"""주소 행동 패턴 지표: 반복 경로, 자금 집중·분산, 이상 패턴.

주소마다 전송 이력(공통 관측 구간)과 직접 근거 검증기 v2 에피소드로 지표를 계산한다.
- 반복 경로: 검증기가 해석한 스왑이 지난 풀 순서(경로)를 에피소드마다 만들고, 앞에서 이미 나온 경로를 다시 쓴 비율.
- 자금 집중·분산: 값이 있는 ETH·토큰 이동의 송신·수신 상대 HHI, 최다 상대 비중, fan-in/fan-out, 흐름 모양.
- 이상 패턴: 지표 12개에 robust z-score(중앙값·MAD)를 무작위 300개 기준으로 적용. 상위 3개 |z| 평균이 점수,
  그 3개 지표가 이유다. 이상 = 드문 행동이라는 뜻이고 위험·불법·아비트라지라는 뜻이 아니다.

네트워크를 쓰지 않는다. 대조군·다른 송신 EOA 의 이력은 operator_graph.py 가 남긴 캐시에서 읽는다.
비공개 주소 목록은 operator_graph.py 결과(graph.json 의 private)를 쓴다.

사용:
  python3 data-pipeline/patterns.py --data ../radius-data --public mockup-data/patterns.json
"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import json
import math
import statistics
from pathlib import Path

import operator_graph as og
from pipeline import now, write_json

VERSION = "patterns-v1"
CAP = 10.0            # |z| 상한 (한 지표가 점수를 독점하지 않게). 탐색값
TOP_REASONS = 3       # 점수에 쓰는 지표 수 = 이유로 보여 줄 지표 수
FLAG_SCORE = 3.5      # 이상 표시 기준. 수정 z 점수의 관례값(Iglewicz & Hoaglin 1993), 이 데이터로 보정하지 않음
FLOW_MIN = 10         # 흐름 모양: 상대 수 최소
FLOW_RATIO = 5        # 흐름 모양: 한쪽 상대 수가 다른 쪽의 이 배 이상
SINK_SHARE = 0.8      # 흐름 모양: 송신 이동의 이 비율 이상이 한 곳으로
SINK_MIN = 5          # 흐름 모양: 송신 이동 최소 건수
TOP_LIST = 15

# (이름, 화면 이름, 변환, 설명). 변환 'log' = log10(1+x)
FEATURES = [
    ("out_per_day", "하루 송신 거래", "log", "공통 구간에서 보낸 거래 수 / 일"),
    ("in_per_day", "하루 수신 이동", "log", "받은 ETH·토큰 이동 수 / 일"),
    ("hour_evenness", "시간대 균등도", None, "24시간(UTC) 송신 분포의 정규화 엔트로피. 1 이면 하루 종일 고르게"),
    ("gap_median_s", "송신 간격 중앙값", "log", "연속한 송신 거래 사이 초"),
    ("call_top_share", "최다 호출 상대 비중", None, "보낸 거래 중 가장 많이 보낸 상대의 비중 (0 주소·EntryPoint 제외)"),
    ("out_hhi", "보낸 상대 집중도", None, "값이 있는 송신 이동의 상대별 건수 HHI (1 = 한 곳)"),
    ("in_hhi", "받은 상대 집중도", None, "값이 있는 수신 이동의 상대별 건수 HHI"),
    ("fan_out", "보낸 상대 수", "log", "값을 보낸 서로 다른 주소 수"),
    ("fan_in", "받은 상대 수", "log", "값을 받은 서로 다른 주소 수"),
    ("zero_value_share", "금액 없는 호출 비중", None, "보낸 거래 중 ETH 0 인 비중"),
    ("token_kinds", "다룬 토큰 종류", "log", "ERC-20 토큰 종류 수"),
    ("path_reuse", "경로 재사용 비율", None, "스왑이 있는 검증 에피소드 중 앞에서 나온 풀 경로를 다시 쓴 비율"),
]
FEATURE_NAMES = [f[0] for f in FEATURES]


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def common_start(raw):
    """screen_addresses.common_start 와 같음: 잘린 쪽의 가장 오래된 시각. 이 시각 이후(엄격히)만 쓴다."""
    tr = raw.get("truncated") or {}
    s = [min(t["metadata"]["blockTimestamp"] for t in raw[k]) for k in ("out", "in") if tr.get(k) and raw.get(k)]
    return max(s) if s else None


def hhi(counter):
    n = sum(counter.values())
    return round(sum((v / n) ** 2 for v in counter.values()), 4) if n else None


def entropy_evenness(hours):
    n = sum(hours)
    if not n:
        return None
    return round(-sum(c / n * math.log(c / n) for c in hours if c) / math.log(24), 4)


def path_stats(episodes):
    """에피소드(블록·거래 순서)마다 스왑 풀 경로. 재사용 비율 = (경로 있는 에피소드 - 서로 다른 경로) / 경로 있는 에피소드."""
    paths = []
    for e in sorted(episodes, key=lambda e: (e["block_number"], e.get("tx_index", 0), e["tx_hash"])):
        legs = sorted((e.get("swaps") or []) + (e.get("vault_swaps") or []), key=lambda s: s.get("log_index", 0))
        p = tuple(s["market"] for s in legs if s.get("market"))
        if p:
            paths.append(p)
    status = Counter(e["status"] for e in episodes)
    if not paths:
        return dict(episodes=len(episodes), with_path=0, distinct=0, reuse=None, top_path=None, top_share=None,
                    status=dict(status))
    c = Counter(paths)
    top, n = c.most_common(1)[0]
    return dict(episodes=len(episodes), with_path=len(paths), distinct=len(c), reuse=round(1 - len(c) / len(paths), 4),
                top_path=list(top), top_count=n, top_share=round(n / len(paths), 4), status=dict(status))


def flow_shape(fan_in, fan_out, out_top_share, out_moves):
    """자금 흐름 모양. 위에서부터 처음 맞는 것."""
    if out_moves >= SINK_MIN and out_top_share is not None and out_top_share >= SINK_SHARE:
        return "sink"         # 보낸 돈 대부분이 한 곳으로
    if fan_in >= FLOW_MIN and fan_in >= FLOW_RATIO * max(fan_out, 1):
        return "collect"      # 여러 곳에서 받아 모음
    if fan_out >= FLOW_MIN and fan_out >= FLOW_RATIO * max(fan_in, 1):
        return "distribute"   # 여러 곳으로 나눠 보냄
    return "mixed"


def features(address, raw, episodes):
    """주소 하나의 지표. 공통 관측 구간(잘린 쪽 경계 이후)만 쓴다."""
    a = address.lower()
    start = common_start(raw)
    rows = [r for r in og.transfers(raw) if start is None or r["ts"] > start]
    sent = {}
    for r in rows:
        if r["category"] == "external" and r["sender"] == a and r["hash"] not in sent:
            sent[r["hash"]] = r
    out_tx = list(sent.values())
    times = sorted(ts(r["ts"]) for r in rows)
    span = max((times[-1] - times[0]) / 86400, 1 / 24) if times else None
    hours = [0] * 24
    for r in out_tx:
        hours[int(r["ts"][11:13])] += 1
    gaps = [y - x for x, y in zip(sorted(ts(r["ts"]) for r in out_tx), sorted(ts(r["ts"]) for r in out_tx)[1:])]
    calls = Counter(r["to"] for r in out_tx if r["to"] and r["to"] != a)
    counted = Counter({p: n for p, n in calls.items() if p != og.ZERO})
    ranked = [(p, n) for p, n in counted.most_common() if p not in og.ENTRYPOINTS]
    moves = [r for r in rows if r["value"] > 0 and r["sender"] != r["to"]]
    out_c = Counter(r["to"] for r in moves if r["sender"] == a)
    in_c = Counter(r["sender"] for r in moves if r["to"] == a)
    tokens = {r["asset"] for r in rows if r["category"] == "erc20" and r["asset"]}
    out_top = out_c.most_common(1)[0] if out_c else (None, 0)
    in_top = in_c.most_common(1)[0] if in_c else (None, 0)
    path = path_stats(episodes)
    f = dict(
        out_per_day=round(len(out_tx) / span, 3) if span else None,
        in_per_day=round(sum(in_c.values()) / span, 3) if span else None,
        hour_evenness=entropy_evenness(hours),
        gap_median_s=statistics.median(gaps) if gaps else None,
        call_top_share=round(ranked[0][1] / sum(counted.values()), 4) if ranked else None,
        out_hhi=hhi(out_c), in_hhi=hhi(in_c), fan_out=len(out_c), fan_in=len(in_c),
        zero_value_share=round(sum(1 for r in out_tx if r["value"] == 0) / len(out_tx), 4) if out_tx else None,
        token_kinds=len(tokens), path_reuse=path["reuse"])
    flow = dict(shape=flow_shape(len(in_c), len(out_c), round(out_top[1] / sum(out_c.values()), 4) if out_c else None,
                                 sum(out_c.values())),
                out_moves=sum(out_c.values()), in_moves=sum(in_c.values()),
                out_top=out_top[0], out_top_share=round(out_top[1] / sum(out_c.values()), 4) if out_c else None,
                in_top=in_top[0], in_top_share=round(in_top[1] / sum(in_c.values()), 4) if in_c else None)
    return dict(address=a, window=[rows[0]["ts"], rows[-1]["ts"]] if rows else None, common_start=start,
                span_days=round(span, 3) if span else None, out_tx=len(out_tx), rows=len(rows),
                top_call=ranked[0][0] if ranked else None, features=f, flow=flow, path=path)


def transform(name, value):
    if value is None:
        return None
    kind = next(t for n, _, t, _ in FEATURES if n == name)
    return math.log10(1 + value) if kind == "log" else float(value)


def reference(rows):
    """기준 집단(무작위 300개)의 지표별 중앙값·MAD·평균 절대 편차 (변환 후)."""
    ref = {}
    for name in FEATURE_NAMES:
        xs = [transform(name, r["features"][name]) for r in rows if r["features"][name] is not None]
        if not xs:
            ref[name] = dict(n=0, median=None, mad=None, meanad=None)
            continue
        med = statistics.median(xs)
        ref[name] = dict(n=len(xs), median=round(med, 6), mad=round(statistics.median(abs(x - med) for x in xs), 6),
                         meanad=round(statistics.fmean(abs(x - med) for x in xs), 6))
    return ref


def robust_z(x, stat):
    """수정 z = (x - 중앙값) / 흩어짐. 흩어짐 = max(1.4826·MAD, 1.2533·평균 절대 편차). 둘 다 0 이면 같으면 0, 다르면 ±상한.
    값이 한쪽에 몰린 지표(시간대 균등도 중앙값 0.98, 최다 호출 비중 중앙값 1 등)는 MAD 가 0 에 가까워 z 가 과하게
    커지므로 평균 절대 편차 쪽을 함께 본다. 300개 중 이상 표시: MAD 만 177개, MAD 가 0 일 때만 평균 절대 편차로
    대체 108개, 지금 식 19개(평균 절대 편차만 쓴 것과 같은 결과) (OPERATOR_PATTERNS.md 7절)."""
    if x is None or stat["median"] is None:
        return None
    d = x - stat["median"]
    scale = max(1.4826 * stat["mad"], 1.2533 * stat["meanad"])
    if not scale:
        return 0.0 if d == 0 else math.copysign(CAP, d)
    return round(max(-CAP, min(CAP, d / scale)), 3)


def score(row, ref):
    z = {n: robust_z(transform(n, row["features"][n]), ref[n]) for n in FEATURE_NAMES}
    ranked = sorted(((n, v) for n, v in z.items() if v is not None), key=lambda x: (-abs(x[1]), x[0]))
    top = ranked[:TOP_REASONS]
    s = round(statistics.fmean(abs(v) for _, v in top), 3) if top else None
    return z, s, [[n, v] for n, v in top]


def analyse(rows_by_set, reference_set="random300"):
    """지표 + 기준 집단 대비 z·점수·순위. 기준 밖 주소는 기준 집단 점수 중 몇 %보다 높은지(percentile)."""
    ref = reference(rows_by_set[reference_set])
    for name, rows in rows_by_set.items():
        for r in rows:
            r["z"], r["score"], r["reasons"] = score(r, ref)
    base = sorted((r for r in rows_by_set[reference_set] if r["score"] is not None), key=lambda r: (-r["score"], r["address"]))
    for i, r in enumerate(base, 1):
        r["rank"] = i
    scores = [r["score"] for r in base]
    for name, rows in rows_by_set.items():
        for r in rows:
            r["flagged"] = r["score"] is not None and r["score"] >= FLAG_SCORE
            if r["score"] is not None:
                r["percentile"] = round(sum(1 for s in scores if s < r["score"]) / len(scores), 4) if scores else None
    return ref


def summary(rows_by_set, ref):
    out = {}
    for name, rows in rows_by_set.items():
        sc = [r["score"] for r in rows if r["score"] is not None]
        reuse = [r["features"]["path_reuse"] for r in rows if r["features"]["path_reuse"] is not None]
        out[name] = dict(n=len(rows), flagged=sum(1 for r in rows if r["flagged"]),
                         score_median=round(statistics.median(sc), 3) if sc else None,
                         flow=dict(Counter(r["flow"]["shape"] for r in rows)),
                         with_path=len(reuse), path_reuse_median=round(statistics.median(reuse), 4) if reuse else None,
                         reasons=dict(Counter(n for r in rows if r["flagged"] for n, _ in r["reasons"]).most_common()))
    return out


def collect(data, private_src=None, progress=print):
    """기준 300개 + 기업 제공 5개 + 대조군 8개 + 다른 송신 EOA 의 지표 행."""
    sets = og.load_sets(data)
    results = og.load_results(data)
    extra = og.other_callers(results, sets)
    eps = defaultdict(list)
    for e in og.unique_episodes(res["episodes"] for res in results.values()):
        eps[e["eoa"].lower()].append(e)
    src = private_src or og.ChainSource([data / "direct_evidence" / "cache"], data / "operator" / "cache", offline=True)
    hist = og.histories(data, sets, extra, src, og.DEFAULT_TO_BLOCK, progress=lambda m: None)
    groups = {"random300": sets["random300"], "known_arb5": sets["known_arb5"],
              "controls_automation": sets["controls_automation"], "controls_human": sets["controls_human"],
              "other_callers": extra}
    rows = {}
    for name, addrs in groups.items():
        rows[name] = []
        for a in addrs:
            raw, source = og.load_raw(hist[a])
            r = features(a, raw, eps.get(a, []))
            r["group"], r["source"] = name, source
            rows[name].append(r)
        progress(f"{name}: {len(rows[name])}")
    return rows


def public_export(rows_by_set, ref, summ, private, meta, screen_groups=None, open_set=None):
    """mockup-data/patterns.json. 300개 주소는 전체 주소(대조군 8개는 가림), 나머지는 가린 주소와 지표만
    (경로·상대 주소 없음). open_set 이 없으면 300개 중 private 에 없는 주소를 연다."""
    if open_set is None:
        open_set = {r["address"] for r in rows_by_set["random300"]} - set(private)
    show = lambda a: og.display(a, private, open_set)
    rd = lambda v: None if v is None else round(v, 4) if isinstance(v, float) else v

    def row(r, full):
        # 가린 주소 행에는 관측 구간 시각을 싣지 않는다 (Base 는 2초 블록이라 시각에서 블록이 정해진다)
        masked = show(r["address"]) != r["address"]
        out = dict(id=show(r["address"]), group=r["group"], score=r["score"], rank=r.get("rank"),
                   percentile=r.get("percentile"), flagged=r["flagged"], reasons=r["reasons"],
                   f={k: rd(v) for k, v in r["features"].items()}, z=r["z"], span_days=r["span_days"], out_tx=r["out_tx"],
                   window=None if masked else r["window"], flow=dict(shape=r["flow"]["shape"], out_moves=r["flow"]["out_moves"],
                                                 in_moves=r["flow"]["in_moves"], out_top_share=r["flow"]["out_top_share"],
                                                 in_top_share=r["flow"]["in_top_share"]),
                   path={k: v for k, v in r["path"].items() if k != "top_path"})
        if full:
            out["flow"].update(out_top=show(r["flow"]["out_top"]), in_top=show(r["flow"]["in_top"]))
            out["path"]["top_path"] = [show(x) for x in r["path"]["top_path"]] if r["path"]["top_path"] else None
            out["top_call"] = show(r["top_call"])
        return out

    addresses = {show(r["address"]): row(r, True) for r in rows_by_set["random300"]}
    top = [show(r["address"]) for r in sorted(rows_by_set["random300"], key=lambda r: r.get("rank") or 1e9)[:TOP_LIST]]
    others = [row(r, False) for name, rows in rows_by_set.items() if name != "random300" for r in rows]
    stage = None
    if screen_groups:
        stage = defaultdict(Counter)
        for r in rows_by_set["random300"]:
            stage["flagged" if r["flagged"] else "not_flagged"][screen_groups.get(r["address"], "unknown")] += 1
        stage = {k: dict(v) for k, v in stage.items()}
    out = dict(version=VERSION, meta=meta, features=[dict(name=n, ko=k, transform=t, text=x) for n, k, t, x in FEATURES],
               reference={k: v for k, v in ref.items()}, summary=summ, top=top, addresses=addresses, others=others,
               stage_vs_flag=stage)
    og.leak_check(json.dumps(out, ensure_ascii=False), set(private) - open_set)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=None, help="radius-data 폴더 (기본: 상위 폴더에서 찾음)")
    ap.add_argument("--graph", default=None, help="operator_graph.py 결과 (기본 <data>/operator/graph.json)")
    ap.add_argument("--out", default=None, help="전체 결과 (기본 <data>/operator/patterns.json)")
    ap.add_argument("--public", default=None, help="가린 화면 데이터 경로 (예: mockup-data/patterns.json)")
    ap.add_argument("--screen", default=str(og.ROOT / "mockup-data" / "screen_review.json"),
                    help="단계 대조용 screen_review.json (없으면 생략)")
    args = ap.parse_args()
    data = Path(args.data) if args.data else og.find_data()
    graph = json.loads(Path(args.graph or data / "operator" / "graph.json").read_text())
    private = set(graph["private"])
    rows = collect(data)
    ref = analyse(rows)
    summ = summary(rows, ref)
    screen_groups = None
    if Path(args.screen).exists():
        screen_groups = {a["address"].lower(): a["group"] for a in json.loads(Path(args.screen).read_text())["addresses"]}
    meta = dict(generated_at=now(), graph_generated_at=graph["meta"]["generated_at"], reference_set="random300",
                code_sha256={f: og.sha_file(Path(__file__).resolve().parent / f) for f in ("patterns.py", "operator_graph.py")},
                parameters=dict(cap=CAP, top_reasons=TOP_REASONS, flag_score=FLAG_SCORE, flow_min=FLOW_MIN,
                                flow_ratio=FLOW_RATIO, sink_share=SINK_SHARE, sink_min=SINK_MIN),
                scope="이상 = 무작위 300개 기준으로 드문 행동. 위험·불법·아비트라지 판정이 아니다. "
                      "지표는 수집한 최근 이력(공통 관측 구간)과 검증기가 본 최근 거래 표본만 쓴다.")
    out = Path(args.out) if args.out else data / "operator" / "patterns.json"
    write_json(out, dict(version=VERSION, meta=meta, reference=ref, summary=summ, rows=rows))
    print(" ".join(f"{k}: n={v['n']} flagged={v['flagged']} median={v['score_median']}" for k, v in summ.items()))
    if args.public:
        pub = public_export(rows, ref, summ, private, meta, screen_groups, og.open_addresses(graph["sets"]))
        Path(args.public).write_text(json.dumps(pub, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print(f"wrote {args.public}")


if __name__ == "__main__":
    main()
