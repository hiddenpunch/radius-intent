"""evaluate_answer_set: interval math, masking, and the committed mockup-data/answer_set_eval.json."""
import json
import pathlib
import re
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


if __name__ == "__main__":
    unittest.main()
