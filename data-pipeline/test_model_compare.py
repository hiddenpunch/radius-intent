"""model_compare: raw receipt features, operator groups, metrics, label merge and the committed screen file.
No network; the real-data run is only checked through the committed mockup-data/model_compare.json."""
import csv
import importlib.util
import json
import pathlib
import random
import re
import tempfile
import unittest

import model_compare as mc
from direct_evidence import PUBLIC_ROUTERS, USDC, WETH
from pipeline import TRANSFER, V2

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCREEN = ROOT / "mockup-data" / "model_compare.json"
EVAL = ROOT / "mockup-data" / "answer_set_eval.json"

EOA = "0x" + "e1" * 20
BOT = "0x" + "b0" * 20
P1, P2 = "0x" + "a1" * 20, "0x" + "a2" * 20
ROUTER = next(iter(PUBLIC_ROUTERS))
# numpy / scikit-learn are only needed for folds, bootstrap and the models; the rest runs on the standard library.
HAS_SKLEARN = all(importlib.util.find_spec(m) for m in ("numpy", "sklearn"))
NEEDS_SKLEARN = unittest.skipUnless(HAS_SKLEARN, "numpy / scikit-learn not installed")


def word(n):
    return f"{n:064x}"


def topic_addr(a):
    return "0x" + "0" * 24 + a[2:]


def transfer(i, token, sender, recipient, amount):
    return dict(logIndex=hex(i), address=token, topics=[TRANSFER, topic_addr(sender), topic_addr(recipient)],
                data="0x" + word(amount))


def v2_swap(i, pool, caller, recipient):
    return dict(logIndex=hex(i), address=pool, topics=[V2, topic_addr(caller), topic_addr(recipient)],
                data="0x" + word(1) * 4)


def receipt(logs, to=BOT, status="0x1"):
    return {"from": EOA, "to": to, "status": status, "gasUsed": hex(21000), "effectiveGasPrice": hex(10**9),
            "l1Fee": hex(5 * 10**9), "transactionIndex": "0x3", "logs": logs}


def cycle_logs(nested=False):
    """USDC -> WETH (P1) -> USDC (P2), +10 USDC to the bot. nested=True logs the USDC return before the first payment."""
    pay = transfer(0, USDC, BOT, P1, 100)
    back = transfer(3, USDC, P2, BOT, 110)
    if nested:
        pay, back = transfer(3, USDC, BOT, P1, 100), transfer(0, USDC, P2, BOT, 110)
    return [pay, transfer(1, WETH, P1, BOT, 5), v2_swap(2, P1, BOT, BOT), back,
            transfer(4, WETH, BOT, P2, 5), v2_swap(5, P2, BOT, BOT)]


class FeatureTests(unittest.TestCase):
    def test_two_pool_cycle(self):
        f = mc.receipt_features(receipt(cycle_logs()))
        self.assertEqual(set(f), set(mc.FEATURE_NAMES))
        self.assertEqual((f["n_logs"], f["n_transfers"], f["n_swaps"], f["n_v2_swaps"], f["n_pools"], f["n_tokens"]),
                         (6, 4, 2, 2, 2, 2))
        self.assertEqual((f["start_token_returns"], f["start_token_net_sign"], f["any_token_in_and_out"]), (1, 1, 1))
        self.assertEqual((f["group_tokens_up"], f["group_tokens_down"], f["contract_tokens_up"], f["sender_tokens_up"]),
                         (1, 0, 1, 0))
        self.assertEqual((f["usdc_net_raw"], f["weth_net_gwei"]), (10, 0))
        self.assertEqual((f["l2_fee_gwei"], f["l1_fee_gwei"], f["weth_net_after_fee_gwei"]), (21000, 5, -21005))
        self.assertEqual((f["tx_index"], f["success"], f["to_public_router"], f["has_flash_loan"]), (3, 1, 0, 0))

    def test_return_found_whatever_the_log_order(self):
        self.assertEqual(mc.receipt_features(receipt(cycle_logs(nested=True)))["start_token_returns"], 1)

    def test_public_router_is_not_the_senders_side(self):
        logs = [transfer(0, USDC, EOA, ROUTER, 100), transfer(1, WETH, P1, EOA, 5), v2_swap(2, P1, ROUTER, EOA)]
        f = mc.receipt_features(receipt(logs, to=ROUTER))
        self.assertEqual((f["to_public_router"], f["contract_tokens_up"], f["contract_tokens_down"]), (1, 0, 0))
        self.assertEqual((f["sender_tokens_up"], f["sender_tokens_down"], f["start_token_returns"]), (1, 1, 0))

    def test_reverted_and_empty(self):
        f = mc.receipt_features(receipt([], status="0x0"))
        self.assertEqual((f["success"], f["n_logs"], f["start_token_returns"], f["start_token_net_sign"]), (0, 0, 0, 0))

    def test_slog_is_signed_and_monotone(self):
        self.assertEqual(mc.slog(0), 0)
        self.assertLess(mc.slog(-5), 0)
        self.assertLess(mc.slog(3), mc.slog(4))


class GroupAndMetricTests(unittest.TestCase):
    def test_groups_join_by_contract_not_by_router(self):
        pairs = [("0xa", "0xc1"), ("0xb", "0xc1"), ("0xd", ROUTER), ("0xe", ROUTER), ("0xa", "0xc2"), ("0xf", "")]
        g = mc.operator_groups(pairs)
        self.assertEqual(g[0], g[1])
        self.assertEqual(g[0], g[4])
        self.assertNotEqual(g[2], g[3])
        self.assertEqual(len(set(g)), 4)

    @NEEDS_SKLEARN
    def test_folds_keep_groups_together(self):
        rng = random.Random(1)
        groups = [f"g{rng.randrange(25)}" for _ in range(200)]
        y = [rng.random() < 0.5 for _ in groups]
        fold = mc.folds([int(v) for v in y], groups, seed=0)
        by_group = {}
        for g, k in zip(groups, fold):
            by_group.setdefault(g, set()).add(k)
        self.assertTrue(all(len(v) == 1 for v in by_group.values()))
        self.assertEqual(len(set(fold)), mc.N_SPLITS)

    def test_scores_and_verdict(self):
        s = mc.scores([True, True, False, False], [True, False, True, False])
        self.assertEqual((s["tp"], s["fp"], s["fn"], s["f1"]), (1, 1, 1, 0.5))
        self.assertEqual((s["precision"]["k"], s["precision"]["n"], s["recall"]["k"], s["recall"]["n"]), (1, 2, 1, 2))
        self.assertEqual(mc.scores([False, False], [True, False])["f1"], 0.0)
        a = dict(precision=mc.ratio(46, 46), recall=mc.ratio(46, 71), f1=0.79, f1_ci=[0.6, 0.9])
        b = dict(precision=mc.ratio(69, 79), recall=mc.ratio(69, 71), f1=0.92, f1_ci=[0.85, 0.96])
        v = mc.verdict(a, b, "규칙", "모델")
        self.assertEqual(v["precision"], "차이 없음 (95% 구간 겹침)")
        self.assertTrue(v["recall"].startswith("모델 쪽이 높음"))
        self.assertEqual(v["f1"], "차이 없음 (95% 구간 겹침)")
        self.assertFalse(mc.overlap([0, 0.1], [0.2, 0.3]))
        self.assertFalse(mc.overlap(None, [0, 1]))
        none = dict(a, precision=mc.ratio(0, 0))  # no positive prediction: precision has no denominator
        self.assertEqual(mc.verdict(none, b, "규칙", "모델")["precision"], "비교 불가 (한쪽 분모 0)")

    @NEEDS_SKLEARN
    def test_bootstrap_identical_methods_have_zero_difference(self):
        import numpy as np
        p = [True, False, True, True, False, False]
        draws, ci = mc.bootstrap_f1({"a": p, "b": list(p)}, [True, False, True, False, False, True],
                                    ["g1", "g1", "g2", "g3", "g3", "g4"], np.random.default_rng(0), reps=50)
        self.assertEqual(draws["a"], draws["b"])
        self.assertEqual(ci["a"], ci["b"])


def toy_rows(n=120, seed=3):
    """Separable-ish toy data: label follows start_token_returns with noise; the rule says yes on a subset."""
    rng = random.Random(seed)
    rows, feats = [], []
    for i in range(n):
        arb = rng.random() < 0.5
        f = {k: 0 for k in mc.FEATURE_NAMES}
        f.update(n_logs=rng.randrange(3, 30), n_swaps=rng.randrange(1, 5), n_transfers=rng.randrange(1, 10),
                 start_token_returns=int(arb if rng.random() < 0.9 else not arb), group_tokens_down=int(not arb))
        status = "arbitrage_validated" if arb and rng.random() < 0.6 else "hold" if rng.random() < 0.5 else "not_arbitrage"
        rows.append(dict(tx_hash="0x%064x" % i, run="blind", source="answer_set" if i % 3 else "r300_other",
                         adjudicated=i % 7 == 0,
                         label="arbitrage" if arb else "not_arbitrage", v2=status, v1="hold", hold_reason="",
                         v2_reasons=[] if status == "arbitrage_validated" else ["net_profit:pending"],
                         sender="0x%040x" % (i % 30), to="0x%040x" % (1000 + i % 30)))
        feats.append(f)
    return rows, feats


@NEEDS_SKLEARN
class CompareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.feats = toy_rows()
        cls.r = mc.compare(cls.rows, cls.feats, seeds=(0, 1))

    def test_shape(self):
        r = self.r
        self.assertEqual(set(r["subsets"]), set(mc.SUBSETS))
        alt = r["gbdt_alt_implementation"]
        for s in r["subsets"].values():
            self.assertEqual(set(s["methods"]), set(mc.METHODS) | ({"gbdt_alt"} if alt else set()))
            self.assertEqual("gbdt_alt_vs_v2" in s["pairs"], bool(alt))
            self.assertEqual(len(s["seed_f1"]["gbdt"]["f1"]), 2)
            self.assertEqual(len(s["seed_f1"]["gbdt"]["precision_overlaps_v2"]), 2)
            k, n = s["seed_f1"]["gbdt"]["precision"][0]
            self.assertEqual((k, n), (s["methods"]["gbdt"]["precision"]["k"], s["methods"]["gbdt"]["precision"]["n"]))
        self.assertEqual(len(r["importance"]), len(mc.FEATURE_NAMES))
        self.assertEqual(r["groups"], 30)
        self.assertTrue(r["gbdt_implementation"].startswith(("lightgbm", "sklearn")))
        if alt:  # the other implementation, never the same one twice
            self.assertNotEqual(alt.split(".")[0], r["gbdt_implementation"].split(".")[0])

    def test_alternative_is_the_other_implementation(self):
        self.assertTrue(mc.alternative_gbdt("lightgbm.LGBMClassifier x")[0].startswith("sklearn.ensemble"))
        other = mc.alternative_gbdt("sklearn.ensemble.HistGradientBoostingClassifier x")
        self.assertTrue(other is None or other[0].startswith("lightgbm"))

    def test_rule_scores_are_plain_counts(self):
        m = self.r["subsets"]["all"]["methods"]["v2"]
        tp = sum(r["v2"] == "arbitrage_validated" and r["label"] == "arbitrage" for r in self.rows)
        fp = sum(r["v2"] == "arbitrage_validated" and r["label"] != "arbitrage" for r in self.rows)
        self.assertEqual((m["tp"], m["fp"]), (tp, fp))
        self.assertEqual(m["recall"]["n"], sum(r["label"] == "arbitrage" for r in self.rows))
        hold = self.r["hold"]
        self.assertEqual(hold["n"], sum(r["v2"] == "hold" for r in self.rows))

    def test_disagreements_are_rule_vs_gbdt(self):
        r = self.r
        for d in r["disagreements"]:
            rule = d["v2"] == "arbitrage_validated"
            self.assertNotEqual(rule, d["gbdt_prob"] >= mc.THRESHOLD)
            self.assertIn(d["cause"], mc.CAUSES.values())
        self.assertEqual(sum(r["disagreement_causes"].values()), len(r["disagreements"]))

    def test_screen_view_is_masked(self):
        view = mc.screen_view(dict(self.r, version=mc.VERSION, generated_at="t", labels_source=mc.LABELS_SOURCE,
                                   network_requests=0, logit_implementation="x", unclear_excluded=0, threshold=0.5,
                                   excluded_runs=[],
                                   n_splits=5, seeds=[0, 1], params={}, label_counts={}, set_counts={},
                                   features=mc.FEATURES))
        text = json.dumps(view, ensure_ascii=False)
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}", text))
        self.assertNotIn("per_row", view)
        for d in view["disagreements"]:
            self.assertRegex(d["tx"], r"^0x[0-9a-f]{8}…[0-9a-f]{4}$")
            self.assertIn("run", d)


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


class LabelMergeTests(unittest.TestCase):
    def test_adjudication_first_and_first_run_wins(self):
        h = {k: "0x" + k * 64 for k in "abcdef"}
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            a = d / "answer_set"
            write_json(a / "blind" / "_key_DO_NOT_GIVE_LABELER.json", [
                dict(id="B001", tx_hash=h["a"], source="answer_set"), dict(id="B002", tx_hash=h["b"], source="r300_other"),
                dict(id="B003", tx_hash=h["c"], source="r300_other")])
            write_csv(a / "blind" / "labeler" / "labels.csv", [dict(id="B001", label="not_arbitrage"),
                                                               dict(id="B002", label="arbitrage"),
                                                               dict(id="B003", label="unclear")])
            write_csv(a / "adjudication" / "adjudicated.csv", [dict(id="B001", tx_hash=h["a"], true_label="arbitrage",
                                                                    labeler_label="not_arbitrage",
                                                                    hold_reason_category="v4_hooked_pool", note="")])
            write_json(a / "candidates.json", {"candidates": [dict(tx_hash=h["a"], stratum="S1")],
                                               "strata": {"weight": {"S1": 1.0}, "pool": {"S1": 1}}})
            for name, st in (("predictions.json", "hold"), ("predictions_v2.json", "arbitrage_validated")):
                write_json(a / name, {"verifier": name, "episodes": [dict(tx_hash=h["a"], status=st)]})
            for name, st in (("random300", "hold"), ("random300_v2", "arbitrage_validated")):
                write_json(d / "direct_evidence" / name / "results.json",
                           {"episodes": [dict(tx_hash=h[k], status=st) for k in "bcdef"]})
            write_json(a / "blind_v2" / "_key_DO_NOT_GIVE_LABELER.json", [
                dict(id="B001", tx_hash=h["b"], source="r300_new_validated"),
                dict(id="B002", tx_hash=h["d"], source="r300_not_validated")])
            write_csv(a / "blind_v2" / "labeler" / "labels.csv", [dict(id="B001", label="not_arbitrage"),
                                                                  dict(id="B002", label="lp_redemption")])
            # first run of the second blind: same ids, other hashes; d is already read from blind_v2
            write_json(a / "blind_v2_run1" / "_key_DO_NOT_GIVE_LABELER.json", [
                dict(id="B001", tx_hash=h["d"], source="r300_not_validated"),
                dict(id="B002", tx_hash=h["e"], source="r300_new_validated"),
                dict(id="B003", tx_hash=h["f"], source="r300_not_validated")])
            write_csv(a / "blind_v2_run1" / "labeler" / "labels.csv", [dict(id="B001", label="arbitrage"),
                                                                       dict(id="B002", label="not_arbitrage"),
                                                                       dict(id="B003", label="unclear")])
            rows = {r["tx_hash"]: r for r in mc.labelled_transactions(d)}
            without = {r["tx_hash"] for r in mc.labelled_transactions(d, exclude=("blind_v2_run1",))}
        self.assertEqual(len(rows), 6)
        self.assertEqual(without, {h[k] for k in "abcd"})
        self.assertEqual((rows[h["e"]]["label"], rows[h["e"]]["run"], rows[h["e"]]["source"], rows[h["e"]]["v2"]),
                         ("not_arbitrage", "blind_v2_run1", "r300_new_validated", "arbitrage_validated"))
        self.assertEqual(rows[h["f"]]["label"], "unclear")
        self.assertEqual((rows[h["a"]]["label"], rows[h["a"]]["adjudicated"], rows[h["a"]]["hold_reason"]),
                         ("arbitrage", True, "v4_hooked_pool"))
        self.assertEqual((rows[h["a"]]["v2"], rows[h["a"]]["v1"]), ("arbitrage_validated", "hold"))
        self.assertEqual((rows[h["b"]]["label"], rows[h["b"]]["run"]), ("arbitrage", "blind"))  # first run kept
        self.assertEqual((rows[h["d"]]["label"], rows[h["d"]]["run"], rows[h["d"]]["v2"]),
                         ("lp_redemption", "blind_v2", "arbitrage_validated"))
        self.assertEqual(rows[h["c"]]["label"], "unclear")


@unittest.skipUnless(SCREEN.exists(), "mockup-data/model_compare.json not generated")
class ScreenFileTests(unittest.TestCase):
    def setUp(self):
        self.text = SCREEN.read_text(encoding="utf-8")
        self.data = json.loads(self.text)

    def test_no_full_addresses_or_hashes(self):
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}", self.text))
        stripped = self.text
        for digest in self.data["generated_from"].values():
            stripped = stripped.replace(digest, "")
        self.assertIsNone(re.search(r"[0-9a-fA-F]{64}", stripped))

    def test_rule_numbers_match_the_answer_set_evaluation(self):
        ev = json.loads(EVAL.read_text(encoding="utf-8"))["versions"]
        s = self.data["subsets"]
        for version in ("v1", "v2"):
            for subset, block in (("answer_set", "all_labelled"), ("answer_set_not_adjudicated", "not_adjudicated")):
                mine, theirs = s[subset]["methods"][version], ev[version][block]
                for metric in ("precision", "recall"):
                    self.assertEqual((mine[metric]["k"], mine[metric]["n"]), (theirs[metric]["k"], theirs[metric]["n"]))
        self.assertEqual((s["answer_set"]["methods"]["v2"]["precision"]["k"], s["answer_set"]["methods"]["v2"]["recall"]["n"]),
                         (46, 71))

    def test_honest_labels_and_recorded_implementation(self):
        d = self.data
        self.assertIn("사람 라벨 아님", d["labels_source"])
        self.assertTrue(d["gbdt_implementation"].startswith(("lightgbm.LGBMClassifier", "sklearn.ensemble.HistGradient")))
        self.assertEqual(d["network_requests"], 0)
        self.assertIn("1회차", d["labels_source"])

    def test_every_labeller_run_is_in(self):
        d = self.data
        self.assertEqual(d["excluded_runs"], [])
        self.assertEqual({k.split(":")[0] for k in d["set_counts"]}, {"blind", *mc.BLIND_RUNS})
        self.assertEqual(sum(d["set_counts"].values()), d["rows"])
        self.assertEqual(len(d["importance"]), len(mc.FEATURE_NAMES))
        for name in d["features"]:
            self.assertNotIn(name, ("status", "gates", "reasons"))


if __name__ == "__main__":
    unittest.main()
