"""직접 근거 검증기 결과(radius-data/direct_evidence/*_v3/results.json)에서 #/screen·#/evidence 화면에 쓰는 필드만 뽑는다.

사용: python3 export_direct_evidence.py [--root <radius-data 경로>] [출력 경로]
기본 출력은 이 폴더의 direct_evidence.json. 재생성 순서는 VERIFY.md.
- 무작위 300개 주소: 주소별 상태 개수 + 아비트라지 검증·청산·LP 회수 거래의 상세(순환·순이익·7개 근거).
  보류는 상세 없이 개수와 사유 분포만 싣는다. 비아비트라지는 개수만 싣는다.
- 알려진 5개(known_arb5)·대조군(controls): 대상별 상태 개수만 싣고, 주소는 0x1234…abcd 로 가린다
  (알려진 5개는 협력사에서 비공개로 받은 주소다).
- 단계 변화: v6 보고서(검증기 없음)와 이 화면의 screen_review.json(v10, 검증기 v3) 단계가 다른 주소.
- 이전 검증기 → 지금: 이전 검증기(v2) 결과(*_v2 폴더)의 상태 개수와,
  이전 검증기로 만든 보고서(v9)와 v10 사이에 단계가 바뀐 주소 (주소별 검증 거래 수 이전·지금).
판정·수치는 results.json 값을 그대로 옮기고, 토큰 수량만 소수 자릿수로 환산한다.
"""
import argparse, hashlib, json, pathlib
from collections import Counter
from datetime import datetime, timezone, timedelta
from decimal import Decimal

HERE = pathlib.Path(__file__).resolve().parent
STATUSES = ("arbitrage_validated", "liquidation", "lp_redemption", "hold", "not_arbitrage")
DETAIL_STATUSES = ("arbitrage_validated", "liquidation", "lp_redemption")
GATES = ("successful_execution", "distinct_markets", "same_asset_quantity", "complete_cash_flow",
         "net_profit", "price_gap_source", "alternatives")
# 시작 토큰(순이익을 재는 토큰)의 소수 자릿수. 그 밖의 토큰은 전송 원문(raw)에서 찾고, 없으면 수량 없이 주소만 보인다.
KNOWN_TOKENS = {"0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": ("USDC", 6),
                "0x4200000000000000000000000000000000000006": ("WETH", 18)}
TOP_REASONS = 6
V6_REPORT = "random300/deliverables-v6/review_report.json"
PREVIOUS_REPORT = "liquidation/deliverables-v9-liquidation/review_report.json"  # 이전 검증기(v2)를 켠 보고서 (v1 은 random300/deliverables-v7-direct)
RUNS = {"random300": "random300_v3", "known_arb5": "known_arb5_v3", "controls": "controls_v3"}  # 검증기 v3
PREVIOUS_RUNS = {"random300": "random300_v2", "known_arb5": "known_arb5_v2", "controls": "controls_v2"}  # 이전 검증기 v2 (v1 은 접미사 없는 폴더)


def mask(address):
    """direct_evidence.mask 와 같은 규칙: 앞 6자·끝 4자."""
    return address[:6] + "…" + address[-4:] if address and address.startswith("0x") and len(address) == 42 else address


def mask_label(label):
    kind, _, addr = label.partition(":")
    return f"{kind}:{mask(addr)}" if addr else label


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_root(explicit=None):
    if explicit:
        return pathlib.Path(explicit)
    for base in (HERE.parent, *HERE.parents):  # 워크트리(.claude/worktrees/…)에서도 원래 체크아웃의 radius-data 를 찾는다
        if (base / "radius-data" / "direct_evidence" / RUNS["random300"] / "results.json").exists():
            return base / "radius-data"
    raise FileNotFoundError(f"radius-data/direct_evidence/{RUNS['random300']}/results.json 없음")


def token_meta(root, tokens, paths=None):
    """전송 원문에서 토큰 기호·소수 자릿수를 찾는다. 시작 토큰 두 개는 고정값.
    paths 를 주면 그 원문 파일만 본다 (실시간 판정: 그 주소의 원문 하나)."""
    meta = {t: dict(symbol=s, decimals=d) for t, (s, d) in KNOWN_TOKENS.items() if t in tokens}
    for path in sorted((root / "random300").glob("*/raw/0x*.json")) if paths is None else paths:
        if len(meta) == len(tokens):
            break
        raw = json.loads(path.read_text(encoding="utf-8"))
        for side in ("out", "in"):
            for t in raw[side]:
                rc = t.get("rawContract") or {}
                a = (rc.get("address") or "").lower()
                if a in tokens and a not in meta and rc.get("decimal"):
                    meta[a] = dict(symbol=t.get("asset"), decimals=int(rc["decimal"], 16))
    return meta


def units(raw, decimals):
    """원시 수량 → 소수 문자열 (최대 12자리, 끝 0 제거)."""
    if raw is None:
        return None
    d = Decimal(str(raw)) / (Decimal(10) ** decimals)
    s = format(d.quantize(Decimal(1).scaleb(-min(decimals, 12))), "f")
    return (s.rstrip("0").rstrip(".") if "." in s else s) or "0"


def cycle_of(e):
    """에피소드의 순환: primary_cycle 이 있으면 그것, 없으면 검증기가 찾은 첫 순환."""
    pc = e.get("primary_cycle")
    if pc:
        return pc["start_token"], pc["legs"]
    if e.get("cycles"):
        c = e["cycles"][0]
        by = {s["log_index"]: s for s in e["swaps"]}
        return c["start_token"], [by[i] for i in c["log_indices"] if i in by]
    return None, []


def gate_row(gid, g):
    ev = g.get("evidence") or []
    return dict(id=gid, status=g["status"], detail=g.get("detail"),
                log_indices=sorted({i for x in ev for i in x.get("log_indices", [])}),
                rpc_sources=sum(1 for x in ev if x.get("method")))


def episode_row(e, meta):
    start, legs = cycle_of(e)
    m = meta.get(start)
    dec = m["decimals"] if m else None
    gas = e["gas"]
    # v2: ETH 와 WETH 를 한 자산으로 센 순증가(net_asset_deltas). v1 결과에는 없어 토큰 전송 기준으로 대신한다.
    gross = (e.get("net_asset_deltas") or e["net_token_deltas"]).get(start) if start else None
    net = e.get("net_profit_start_token")
    return dict(
        tx=e["tx_hash"], block=e["block_number"], time=e["timestamp"], status=e["status"],
        eoa=e["eoa"], contract=e["contract"], flash_loan=bool(e.get("flash_loan_funding")),
        cycle=dict(start_token=start, legs=[dict(log_index=l["log_index"], kind=l["kind"], market=l["market"],
                                                 token_in=l["token_in"], token_out=l["token_out"],
                                                 amount_in=str(l["amount_in"]), amount_out=str(l["amount_out"]))
                                            for l in legs],
                   markets=list(dict.fromkeys(l["market"] for l in legs))),
        # 순이익 단위: 시작 토큰. 환산은 소수 자릿수를 알 때만 (모르면 원시 단위 문자열)
        money=dict(unit=(m or {}).get("symbol") or start, decimals=dec,
                   gain=units(gross, dec) if dec is not None and gross is not None else gross,
                   gas=units(gas.get("in_start_token"), dec) if dec is not None and gas.get("in_start_token") is not None else gas.get("in_start_token"),
                   net=units(net, dec) if dec is not None and net is not None else net,
                   gas_eth=units(gas["fee_wei"], 18), gas_basis=(gas.get("conversion") or {}).get("basis")),
        gates=[gate_row(g, e["gates"][g]) for g in GATES],
        reasons=e["reasons"], lp_redemption=bool(e.get("lp_redemption")))


def address_entry(rows, meta):
    """주소 한 개의 검증 결과 (direct_evidence.json addresses 의 값). rows: 그 주소 표본 틀의 에피소드."""
    holds = [r for r in rows if r["status"] == "hold"]
    return dict(transactions=len(rows), counts=counts_of(rows), hold_reasons=top_reasons(holds),
                episodes=[episode_row(e, meta) for e in sorted(rows, key=lambda r: (r["block_number"], r["tx_index"]))
                          if e["status"] in DETAIL_STATUSES])


def counts_of(rows):
    c = Counter(r["status"] for r in rows)
    return {s: c.get(s, 0) for s in STATUSES}


def top_reasons(rows):
    c = Counter(x for r in rows for x in r["reasons"])
    return [[k, n] for k, n in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_REASONS]]


def run_summary(result):
    by = result["summary"]["by_target"]
    targets = []
    for label, b in by.items():
        targets.append(dict(label=mask_label(label), group=b["frame"]["group"], frame=b["frame"]["frame"],
                            transactions=b["transactions"], counts={s: b[s] for s in STATUSES},
                            top_reasons=[[k, n] for k, n in sorted(b["reasons"].items(), key=lambda kv: (-kv[1], kv[0]))[:TOP_REASONS]]))
    t = result["summary"]["total"]
    return dict(n_per_target=result["n_per_target"], to_block=result["to_block"], generated_at=result["generated_at"],
                transactions=t["transactions"], counts={s: t[s] for s in STATUSES}, targets=targets)


def stage_changes(v6, rows, by_addr):
    """검증기를 끈 v6 와 지금(v10) 단계가 다른 주소. group/label 이 지금 단계."""
    old = {r["address"]: r for r in v6["population"]}
    out = []
    for a in rows:
        o = old[a["address"]]
        if o["group"] != a["group"]:
            out.append(dict(address=a["address"], v6_group=o["group"], v6_label=o["assessment"],
                            group=a["group"], label=a["label"], independent_episodes=a["independent_episodes"],
                            validated=by_addr[a["address"]]["counts"]["arbitrage_validated"]))
    return sorted(out, key=lambda x: (x["group"], -x["independent_episodes"], x["address"]))


def version_changes(prev_report, rows, before, after):
    """이전 검증기(PREVIOUS_REPORT) → 지금 검증기(screen_review.json) 에서 단계가 바뀐 주소와 주소별 검증 거래 수."""
    old = {r["address"]: r for r in prev_report["population"]}
    out = []
    for a in rows:
        o = old[a["address"]]
        if o["group"] != a["group"]:
            out.append(dict(address=a["address"], previous_group=o["group"], group=a["group"],
                            validated_previous=before.get(a["address"], 0), validated=after.get(a["address"], 0)))
    return sorted(out, key=lambda x: (x["group"], -x["validated"], x["address"]))


def validated_by_address(result):
    c = Counter(e["frame_address"] for e in result["episodes"] if e["status"] == "arbitrage_validated")
    return dict(c)


def export(root, screen, exported_at=None):
    rd = root / "direct_evidence"
    raw300 = (rd / RUNS["random300"] / "results.json").read_bytes()
    res = json.loads(raw300)
    per = {}
    for e in res["episodes"]:
        per.setdefault(e["frame_address"], []).append(e)
    detail = [e for rows in per.values() for e in rows if e["status"] in DETAIL_STATUSES]
    tokens = set()
    for e in detail:
        s, legs = cycle_of(e)
        tokens |= {s} | {l[k] for l in legs for k in ("token_in", "token_out")}
    meta = token_meta(root, tokens - {None})
    addresses = {}
    for addr in sorted(per):
        addresses[addr] = address_entry(per[addr], meta)
    runs = {}
    for name in ("known_arb5", "controls"):
        runs[name] = run_summary(json.loads((rd / RUNS[name] / "results.json").read_text(encoding="utf-8")))
    prev = {n: json.loads((rd / d / "results.json").read_text(encoding="utf-8")) for n, d in PREVIOUS_RUNS.items()}
    previous = dict(verifier=prev["random300"]["verifier"],
                    runs={n: dict(transactions=r["summary"]["total"]["transactions"],
                                  counts={s: r["summary"]["total"][s] for s in STATUSES}) for n, r in prev.items()},
                    sources={n: dict(file=f"radius-data/direct_evidence/{d}/results.json", sha256=sha_file(rd / d / "results.json"))
                             for n, d in PREVIOUS_RUNS.items()})
    v6 = json.loads((root / V6_REPORT).read_text(encoding="utf-8"))
    prev_report = json.loads((root / PREVIOUS_REPORT).read_text(encoding="utf-8"))
    changes = stage_changes(v6, screen["addresses"], addresses)
    moved = version_changes(prev_report, screen["addresses"], validated_by_address(prev["random300"]), validated_by_address(res))
    t = res["summary"]["total"]
    return dict(
        meta=dict(source_file=f"radius-data/direct_evidence/{RUNS['random300']}/results.json", source_sha256=hashlib.sha256(raw300).hexdigest(),
                  verifier=res["verifier"], source_generated_at=res["generated_at"], to_block=res["to_block"],
                  n_per_target=res["n_per_target"], verifier_code_sha256=res["code_sha256"], scope=res["scope"],
                  exported_at=exported_at or datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                  generator=dict(file="mockup-data/export_direct_evidence.py", sha256=sha_file(pathlib.Path(__file__))),
                  other_sources={n: dict(file=f"radius-data/direct_evidence/{RUNS[n]}/results.json",
                                         sha256=sha_file(rd / RUNS[n] / "results.json")) for n in runs},
                  v6_report=dict(file="radius-data/" + V6_REPORT, sha256=sha_file(root / V6_REPORT)),
                  previous_report=dict(file="radius-data/" + PREVIOUS_REPORT, sha256=sha_file(root / PREVIOUS_REPORT)),
                  rules=sorted(res.get("rules", {}))),
        gates=list(GATES),
        random300=dict(transactions=t["transactions"], counts={s: t[s] for s in STATUSES}),
        tokens=meta, addresses=addresses, runs=runs, stage_changes=changes, previous=previous,
        version_changes=moved)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", help="radius-data 경로 (기본: 상위 폴더에서 찾음)")
    ap.add_argument("out", nargs="?", default=str(HERE / "direct_evidence.json"))
    args = ap.parse_args()
    screen = json.loads((HERE / "screen_review.json").read_text(encoding="utf-8"))
    data = export(find_root(args.root), screen)
    pathlib.Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", args.out, len(data["addresses"]), "addresses", data["random300"]["counts"], len(data["stage_changes"]), "stage changes")


if __name__ == "__main__":
    main()
