"""Sandwich detector: synthetic receipts (no real addresses, no network), plus the committed screen data."""
import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
import urllib.error
from fractions import Fraction
from pathlib import Path
from unittest import mock

import sandwich as sw
from direct_evidence import V3, WETH, ZERO
from pipeline import TRANSFER

A_EOA, A_BOT, A_EOA2 = "0x" + "a0" * 20, "0x" + "ab" * 20, "0x" + "a2" * 20
V_EOA, V_APP, B_EOA, B_BOT = "0x" + "d0" * 20, "0x" + "dd" * 20, "0x" + "b0" * 20, "0x" + "bb" * 20
POOL, POOL2, TKN = "0x" + "11" * 20, "0x" + "22" * 20, "0x" + "7a" * 20
ROUTER = "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad"  # Uniswap Universal Router (public entry point)
BLOCK = 100


def word(value):
    return f"{value % 2**256:064x}"


def topic_of(address):
    return "0x" + address[2:].rjust(64, "0")


def v3_log(i, pool, amount0, amount1, caller):
    return dict(address=pool, topics=[V3, topic_of(caller), topic_of(caller)],
                data="0x" + "".join(word(v) for v in (amount0, amount1, 2**96, 10**18, 0)), logIndex=hex(i))


def receipt(index, sender, to, logs, status=1, gas=100_000, price=10, l1=0):
    return dict(transactionHash="0x" + f"{index:064x}", transactionIndex=hex(index), blockNumber=hex(BLOCK),
                **{"from": sender}, to=to, status=hex(status), gasUsed=hex(gas), effectiveGasPrice=hex(price),
                l1Fee=hex(l1), logs=logs)


def swap(index, sender, to, amount0, amount1, pool=POOL, li=None):
    """token0 into the pool when amount0 > 0 (pool view)."""
    return receipt(index, sender, to, [v3_log(index * 10 if li is None else li, pool, amount0, amount1, to)])


def sandwich_block(back_in=50, back_out=105, victim=(200, -90), front_eoa=A_EOA, back_eoa=A_EOA, bot=A_BOT,
                   victim_party=(V_EOA, V_APP)):
    """A buys 50 token1 for 100 token0, a victim buys token1 too, A sells back_in token1 for back_out token0."""
    return [swap(0, front_eoa, bot, 100, -50), swap(1, *victim_party, *victim),
            swap(2, back_eoa, bot, -back_out, back_in)]


def swaps_of(receipts, block=BLOCK):
    return sw.block_swaps(block, receipts)[0]


class Detection(unittest.TestCase):
    def test_block_swaps_skip_failed_and_bad_logs(self):
        bad = receipt(3, V_EOA, V_APP, [v3_log(30, POOL, 5, 5, V_APP)])  # both positive: not a swap
        failed = swap(4, V_EOA, V_APP, 1, -1)
        failed["status"] = "0x0"
        rows, stats = sw.block_swaps(BLOCK, [swap(0, A_EOA, A_BOT, 100, -50, li=0), bad, failed,
                                             receipt(5, V_EOA, V_APP, [], l1=7)])
        self.assertEqual(stats, dict(transactions=4, swap_transactions=2, swap_logs=2, decode_errors=1, failed=1))
        self.assertEqual(len(rows), 1)
        s = rows[0]
        self.assertEqual((s["token_in"], s["token_out"], s["amount_in"], s["amount_out"]), ("token0", "token1", 100, 50))
        self.assertEqual((s["eoa"], s["contract"], s["fee_wei"], s["market"]), (A_EOA, A_BOT, 1_000_000, POOL))

    def test_l1_fee_is_part_of_the_fee(self):
        rows = swaps_of([receipt(0, A_EOA, A_BOT, [v3_log(0, POOL, 1, -1, A_BOT)], gas=10, price=3, l1=5)])
        self.assertEqual(rows[0]["fee_wei"], 35)

    def test_sandwich_by_eoa(self):
        found = sw.union_sandwiches(swaps_of(sandwich_block()))
        self.assertEqual(len(found), 1)
        t = found[0]
        self.assertTrue(t["is_sandwich"])
        self.assertEqual((t["gain"], t["closure"], t["index_gap"], t["detected_by"]), (5, Fraction(1), 2, "eoa"))
        self.assertEqual([v["eoa"] for v in t["victims"]], [V_EOA])

    def test_closure_outside_tolerance_is_only_loose(self):
        rows = swaps_of(sandwich_block(back_in=49, back_out=104))
        self.assertEqual(sw.union_sandwiches(rows), [])
        loose = sw.union_sandwiches(rows, tolerance=sw.LOOSE_TOLERANCE)
        self.assertEqual(len(loose), 1)
        self.assertEqual(loose[0]["closure"], Fraction(49, 50))

    def test_closure_tolerance_edge(self):
        # 10,000 bought, 10,001 sold: exactly 1e-4 off -> kept; 10,002 -> dropped
        ok = [swap(0, A_EOA, A_BOT, 100, -10_000), swap(1, V_EOA, V_APP, 5, -400), swap(2, A_EOA, A_BOT, -120, 10_001)]
        self.assertEqual(len(sw.union_sandwiches(swaps_of(ok))), 1)
        ok[2] = swap(2, A_EOA, A_BOT, -120, 10_002)
        self.assertEqual(sw.union_sandwiches(swaps_of(ok)), [])

    def test_no_gain_is_closed_round_trip_not_sandwich(self):
        found = sw.union_sandwiches(swaps_of(sandwich_block(back_out=100)))
        self.assertEqual(len(found), 1)
        self.assertFalse(found[0]["is_sandwich"])
        self.assertEqual(found[0]["gain"], 0)

    def test_victim_must_trade_the_same_direction(self):
        self.assertEqual(sw.union_sandwiches(swaps_of(sandwich_block(victim=(-90, 200)))), [])

    def test_victim_must_be_another_party(self):
        # same bot contract, other EOA: the attacker's own second key, not a victim
        self.assertEqual(sw.union_sandwiches(swaps_of(sandwich_block(victim_party=(A_EOA2, A_BOT)))), [])

    def test_contract_key_finds_split_eoas(self):
        rows = swaps_of(sandwich_block(back_eoa=A_EOA2))
        self.assertEqual(sw.find_sandwiches(rows, "eoa"), [])
        found = sw.union_sandwiches(rows)
        self.assertEqual([t["detected_by"] for t in found], ["contract"])
        self.assertEqual(found[0]["attacker"], A_BOT)

    def test_public_router_is_never_an_identity(self):
        rows = swaps_of(sandwich_block(back_eoa=A_EOA2, bot=ROUTER))
        self.assertEqual(sw.union_sandwiches(rows), [])
        self.assertTrue(sw.same_party(dict(eoa=A_EOA, contract=A_BOT), dict(eoa=V_EOA, contract=A_BOT)))
        self.assertFalse(sw.same_party(dict(eoa=A_EOA, contract=ROUTER), dict(eoa=V_EOA, contract=ROUTER)))

    def test_other_market_or_block_does_not_pair(self):
        rows = swaps_of(sandwich_block())
        rows[2] = dict(rows[2], market=POOL2)
        self.assertEqual(sw.union_sandwiches(rows), [])
        rows = swaps_of(sandwich_block()[:2]) + swaps_of(sandwich_block()[2:], block=BLOCK + 1)
        self.assertEqual(sw.union_sandwiches(rows), [])

    def test_each_swap_used_once(self):
        # two victims, one round trip -> one triple with both victims
        rec = [swap(0, A_EOA, A_BOT, 100, -50), swap(1, V_EOA, V_APP, 10, -4), swap(2, B_EOA, B_BOT, 10, -4),
               swap(3, A_EOA, A_BOT, -110, 50)]
        found = sw.union_sandwiches(swaps_of(rec))
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0]["victims"]), 2)
        self.assertEqual(found[0]["index_gap"], 3)

    def test_backruns(self):
        rec = [swap(4, V_EOA, V_APP, 100, -50), swap(5, B_EOA, B_BOT, -99, 50), swap(7, V_EOA, V_APP, 100, -50),
               swap(9, B_EOA, B_BOT, -99, 50)]
        found = sw.find_backruns(swaps_of(rec))
        self.assertEqual([(b["target"]["tx_index"], b["backrun"]["tx_index"]) for b in found], [(4, 5)])
        # same party or same direction: not a back-run
        self.assertEqual(sw.find_backruns(swaps_of([swap(4, V_EOA, V_APP, 100, -50), swap(5, V_EOA, B_BOT, -99, 50)])), [])
        self.assertEqual(sw.find_backruns(swaps_of([swap(4, V_EOA, V_APP, 100, -50), swap(5, B_EOA, B_BOT, 99, -50)])), [])

    def test_sandwich_back_is_not_a_backrun(self):
        rows = swaps_of(sandwich_block())
        self.assertEqual(len(sw.find_backruns(rows)), 1)  # victim -> back leg looks adjacent and opposite
        backs = {t["back"]["tx"] for t in sw.union_sandwiches(rows)}
        self.assertEqual(sw.find_backruns(rows, skip_backs=backs), [])

    def test_opportunities(self):
        self.assertEqual(sw.opportunities(swaps_of(sandwich_block())), 1)
        self.assertEqual(sw.opportunities(swaps_of([swap(0, A_EOA, A_BOT, 1, -1), swap(1, A_EOA, A_BOT, 1, -1)])), 0)
        self.assertEqual(sw.opportunities(swaps_of([swap(0, A_EOA, A_BOT, 1, -1)])), 0)

    def test_shuffled_control_is_deterministic(self):
        rows = swaps_of(sandwich_block())
        first = sw.shuffled_control(rows, rounds=20, seed=1)
        self.assertEqual(first, sw.shuffled_control(rows, rounds=20, seed=1))
        self.assertEqual(len(first), 20)
        self.assertTrue(set(first) <= {0, 1})
        self.assertIn(0, first)  # some orders break the triple

    def test_money(self):
        front = dict(token_in=WETH, token_out=TKN, amount_in=100, amount_out=50, fee_wei=3)
        back = dict(token_in=TKN, token_out=WETH, amount_in=50, amount_out=110, fee_wei=4)
        m = sw.money(front, back, WETH)
        self.assertEqual((m["gain_raw"], m["gas_wei"], m["gas_in_base"], m["net_raw"], m["profitable"]),
                         (10, 7, Fraction(7), Fraction(3), True))
        # base is another token, the other leg is WETH: gas at the front's rate (100 base per 50 wei)
        m = sw.money(dict(front, token_in=TKN, token_out=WETH), dict(back, token_in=WETH, token_out=TKN), WETH)
        self.assertEqual((m["gas_in_base"], m["net_raw"], m["gas_basis"]), (Fraction(14), Fraction(-4), "front execution rate"))
        self.assertFalse(m["profitable"])
        # native ETH counts as ETH; no ETH leg leaves net unknown
        self.assertEqual(sw.money(dict(front, token_in=ZERO), dict(back, token_out=ZERO), WETH)["net_raw"], 3)
        m = sw.money(dict(front, token_in=TKN, token_out="0x" + "5d" * 20), back, WETH)
        self.assertIsNone(m["net_raw"])
        self.assertIsNone(m["profitable"])

    def test_cycle_view_for_chain_weth(self):
        eth_weth = "0x" + "ee" * 20
        legs = [dict(token_in=ZERO, token_out=TKN, log_index=1, market="m1"),
                dict(token_in=TKN, token_out=eth_weth, log_index=2, market="m2"),
                dict(token_in=eth_weth, token_out=ZERO, log_index=3, market="m3")]
        view = sw.cycle_view_for(legs, eth_weth)
        self.assertEqual(len(view), 2)  # the wrap leg is dropped
        self.assertEqual(view[0]["token_in"], eth_weth)

    def test_fee_segments(self):
        # priority-fee sorted runs: 9 8 | 12 5 | 7 ; a deposit (0x7e) in the middle does not reset or count
        rec = [receipt(i, V_EOA, V_APP, [], price=p) for i, p in enumerate((9, 8, 12, 0, 5, 7))]
        rec[3]["type"] = "0x7e"
        self.assertEqual(sw.fee_segments(list(reversed(rec))), {0: 0, 1: 0, 2: 1, 3: 1, 4: 1, 5: 2})
        self.assertEqual(sw.fee_segments([]), {})
        self.assertEqual(sw.segment_spread({"segments_10": 2, "segments_9": 1, "blocks": 3}),
                         dict(median=10, min=9, max=10, blocks_with_10=2))
        self.assertIsNone(sw.segment_spread({"blocks": 0}))

    def test_membership(self):
        t = dict(is_sandwich=True, front=dict(tx="f"), back=dict(tx="b"), victims=[dict(tx="v")])
        r = sw.membership(["f", "v", "x", "n"], [t], [dict(front="f", back="b", victims=["v"])],
                          [dict(backrun=dict(tx="x"), target=dict(tx="v"), cycle=True)])
        self.assertEqual(r["transactions"], 4)
        self.assertEqual(r["with_role"], 3)
        self.assertEqual(r["examples"]["v"], ["backrun_target", "loose_victim", "sandwich_victim"])
        self.assertEqual(r["roles"]["backrun_arbitrage"], 1)

    def test_ratio_uses_wilson(self):
        r = sw.ratio(0, 1826)
        self.assertEqual((r["k"], r["value"]), (0, 0.0))
        self.assertTrue(0 < r["ci"][1] < 0.003)
        self.assertIsNone(sw.ratio(0, 0)["ci"])


class FakeChain:
    """JSON-RPC answers for one synthetic block: receipts, pool tokens, token metadata, block time."""

    def __init__(self, receipts, tokens):
        self.receipts, self.tokens, self.calls = receipts, tokens, []

    def __call__(self, request):
        self.calls.append(request["method"])
        method, params = request["method"], request["params"]
        if method == "eth_getBlockReceipts":
            result = self.receipts
        elif method == "eth_getBlockByNumber":
            result = dict(timestamp=hex(1_800_000_000))
        elif method == "eth_call":
            to, data = params[0]["to"], params[0]["data"]
            if data in ("0x0dfe1681", "0xd21220a7"):
                result = "0x" + self.tokens[to][data == "0xd21220a7"][2:].rjust(64, "0")
            elif data == "0x313ce567":
                result = "0x" + word(18)
            else:  # symbol(): ABI string "TKN"
                result = "0x" + word(32) + word(3) + b"TKN".hex().ljust(64, "0")
        else:
            raise AssertionError(method)
        return json.dumps(dict(jsonrpc="2.0", id=1, result=result)).encode()


class Runs(unittest.TestCase):
    def test_run_blocks_online_then_offline(self):
        rec = sandwich_block()
        # tokens are WETH (token0) / TKN (token1); the attacker's Transfers match the swap gain
        def transfer(i, token, a, b, amount):
            return dict(address=token, topics=[TRANSFER, topic_of(a), topic_of(b)], data="0x" + word(amount),
                        logIndex=hex(i))
        rec[0]["logs"] += [transfer(1, WETH, A_BOT, POOL, 100), transfer(2, TKN, POOL, A_BOT, 50)]
        rec[2]["logs"] += [transfer(21, TKN, A_BOT, POOL, 50), transfer(22, WETH, POOL, A_BOT, 105)]
        fake = FakeChain(rec, {POOL: (WETH, TKN)})
        with tempfile.TemporaryDirectory() as tmp:
            src = sw.ChainSource(Path(tmp), "base", transport=fake)
            swaps, stats, found, loose, backruns = sw.run_blocks(src, "base", [BLOCK], BLOCK, progress=None)
            self.assertEqual(stats["blocks"], 1)
            self.assertEqual(len(found), 1)
            t = found[0]
            self.assertEqual((t["front"]["token_in"], t["money"]["gain_raw"], t["money"]["profitable"]), (WETH, "5", False))
            self.assertEqual(t["money"]["gas_wei"], "2000000")
            self.assertTrue(t["transfer_matches_swaps"])
            self.assertEqual(t["money"]["other_token_meta"], dict(symbol="TKN", decimals=18))
            self.assertEqual(backruns, [])
            self.assertEqual(t["segments"], dict(front=0, victims=[0], back=0))  # equal fees: one segment
            self.assertTrue(t["front_victim_same_segment"])
            self.assertEqual(stats["segments_1"], 1)
            summary = sw.summarize("base", [BLOCK], swaps, stats, found, loose, backruns, [0, 1])
            self.assertEqual((summary["sandwiches"], summary["profit_priced"], summary["opportunities"]), (1, 1, 1))
            self.assertEqual(summary["profitable_after_gas"]["k"], 0)
            self.assertEqual(summary["sandwich_front_victim_same_segment"], 1)
            self.assertEqual(summary["segments_per_block"]["median"], 1)
            n = len(fake.calls)
            again = sw.ChainSource(Path(tmp), "base", offline=True)
            self.assertEqual(sw.run_blocks(again, "base", [BLOCK], BLOCK, progress=None)[2], found)
            self.assertEqual(again.requests, 0)
            self.assertEqual(len(fake.calls), n)
            # Ethereum answers are cached under another endpoint label: no cross-chain cache hit
            with self.assertRaises(RuntimeError):
                sw.ChainSource(Path(tmp), "eth", offline=True).call("eth_getBlockReceipts", [hex(BLOCK)])

    def test_rate_limit_is_never_cached(self):
        def busy(*args, **kwargs):
            raise urllib.error.HTTPError("", 429, "rate", None, None)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(sw.urllib.request, "urlopen", busy), \
                mock.patch.object(sw.time, "sleep") as sleep:
            src = sw.ChainSource(Path(tmp), "base", key="SECRET-KEY-123")
            with self.assertRaises(RuntimeError) as err:
                src.call("eth_getBlockReceipts", [hex(BLOCK)])
            self.assertNotIn("SECRET-KEY-123", str(err.exception))
            self.assertEqual(src.http_requests, sw.RETRIES)
            self.assertEqual(list((Path(tmp) / "responses").iterdir()), [])
            waits = [c.args[0] for c in sleep.call_args_list if c.args[0] >= 0.25]
            self.assertEqual(len(waits), sw.RETRIES - 1)
            for attempt, wait in enumerate(waits):  # exponential backoff, capped at 60 s, with jitter
                self.assertTrue(0.5 * min(60, 2 ** attempt) <= wait <= min(60, 2 ** attempt))

    def test_moving_tags_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                sw.ChainSource(Path(tmp), "eth", offline=True).call("eth_getBlockReceipts", ["latest"])


ROOT = Path(__file__).resolve().parent.parent
SCREEN = ROOT / "mockup-data" / "sandwich.json"


def load_exporter():
    spec = importlib.util.spec_from_file_location("export_sandwich", ROOT / "mockup-data" / "export_sandwich.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def find_root():
    for base in (ROOT, *ROOT.parents):
        if (base / "radius-data" / "sandwich" / "eth_1h.json").exists():
            return base / "radius-data"
    return None


class ScreenData(unittest.TestCase):
    """mockup-data/sandwich.json: made by the current sandwich.py, masked, and equal to a fresh export."""

    def setUp(self):
        self.data = json.loads(SCREEN.read_text(encoding="utf-8"))

    def test_made_by_current_code(self):
        code = hashlib.sha256((ROOT / "data-pipeline" / "sandwich.py").read_bytes()).hexdigest()
        self.assertEqual({i["code_sha256"] for i in self.data["meta"]["inputs"].values()}, {code},
                         "sandwich.py changed: rerun it (--offline) and export_sandwich.py")

    def test_no_full_addresses(self):
        text = SCREEN.read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])", text))
        for name, run in self.data["runs"].items():
            if run["chain"] == "base":
                self.assertNotIn("cases", run, name)

    def test_amount_format(self):
        ex = load_exporter()
        self.assertEqual(ex.amount("9044124114661066", 18), "0.00904412")
        self.assertEqual(ex.amount("1234567", None), "1234567")
        self.assertEqual(ex.amount("0", 6), "0")
        self.assertIsNone(ex.amount(None, 18))
        self.assertEqual(ex.mask("0x" + "ab" * 20), "0xabab…abab")

    def test_pick_case(self):
        ex = load_exporter()
        c = lambda net, ok=True, sym="WETH": dict(net=net, profitable=ok, transfer_matches=ok, base_symbol=sym)
        self.assertEqual(ex.pick_case([c("1"), c("3"), c("9", sym="USDT"), c("5", ok=False)])["net"], "3")
        self.assertEqual(ex.pick_case([c("5", ok=False)])["net"], "5")
        self.assertIsNone(ex.pick_case([]))

    def test_equal_to_fresh_export(self):
        root = find_root()
        if root is None:
            self.skipTest("radius-data/sandwich not available")
        fresh = load_exporter().export(root)
        for d in (fresh, self.data):
            d["meta"].pop("exported_at")
        self.assertEqual(fresh, self.data)


if __name__ == "__main__":
    unittest.main()
