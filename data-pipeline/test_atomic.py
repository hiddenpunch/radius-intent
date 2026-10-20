import tempfile
from pathlib import Path
import unittest

import pipeline as p
import verify_atomic as v
from test_pipeline import A, B, TX, log

C, D, OWNER = ["0x"+byte*20 for byte in ("33", "44", "55")]


class AtomicTests(unittest.TestCase):
    def swaps(self):
        return [
            dict(pool=C, log_index=5, token_in=A, token_out=B, amount_in_raw="100", amount_out_raw="200"),
            dict(pool=D, log_index=6, token_in=B, token_out=A, amount_in_raw="200", amount_out_raw="105"),
        ]

    def transfers(self):
        return [dict(sender=OWNER, recipient=C, token=A, amount_raw="100", log_index=1),
                dict(sender=C, recipient=D, token=B, amount_raw="200", log_index=2),
                dict(sender=D, recipient=OWNER, token=A, amount_raw="105", log_index=3)]

    def test_exact_connected_flow_and_contract_delta(self):
        r = v.transfer_flow(self.swaps(), self.transfers())
        self.assertTrue(r["pool_boundaries_match"])
        self.assertTrue(r["single_settlement_account"])
        self.assertEqual(r["non_pool_token_deltas"], {OWNER: {A: "5"}})

    def test_different_beneficiary_is_not_same_settlement(self):
        rows = self.transfers()
        rows[-1]["recipient"] = "0x"+"66"*20
        r = v.transfer_flow(self.swaps(), rows)
        self.assertTrue(r["pool_boundaries_match"])
        self.assertFalse(r["single_settlement_account"])
        rows[1]["amount_raw"] = "199"
        self.assertFalse(v.transfer_flow(self.swaps(), rows)["pool_boundaries_match"])

    def test_price_direction_and_dynamic_fee_not_assumed(self):
        pools = {C: dict(token0=A, pre_transaction_sqrt_price_x96=2*2**96, fee=100),
                 D: dict(token0=A, pre_transaction_sqrt_price_x96=2**96, fee=999999)}
        r = v.price_direction(self.swaps(), pools)
        self.assertTrue(r["buy_low_sell_high"])
        self.assertEqual(r["pre_trade_marginal_gap_bps"], "30000")
        self.assertNotIn("fee_adjusted_marginal_gap_bps", r)
        pools[C]["pre_transaction_sqrt_price_x96"] = 2**95
        self.assertFalse(v.price_direction(self.swaps(), pools)["buy_low_sell_high"])

    def test_prior_price_excludes_target_and_future_swaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = p.Store(Path(tmp))
            try:
                store.source(dict(id="s", endpoint="fixture", request={}, retrieved_at=p.now(),
                                  sha256="fixture", body_path="fixture"))
                store.db.execute("INSERT INTO pool_metadata "
                                 "(chain_id,address,at_block,token0,token1,source_ids_json) "
                                 "VALUES (8453,?,16,?,?,?)", (C, A, B, '["s"]'))
                for index, tx_hash, sqrt in [(1, "0x"+"77"*32, 2*2**96),
                                              (4, TX, 3*2**96), (9, "0x"+"88"*32, 4*2**96)]:
                    entry = log(amounts=(1, -1, sqrt, 1, 0), index=index, pool=C)
                    entry["transactionHash"] = tx_hash
                    store.logs(8453, [entry], "s")
                class FakeRPC:
                    def call(self, method, params):
                        data = params[0]["data"]
                        if data == "0xc45a0155":
                            return "0x"+next(iter(v.FACTORIES))[2:].zfill(64), "s"
                        if data == "0xddca3f43":
                            return "0x"+f"{100:064x}", "s"
                        if data.startswith("0x1698ee82"):
                            return "0x"+C[2:].zfill(64), "s"
                        raise AssertionError("Must use prior event, not block-end slot0")
                r = v.pool_evidence(store, FakeRPC(), self.swaps()[0], 16, 5, TX)
                self.assertTrue(r["identity_verified"])
                self.assertEqual(r["pre_transaction_sqrt_price_x96"], 2*2**96)
                self.assertEqual(r["price_anchor"]["log_index"], 1)
            finally:
                store.db.close()


if __name__ == "__main__":
    unittest.main()
