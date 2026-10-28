from fractions import Fraction as F
import unittest

from criteria_v2 import decompose, evaluate, evidence_keys


def leg(side, quantity, value, time, market, tx="tx1"):
    return dict(side=side, quantity=F(quantity), value=F(value), time=time, market=market, tx_hash=tx)


class DecomposeTests(unittest.TestCase):
    def prices(self, table):
        return lambda market, t, side: F(table[(market, t)])

    def test_components_sum_and_price_gap_dominates(self):
        price = self.prices({("A", 0): 10, ("B", 0): 11, ("B", 16): 11})
        r = decompose([leg("buy", 100, 1000, 0, "A"), leg("sell", 100, 1090, 16, "B", "tx2")], price)
        self.assertEqual(r["price_gap_pnl"], 100)
        self.assertEqual(r["time_pnl"], 0)
        self.assertEqual(r["execution_pnl"], -10)
        self.assertEqual(r["price_gap_pnl"] + r["time_pnl"] + r["execution_pnl"], 90)
        self.assertEqual((r["price_gap_share"], r["holding_seconds"], r["order"]), (1, 16, "buy_first"))

    def test_sell_first_market_move_is_time_component(self):
        # Sold at 11 in B, waited while A rose to 10.5 before buying: no gap, a time loss.
        price = self.prices({("A", 0): 11, ("B", 0): 11, ("A", 60): F(21, 2)})
        r = decompose([leg("sell", 10, 110, 0, "B"), leg("buy", 10, 105, 60, "A", "tx2")], price)
        self.assertEqual((r["price_gap_pnl"], r["time_pnl"], r["order"]), (0, 5, "sell_first"))
        self.assertEqual(r["price_gap_share"], 0)

    def test_split_fills_and_unmatched_remainder(self):
        price = self.prices({("A", 0): 10, ("B", 0): 12, ("A", 5): 10})
        r = decompose([leg("buy", 60, 600, 0, "A"), leg("buy", 50, 500, 5, "A", "tx2"),
                       leg("sell", 100, 1200, 0, "B", "tx3")], price)
        self.assertEqual(r["matched_quantity"], 100)
        self.assertEqual(r["price_gap_pnl"], 200)
        self.assertEqual(r["net_position_change_ratio"], F(10, 110))
        self.assertEqual(r["split_fills"], dict(buy=2, sell=1))
        self.assertEqual(r["residual_position_quantity"], 10)
        self.assertEqual((r["unmatched_buy_quantity"], r["unmatched_sell_quantity"]), (10, 0))

    def test_atomic_single_transaction(self):
        price = self.prices({("P1", 7): 10, ("P2", 7): 10})
        r = decompose([leg("buy", 5, 50, 7, "P1"), leg("sell", 5, 51, 7, "P2")], price)
        self.assertEqual((r["order"], r["time_pnl"], r["holding_seconds"]), ("same_tx", 0, 0))

    def test_rejects_one_sided_or_empty(self):
        price = self.prices({("A", 0): 1})
        with self.assertRaises(ValueError):
            decompose([leg("buy", 1, 1, 0, "A")], price)
        with self.assertRaises(ValueError):
            decompose([leg("buy", 0, 1, 0, "A"), leg("sell", 1, 1, 0, "A")], price)


class EvaluateTests(unittest.TestCase):
    def setUp(self):
        self.metrics = dict(price_gap_share=F(7, 10), trade_interval_seconds=300,
                            net_position_change_ratio=F(3, 100), price_gap_pnl=F(10),
                            execution_pnl=F(-2), gross_pnl=F(8))
        self.evidence = dict.fromkeys(evidence_keys(), True)

    def assess(self, gas=F(1)):
        return evaluate(self.metrics, gas_cost=gas, evidence=self.evidence)

    def test_inclusive_thresholds_and_no_ground_truth(self):
        result = self.assess()
        self.assertEqual(result["status"], "arbitrage_candidate")
        self.assertEqual(result["matched_net_pnl"], 7)
        self.assertIsNone(result["ground_truth_label"])

    def test_link_tolerance_does_not_imply_position_pass(self):
        self.metrics["net_position_change_ratio"] = F(-1, 10)
        result = self.assess()
        self.assertTrue(result["checks"]["quantity_tolerance"]["passed"])
        self.assertFalse(result["checks"]["residual_position"]["passed"])
        self.assertEqual(result["status"], "criteria_not_met")

    def test_outside_time_and_quantity_boundaries(self):
        self.metrics.update(trade_interval_seconds=301, net_position_change_ratio=F(101, 1000))
        result = self.assess()
        self.assertIn("link_window", result["failed"])
        self.assertIn("quantity_tolerance", result["failed"])

    def test_cost_equality_fails(self):
        self.assertFalse(self.assess(gas=F(8))["checks"]["cost_coverage"]["passed"])

    def test_missing_gas_is_not_zero(self):
        result = self.assess(gas=None)
        self.assertEqual(result["status"], "hold")
        self.assertIsNone(result["matched_net_pnl"])
        self.assertIn("cost_coverage", result["pending"])

    def test_unverified_asset_stays_on_hold_even_when_rules_pass(self):
        self.evidence["same_asset"] = None
        result = self.assess()
        self.assertEqual((result["rule_status"], result["status"]), ("met", "hold"))

    def test_ambiguous_candidate_link_prevents_promotion(self):
        self.evidence['candidate_link'] = None
        self.assertEqual(self.assess()['status'], 'hold')
        self.assertIn('candidate_link', self.assess()['pending'])

    def test_zero_gap_share_and_failed_evidence(self):
        self.metrics["price_gap_share"] = None
        self.evidence["cash_flows_reconciled"] = False
        self.assertEqual(self.assess()["status"], "hold")

    def test_invalid_evidence_and_negative_gas_rejected(self):
        with self.assertRaises(ValueError):
            self.assess(gas=-1)
        self.evidence["same_asset"] = "assumed"
        with self.assertRaises(ValueError):
            self.assess()

    def test_sell_first_residual_is_signed(self):
        result = decompose([leg("sell", 110, 1210, 0, "B"),
                            leg("buy", 100, 1000, 16, "A", "tx2")],
                           lambda market, t, side: F(11 if market == "B" else 10))
        self.assertEqual(result["order"], "sell_first")
        self.assertEqual(result["trade_interval_seconds"], 16)
        self.assertEqual(result["residual_position_quantity"], -10)
        self.assertEqual(result["unmatched_sell_quantity"], 10)


if __name__ == "__main__":
    unittest.main()
