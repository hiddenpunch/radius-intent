import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import analyze_cases as a
from pipeline import Store, TRANSFER, encoded, digest


class CaseTests(unittest.TestCase):
    def swap(self, first, second, index, pool="pool1"):
        return dict(token_in=first,token_out=second,log_index=index,pool=pool)

    def test_callback_order_does_not_hide_cycle(self):
        swaps=[self.swap("B","A",1,"pool2"),self.swap("A","B",2)]
        self.assertEqual(a.topology(swaps)["pattern"],"multi_pool_cycle")
        swaps[0]["pool"]="pool1"
        self.assertEqual(a.topology(swaps)["pattern"],"same_pool_roundtrip")

    def test_split_route_and_distinct_same_prefix_tokens(self):
        self.assertEqual(a.topology([self.swap("A","B",1),self.swap("A","B",2,"pool2")])["pattern"],
                         "split_swap_same_direction")
        self.assertEqual(a.topology([self.swap("0xb20001","B",1),self.swap("B","0xb20002",2)])["pattern"],
                         "multi_hop_or_split_route")
        self.assertEqual(a.topology([])["pattern"],"no_supported_swaps_decoded")

    def test_sandwich_scope_requires_order_direction_and_distinct_victim(self):
        rows=[
            dict(self.swap("A","B",1),tx_hash="front",sender="actor",tx_index=1),
            dict(self.swap("A","B",2),tx_hash="middle",sender="other",tx_index=2),
            dict(self.swap("B","A",3),tx_hash="back",sender="actor",tx_index=3)]
        self.assertEqual(len(a.same_block_brackets(rows,"back","actor")),1)
        rows[1]["sender"]="actor"
        self.assertEqual(a.same_block_brackets(rows,"back","actor"),[])
        rows[1]["sender"]="other"
        rows[2]["tx_index"]=0
        self.assertEqual(a.same_block_brackets(rows,"back","actor"),[])

    def test_raw_liquidation_signature_checked_without_explorer_decoding(self):
        topic=next(iter(a.LIQUIDATION_EVENTS))
        hit=a.event_screen([dict(topics_json=json.dumps([topic]),log_index=2,emitter="pool")])
        self.assertEqual(hit["known_liquidation_signature_matches"],1)
        self.assertEqual(hit["conclusion"],"liquidation_indicator_found")
        self.assertEqual(hit["unidentified_event_names"], [])
        other=a.event_screen([dict(topics_json='["0xunknown"]',log_index=2,emitter="other")])
        self.assertEqual(other["known_liquidation_signature_matches"],0)
        self.assertFalse(other["receipt_only_transfer_swap_approval"])
        self.assertEqual(other["unidentified_event_names"][0]["topic0"], "0xunknown")
        self.assertEqual(other["cash_flow_explanation_status"], "not_assessed_by_event_screen")

    def test_reverted_subtrees_and_delegatecall_not_native_transfers(self):
        trace=dict(type="CALL",value="0x0",calls=[
            dict(type="CALL",value="0x7"),
            dict(type="DELEGATECALL",value="0x7"),
            dict(type="CALL",value="0x2",error="reverted",calls=[dict(type="CALL",value="0x3")])])
        result=a.summarize_trace(trace)
        self.assertEqual([x["value_raw"] for x in result["native_transfers"]],["7"])
        self.assertEqual(result["failed_calls"],2)
        with self.assertRaises(ValueError):
            a.summarize_trace([])

    def test_sample_activity_never_becomes_human_or_negative_label(self):
        rows=[dict(hash=str(i),timestamp=f"2026-10-20T00:00:0{i}Z",
                   **{"from":{"hash":"addr"},"to":{"hash":"router"}},method="swap",status="ok")
              for i in range(3)]
        features=a.control_features("addr",rows+rows)
        self.assertEqual(features["outgoing_transactions"],3)
        self.assertEqual(features["median_gap_seconds"],1)
        self.assertEqual(features["human_or_bot"],"not_established")
        self.assertEqual(features["non_arbitrage_label"],"not_established")

    def test_unavailable_evidence_replay_does_not_invent_empty_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp))
            try:
                endpoint="https://example.invalid/history"
                key=digest((endpoint+encoded(None)).encode())
                store.db.execute("INSERT INTO unavailable_requests VALUES (?,?,?,?,?)",
                                 (key,endpoint,"null","2026-10-21T00:00:00Z","HTTP 403"))
                store.db.commit()
                acquisition=a.Acquisition(store,offline=True)
                with patch("urllib.request.urlopen",side_effect=AssertionError("No network")):
                    result,source=acquisition.get(endpoint)
                    self.assertIsNone(result)
                    self.assertEqual(source["status"],"unavailable")
                    self.assertEqual(source["error"],"HTTP 403")
                    with self.assertRaises(RuntimeError):
                        acquisition.get(endpoint+"/never_requested")
            finally:
                store.db.close()


if __name__=="__main__":
    unittest.main()
