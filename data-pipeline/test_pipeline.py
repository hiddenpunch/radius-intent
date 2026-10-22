import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pipeline as p


A, B = "0x" + "11"*20, "0x" + "22"*20
TX, BLOCK = "0x" + "aa"*32, "0x" + "bb"*32


def log(topic=p.V3, amounts=(2**100, -2**96, 2**96, 1000, 0), index=1, pool=A):
    return dict(address=pool, topics=[topic, "0x"+"00"*32, "0x"+"00"*32],
                data="0x"+"".join(f"{v % 2**256:064x}" for v in amounts),
                transactionHash=TX, blockHash=BLOCK, blockNumber="0x10",
                logIndex=hex(index), removed=False)


class DecodeTests(unittest.TestCase):
    def test_v3_signed_and_large_integer_exact(self):
        swap = p.decode_swap(log(), A, B)
        self.assertEqual(swap["amount_in_raw"], str(2**100))
        self.assertEqual(swap["amount_out_raw"], str(2**96))
        self.assertEqual((swap["token_in"], swap["token_out"]), (A, B))

    def test_v3_reverse(self):
        swap = p.decode_swap(log(amounts=(-100, 200, 1, 1, 0)), A, B)
        self.assertEqual((swap["token_in"], swap["token_out"]), (B, A))

    def test_v2_and_flash_rejection(self):
        swap = p.decode_swap(log(p.V2, (100, 0, 0, 200)), A, B)
        self.assertEqual(swap["amount_out_raw"], "200")
        with self.assertRaises(ValueError):
            p.decode_swap(log(p.V2, (100, 5, 1, 200)), A, B)

    def test_malformed_abi_and_zero_amount(self):
        with self.assertRaises(ValueError):
            p.decode_swap(log(amounts=(0, -100, 1, 1, 0)), A, B)
        with self.assertRaises(ValueError):
            p.decode_swap(log(amounts=(1, -100)), A, B)
        with self.assertRaises(ValueError):
            p.abi_address("0x"+"ff"*32)

    def test_distinguish_cycle_from_route(self):
        first = p.decode_swap(log(amounts=(100, -200, 1, 1, 0)), A, B)
        reverse = p.decode_swap(log(amounts=(-105, 200, 1, 1, 0), index=2, pool=B), A, B)
        cycle = p.find_cycles([reverse, first])[0]
        self.assertEqual(cycle["distinct_pools"], 2)
        self.assertEqual(cycle["pool_path_delta_raw"], "5")
        self.assertTrue(cycle["quantities_link_exactly"])
        self.assertEqual(p.find_cycles([first]), [])
        reverse["pool"] = A
        self.assertEqual(p.find_cycles([first, reverse])[0]["distinct_pools"], 1)

    def test_unmatched_amounts_are_not_flow_proof(self):
        first = p.decode_swap(log(amounts=(100, -200, 1, 1, 0)), A, B)
        reverse = p.decode_swap(log(amounts=(-1000, 500, 1, 1, 0), index=2, pool=B), A, B)
        self.assertFalse(p.find_cycles([first, reverse])[0]["quantities_link_exactly"])


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = p.Store(Path(self.temp.name))
        self.source = dict(id="source", endpoint="https://example.invalid",
                           request={}, retrieved_at="2026-10-20T00:00:00Z",
                           sha256="abc", body_path="test.json")
        self.store.source(self.source)
        self.store.db.execute("INSERT INTO runs VALUES ('run','{}','running',NULL)")
        self.store.db.commit()
        self.case = dict(id="case", kind="atomic_candidate", chain_id=8453,
                         address=A, anchor_tx=TX, grouping_proxy=B, evidence={},
                         missing=["human_review"])
        self.store.case("run", self.case)

    def tearDown(self):
        self.store.db.close()
        self.temp.cleanup()

    def test_idempotent_exact_transfers_and_no_erc721(self):
        transfer = log(p.TRANSFER, (2**200,))
        self.store.logs(8453, [transfer], "source")
        self.store.logs(8453, [transfer], "source")
        row = self.store.db.execute("SELECT * FROM token_transfers").fetchone()
        self.assertEqual(row["amount_raw"], str(2**200))
        nft = log(p.TRANSFER, (), index=2)
        nft["topics"].append("0x"+"00"*32)
        self.store.logs(8453, [nft], "source")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM token_transfers").fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_reorg_conflicts_and_removed_logs_rejected(self):
        entry = log()
        self.store.logs(8453, [entry], "source")
        with self.assertRaises(ValueError):
            self.store.logs(8453, [dict(entry, blockHash="other")], "source")
        with self.assertRaises(ValueError):
            self.store.logs(8453, [dict(entry, data="0x00")], "source")
        with self.assertRaises(ValueError):
            self.store.logs(8453, [dict(entry, removed=True)], "source")

    def test_candidates_not_ground_truth(self):
        self.store.case("run", self.case)
        row = self.store.db.execute("SELECT * FROM review_queue").fetchone()
        self.assertEqual((row["label"], row["review_status"]), ("unknown", "unreviewed"))
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM evaluated_cases").fetchone()[0], 0)

    def review(self, **kwargs):
        row = dict(case_id="case", label="positive", reviewer="tester",
                   reviewed_at="2026-10-20T00:00:00Z", reason="fixture review",
                   evidence_tx_hashes=[TX], criteria_version="v1",
                   checks=dict(paired_trades=True, contemporaneous_price_gap=True,
                               buy_low_sell_high=True, alternative_explanations_reviewed=True))
        row.update(kwargs)
        path = Path(self.temp.name) / "review.json"
        path.write_text(json.dumps([row]))
        p.import_reviews(self.store, path)

    def test_review_requirements_and_append_only_history(self):
        with self.assertRaises(ValueError):
            self.review(reviewer="")
        with self.assertRaises(ValueError):
            self.review(checks={})
        with self.assertRaises(ValueError):
            self.review(evidence_tx_hashes=[BLOCK])
        self.review()
        self.review()
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM evaluated_cases").fetchone()[0], 1)
        self.review(label="unknown", reason="review withdrawn")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 2)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM evaluated_cases").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            self.store.case("run", dict(self.case, evidence={"changed": True}))

    def review_v2(self, **kwargs):
        row = dict(case_id="case", label="positive", episode_type="atomic_arb", reviewer="tester",
                   reviewed_at="2026-10-22T00:00:00Z", reason="fixture review",
                   evidence_tx_hashes=[TX], criteria_version=p.CRITERIA_V2,
                   checks={k: True for k in p.V2_CHECKS},
                   profit=dict(price_gap_pnl=0.002, time_pnl=0, execution_pnl=-0.001, gas_cost=0.0001,
                               holding_seconds=0, net_position_change_ratio=0, pnl_unit="ETH"),
                   linkage=dict(transactions=[dict(tx_hash=TX, role="buy"), dict(tx_hash=TX, role="sell")],
                                order="same_tx", split_fills=1, quantity_match_ratio=1.0))
        row.update(kwargs)
        path = Path(self.temp.name) / "review.json"
        path.write_text(json.dumps([row]))
        p.import_reviews(self.store, path)

    def test_v2_review_records_type_profit_and_linkage(self):
        self.review_v2()
        self.review_v2()
        row = self.store.db.execute("SELECT * FROM reviews").fetchone()
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 1)
        self.assertEqual((row["episode_type"], row["link_order"], row["price_gap_pnl"]),
                         ("atomic_arb", "same_tx", 0.002))
        self.assertEqual(json.loads(row["link_tx_json"])[1]["role"], "sell")
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM evaluated_cases").fetchone()[0], 1)

    def test_v2_review_rejects_inconsistent_records(self):
        bad = [dict(episode_type="non_arb"),  # label contradicts type
               dict(episode_type="spoofing"),
               dict(checks=dict(linkage_criteria_met=True)),
               dict(profit=dict(price_gap_pnl=0.002, pnl_unit="ETH")),
               dict(profit=dict(price_gap_pnl=0.002, time_pnl=1, execution_pnl=0, gas_cost=0,
                                holding_seconds=0, net_position_change_ratio=0, pnl_unit="ETH")),
               dict(linkage=dict(transactions=[dict(tx_hash=TX, role="buy")], order="same_tx")),
               dict(linkage=dict(transactions=[dict(tx_hash=BLOCK, role="buy"), dict(tx_hash=TX, role="sell")],
                                 order="same_tx")),
               dict(linkage=dict(transactions=[dict(tx_hash=TX, role="buy"), dict(tx_hash=TX, role="sell")],
                                 order="buy_first"))]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.review_v2(**change)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0], 0)

    def test_v2_negative_and_held_suspects_need_no_profit_fields(self):
        self.review_v2(label="negative", episode_type="non_arb", checks={}, profit=None, linkage=None)
        self.review_v2(label="unknown", episode_type="other_suspect", reason="sandwich-like, held",
                       checks={}, profit=None, linkage=None)
        types = [r[0] for r in self.store.db.execute("SELECT episode_type FROM reviews ORDER BY id")]
        self.assertEqual(types, ["non_arb", "other_suspect"])

    def test_migration_keeps_v1_reviews_and_is_idempotent(self):
        self.review()
        self.store.migrate()
        reopened = p.Store(self.store.out)
        row = reopened.db.execute("SELECT * FROM reviews").fetchone()
        self.assertEqual((row["criteria_version"], row["episode_type"]), ("v1", None))
        self.assertEqual(reopened.db.execute("SELECT MAX(version) FROM schema_version").fetchone()[0], 2)
        reopened.db.close()

    def test_legacy_import_never_promotes_old_claims(self):
        self.store.legacy()
        counts = self.store.db.execute("SELECT COUNT(*) FROM legacy_events").fetchone()[0]
        self.store.legacy()
        self.assertGreater(counts, 0)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM legacy_events").fetchone()[0], counts)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM evaluated_cases").fetchone()[0], 0)

    def test_cached_response_integrity_and_offline(self):
        endpoint = "https://example.invalid"
        request = dict(jsonrpc="2.0", id=1, method="eth_chainId", params=[])
        key = p.digest((endpoint+p.encoded(request)).encode())
        rpc = p.RPC(self.store, endpoint, offline=True)
        body = b'{"result":"0x2105"}'
        path = self.store.out / "responses" / (key+".json")
        path.write_bytes(body)
        p.write_json(path.with_suffix(".meta.json"), dict(self.source, id=key,
            request=request, sha256=p.digest(body), body_path=str(path.relative_to(self.store.out))))
        with patch("urllib.request.urlopen", side_effect=AssertionError("Network forbidden")):
            self.assertEqual(rpc.call("eth_chainId", [])[0], "0x2105")
            path.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                rpc.call("eth_chainId", [])
            with self.assertRaises(RuntimeError):
                rpc.call("eth_getTransactionReceipt", [TX])
            with self.assertRaises(ValueError):
                rpc.call("eth_sendRawTransaction", ["0x"])


if __name__ == "__main__":
    unittest.main()
