"""검토 루프(G) 채점: 사람 라벨 CSV 와 review_key.json 으로 층별 결과를 낸다.

입력: 사람 라벨 CSV (GET /api/review/export 또는 #/review 의 CSV, review_labels.COLUMNS), review_key.json (review_items.py 가 만든 키).
층: validated(검증 통과) / not_arbitrage(해당 없음) / hold_top(모델 점수 높은 보류) / hold_random(무작위 보류).
읽는 법:
  validated 층에서 사람도 arbitrage 라고 한 비율이 사람 기준 정밀도다 (Wilson 95% 구간). 59건이 단순 무작위로 뽑혔으므로
  Clopper-Pearson 한쪽 95% 하한도 낸다 (59건 모두 맞으면 약 95.1%, 2건 틀리면 약 89.7%).
  not_arbitrage 층에서 사람이 arbitrage 라고 한 건수는 검증기가 놓쳤거나 잘못 뺀 것이다. 그 비율의 Clopper-Pearson 한쪽 95% 상한도 낸다
  (29건에서 0건이면 약 9.8%). 이 층의 모집단은 스왑 2개 이상인 해당 없음 거래다.
  hold_top 과 hold_random 에서 사람이 arbitrage 라고 한 비율의 차이(Fisher 정확 검정, 양쪽)가
  우선순위 모델을 검증기와 독립적으로 확인하는 숫자다.
  unclear 는 비율의 분모에서 빼고 따로 센다. 검토자 두 명이 같은 거래를 다르게 봤으면 충돌로 두고 비율에 넣지 않는다.
  검토자가 둘 이상이고 같은 거래를 봤으면 겹친 건수·일치 건수·Cohen kappa 를 낸다.
주의: 지금 판(label-guide-v2)의 라벨은 검토 화면이 보여 준 프로그램의 제안을 보고 사람이 확인한 것이라 독립(블라인드) 판정이 아니다.
  위의 59건·29건 통계 주장(0.95^59 등)은 독립 판정을 전제로 계산한 것이다. 결과에 `caution` 한 줄을 싣고,
  다른 판(label-guide-v1, 블라인드)의 기록은 섞지 않고 `records_other_guide` 로 세기만 한다
  (review_labels.read_csv 는 그런 행을 이미 버린 행으로 돌려준다).

사용:
  python3 data-pipeline/review_eval.py --labels review_labels.csv --key radius-data/review/review_key.json --out radius-data/review/review_eval.json
"""
import argparse
from collections import Counter
import itertools
import json
import math
from pathlib import Path

import evaluate_answer_set as ev
import review_labels as rl

LAYER_ORDER = ("validated", "not_arbitrage", "hold_top", "hold_random")
LAYER_NAME = {"validated": "검증 통과", "not_arbitrage": "해당 없음", "hold_top": "보류(모델 상위)", "hold_random": "보류(무작위)"}
WAITING = "검토 대기"
CAUTION = f"제안을 본 검토({rl.GUIDE_VERSION})라 독립 판정이 아니다. 59건·29건 통계 주장은 독립 판정을 전제로 한 것이다."


def fisher_exact(a, b, c, d):
    """2x2 표 [[a, b], [c, d]] 의 Fisher 정확 검정 양쪽 p 값 (관측보다 확률이 같거나 작은 표를 모두 더한다)."""
    row1, row2, col1, n = a + b, c + d, a + c, a + b + c + d
    if n == 0:
        return None
    denom = math.comb(n, col1)
    prob = lambda x: math.comb(row1, x) * math.comb(row2, col1 - x) / denom
    lo, hi = max(0, col1 - row2), min(row1, col1)
    observed = prob(a)
    return round(min(1.0, sum(p for p in map(prob, range(lo, hi + 1)) if p <= observed * (1 + 1e-9))), 4)


def clopper_pearson(k, n, alpha=0.05):
    """Clopper-Pearson 한쪽 구간 (표준 라이브러리 이분법). -> (하한, 상한): 각각 한쪽 1-alpha 신뢰수준, n 이 0 이면 None.
    하한: P(X>=k | p) = alpha 인 p (k=0 이면 0), 상한: P(X<=k | p) = alpha 인 p (k=n 이면 1)."""
    if n == 0:
        return None, None
    cdf = lambda p: sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))  # P(X<=k)

    def solve(f):  # f 는 p 에 대해 줄어드는 함수, f(p) = alpha 인 p
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) > alpha else (lo, mid)
        return (lo + hi) / 2

    upper = 1.0 if k == n else solve(cdf)
    lower = 0.0 if k == 0 else 1 - solve(lambda q: sum(math.comb(n, i) * q ** i * (1 - q) ** (n - i) for i in range(n - k + 1)))
    return round(lower, 4), round(upper, 4)


def per_labeler(records):
    """{거래 해시: {검토자: 가장 늦은 기록}} (같은 검토자가 여러 번 저장했으면 늦은 것)."""
    latest = {}
    for r in sorted(records, key=lambda r: (r["reviewed_at"], r["line"])):
        latest.setdefault(r["tx_hash"], {})[r["labeler"]] = r
    return latest


def agreement(latest, key_hashes):
    """검토자가 둘 이상이면 검토자 쌍마다 겹친 건수·일치 건수·Cohen kappa. 한 명이면 {'reviewers': 1}."""
    names = sorted({n for tx, by in latest.items() if tx in key_hashes for n in by})
    if len(names) < 2:
        return {"reviewers": len(names), "note": "검토자 1명" if names else WAITING}
    pairs = []
    for a, b in itertools.combinations(names, 2):
        both = [(by[a]["label"], by[b]["label"]) for tx, by in latest.items() if tx in key_hashes and a in by and b in by]
        pairs.append({"reviewers": f"{names.index(a) + 1}-{names.index(b) + 1}", "overlap": len(both),
                      "agree": sum(x == y for x, y in both), "kappa": ev.kappa(both)})
    return {"reviewers": len(names), "pairs": pairs}


def evaluate(records, key):
    """records: review_labels.read_csv 의 기록 목록, key: review_key.json 목록. -> 결과 dict.
    지금 판(rl.GUIDE_VERSION)이 아닌 기록은 집계에서 빼고 수만 센다."""
    other = sum(r.get("guide_version") != rl.GUIDE_VERSION for r in records)
    records = [r for r in records if r.get("guide_version") == rl.GUIDE_VERSION]
    by_tx = {k["tx_hash"].lower(): k for k in key}
    latest = per_labeler([r for r in records if r["tx_hash"] in by_tx])
    labels, conflicts = rl.resolve([r for r in records if r["tx_hash"] in by_tx])
    layers = {}
    for layer in LAYER_ORDER:
        items = [k for k in key if k["layer"] == layer]
        got = [k for k in items if k["tx_hash"].lower() in labels]
        dist = Counter(labels[k["tx_hash"].lower()]["label"] for k in got)
        decided = len(got) - dist["unclear"]  # unclear 는 분모에서 뺀다
        arb = dist["arbitrage"]
        layers[layer] = {"n": len(items), "reviewed": len(got), "unreviewed": len(items) - len(got) - sum(
            k["tx_hash"].lower() in conflicts for k in items),
            "conflicts": sum(k["tx_hash"].lower() in conflicts for k in items),
            "labels": {l: dist[l] for l in rl.LABELS}, "unclear": dist["unclear"], "decided": decided,
            "human_arbitrage": ev.ratio(arb, decided)}
    total = sum(v["reviewed"] for v in layers.values())
    out = {"version": "review-eval-v1", "guide_version": rl.GUIDE_VERSION, "caution": CAUTION, "records": len(records),
           "records_other_guide": other, "records_not_in_key": sum(r["tx_hash"] not in by_tx for r in records),
           "transactions_reviewed": total, "conflicts": len(conflicts)}
    if not total:
        out.update(status=WAITING, layers=layers)
        return out
    human = lambda k: labels.get(k["tx_hash"].lower(), {}).get("label")
    pick = lambda layer, test: [{"n": k["n"], "tx": ev.mask_tx(k["tx_hash"]), "human": human(k)} for k in key
                                if k["layer"] == layer and human(k) is not None and test(human(k))]
    top, rnd = layers["hold_top"]["human_arbitrage"], layers["hold_random"]["human_arbitrage"]
    diff = None
    if top["n"] and rnd["n"]:
        diff = {"top_minus_random": round(top["value"] - rnd["value"], 4),
                "fisher_p": fisher_exact(top["k"], top["n"] - top["k"], rnd["k"], rnd["n"] - rnd["k"])}
    out.update(
        status="채점됨", layers=layers,
        validated_precision=dict(layers["validated"]["human_arbitrage"],
                                 lower95_one_sided=clopper_pearson(layers["validated"]["human_arbitrage"]["k"],
                                                                   layers["validated"]["human_arbitrage"]["n"])[0],
                                 mismatches=pick("validated", lambda l: l not in ("arbitrage", "unclear"))),
        not_arbitrage_missed=dict(count=layers["not_arbitrage"]["labels"]["arbitrage"],
                                  upper95_one_sided=clopper_pearson(layers["not_arbitrage"]["human_arbitrage"]["k"],
                                                                    layers["not_arbitrage"]["human_arbitrage"]["n"])[1], items=pick("not_arbitrage", lambda l: l == "arbitrage")),
        hold_top_vs_random=dict(hold_top=top, hold_random=rnd, **(diff or {"top_minus_random": None, "fisher_p": None})),
        agreement=agreement(latest, set(by_tx)),
        note="사람 라벨은 docs/LABEL_GUIDE.md 기준을 적용한 값이라, 이 숫자는 검증기가 그 기준을 맞게 적용했는지만 말해 준다. "
             "보류 두 층은 15건씩이라 구간이 넓고, 무작위 300개 주소의 거래에만 해당한다. 해당 없음 층은 스왑 2개 이상인 거래만 해당한다.")
    return out


def pct(r):
    return "n=0" if not r["n"] else f"{r['k']}/{r['n']} = {r['value']:.1%} (95% {r['ci'][0]:.1%}~{r['ci'][1]:.1%})"


def summary(res):
    """콘솔에 찍을 한국어 요약 (줄 목록). 마지막 줄은 주의 문구."""
    caution = f"주의: {res['caution']} 다른 판 기록 {res['records_other_guide']}건은 세지 않았다."
    if res["status"] == WAITING:
        return [f"{WAITING}: 키에 있는 거래의 사람 라벨이 0건입니다 (기록 {res['records']}건, 키 밖 {res['records_not_in_key']}건)", caution]
    out = [f"사람 라벨 거래 {res['transactions_reviewed']}건 (기록 {res['records']}건, 충돌 {res['conflicts']}건, 키 밖 {res['records_not_in_key']}건)"]
    for layer in LAYER_ORDER:
        v = res["layers"][layer]
        dist = ", ".join(f"{l} {n}" for l, n in v["labels"].items() if n) or "없음"
        out.append(f"[{LAYER_NAME[layer]}] {v['n']}건 중 검토 {v['reviewed']}, 미검토 {v['unreviewed']}, 충돌 {v['conflicts']}: {dist} (판단 불가 {v['unclear']}건은 분모 제외)")
    p = res["validated_precision"]
    out.append(f"검증 통과 중 사람도 arbitrage: {pct(p)}; 어긋난 건 {len(p['mismatches'])}건 " + ", ".join(f"{m['n']}({m['human']})" for m in p["mismatches"]))
    if p["lower95_one_sided"] is not None:
        out.append(f"검증 통과 중 맞는 비율 한쪽 95% 하한 (Clopper-Pearson): {p['lower95_one_sided']:.1%}")
    out.append(f"해당 없음 중 사람이 arbitrage 라고 한 건: {res['not_arbitrage_missed']['count']}건 " + ", ".join(m["n"] for m in res["not_arbitrage_missed"]["items"]))
    if res["not_arbitrage_missed"]["upper95_one_sided"] is not None:
        out.append(f"해당 없음 중 놓친 arbitrage 비율 한쪽 95% 상한 (Clopper-Pearson, 스왑 2개 이상 거래 기준): {res['not_arbitrage_missed']['upper95_one_sided']:.1%}")
    h = res["hold_top_vs_random"]
    out.append(f"보류 모델 상위 arbitrage 비율: {pct(h['hold_top'])}")
    out.append(f"보류 무작위 arbitrage 비율: {pct(h['hold_random'])}")
    out.append("두 비율 차이: " + ("계산 불가 (한쪽 분모 0)" if h["fisher_p"] is None else f"{h['top_minus_random']:+.1%}p, Fisher 정확 검정 p = {h['fisher_p']}"))
    a = res["agreement"]
    if "pairs" in a:
        out += [f"검토자 {p['reviewers']}: 겹친 {p['overlap']}건, 일치 {p['agree']}건, kappa {p['kappa']}" for p in a["pairs"]]
    else:
        out.append(a["note"])
    return out + [caution]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", required=True, help="사람 라벨 CSV (review_labels.COLUMNS)")
    ap.add_argument("--key", required=True, help="review_key.json")
    ap.add_argument("--out", help="결과 JSON 경로")
    args = ap.parse_args()
    records, rejected = rl.read_csv(args.labels)
    res = evaluate(records, json.loads(Path(args.key).read_text(encoding="utf-8")))
    res["rejected_rows"] = len(rejected)
    if args.out:
        Path(args.out).write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("\n".join(summary(res)))
    if rejected:
        print(f"버린 행 {len(rejected)}건: " + "; ".join(f"{line}행 {why}" for line, why in rejected[:5]))


if __name__ == "__main__":
    main()
