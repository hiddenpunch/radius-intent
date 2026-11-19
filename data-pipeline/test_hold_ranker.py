"""hold_ranker: weak labels, top-N metrics, address-leak filters, stable ranking and graph features without future
results. Small synthetic data only, no network; the real run is only checked through the committed report."""
import copy
import importlib.util
import itertools
import pathlib
import re
import unittest

import hold_ranker as hr
from direct_evidence import PUBLIC_ROUTERS

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORT = ROOT / "data-pipeline" / "reports" / "HOLD_RANKER.md"
HAS_SKLEARN = all(importlib.util.find_spec(m) for m in ("numpy", "sklearn"))
NEEDS_SKLEARN = unittest.skipUnless(HAS_SKLEARN, "numpy / scikit-learn not installed")
P, N, H = hr.POSITIVE, hr.NEGATIVE, hr.HOLD
ROUTER = next(iter(PUBLIC_ROUTERS))


def addr(c):
    return "0x" + c * 40


class WeakLabelTests(unittest.TestCase):
    def test_hold_and_unlabelled_statuses_stay_out_of_training(self):
        statuses = [P, N, H, N, "liquidation", P, H, "lp_redemption"]
        train, y, hold, counts = hr.weak_labels(statuses)
        self.assertEqual(train, [0, 1, 3, 5])
        self.assertEqual(y, [1, 0, 0, 1])
        self.assertEqual(hold, [2, 6])
        self.assertEqual((counts["positive"], counts["negative"], counts["hold"]), (2, 2, 2))
        self.assertEqual(counts["left_out"], {"liquidation": 1, "lp_redemption": 1})

    def test_no_hold_index_is_a_training_index(self):
        statuses = [P, H, N, H, H, P, N]
        train, _, hold, _ = hr.weak_labels(statuses)
        self.assertFalse(set(train) & set(hold))


class MetricTests(unittest.TestCase):
    def test_precision_recall_lift_at_n(self):
        rel = [1, 1, 0, 1, 0, 0, 0, 0, 0, 0]  # 3 positives in 10
        t = {x["n"]: x for x in hr.top_n(rel, ns=(2, 4, 20))}
        self.assertEqual((t[2]["hits"], t[2]["precision"], t[2]["recall"]), (2, 1.0, round(2 / 3, 4)))
        self.assertEqual(t[2]["random_precision"], 0.3)
        self.assertEqual(t[2]["random_hits"], 0.6)
        self.assertEqual(t[2]["lift"], round(1.0 / 0.3, 4))
        self.assertEqual((t[4]["hits"], t[4]["precision"], t[4]["recall"]), (3, 0.75, 1.0))
        self.assertEqual((t[20]["n_used"], t[20]["hits"], t[20]["precision"], t[20]["lift"]), (10, 3, 0.3, 1.0))

    def test_hypergeometric_tail_matches_enumeration(self):
        rel = [1, 0, 1, 0, 0, 1, 0]
        n, pos = len(rel), sum(rel)
        for draw in range(1, n + 1):
            picks = list(itertools.combinations(range(n), draw))
            for k in range(0, min(draw, pos) + 1):
                brute = sum(sum(rel[i] for i in c) >= k for c in picks) / len(picks)
                self.assertAlmostEqual(hr.hypergeom_tail(k, n, pos, draw), brute, places=12)
        self.assertEqual(hr.hypergeom_tail(0, 10, 3, 4), 1.0)

    def test_average_precision(self):
        self.assertAlmostEqual(hr.average_precision([1, 0, 1]), (1 + 2 / 3) / 2)
        self.assertEqual(hr.average_precision([1, 1, 0, 0]), 1.0)
        self.assertIsNone(hr.average_precision([0, 0]))

    def test_tie_block_at_cutoff(self):
        ties = hr.tie_blocks([0.9, 0.5, 0.5, 0.5, 0.1], ns=(1, 2, 4, 9))
        self.assertEqual(ties[1], {"size": 1, "inside": 1})
        self.assertEqual(ties[2], {"size": 3, "inside": 1})
        self.assertEqual(ties[4], {"size": 3, "inside": 3})
        self.assertNotIn(9, ties)

    @NEEDS_SKLEARN
    def test_bootstrap_identical_orders_have_zero_difference(self):
        truth = [1, 0, 1, 0, 0, 1, 0, 0]
        groups = ["a", "a", "b", "c", "c", "d", "e", "e"]
        pos = list(range(8))
        b = hr.bootstrap(truth, groups, {"x": pos, "y": list(pos)}, ns=(2, 4), reps=50, pairs=(("x", "y"),))
        self.assertEqual(b["intervals"]["x"], b["intervals"]["y"])
        self.assertEqual(b["differences"]["x-y"]["ap"], [0.0, 0.0])
        self.assertEqual(b["groups"], 5)

    @NEEDS_SKLEARN
    def test_random_order_ap_is_near_the_positive_share(self):
        rel = [1] * 20 + [0] * 180
        perm = hr.permutation_ap(rel, reps=200)
        self.assertLess(abs(perm["random_mean"] - 0.1), 0.05)
        self.assertLess(perm["p_value"], 0.01)  # all positives first: no random order does as well


class RankingTests(unittest.TestCase):
    def test_order_is_by_score_then_key(self):
        scores = [0.2, 0.9, 0.5, 0.9, 0.2]
        keys = ["0xe", "0xd", "0xc", "0xa", "0xb"]
        self.assertEqual(hr.rank_order(scores, keys), [3, 1, 2, 4, 0])

    def test_same_input_in_any_row_order_gives_the_same_ranking(self):
        scores = [0.3, 0.3, 0.7, 0.1, 0.3, 0.7]
        keys = [f"0x{i}" for i in "fedcba"]
        ref = [keys[i] for i in hr.rank_order(scores, keys)]
        for perm in itertools.islice(itertools.permutations(range(6)), 0, 720, 37):
            s2, k2 = [scores[i] for i in perm], [keys[i] for i in perm]
            self.assertEqual([k2[i] for i in hr.rank_order(s2, k2)], ref)

    @NEEDS_SKLEARN
    def test_models_give_the_same_scores_twice(self):
        import random
        rng = random.Random(3)
        X = [[rng.random() for _ in range(4)] for _ in range(120)]
        y = [int(x[0] + 0.3 * rng.random() > 0.7) for x in X]
        Xe = [[rng.random() for _ in range(4)] for _ in range(30)]
        _, make = hr.gbdt()
        for m in hr.MODELS:
            a = hr.fit_scores(X, y, Xe, m, make_gbdt=make)
            b = hr.fit_scores(X, y, Xe, m, make_gbdt=make)
            self.assertEqual(a, b)


class LeakFilterTests(unittest.TestCase):
    def rows(self):
        e1, e2, e3, e4 = addr("1"), addr("2"), addr("3"), addr("4")
        bot = addr("b")
        return [
            dict(tx_hash="0x01", sender=e1, to=bot, v1=P, v2=P),
            dict(tx_hash="0x02", sender=e1, to=bot, v1=H, v2=P),   # same sender as a v1 positive
            dict(tx_hash="0x03", sender=e2, to=bot, v1=H, v2=P),   # other sender, same contract as the v1 positive
            dict(tx_hash="0x04", sender=e3, to=ROUTER, v1=H, v2=H),  # public router joins nothing
            dict(tx_hash="0x05", sender=e4, to=ROUTER, v1=N, v2=N),
        ]

    def test_exclude_seen(self):
        self.assertEqual(hr.exclude_seen([0, 1, 2, 3], ["a", "b", "a", "c"], {"a"}), [1, 3])

    def test_sender_and_group_control(self):
        rows = self.rows()
        _, _, hold, _ = hr.weak_labels([r["v1"] for r in rows])
        subsets, info = hr.control_subsets(rows, hold)
        names = lambda idx: [rows[hold[i]]["tx_hash"] for i in idx]
        self.assertEqual(names(subsets["all"]), ["0x02", "0x03", "0x04"])
        self.assertEqual(names(subsets["sender_control"]), ["0x03", "0x04"])
        self.assertEqual(names(subsets["group_control"]), ["0x04"])
        self.assertEqual((info["sender_control"]["removed_senders"], info["group_control"]["removed_groups"]), (1, 1))

    def test_call_groups_count_senders_and_contracts(self):
        gof, size = hr.call_groups(self.rows())
        self.assertEqual(gof[addr("1")], gof[addr("2")])
        self.assertEqual(size[gof[addr("1")]], 3)  # two senders + the bot contract
        self.assertNotEqual(gof[addr("3")], gof[addr("4")])
        self.assertEqual(size[gof[addr("3")]], 1)


class GraphFeatureTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.c = addr("a"), addr("b"), addr("c")
        self.groups = ({self.a: "G", self.b: "G"}, {"G": 4})
        self.rows = [dict(sender=self.a, v1=P, v2=P), dict(sender=self.a, v1=H, v2=P),
                     dict(sender=self.b, v1=H, v2=P), dict(sender=self.b, v1=N, v2=P),
                     dict(sender=self.c, v1=H, v2=P)]

    def test_counts_come_from_the_training_version_only(self):
        f = hr.row_graph_features(self.rows, "v1", self.groups, with_self=True)
        self.assertEqual([x["g_group_size"] for x in f], [4, 4, 4, 4, 1])
        self.assertEqual([x["g_others_validated"] for x in f], [0, 0, 1, 1, 0])
        self.assertEqual([x["g_others_any"] for x in f], [0, 0, 1, 1, 0])
        # leave-one-out: the v1 positive itself does not count its own label
        self.assertEqual([x["g_self_validated"] for x in f], [0, 1, 0, 0, 0])

    def test_future_results_do_not_change_features(self):
        before = hr.row_graph_features(self.rows, "v1", self.groups, with_self=True)
        future = copy.deepcopy(self.rows)
        for r, s in zip(future, (N, N, H, P, P)):
            r["v2"] = s
        self.assertEqual(hr.row_graph_features(future, "v1", self.groups, with_self=True), before)

    def test_an_evaluation_rows_own_status_does_not_feed_its_features(self):
        # Row 2 is a hold being scored; whatever its own training-time status is, its own features stay the same.
        base = hr.row_graph_features(self.rows, "v1", self.groups, with_self=True)[2]
        for s in (N, P, "liquidation"):
            rows = copy.deepcopy(self.rows)
            rows[2]["v1"] = s
            self.assertEqual(hr.row_graph_features(rows, "v1", self.groups, with_self=True)[2], base)

    def test_without_self_feature(self):
        f = hr.row_graph_features(self.rows, "v1", self.groups)
        self.assertNotIn("g_self_validated", f[0])
        self.assertEqual(set(f[0]), set(hr.GRAPH_FEATURES))

    def test_cluster_groups(self):
        gof, size = hr.cluster_groups([{"id": "OP-001", "members": [self.a, self.b, addr("d")]}])
        self.assertEqual((gof[self.a], gof[self.b], size["OP-001"]), ("OP-001", "OP-001", 3))
        self.assertNotIn(self.c, gof)


class DescribeTests(unittest.TestCase):
    def test_lookalike_addresses_are_counted_apart(self):
        x = "0x1234" + "0" * 32 + "abcd"
        y = "0x1234" + "f" * 32 + "abcd"  # same masked form as x
        detail = lambda e: dict(swap_kinds=[], decode_errors=[], unidentified_emitters=[e], unidentified_topics=[],
                                event_kinds=[], contract="")
        rows = [dict(sender=x, v2_reasons=["r"], v2_detail=detail(x)), dict(sender=y, v2_reasons=["r"], v2_detail=detail(y))]
        d = hr.describe(rows, rows)
        self.assertEqual([c for _, c, _, _ in d["unidentified_emitters"]], [1, 1])
        self.assertEqual(d["reasons"], [["r", 2, 1.0, 1.0]])
        self.assertEqual(d["decoded_holds"], 2)  # neither row has undecoded_swaps_or_events


class ReportTests(unittest.TestCase):
    @unittest.skipUnless(REPORT.exists(), "report not generated")
    def test_report_has_no_full_address_or_hash(self):
        text = REPORT.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}", text))
        self.assertIn("판정을 하지 않는다", text.split("\n## ")[0])


if __name__ == "__main__":
    unittest.main()
