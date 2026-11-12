"""Compare the verifier's answer-set predictions with the (preliminary, automated) final labels.

Inputs live outside the repository (radius-data/, company data). Default data root is
`../radius-data` relative to the repository root; override with --data.
  answer_set/blind/_key_DO_NOT_GIVE_LABELER.json   [{id, tx_hash, source}] source: answer_set | r300_validated | r300_other
  answer_set/blind/labeler/labels.csv              independent labeller (blind to the verifier)
  answer_set/adjudication/adjudicated.csv          58 re-judged rows; true_label overrides the labeller
  answer_set/predictions_v2.json                   verifier v2 on the answer-set transactions (used first)
  direct_evidence/random300_v2/results.json        verifier v2 on the 300 addresses
  answer_set/predictions.json, direct_evidence/random300/results.json   the same for v1 (side by side)
  answer_set/candidates.json                       stratum (S1/S2) per transaction, pool sizes, weights
  answer_set/blind_v2/{_key_DO_NOT_GIVE_LABELER.json, labeler/labels.csv}   second blind labeller run: the
                                                   300-address transactions v2 newly validated, mixed with as many
                                                   non-validated ones (optional)
  answer_set/blind_v2_run1/...                     first run of it, before the full-block check of
                                                   native_outflow_as_cost (added after reading that run; optional)

Final label = adjudicated true_label if present, else the labeller's label. Negative class for
arbitrage-vs-not: not_arbitrage, lp_redemption, liquidation. `unclear` is excluded from metrics and
counted separately. Verifier: arbitrage_validated = positive, hold = abstain, the rest = negative.
The output has masked hashes and addresses only.

Top level of the output = the current version (--predictions/--random300); `versions` holds v1 and v2 side by side,
each with (a) all labelled answer-set transactions and (b) those outside the 58 adjudicated ones (the v2 rules were
written after reading the adjudicated rows, so (b) is the less tuned view). `blind_v2` is the precision of the
newly validated 300-address transactions against the second labeller run (automated labels as well);
`blind_v2.run1` is its first run, kept because the verifier was changed after reading it.

Usage: python3 data-pipeline/evaluate_answer_set.py [--data <radius-data>] [--out mockup-data/answer_set_eval.json]
       [--predictions <file>] [--random300 <file>]   any predictions / 300-address results file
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


VERSION_FILES = {"v1": ("predictions.json", "random300"), "v2": ("predictions_v2.json", "random300_v2")}


def load_inputs(data, predictions=None, random300=None, version="v2"):
    a = Path(data) / "answer_set"
    pred_name, r300_dir = VERSION_FILES[version]
    paths = {
        "key": a / "blind" / "_key_DO_NOT_GIVE_LABELER.json",
        "labels": a / "blind" / "labeler" / "labels.csv",
        "adjudicated": a / "adjudication" / "adjudicated.csv",
        "predictions": Path(predictions) if predictions else a / pred_name,
        "random300": Path(random300) if random300 else Path(data) / "direct_evidence" / r300_dir / "results.json",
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


def subset_metrics(rows):
    """Answer-set metrics on a subset of rows (labels other than unclear)."""
    rows = [r for r in rows if r["label"] != "unclear"]
    arb = [r for r in rows if r["label"] == "arbitrage"]
    neg = [r for r in rows if label_class(r["label"]) == "negative"]
    status = lambda sub: dict(Counter(verifier_class(r["status"]) for r in sub))
    return {"n": len(rows), "arbitrage": len(arb), "negative": len(neg),
            "precision": ratio(*precision_counts(rows)),
            "recall": ratio(sum(r["status"] == "arbitrage_validated" for r in arb), len(arb)),
            "hold_rate": round(sum(r["status"] == "hold" for r in rows) / len(rows), 4) if rows else None,
            "false_positive": sum(r["status"] == "arbitrage_validated" for r in neg),
            "hard_false_negative": sum(verifier_class(r["status"]) == "negative" for r in arb),
            "arbitrage_by_verifier": status(arb), "negative_by_verifier": status(neg)}


def version_block(inp):
    """(a) every labelled answer-set transaction, (b) those not among the 58 adjudicated rows."""
    ans = [r for r in build_rows(inp) if r["source"] == "answer_set"]
    return {"verifier": inp["predictions"].get("verifier"),
            "all_labelled": subset_metrics(ans),
            "not_adjudicated": subset_metrics([r for r in ans if not r["adj"]]),
            "counts": dict(Counter(r["status"] for r in ans))}


def blind_v2_block(data, current, baseline, name="blind_v2"):
    """Precision of the 300-address transactions v2 newly validated, against the second blind labeller run.
    Returns None when that run is not there."""
    b = Path(data) / "answer_set" / name
    key_path, labels_path = b / "_key_DO_NOT_GIVE_LABELER.json", b / "labeler" / "labels.csv"
    if not (key_path.exists() and labels_path.exists()):
        return None, {}
    key = json.loads(key_path.read_text(encoding="utf-8"))
    labels = {r["id"]: r["label"] for r in read_csv(labels_path)}
    now = {e["tx_hash"].lower(): e["status"] for e in current["episodes"]}
    before = {e["tx_hash"].lower(): e["status"] for e in baseline["episodes"]}
    rows = [dict(k, label=labels[k["id"]], status=now[k["tx_hash"].lower()], v1=before.get(k["tx_hash"].lower()))
            for k in key]
    new = [r for r in rows if r["source"] == "r300_new_validated"]
    other = [r for r in rows if r["source"] == "r300_not_validated"]
    decided = [r for r in new if r["label"] != "unclear"]
    fp = [{"id": r["id"], "tx": mask_tx(r["tx_hash"]), "final_label": r["label"]} for r in decided
          if label_class(r["label"]) == "negative"]
    return {"labels_source": "독립 판정 에이전트 2차 실행(자동 판정, 사람 확인 전). 재판정 없음",
            "n": len(rows), "n_new_validated": len(new), "n_not_validated": len(other),
            "new_validated_labels": dict(Counter(r["label"] for r in new)),
            "not_validated_labels": dict(Counter(r["label"] for r in other)),
            "precision_new_validated": ratio(sum(r["label"] == "arbitrage" for r in decided), len(decided)),
            "false_positives": fp,
            "new_validated_now": dict(Counter(r["status"] for r in new)),
            "not_validated_by_verifier": {lab: dict(Counter(r["status"] for r in other if r["label"] == lab))
                                          for lab in LABELS if any(r["label"] == lab for r in other)},
            "note": "새로 검증된 거래와 검증되지 않은 거래를 섞어 라벨러에게 검증기 결과 없이 보냈다. 라벨도 자동 판정이라 "
                    "정밀도는 '라벨러와 일치하는 비율'이다."}, {f"{name}_key": key_path, f"{name}_labels": labels_path}


def evaluate_all(data, predictions=None, random300=None, baseline=True):
    """Current version (top level) plus v1 / v2 side by side and the second blind run."""
    paths, inp = load_inputs(data, predictions, random300)
    result = evaluate(inp)
    name = str(inp["predictions"].get("verifier") or "current").rsplit("-", 1)[-1]  # direct-evidence-v2 -> v2
    result["versions"] = {name: version_block(inp)}
    if baseline:
        base_paths, base = load_inputs(data, version="v1")
        result["versions"]["v1"] = version_block(base)
        paths.update({f"v1_{k}": base_paths[k] for k in ("predictions", "random300")})
        block, extra = blind_v2_block(data, inp["random300"], base["random300"])
        if block:
            result["blind_v2"] = block
            paths.update(extra)
            run1, extra1 = blind_v2_block(data, inp["random300"], base["random300"], "blind_v2_run1")
            if run1:  # first run, before the full-block check of native_outflow_as_cost was added after reading it
                block["run1"] = {k: run1[k] for k in ("n", "precision_new_validated", "false_positives", "new_validated_now")}
                paths.update(extra1)
    result["generated_from"] = {k: sha256_file(p) for k, p in paths.items()}
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(ROOT.parent / "radius-data"), help="radius-data directory")
    ap.add_argument("--out", default=str(ROOT / "mockup-data" / "answer_set_eval.json"))
    ap.add_argument("--predictions", help="answer-set predictions file (default answer_set/predictions_v2.json)")
    ap.add_argument("--random300", help="300-address results file (default direct_evidence/random300_v2/results.json)")
    ap.add_argument("--no-baseline", action="store_true", help="skip the v1 side-by-side block")
    args = ap.parse_args()
    result = evaluate_all(args.data, args.predictions, args.random300, not args.no_baseline)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
