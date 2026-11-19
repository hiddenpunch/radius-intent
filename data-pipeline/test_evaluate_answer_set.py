"""evaluate_answer_set: interval math, masking, and the committed mockup-data/answer_set_eval.json."""
import csv
import json
import pathlib
import re
import tempfile
import unittest

import evaluate_answer_set as ev

ROOT = pathlib.Path(__file__).resolve().parent.parent
EVAL = ROOT / "mockup-data" / "answer_set_eval.json"


def find_root():
    for base in (ROOT, *ROOT.parents):
        if (base / "radius-data" / "answer_set" / "predictions_v2.json").exists():
            return base / "radius-data"
    return None


class HelperTests(unittest.TestCase):
    def test_wilson_known_values(self):
        self.assertEqual(ev.wilson(91, 91), [0.9595, 1.0])
        self.assertEqual(ev.wilson(0, 0), None)
        lo, hi = ev.wilson(19, 71)
        self.assertAlmostEqual(lo, 0.1785, places=3)
        self.assertAlmostEqual(hi, 0.3805, places=3)

    def test_masks(self):
        h = "0x" + "ab" * 32
        self.assertEqual(ev.mask_tx(h), "0xabababab…abab")
        self.assertEqual(ev.mask_addr("0x" + "12" * 20), "0x1212…1212")

    def test_classes(self):
        self.assertEqual([ev.verifier_class(s) for s in ("arbitrage_validated", "hold", "lp_redemption")],
                         ["positive", "abstain", "negative"])
        self.assertEqual([ev.label_class(l) for l in ("arbitrage", "unclear", "lp_redemption")],
                         ["positive", "excluded", "negative"])

    def test_precision_and_confusion_on_toy_rows(self):
        rows = [dict(status="arbitrage_validated", label="arbitrage"), dict(status="arbitrage_validated", label="not_arbitrage"),
                dict(status="hold", label="arbitrage")]
        self.assertEqual(ev.precision_counts(rows), (1, 2))
        self.assertEqual(ev.precision_counts(rows + [dict(status="arbitrage_validated", label="unclear")]), (1, 2))  # unclear 제외
        c = ev.confusion(rows)
        self.assertEqual((c["arbitrage"]["arbitrage_validated"], c["arbitrage"]["hold"], c["not_arbitrage"]["arbitrage_validated"]), (1, 1, 1))


    def test_subset_metrics_on_toy_rows(self):
        rows = [dict(status="arbitrage_validated", label="arbitrage"), dict(status="not_arbitrage", label="arbitrage"),
                dict(status="arbitrage_validated", label="lp_redemption"), dict(status="hold", label="unclear")]
        m = ev.subset_metrics(rows)
        self.assertEqual((m["n"], m["arbitrage"], m["negative"]), (3, 2, 1))  # unclear left out
        self.assertEqual((m["precision"]["k"], m["precision"]["n"], m["recall"]["k"], m["recall"]["n"]), (1, 2, 1, 2))
        self.assertEqual((m["false_positive"], m["hard_false_negative"], m["hold_rate"]), (1, 1, 0.0))


class EvalFileTests(unittest.TestCase):
    def setUp(self):
        self.text = EVAL.read_text(encoding="utf-8")
        self.data = json.loads(self.text)

    def test_no_full_addresses_or_hashes(self):
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}", self.text))
        # 64-hex strings: only the SHA-256 digests of the inputs (generated_from) may appear
        stripped = self.text
        for digest in self.data["generated_from"].values():
            stripped = stripped.replace(digest, "")
        self.assertIsNone(re.search(r"[0-9a-fA-F]{64}", stripped))
        for h in self.data["hard_errors"]:
            self.assertRegex(h["tx"], r"^0x[0-9a-f]{8}…[0-9a-f]{4}$")

    def test_shape_and_headline_numbers(self):
        d = self.data
        for key in ("labels_source", "n", "by_stratum", "confusion", "precision", "recall", "hold_rate", "ci", "notes",
                    "decisive_accuracy", "hard_errors", "hold_reasons", "r300_implication", "labeller_check", "generated_from"):
            self.assertIn(key, d)
        self.assertEqual(d["labels_source"], ev.LABELS_SOURCE)
        self.assertEqual((d["precision_detail"]["combined"]["k"], d["precision_detail"]["combined"]["n"]), (150, 150))
        self.assertEqual((d["recall_detail"]["k"], d["recall_detail"]["n"]), (46, 71))
        self.assertEqual(sum(sum(r.values()) for r in d["confusion"]["S1"].values()), 150)
        self.assertEqual(len(d["hard_errors"]), 0)
        self.assertEqual((d["r300_implication"]["addresses_with_other_arbitrage"], d["r300_implication"]["not_in_validated_addresses"]), (19, 2))
        self.assertEqual(d["labeller_check"], {"n": 58, "correct": 54, "errors_by_type": {"lp_redemption->not_arbitrage": 4}})

    def test_versions_side_by_side(self):
        v = self.data["versions"]
        self.assertEqual(set(v), {"v1", "v2"})
        pr = lambda b: (b["precision"]["k"], b["precision"]["n"], b["recall"]["k"], b["recall"]["n"], b["false_positive"])
        self.assertEqual(pr(v["v1"]["all_labelled"]), (19, 19, 19, 71, 0))
        self.assertEqual(pr(v["v2"]["all_labelled"]), (46, 46, 46, 71, 0))
        self.assertEqual(pr(v["v1"]["not_adjudicated"]), (15, 15, 15, 56, 0))
        self.assertEqual(pr(v["v2"]["not_adjudicated"]), (35, 35, 35, 56, 0))
        self.assertEqual((v["v1"]["all_labelled"]["hard_false_negative"], v["v2"]["all_labelled"]["hard_false_negative"]), (1, 0))

    def test_blind_v2_block(self):
        b = self.data["blind_v2"]
        self.assertEqual((b["n_new_validated"], b["n_not_validated"]), (150, 150))
        self.assertEqual((b["precision_new_validated"]["k"], b["precision_new_validated"]["n"]), (146, 150))
        self.assertEqual([f["id"] for f in b["false_positives"]], ["B005", "B040", "B118", "B147"])
        for f in b["false_positives"]:
            self.assertRegex(f["tx"], r"^0x[0-9a-f]{8}…[0-9a-f]{4}$")
        self.assertIn("자동 판정", b["labels_source"])

    def test_equals_fresh_computation_when_data_exists(self):
        root = find_root()
        if root is None:
            self.skipTest("radius-data not available")
        fresh = ev.evaluate_all(root)
        self.assertEqual(self.data, json.loads(json.dumps(fresh, ensure_ascii=False)))


def toy_inputs(human=None):
    """build_rows 에 필요한 최소 입력: 정답셋 3건(재판정 1건)과 300개 주소 1건."""
    h = lambda i: "0x" + str(i) * 64
    inp = {"key": [{"id": f"B00{i}", "tx_hash": h(i), "source": s} for i, s in
                   ((1, "answer_set"), (2, "answer_set"), (3, "answer_set"), (4, "r300_other"))],
           "labels": {f"B00{i}": {"label": l} for i, l in ((1, "arbitrage"), (2, "not_arbitrage"), (3, "lp_redemption"), (4, "arbitrage"))},
           "adjudicated": {"B002": {"true_label": "arbitrage", "labeler_label": "not_arbitrage", "note": "재판정"}},
           "predictions": {"episodes": [{"tx_hash": h(i), "status": s} for i, s in
                                        ((1, "arbitrage_validated"), (2, "hold"), (3, "not_arbitrage"))]},
           "random300": {"episodes": [{"tx_hash": h(4), "status": "hold", "frame_address": "0x" + "a" * 40}]},
           "candidates": {"candidates": [{"tx_hash": h(i), "stratum": "S1"} for i in (1, 2, 3)]}}
    if human is not None:
        inp["human"] = dict(labels={h(i): {"label": l} for i, l in human.items()}, conflicts={h(9): {"A": "arbitrage", "B": "unclear"}},
                            records=len(human) + 2, rejected=[(5, "라벨은 ...")])
    return inp, h


class HumanLabelTests(unittest.TestCase):
    def test_kappa(self):
        self.assertEqual(ev.kappa([("a", "a"), ("a", "b"), ("b", "b"), ("b", "b")]), 0.5)
        self.assertEqual(ev.kappa([("a", "b"), ("b", "a")]), -1.0)
        self.assertIsNone(ev.kappa([]))
        self.assertIsNone(ev.kappa([("a", "a"), ("a", "a")]))  # 우연 일치가 1이면 정의되지 않는다

    def test_label_source_grades(self):
        inp, h = toy_inputs()
        rows = {r["id"]: r for r in ev.build_rows(inp)}
        self.assertEqual([(rows[i]["label"], rows[i]["label_source"]) for i in ("B001", "B002", "B003")],
                         [("arbitrage", "labeller"), ("arbitrage", "adjudicated"), ("lp_redemption", "labeller")])
        inp, h = toy_inputs({2: "unclear", 3: "arbitrage"})
        rows = {r["id"]: r for r in ev.build_rows(inp)}
        self.assertEqual([(rows[i]["label"], rows[i]["label_source"], rows[i]["preliminary"]) for i in ("B001", "B002", "B003")],
                         [("arbitrage", "labeller", "arbitrage"), ("unclear", "human", "arbitrage"), ("arbitrage", "human", "lp_redemption")])
        self.assertEqual(rows["B002"]["preliminary_source"], "adjudicated")

    def test_human_review_block(self):
        inp, h = toy_inputs({1: "arbitrage", 2: "not_arbitrage", 3: "arbitrage", 4: "arbitrage"})
        b = ev.human_review_block(ev.build_rows(inp), inp["human"])
        self.assertEqual((b["used"], b["used_by_set"]["answer_set"], b["used_by_set"]["r300_other"], b["not_in_key"]), (4, 3, 1, 0))
        self.assertEqual((b["records"], b["rejected_rows"], b["transactions"]), (6, 1, 5))
        self.assertEqual(b["conflicts"], [{"tx": ev.mask_tx(h(9)), "labels": ["arbitrage", "unclear"]}])
        self.assertEqual((b["agreement"]["exact"]["k"], b["agreement"]["exact"]["n"]), (2, 4))
        self.assertEqual(b["agreement"]["by_preliminary_source"]["adjudicated"]["exact"]["k"], 0)
        self.assertEqual([(d["id"], d["human"], d["preliminary"]) for d in b["disagreements"]],
                         [("B002", "not_arbitrage", "arbitrage"), ("B003", "arbitrage", "lp_redemption")])
        hu = b["human_only"]  # 정답셋 사람 라벨 3건: 검증 1건(맞음), 아비트라지 2건 중 1건 검증
        self.assertEqual((hu["precision"]["k"], hu["precision"]["n"], hu["recall"]["k"], hu["recall"]["n"]), (1, 1, 1, 2))
        self.assertEqual(hu["precision"]["ci"], ev.wilson(1, 1))
        self.assertNotRegex(json.dumps(b), r"0x[0-9a-f]{64}")

    def test_with_real_data_human_labels_come_first(self):
        root = find_root()
        if root is None:
            self.skipTest("radius-data not available")
        base = ev.evaluate_all(root)
        self.assertNotIn("human_review", base)
        self.assertEqual(json.dumps(base, ensure_ascii=False, indent=2) + "\n", EVAL.read_text(encoding="utf-8"))  # 바이트 동일
        ans = [r["tx_hash"] for r in ev.build_rows(ev.load_inputs(root)[1])
               if r["source"] == "answer_set" and r["label"] != "unclear"][:3]
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "human.csv"
            with open(p, "w", encoding="utf-8", newline="") as f:
                w = csv.writer(f)
                w.writerow(["tx_hash", "label", "note", "labeler"])
                w.writerows([[ans[0], "unclear", "로그를 못 읽음", "A"], [ans[1], "arbitrage", "", "A"],
                             [ans[2], "not_arbitrage", "", "A"], [ans[2], "arbitrage", "", "B"],  # 검토자끼리 충돌
                             ["0x" + "f" * 64, "arbitrage", "", "A"], [ans[0], "bad", "", "A"]])
            out = ev.evaluate_all(root, human_labels=p)
        hr = out["human_review"]
        self.assertTrue(out["labels_source"].startswith("사람 검토 라벨 2건"))
        self.assertEqual((hr["records"], hr["rejected_rows"], hr["used"], hr["not_in_key"], len(hr["conflicts"])), (5, 1, 2, 1, 1))
        self.assertEqual(hr["label_source"]["answer_set"].get("human"), 2)
        self.assertEqual(sum(hr["label_source"]["answer_set"].values()), 184)
        self.assertEqual(out["unclear"]["answer_set"], base["unclear"]["answer_set"] + 1)  # 사람이 unclear 로 바꾼 1건
        self.assertEqual(out["n"], base["n"])
        self.assertIn("human_labels", out["generated_from"])
        self.assertIn("blind_v2", out)  # 2차 블라인드는 그대로
        self.assertEqual(out["blind_v2"], base["blind_v2"])
        text = json.dumps(out, ensure_ascii=False)
        for digest in out["generated_from"].values():
            text = text.replace(digest, "")
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}", text))
        self.assertIsNone(re.search(r"[0-9a-fA-F]{64}", text))

    def test_with_real_data_unclear_on_validated_leaves_precision(self):
        """검증된 정답셋 거래를 사람이 unclear 로 두면 맨 위 정밀도 분모가 1 줄고, 오류로 세지 않는다."""
        root = find_root()
        if root is None:
            self.skipTest("radius-data not available")
        base = ev.evaluate_all(root)
        h = next(r["tx_hash"] for r in ev.build_rows(ev.load_inputs(root)[1])
                 if r["source"] == "answer_set" and r["status"] == "arbitrage_validated" and r["label"] == "arbitrage")
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "human.csv"
            with open(p, "w", encoding="utf-8", newline="") as f:
                csv.writer(f).writerows([["tx_hash", "label", "note", "labeler"], [h, "unclear", "로그만으로는 판단이 어렵다", "A"]])
            out = ev.evaluate_all(root, human_labels=p)
        b, o = base["precision_detail"]["answer_set"], out["precision_detail"]["answer_set"]
        self.assertEqual((o["k"], o["n"]), (b["k"] - 1, b["n"] - 1))
        self.assertEqual(o["value"], 1.0)
        v2 = out["versions"]["v2"]["all_labelled"]["precision"]
        self.assertEqual((o["k"], o["n"]), (v2["k"], v2["n"]))
        self.assertEqual(out["precision_detail"]["combined"]["n"], base["precision_detail"]["combined"]["n"] - 1)
        self.assertEqual(sum(s["precision"]["n"] for s in out["by_stratum"].values()), o["n"])
        self.assertEqual(out["hard_errors"], base["hard_errors"])


if __name__ == "__main__":
    unittest.main()
