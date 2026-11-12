"""Compare the verifier's answer-set predictions with the (preliminary, automated) final labels.

Inputs live outside the repository (radius-data/, company data). Default data root is
`../radius-data` relative to the repository root; override with --data.
  answer_set/blind/_key_DO_NOT_GIVE_LABELER.json   [{id, tx_hash, source}] source: answer_set | r300_validated | r300_other
  answer_set/blind/labeler/labels.csv              independent labeller (blind to the verifier)
  answer_set/adjudication/adjudicated.csv          58 re-judged rows; true_label overrides the labeller
  answer_set/predictions.json                      verifier on the answer-set transactions (used first)
  direct_evidence/random300/results.json           verifier on the 300 addresses
  answer_set/candidates.json                       stratum (S1/S2) per transaction, pool sizes, weights

Final label = adjudicated true_label if present, else the labeller's label. Negative class for
arbitrage-vs-not: not_arbitrage, lp_redemption, liquidation. `unclear` is excluded from metrics and
counted separately. Verifier: arbitrage_validated = positive, hold = abstain, the rest = negative.
The output has masked hashes and addresses only.

Usage: python3 data-pipeline/evaluate_answer_set.py [--data <radius-data>] [--out mockup-data/answer_set_eval.json]
"""
import argparse
import csv
from collections import Counter
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS_SOURCE = "독립 판정 에이전트 라벨(328건) + 원문 재판정 58건. 사람 라벨 아님"
NEGATIVE = ("not_arbitrage", "lp_redemption", "liquidation")
VERIFIER_NEGATIVE = ("not_arbitrage", "liquidation", "lp_redemption")
SETS = ("answer_set", "r300_validated", "r300_other")
LABELS = ("arbitrage", "not_arbitrage", "liquidation", "lp_redemption", "unclear")
STATUSES = ("arbitrage_validated", "hold", "not_arbitrage", "liquidation", "lp_redemption")
NOTES = ("예비 라벨(자동 판정, 사람 확인 전). 관측 창은 20블록 3개, 층 S1 에는 여러 단계 경로가 섞여 있다. "
         "재현율은 보류를 미검출로 센다. 가중 재현율은 S1 을 풀 크기/표본 크기로 환산한 값이다.")


def mask_tx(h):
    return h[:10] + "…" + h[-4:]


def mask_addr(a):
    return a[:6] + "…" + a[-4:]


def wilson(k, n, z=1.96):
    """95% Wilson score interval; None when n is 0."""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def ratio(k, n):
    return {"k": k, "n": n, "value": round(k / n, 4) if n else None, "ci": wilson(k, n)}


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verifier_class(status):
    return "positive" if status == "arbitrage_validated" else "abstain" if status == "hold" else "negative"


def label_class(label):
    return "positive" if label == "arbitrage" else "excluded" if label == "unclear" else "negative"


def load_inputs(data):
    a = Path(data) / "answer_set"
    paths = {
        "key": a / "blind" / "_key_DO_NOT_GIVE_LABELER.json",
        "labels": a / "blind" / "labeler" / "labels.csv",
        "adjudicated": a / "adjudication" / "adjudicated.csv",
        "predictions": a / "predictions.json",
        "random300": Path(data) / "direct_evidence" / "random300" / "results.json",
        "candidates": a / "candidates.json",
    }
    load = lambda p: json.loads(p.read_text(encoding="utf-8"))
    return paths, {
        "key": load(paths["key"]),
        "labels": {r["id"]: r for r in read_csv(paths["labels"])},
        "adjudicated": {r["id"]: r for r in read_csv(paths["adjudicated"])},
        "predictions": load(paths["predictions"]),
        "random300": load(paths["random300"]),
        "candidates": load(paths["candidates"]),
    }


def build_rows(inp):
    """One row per key entry: id, source, stratum, verifier status, final label, adjudication row."""
    pred = {e["tx_hash"].lower(): e for e in inp["predictions"]["episodes"]}
    r300 = {e["tx_hash"].lower(): e for e in inp["random300"]["episodes"]}
    stratum = {c["tx_hash"].lower(): c["stratum"] for c in inp["candidates"]["candidates"]}
    rows = []
    for k in inp["key"]:
        h = k["tx_hash"].lower()
        ep = pred.get(h) or r300.get(h)
        adj = inp["adjudicated"].get(k["id"])
        label = (adj["true_label"] if adj else inp["labels"][k["id"]]["label"])
        rows.append({"id": k["id"], "tx_hash": h, "source": k["source"], "stratum": stratum.get(h),
                     "status": ep["status"], "frame_address": ep.get("frame_address"),
                     "label": label, "adj": adj})
    return rows


def confusion(rows):
    out = {l: {s: 0 for s in STATUSES} for l in LABELS}
    for r in rows:
        out[r["label"]][r["status"]] += 1
    return out


def precision_counts(rows):
    pos = [r for r in rows if r["status"] == "arbitrage_validated"]
    return sum(r["label"] == "arbitrage" for r in pos), len(pos)


def stratum_weights(cands):
    s = cands["strata"]
    return {k: s["weight"][k] for k in s["weight"]}


def evaluate(inp):
    rows = build_rows(inp)
    by_set = {s: [r for r in rows if r["source"] == s] for s in SETS}
    ans = by_set["answer_set"]
    r300 = by_set["r300_validated"] + by_set["r300_other"]
    weights = stratum_weights(inp["candidates"])
    strata = inp["candidates"]["strata"]

    conf = {"S1": confusion([r for r in ans if r["stratum"] == "S1"]),
            "S2": confusion([r for r in ans if r["stratum"] == "S2"]),
            "r300_validated": confusion(by_set["r300_validated"]),
            "r300_other": confusion(by_set["r300_other"])}

    prec = {"answer_set": ratio(*precision_counts(ans)), "r300": ratio(*precision_counts(r300)),
            "combined": ratio(*precision_counts(ans + r300))}

    arb = [r for r in ans if r["label"] == "arbitrage"]
    tp = [r for r in arb if r["status"] == "arbitrage_validated"]
    w = lambda r: weights[r["stratum"]]
    rec = ratio(len(tp), len(arb))
    rec["weighted"] = round(sum(map(w, tp)) / sum(map(w, arb)), 4) if arb else None

    decisive = [r for r in ans if r["status"] != "hold" and r["label"] != "unclear"]
    dec_ok = sum((label_class(r["label"]) == "positive") == (verifier_class(r["status"]) == "positive") for r in decisive)
    hold = sum(r["status"] == "hold" for r in ans)

    def stratum_block(name):
        sub = [r for r in ans if r["stratum"] == name]
        ps = precision_counts(sub)
        a = [r for r in sub if r["label"] == "arbitrage"]
        return {"n": len(sub), "pool": strata["pool"][name], "weight": round(weights[name], 4),
                "final_arbitrage": len(a), "validated": sum(r["status"] == "arbitrage_validated" for r in sub),
                "precision": ratio(*ps), "recall": ratio(sum(r["status"] == "arbitrage_validated" for r in a), len(a)),
                "hold_rate": round(sum(r["status"] == "hold" for r in sub) / len(sub), 4) if sub else None}

    hard = []
    for r in rows:
        v, l = verifier_class(r["status"]), label_class(r["label"])
        if (v == "negative" and l == "positive") or (v == "positive" and l == "negative"):
            hard.append({"id": r["id"], "set": r["source"], "tx": mask_tx(r["tx_hash"]), "verifier": r["status"],
                         "final_label": r["label"], "note": (r["adj"] or {}).get("note", "")})

    hold_reasons = Counter(r["adj"]["hold_reason_category"] for r in rows
                           if r["adj"] and r["status"] == "hold" and r["label"] == "arbitrage")

    validated_frames = {e["frame_address"] for e in inp["random300"]["episodes"]
                        if e["status"] == "arbitrage_validated" and e.get("frame_address")}
    other_arb = {r["frame_address"] for r in by_set["r300_other"] if r["label"] == "arbitrage" and r["frame_address"]}
    new = sorted(other_arb - validated_frames)

    adj_rows = list(inp["adjudicated"].values())
    wrong = Counter(f'{r["labeler_label"]}->{r["true_label"]}' for r in adj_rows if r["labeler_label"] != r["true_label"])

    return {
        "labels_source": LABELS_SOURCE,
        "n": len(ans),
        "n_by_set": {s: len(by_set[s]) for s in SETS},
        "unclear": {s: sum(r["label"] == "unclear" for r in by_set[s]) for s in SETS},
        "by_stratum": {"S1": stratum_block("S1"), "S2": stratum_block("S2")},
        "confusion": conf,
        "precision": prec["combined"]["value"],
        "precision_detail": prec,
        "recall": rec["value"],
        "recall_detail": rec,
        "recall_weighted": rec["weighted"],
        "hold_rate": round(hold / len(ans), 4),
        "decisive_accuracy": ratio(dec_ok, len(decisive)),
        "ci": {"precision": prec["combined"]["ci"], "recall": rec["ci"], "decisive_accuracy": wilson(dec_ok, len(decisive))},
        "hard_errors": hard,
        "hold_reasons": dict(hold_reasons.most_common()),
        "r300_implication": {"addresses_with_other_arbitrage": len(other_arb),
                             "not_in_validated_addresses": len(new),
                             "validated_addresses": len(validated_frames),
                             "new_addresses_masked": [mask_addr(a) for a in new]},
        "labeller_check": {"n": len(adj_rows), "correct": sum(r["labeler_label"] == r["true_label"] for r in adj_rows),
                           "errors_by_type": dict(wrong)},
        "notes": NOTES,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(ROOT.parent / "radius-data"), help="radius-data directory")
    ap.add_argument("--out", default=str(ROOT / "mockup-data" / "answer_set_eval.json"))
    args = ap.parse_args()
    paths, inp = load_inputs(args.data)
    result = evaluate(inp)
    result["generated_from"] = {k: sha256_file(p) for k, p in paths.items()}
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
