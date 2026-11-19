"""Answer-set candidates: stratum rule, seeded sampling, blind label sheet (synthetic data only)."""
import tempfile
import unittest
from pathlib import Path

import collect_answer_set as ca
import direct_evidence as de
from pipeline import V3, encoded
from test_direct_evidence import addr_topic, word

WETH, TKN, USD = de.WETH, "0x" + "7a" * 20, "0x" + "5d" * 20
POOL_A, POOL_B, BOT, EOA = "0x" + "a1" * 20, "0x" + "b2" * 20, "0x" + "c0" * 20, "0x" + "e0" * 20


def swap(token_in, token_out, market):
    return dict(token_in=token_in, token_out=token_out, market=market)


class StratumTests(unittest.TestCase):
    def test_two_pool_cycle_is_s1(self):
        self.assertEqual(ca.stratum([swap(WETH, TKN, POOL_A), swap(TKN, WETH, POOL_B)]), "S1")

    def test_two_pool_route_through_a_token_is_s1_by_the_simple_rule(self):
        # A -> B -> C: B is an output of one swap and the input of another (no closed cycle needed).
        self.assertEqual(ca.stratum([swap(WETH, TKN, POOL_A), swap(TKN, USD, POOL_B)]), "S1")

    def test_same_pool_roundtrip_is_s2(self):
        self.assertEqual(ca.stratum([swap(WETH, TKN, POOL_A), swap(TKN, WETH, POOL_A)]), "S2")

    def test_shared_token_decides_between_strata(self):
        self.assertEqual(ca.stratum([swap(WETH, TKN, POOL_A), swap(USD, WETH, POOL_B)]), "S1")  # WETH in and out
        self.assertEqual(ca.stratum([swap(WETH, TKN, POOL_A), swap(WETH, USD, POOL_B)]), "S2")

    def test_v4_pool_ids_are_distinct_pools(self):
        manager = "0x" + "44" * 20
        swaps = [swap(WETH, TKN, manager + ":0x" + "01" * 32), swap(TKN, WETH, manager + ":0x" + "02" * 32)]
        self.assertEqual(ca.stratum(swaps), "S1")


def row(i, stratum):
    return dict(tx_hash="0x%064x" % i, block=100 + i, tx_index=0, window="W1", stratum=stratum)


class SampleTests(unittest.TestCase):
    def test_caps_and_seed(self):
        pool = [row(i, "S1") for i in range(200)] + [row(1000 + i, "S2") for i in range(300)]
        picked = ca.sample(pool)
        self.assertEqual(sum(p["stratum"] == "S1" for p in picked), ca.SAMPLE_S1_CAP)
        self.assertEqual(sum(p["stratum"] == "S2" for p in picked), ca.SAMPLE_S2)
        self.assertEqual(picked, ca.sample(list(reversed(pool))[::-1]))
        self.assertNotEqual([p["tx_hash"] for p in picked], [p["tx_hash"] for p in ca.sample(pool, seed=1)])
        small = [row(i, "S1") for i in range(3)] + [row(9, "S2")]
        self.assertEqual(len(ca.sample(small)), 4)


class SheetTests(unittest.TestCase):
    def rows(self):
        rows = [dict(row(i, "S1" if i % 2 else "S2"), id=f"AS{i:03d}", status="arbitrage_validated",
                     prediction="hold", sender=EOA, to=BOT) for i in range(1, 21)]
        return rows

    def test_sheet_has_only_blind_columns(self):
        sheet = ca.label_sheet(self.rows())
        self.assertEqual({tuple(r) for r in sheet}, {ca.SHEET_COLUMNS})
        for r in sheet:
            self.assertEqual([r[k] for k in ("label", "liquidation", "flash_loan", "note", "labeler")], [""] * 5)
            self.assertEqual(r["basescan_url"], "https://basescan.org/tx/" + r["tx_hash"])

    def test_written_sheet_has_no_prediction_or_stratum(self):
        path = Path(tempfile.mkdtemp(), "sheet.csv")
        ca.write_sheet(path, ca.label_sheet(self.rows()))
        header, *body = path.read_text().splitlines()
        self.assertEqual(tuple(header.split(",")), ca.SHEET_COLUMNS)
        text = "\n".join(body)  # the header's own "liquidation" column is a label to fill, not an output
        for word_ in ("S1", "S2", "status", "stratum", "arbitrage", "hold", "prediction", "verifier", "W1"):
            self.assertNotIn(word_, text)
        for status in de.STATUSES:
            self.assertNotIn(status, text)

    def test_sheet_order_is_seeded_not_by_stratum(self):
        sheet = ca.label_sheet(self.rows())
        self.assertEqual(sheet, ca.label_sheet(list(reversed(self.rows()))))
        self.assertNotEqual([r["id"] for r in sheet], sorted(r["id"] for r in sheet))


class Chain:
    """Two blocks: tx1 = two-pool cycle, tx2 = one swap, tx3 = same-pool roundtrip."""

    def __init__(self, start):
        self.answers, self.start = {}, start
        tx = lambda h, frm: {"hash": h, "from": frm, "to": BOT, "value": "0x0"}
        t1, t2, t3 = ("0x" + c * 64 for c in "123")
        self.put("eth_getBlockByNumber", [hex(start), True], dict(number=hex(start), timestamp="0x10",
                                                                  transactions=[tx(t1, EOA), tx(t2, BOT)]))
        self.put("eth_getBlockByNumber", [hex(start + 1), True], dict(number=hex(start + 1), timestamp="0x12",
                                                                      transactions=[tx(t3, EOA)]))
        log = lambda h, b, i, pool, a0, a1: dict(address=pool, topics=[V3, addr_topic(BOT), addr_topic(BOT)],
                                                 data="0x" + "".join(word(v) for v in (a0, a1, 2**96, 1, 0)),
                                                 logIndex=hex(i), blockNumber=hex(b), transactionIndex="0x0",
                                                 transactionHash=h)
        logs = [log(t1, start, 0, POOL_A, 10, -5), log(t1, start, 1, POOL_B, -11, 5), log(t2, start, 2, POOL_A, 10, -5),
                log(t3, start + 1, 0, POOL_A, 10, -5), log(t3, start + 1, 1, POOL_A, -9, 5)]
        self.put("eth_getLogs", [dict(fromBlock=hex(start), toBlock=hex(start + 1), topics=[ca.SWAP_TOPICS])], logs)
        for pool in (POOL_A, POOL_B):
            self.put("eth_call", [dict(to=pool, data=de.TOKEN0), hex(start + 1)], "0x" + word(int(WETH, 16)))
            self.put("eth_call", [dict(to=pool, data=de.TOKEN1), hex(start + 1)], "0x" + word(int(TKN, 16)))

    def put(self, method, params, result):
        self.answers[encoded([method, params])] = encoded(dict(jsonrpc="2.0", id=1, result=result)).encode()

    def __call__(self, request):
        return self.answers[encoded([request["method"], request["params"]])]


class CollectTests(unittest.TestCase):
    def test_pool_needs_two_decoded_swaps_and_never_calls_the_cycle_finder(self):
        start, saved, find = 500, ca.WINDOWS, de.find_cycles
        ca.WINDOWS = (dict(name="W1", start=start, end=start + 1),)
        de.find_cycles = None  # selection must not depend on the verifier's cycle finder
        try:
            pool, _blocks, windows = ca.collect(de.Source(tempfile.mkdtemp(), transport=Chain(start)), start + 1)
        finally:
            ca.WINDOWS, de.find_cycles = saved, find
        self.assertEqual([(p["tx_hash"][:3], p["stratum"], p["sender"]) for p in pool],
                         [("0x1", "S1", EOA), ("0x3", "S2", EOA)])
        self.assertEqual((windows[0]["transactions"], windows[0]["swap_transactions"]), (3, 3))


if __name__ == "__main__":
    unittest.main()
