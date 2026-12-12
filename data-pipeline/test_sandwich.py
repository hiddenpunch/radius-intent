"""Sandwich detector: synthetic receipts (no real addresses, no network), plus the committed screen data."""
import hashlib
import importlib.util
import json
import re
import tempfile
import unittest
import urllib.error
from collections import Counter
from fractions import Fraction
from pathlib import Path
from unittest import mock

import sandwich as sw
from direct_evidence import V3, WETH, WETH_DEPOSIT, WETH_WITHDRAWAL, ZERO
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


def transfer(i, token, a, b, amount):
    return dict(address=token, topics=[TRANSFER, topic_of(a), topic_of(b)], data="0x" + word(amount), logIndex=hex(i))


def wrap_log(i, weth, kind, account, amount):
    return dict(address=weth, topics=[WETH_DEPOSIT if kind == "deposit" else WETH_WITHDRAWAL, topic_of(account)],
                data="0x" + word(amount), logIndex=hex(i))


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

    def test_union_uses_a_leg_once_over_both_keys(self):
        # EOA pass pairs F with B2 (same EOA); contract pass would pair the same F with B1 (same bot): dropped
        rec = [swap(0, A_EOA, A_BOT, 100, -50), swap(1, V_EOA, V_APP, 10, -4), swap(2, A_EOA2, A_BOT, -105, 50),
               swap(3, A_EOA, B_BOT, -106, 50)]
        rows = swaps_of(rec)
        self.assertEqual([t["back"]["tx_index"] for t in sw.find_sandwiches(rows, "eoa")], [3])
        self.assertEqual([t["back"]["tx_index"] for t in sw.find_sandwiches(rows, "contract")], [2])
        found = sw.union_sandwiches(rows)
        self.assertEqual([(t["detected_by"], t["front"]["tx_index"], t["back"]["tx_index"]) for t in found],
                         [("eoa", 0, 3)])
        # the same triple from both keys is kept once
        self.assertEqual(len(sw.union_sandwiches(swaps_of(sandwich_block()))), 1)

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

    def test_weth_wraps_use_the_chain_weth(self):
        eth_weth = "0x" + "ee" * 20
        logs = [wrap_log(1, eth_weth, "withdrawal", A_BOT, 8), wrap_log(2, eth_weth, "deposit", A_EOA, 3),
                wrap_log(3, WETH, "withdrawal", A_BOT, 100),       # Base WETH on another chain: not this chain's WETH
                wrap_log(4, eth_weth, "withdrawal", V_EOA, 50)]    # not the attacker group
        self.assertEqual(sw.weth_wraps(logs, eth_weth, {A_EOA, A_BOT}), (3, 8))
        self.assertEqual(sw.weth_wraps(logs, WETH, {A_EOA, A_BOT}), (0, 100))

    def test_attacker_delta_counts_unwraps(self):
        # case-1 shape: the bot gains 9 WETH by Transfers and unwraps 8 of them in the back transaction
        eth_weth = "0x" + "ee" * 20
        f = receipt(0, A_EOA, A_BOT, [transfer(1, eth_weth, A_BOT, POOL, 100), transfer(2, TKN, POOL, A_BOT, 50)])
        b = receipt(2, A_EOA, A_BOT, [transfer(3, TKN, A_BOT, POOL, 50), transfer(4, eth_weth, POOL, A_BOT, 109),
                                      wrap_log(5, eth_weth, "withdrawal", A_BOT, 8)])
        d = sw.attacker_delta([f, b], {A_EOA, A_BOT}, eth_weth)
        self.assertEqual(d["transfers"], {eth_weth: 9})  # Transfer logs alone agree with the swap gain
        self.assertEqual((d["deposit_wei"], d["withdrawal_wei"], d["weth_change"]), (0, 8, 1))

    def test_eth_payout(self):
        m = dict(base_token=WETH, other_token=TKN, gain_raw=9, leftover_other_raw=0)
        delta = dict(transfers={WETH: 9}, deposit_wei=0, withdrawal_wei=8, weth_change=1)
        paid = dict(group_transactions=2, kept_wei=0)  # the 8 ETH unwrapped did not stay with the group
        kept = dict(group_transactions=2, kept_wei=8)  # ... or it did
        self.assertEqual(sw.eth_payout(m, delta, paid, WETH), 8)
        self.assertEqual(sw.eth_payout(m, delta, kept, WETH), 0)
        # paid from the bot's own ETH without unwrapping: also a payout
        self.assertEqual(sw.eth_payout(m, dict(delta, withdrawal_wei=0, weth_change=9), dict(paid, kept_wei=-5), WETH), 5)
        # not told: another group transaction in the block, another swap in F or B, Transfer delta != gain, no flow
        self.assertIsNone(sw.eth_payout(m, delta, dict(paid, group_transactions=3), WETH))
        self.assertIsNone(sw.eth_payout(m, delta, paid, WETH, legs_only=False))
        self.assertIsNone(sw.eth_payout(m, dict(delta, transfers={WETH: 0}), paid, WETH))
        self.assertIsNone(sw.eth_payout(m, delta, None, WETH))
        # base is another token, the other leg is WETH: only the leftover WETH is expected
        m2 = dict(base_token=TKN, other_token=WETH, gain_raw=4, leftover_other_raw=2)
        d2 = dict(transfers={TKN: 4, WETH: 2}, deposit_wei=0, withdrawal_wei=0, weth_change=2)
        self.assertEqual(sw.eth_payout(m2, d2, dict(paid, kept_wei=0), WETH), 0)
        # no ETH leg: nothing expected, ETH that left is still measured
        m3 = dict(base_token=TKN, other_token="0x" + "5d" * 20, gain_raw=4, leftover_other_raw=0)
        self.assertEqual(sw.eth_payout(m3, dict(transfers={TKN: 4}, deposit_wei=0, withdrawal_wei=0, weth_change=0),
                                       dict(paid, kept_wei=-3), WETH), 3)

    def test_eth_in_base(self):
        front = dict(token_in=TKN, token_out=WETH, amount_in=100, amount_out=50)
        self.assertEqual(sw.eth_in_base(5, front, WETH), (Fraction(10), "front execution rate"))
        self.assertEqual(sw.eth_in_base(5, dict(front, token_in=WETH), WETH)[0], 5)
        self.assertIsNone(sw.eth_in_base(5, dict(front, token_out=TKN), WETH)[0])

    def test_summary_counts_near_misses_and_cheap_fronts(self):
        leg = lambda price: dict(tx="t", gas_price_wei=str(price), eoa=A_EOA)
        hit = dict(is_sandwich=True, detected_by="eoa", attacker=A_EOA, victims=[leg(20)], index_gap=2,
                   front_victim_same_segment=False, front=leg(10), back=leg(10), kind="v3_compatible", money=None,
                   transfer_matches_swaps=None, wraps=None)
        loose = [dict(closure=c) for c in ("1.00005", "1.0005", "0.9993", "1.001", "1.05")]
        s = sw.summarize("eth", [BLOCK], [], dict(blocks=1), [hit], loose, [], [0])
        self.assertEqual((s["front_cheaper_than_victims"], s["loose_near"], s["payout_measured"]), (1, 3, 0))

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


def leg(tx, index, eoa, contract, token_in=WETH, token_out=TKN):
    return dict(tx=tx, tx_index=index, log_index=index * 10, eoa=eoa, contract=contract, token_in=token_in,
                token_out=token_out, amount_in="1", amount_out="1", fee_wei="1", gas_price_wei="1")


def candidate(**over):
    """Facts of one candidate as run_blocks gathers them: an adjacent, gainful, priced, decoded sandwich by EOA."""
    c = dict(block=BLOCK, market=POOL, kind="v3_compatible", detected_by="eoa", attacker=A_EOA, closure="1",
             band="strict", index_gap=2, found_by=["loose", "strict"], gain="5",
             front=leg("f", 0, A_EOA, A_BOT), back=leg("b", 2, A_EOA, A_BOT, TKN, WETH), victims=[leg("v", 1, V_EOA, V_APP)],
             segments=dict(front=0, victims=[0], back=0), block_segments=1,
             between=dict(transactions=1, victim_transactions=1, other_transactions=0),
             money=dict(base_token=WETH, other_token=TKN, gain_raw="5", gas_wei="2", gas_in_base="2",
                        gas_basis="base token is ETH/WETH", net_raw="3", payout_wei=None, payout_in_base=None,
                        net_after_payout_raw=None),
             transfer_matches_swaps=True, transfer_delta_base="5", payout_check="other swaps in front or back",
             victim_touches={}, offline_cache_misses=[])
    c.update(over)
    return c


SENDERS = {A_BOT: {A_EOA}, V_APP: {V_EOA}}


def statuses(c, chain="eth", senders=SENDERS, rules=sw.ALL_RULES):
    return {k: g["status"] for k, g in sw.candidate_gates(c, chain, senders, rules).items()}


def verdict(c, chain="eth", senders=SENDERS, rules=sw.ALL_RULES):
    return sw.decide(sw.candidate_gates(c, chain, senders, rules), rules)


V3_ON = sw.ALL_V3_RULES  # sandwich-v4 with loose_closure off


class Gates(unittest.TestCase):
    """sandwich-v3/v4: named gates and statuses of one candidate, and the v2 decision with the rules off."""

    def test_clean_sandwich_is_validated(self):
        self.assertEqual(set(statuses(candidate()).values()), {"met"})
        self.assertEqual(verdict(candidate()), "sandwich_validated")
        self.assertEqual(list(sw.candidate_gates(candidate(), "eth", SENDERS)), list(sw.GATE_ORDER))

    def test_closure_bands(self):
        self.assertEqual([sw.closure_band(Fraction(x)) for x in ("1", "1.0001", "0.9999", "1.00011", "1.001", "0.999",
                                                                   "1.0011", "0.95")],
                         ["strict", "strict", "strict", "near", "near", "near", "loose", "loose"])
        # v3: only the strict band closes; the near band is pending
        self.assertEqual(statuses(candidate(band="near"), rules=V3_ON)["closed_round_trip"], "pending")
        self.assertEqual(verdict(candidate(band="near"), rules=V3_ON), "hold")
        self.assertEqual(verdict(candidate(band="loose"), rules=V3_ON), "not_sandwich")

    def test_profit_after_gas(self):
        # gain <= 0: no pricing needed; shape and decoding met -> unprofitable
        c = candidate(gain="0", money=dict(candidate()["money"], gain_raw="0", net_raw="-2"))
        self.assertEqual((statuses(c)["same_token_gain"], statuses(c)["profit_after_gas"]), ("not_met", "not_met"))
        self.assertEqual(verdict(c), "sandwich_unprofitable")
        # gas eats the gain
        c = candidate(money=dict(candidate()["money"], net_raw="-1"))
        self.assertEqual((statuses(c)["profit_after_gas"], verdict(c)), ("not_met", "sandwich_unprofitable"))
        # ... but with the decoding unconfirmed the loss may be a decoding artefact: profit unknown (v3: hold)
        self.assertEqual(verdict(dict(c, transfer_matches_swaps=False)), sw.PROFIT_UNKNOWN)
        self.assertEqual(verdict(dict(c, transfer_matches_swaps=False), rules=V3_ON), "hold")
        # ETH that left the group is deducted when measured
        paid = dict(candidate()["money"], payout_in_base="4", net_after_payout_raw="-1")
        self.assertEqual(statuses(candidate(money=paid, payout_check="measured"))["profit_after_gas"], "not_met")
        self.assertEqual(statuses(candidate(money=dict(paid, net_after_payout_raw="1"), payout_check="measured"))
                         ["profit_after_gas"], "met")
        # cannot be priced: pending
        self.assertEqual(statuses(candidate(money=None, transfer_matches_swaps=None))["profit_after_gas"], "pending")
        unpriced = dict(candidate()["money"], net_raw=None, gas_basis="no ETH leg: gas not converted")
        self.assertEqual(statuses(candidate(money=unpriced))["profit_after_gas"], "pending")
        self.assertEqual(statuses(candidate(payout_check="cache_miss"))["profit_after_gas"], "pending")
        self.assertEqual(verdict(candidate(money=unpriced)), sw.PROFIT_UNKNOWN)
        self.assertEqual(verdict(candidate(money=unpriced), rules=V3_ON), "hold")

    def test_swap_decoding(self):
        self.assertEqual(statuses(candidate(transfer_matches_swaps=False, transfer_delta_base="0"))["swap_decoding"],
                         "pending")
        self.assertEqual(statuses(candidate(transfer_matches_swaps=None, money=None))["swap_decoding"], "pending")
        self.assertEqual(verdict(candidate(transfer_matches_swaps=False, transfer_delta_base="0")), sw.PROFIT_UNKNOWN)
        self.assertEqual(verdict(candidate(transfer_matches_swaps=False, transfer_delta_base="0"), rules=V3_ON), "hold")

    def test_attacker_identity_by_contract(self):
        c = candidate(detected_by="contract", attacker=A_BOT, back=leg("b", 2, A_EOA2, A_BOT, TKN, WETH))
        bots = {A_BOT: {f"0x{i:040x}" for i in range(sw.MAX_BOT_SENDERS)}, V_APP: {V_EOA}}
        self.assertEqual(statuses(c, senders=bots)["attacker_identity"], "met")
        bots[A_BOT].add(A_EOA)  # one sender more: may be an unlisted public router
        self.assertEqual(statuses(c, senders=bots)["attacker_identity"], "pending")
        self.assertEqual(verdict(c, senders=bots), "hold")

    def test_victim_distinct(self):
        # the victim's EOA also sent transactions to the attacker's bot contract: another key of the same bot
        self.assertEqual(statuses(candidate(), senders={A_BOT: {A_EOA, V_EOA}})["victim_distinct"], "not_met")
        self.assertEqual(verdict(candidate(), senders={A_BOT: {A_EOA, V_EOA}}), "not_sandwich")
        # an attacker EOA also called the victim's (private) contract
        self.assertEqual(statuses(candidate(), senders={A_BOT: {A_EOA}, V_APP: {V_EOA, A_EOA}})["victim_distinct"],
                         "not_met")
        # the victim transaction moved tokens to or from the attacker group
        c = candidate(victim_touches={"v": [A_BOT]})
        self.assertEqual(statuses(c)["victim_distinct"], "not_met")
        # one clean victim is enough
        two = candidate(victims=[leg("v", 1, V_EOA, V_APP), leg("w", 1, B_EOA, B_BOT)], victim_touches={"v": [A_BOT]})
        self.assertEqual(statuses(two)["victim_distinct"], "met")
        # a public router or a crowded contract is not the attacker's: sharing it links nobody
        c = candidate(front=leg("f", 0, A_EOA, ROUTER), back=leg("b", 2, A_EOA, ROUTER, TKN, WETH),
                      victims=[leg("v", 1, V_EOA, ROUTER)])
        self.assertEqual(statuses(c, senders={ROUTER: {A_EOA, V_EOA}})["victim_distinct"], "met")
        crowd = {A_BOT: {A_EOA, V_EOA} | {f"0x{i:040x}" for i in range(sw.MAX_BOT_SENDERS)}}
        self.assertEqual(statuses(candidate(), senders=crowd)["victim_distinct"], "met")

    def test_victim_same_direction(self):
        c = candidate(victims=[leg("v", 1, V_EOA, V_APP, TKN, WETH)])
        self.assertEqual((statuses(c)["victim_same_direction"], verdict(c)), ("not_met", "not_sandwich"))

    def test_ordering_ethereum(self):
        gap = candidate(between=dict(transactions=3, victim_transactions=1, other_transactions=2), index_gap=4)
        self.assertEqual((statuses(gap)["ordering_feasible"], verdict(gap)), ("pending", "hold"))

    def test_ordering_base(self):
        same = candidate(block_segments=10)
        self.assertEqual((statuses(same, "base")["ordering_feasible"], verdict(same, "base")), ("pending", "hold"))
        earlier = candidate(segments=dict(front=0, victims=[3], back=6), block_segments=10)
        self.assertEqual((statuses(earlier, "base")["ordering_feasible"], verdict(earlier, "base")),
                         ("not_met", "not_sandwich"))
        # more fee segments than Flashblocks: boundaries not trusted
        self.assertEqual(statuses(dict(earlier, block_segments=13), "base")["ordering_feasible"], "pending")
        # Ethereum ignores segments (one auction per block)
        self.assertEqual(statuses(earlier, "eth")["ordering_feasible"], "met")

    def test_rules_off_decide_as_v2(self):
        """v2: strict & gain > 0 -> sandwich, strict & no gain -> closed round trip, else only a loose round trip."""
        off = frozenset()
        cases = {
            "near": (candidate(band="near"), "not_sandwich"),
            "decoding unconfirmed": (candidate(transfer_matches_swaps=False, transfer_delta_base="0"), "sandwich_validated"),
            "unpriced": (candidate(money=None, transfer_matches_swaps=None), "sandwich_validated"),
            "gas eats the gain": (candidate(money=dict(candidate()["money"], net_raw="-1")), "sandwich_validated"),
            "Base earlier Flashblock": (candidate(segments=dict(front=0, victims=[3], back=6), block_segments=10),
                                        "sandwich_validated"),
            "victim linked": (candidate(victim_touches={"v": [A_BOT]}), "sandwich_validated"),
            "no gain": (candidate(gain="0", transfer_matches_swaps=False, transfer_delta_base="0"), "sandwich_unprofitable"),
            "loose": (candidate(band="loose"), "not_sandwich"),
        }
        for name, (c, expected) in cases.items():
            self.assertEqual(verdict(c, "base", rules=off), expected, name)
        crowd = {A_BOT: {f"0x{i:040x}" for i in range(sw.MAX_BOT_SENDERS + 1)}}
        c = candidate(detected_by="contract", attacker=A_BOT)
        self.assertEqual((verdict(c, senders=crowd), verdict(c, senders=crowd, rules=off)), ("hold", "sandwich_validated"))
        # each rule alone
        self.assertEqual(verdict(candidate(band="near"), rules={"near_closure_pending"}), "hold")
        self.assertEqual(verdict(candidate(victim_touches={"v": [A_BOT]}), rules={"victim_distinct"}), "not_sandwich")

    def test_rule_names(self):
        self.assertEqual(sw.enabled_rules([""]), sw.ALL_RULES)
        self.assertEqual(sw.enabled_rules(["all"]), frozenset())
        self.assertEqual(sw.enabled_rules(["O", "profit_after_gas"]), sw.ALL_RULES - {"ordering_feasible", "profit_after_gas"})
        self.assertEqual(sw.enabled_rules(["L", "T", "U"]), sw.ALL_V3_RULES)  # --disable-rules L,T,U: sandwich-v3
        self.assertEqual(sw.enabled_rules(["loose_closure", "token_gain_eth", "profit_unknown"]), sw.ALL_V3_RULES)
        self.assertEqual(sw.ALL_RULES - sw.ALL_V3_RULES, sw.ALL_V4_RULES)
        self.assertEqual(sw.version(sw.ALL_RULES - {"loose_closure"}), "sandwich-v4")  # any v4 rule on: v4
        self.assertEqual(sw.status_names(sw.ALL_RULES), sw.STATUSES)
        self.assertEqual(sw.status_names(sw.ALL_V3_RULES), ("sandwich_validated", "sandwich_unprofitable", "hold",
                                                            "not_sandwich"))
        with self.assertRaises(ValueError):
            sw.enabled_rules(["Z"])
        self.assertEqual((sw.version(sw.ALL_RULES), sw.version(sw.ALL_V3_RULES), sw.version(frozenset())),
                         ("sandwich-v4", "sandwich-v3", "sandwich-v2"))

    def test_judge_and_summary(self):
        rows = sw.judge([candidate(), candidate(band="near"), candidate(band="loose"), candidate(gain="0")], "eth", SENDERS,
                        V3_ON)
        self.assertEqual([c["status"] for c in rows], ["sandwich_validated", "hold", "not_sandwich",
                                                       "sandwich_unprofitable"])
        self.assertEqual(rows[1]["reasons"], ["closed_round_trip:pending"])
        s = sw.verifier_summary(rows, V3_ON)
        self.assertEqual(s["statuses"], dict(sandwich_validated=1, sandwich_unprofitable=1, hold=1, not_sandwich=1))
        self.assertEqual(s["without_v3_rules"]["statuses"], dict(sandwich_validated=1, sandwich_unprofitable=1, hold=0,
                                                                 not_sandwich=2))
        self.assertEqual(s["gate_status"]["closed_round_trip"], {"met": 2, "pending": 1, "not_met": 1})

    def test_v4_closure_within_ten_percent(self):
        """v4: closed_round_trip met within 1 +/- 10%, the detail telling exact (<= 1e-4) from the % difference."""
        def closing(x):
            return candidate(closure=x, band=sw.closure_band(Fraction(x)))
        cases = {"1": ("met", "exact round trip"), "1.0001": ("met", "exact round trip"),
                 "0.9999": ("met", "exact round trip"), "1.00011": ("met", "0.011% off 1"),
                 "0.982": ("met", "1.8% off 1"), "1.018": ("met", "1.8% off 1"), "1.1": ("met", "10% off 1"),
                 "0.9": ("met", "10% off 1"), "1.101": ("not_met", "10.1% off 1"), "0.899": ("not_met", "10.1% off 1")}
        for x, (status, words) in cases.items():
            g = sw.closure_gate(closing(x))
            self.assertEqual(g["status"], status, x)
            self.assertIn(words, g["detail"], x)
            self.assertEqual("exact round trip" in g["detail"], abs(Fraction(x) - 1) <= sw.CLOSURE_TOLERANCE, x)
        self.assertIn("reference only", sw.closure_gate(closing("1"))["detail"])
        self.assertIn("did not sell", sw.closure_gate(closing("1.101"))["detail"])
        # an otherwise clean candidate: v4 validates up to 10%, v3 only the strict band (near: hold, loose: not)
        got = {x: (verdict(closing(x)), verdict(closing(x), rules=V3_ON)) for x in ("1.0001", "1.0005", "0.982", "1.1", "1.101")}
        self.assertEqual(got, {"1.0001": ("sandwich_validated", "sandwich_validated"),
                               "1.0005": ("sandwich_validated", "hold"),
                               "0.982": ("sandwich_validated", "not_sandwich"),
                               "1.1": ("sandwich_validated", "not_sandwich"),
                               "1.101": ("not_sandwich", "not_sandwich")})
        # no pending from this gate in v4
        for x in ("1.0002", "1.0009", "0.999", "1.05"):
            self.assertNotEqual(statuses(closing(x))["closed_round_trip"], "pending", x)

    def test_v4_judged_rows_redecide_as_v3_and_v2(self):
        """decide_as re-reads closed_round_trip: v4 gates -> the v3 run's statuses (loose_closure off) and v2's."""
        rows = [candidate(), candidate(closure="1.0005", band="near"), candidate(closure="0.982", band="loose"),
                candidate(closure="1.05", band="loose", gain="0"), candidate(closure="1.0005", band="near", gain="0")]
        v4 = sw.judge([dict(c) for c in rows], "eth", SENDERS)
        v3 = sw.judge([dict(c) for c in rows], "eth", SENDERS, V3_ON)
        self.assertEqual([c["status"] for c in v4], ["sandwich_validated", "sandwich_validated", "sandwich_validated",
                                                      "sandwich_unprofitable", "sandwich_unprofitable"])
        self.assertEqual([c["status"] for c in v3], ["sandwich_validated", "hold", "not_sandwich", "not_sandwich",
                                                      "hold"])
        self.assertEqual([sw.decide_as(c, V3_ON) for c in v4], [c["status"] for c in v3])
        self.assertEqual([c["gates"]["closed_round_trip"] for c in v3], [sw.closure_gate(c, V3_ON) for c in v4])
        s = sw.verifier_summary(v4, sw.ALL_RULES)
        self.assertEqual(s["statuses"], dict(sandwich_validated=3, sandwich_unprofitable=2, sandwich_profit_unknown=0,
                                             hold=0, not_sandwich=0))
        self.assertEqual(s["by_band"]["loose"], dict(sandwich_validated=1, sandwich_unprofitable=1,
                                                     sandwich_profit_unknown=0, hold=0, not_sandwich=0))
        self.assertEqual(s["gate_status"]["closed_round_trip"], {"met": 5})
        # v2 counts are those of the v3 summary: strict & gain -> validated, the rest not closed
        self.assertEqual(s["without_v3_rules"], sw.verifier_summary(v3, V3_ON)["without_v3_rules"])
        self.assertEqual(s["without_v3_rules"]["statuses"], dict(sandwich_validated=1, sandwich_unprofitable=0, hold=0,
                                                                 not_sandwich=4))

    def test_v4_profit_unknown_status(self):
        """Every shape gate met, only profit-side gates undecided: sandwich_profit_unknown; v3 (rule off): hold."""
        no_rule = sw.ALL_RULES - {"profit_unknown"}
        cases = {
            "decoding unconfirmed": candidate(transfer_matches_swaps=False, transfer_delta_base="0"),
            "unpriced": candidate(money=dict(candidate()["money"], net_raw=None, gas_basis="no ETH leg: gas not converted")),
            "tokens not read": candidate(money=None, transfer_matches_swaps=None),
            "payout not read": candidate(payout_check="cache_miss"),
            "loss, decoding unconfirmed": candidate(gain="0", transfer_matches_swaps=False, transfer_delta_base="1"),
        }
        for name, c in cases.items():
            self.assertEqual(verdict(c), sw.PROFIT_UNKNOWN, name)
            self.assertEqual(verdict(c, rules=no_rule), "hold", name)
        # a shape gate pending keeps hold, also with an undecided profit (Base ordering, crowded bot contract)
        base_same = candidate(block_segments=10, transfer_matches_swaps=False, transfer_delta_base="0")
        self.assertEqual(verdict(base_same, "base"), "hold")
        crowd = {A_BOT: {f"0x{i:040x}" for i in range(sw.MAX_BOT_SENDERS + 1)}, V_APP: {V_EOA}}
        self.assertEqual(verdict(candidate(detected_by="contract", attacker=A_BOT, money=None,
                                           transfer_matches_swaps=None), senders=crowd), "hold")
        # validated, unprofitable and not_sandwich are unchanged by the rule
        self.assertEqual(verdict(candidate()), "sandwich_validated")
        self.assertEqual(verdict(candidate(gain="0")), "sandwich_unprofitable")
        self.assertEqual(verdict(candidate(victim_touches={"v": [A_BOT]}, money=None, transfer_matches_swaps=None)),
                         "not_sandwich")
        # with the swap_decoding rule off a loss is unprofitable even when the decoding is unconfirmed (as v3)
        loss = candidate(gain="0", transfer_matches_swaps=False, transfer_delta_base="1")
        self.assertEqual(verdict(loss, rules=sw.ALL_RULES - {"swap_decoding"}), "sandwich_unprofitable")

    def test_token_gain_eth_gate(self):
        """profit_after_gas reads gain_eth (gain priced in ETH) only with the rule token_gain_eth; the detail is in wei."""
        unpriced = dict(candidate()["money"], net_raw=None, gas_basis="no ETH leg: gas not converted", gas_wei="2")
        priced = dict(wei_per_raw="3", basis="front transaction's own swaps to WETH (log [7]), execution rate",
                      source=dict(front_log_indices=[7], to=WETH), gain_wei="15", gas_wei="2", net_wei="13")
        c = candidate(money=unpriced, gain_eth=priced)
        g = sw.profit_gate(c)
        self.assertEqual(g["status"], "met")
        self.assertIn("gain 5 x 3 wei = 15 wei (front transaction's own swaps to WETH (log [7]), execution rate) - gas 2 "
                      "= 13 (wei); payout not measurable", g["detail"])
        self.assertEqual(verdict(c), "sandwich_validated")
        # rule off: as v3, the gate does not read it (same detail as v3)
        off = sw.ALL_RULES - {"token_gain_eth"}
        self.assertEqual(sw.profit_gate(c, off), dict(sw.profit_gate(candidate(money=unpriced), V3_ON)))
        self.assertEqual(sw.profit_gate(c, off)["detail"], "gas not converted: no ETH leg: gas not converted")
        self.assertEqual(verdict(c, rules=V3_ON), "hold")
        self.assertEqual(sw.decide_as(sw.judge([dict(c)], "eth", SENDERS)[0], V3_ON), "hold")
        # gas eats the gain in wei -> unprofitable (decoding confirmed)
        c = candidate(money=unpriced, gain_eth=dict(priced, net_wei="-1"))
        self.assertEqual((sw.profit_gate(c)["status"], verdict(c)), ("not_met", "sandwich_unprofitable"))
        # measured payout is subtracted; cache miss of the balances stays pending
        c = candidate(money=unpriced, payout_check="measured",
                      gain_eth=dict(priced, payout_wei="20", net_after_payout_wei="-7"))
        g = sw.profit_gate(c)
        self.assertEqual(g["status"], "not_met")
        self.assertIn("- payout 20 = -7 (wei)", g["detail"])
        self.assertEqual(sw.profit_gate(candidate(money=unpriced, payout_check="cache_miss", gain_eth=priced))["status"],
                         "pending")
        # not priced: pending with the reason
        c = candidate(money=unpriced, gain_eth=dict(reason="no swap of the front transaction leads from the base "
                                                           "token to WETH; no reference price for it"))
        g = sw.profit_gate(c)
        self.assertEqual(g["status"], "pending")
        self.assertIn("gain not priced in ETH: no swap of the front transaction", g["detail"])
        self.assertEqual(verdict(c), sw.PROFIT_UNKNOWN)

    def test_review_candidates_fixed_seed(self):
        rows = [dict(candidate(band=b, block=BLOCK + i, front=leg(f"f{i}", 0, A_EOA, A_BOT)),  # ids: run:block:logs
                     gates=sw.candidate_gates(candidate(band=b), "eth", SENDERS), status="hold", reasons=[],
                     explorer="https://etherscan.io/tx/", payout_check="measured")
                for i, b in enumerate(["strict", "near"] + ["loose"] * 12)]
        results = dict(eth_1h=dict(chain="eth", candidates=rows), base_1h=dict(chain="base", candidates=rows[:3]))
        plan = dict(eth_1h=dict(loose=5), base_1h=dict(loose=None), answer_set=dict(loose=None))
        a = sw.review_candidates(results, plan, seed=7)
        self.assertEqual(a["total"], 2 + 5 + 3)
        self.assertEqual(a["composition"]["eth_1h"]["taken"], dict(strict=1, near=1, loose=5))
        self.assertNotIn("answer_set", a["composition"])
        b = sw.review_candidates(results, plan, seed=7)
        self.assertEqual([c["id"] for c in a["candidates"]], [c["id"] for c in b["candidates"]])
        others = {tuple(c["id"] for c in sw.review_candidates(results, plan, seed=s)["candidates"]) for s in range(8, 14)}
        self.assertGreater(len(others), 1)  # the seed picks the sample
        c = a["candidates"][0]
        self.assertEqual((c["suggestion"], c["label"], c["front"]["url"]), ("hold", None, "https://etherscan.io/tx/f0"))
        self.assertEqual(set(c["gates"]), set(sw.GATE_ORDER))


USDT_ETH = "0xdac17f958d2ee523a2206206994597c13d831ec7"  # sandwich.REFERENCES["eth"]["stable"]
ETH_WETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"


def real_leg(i, token_in, token_out, amount_in, amount_out, market=POOL):
    return dict(log_index=i, market=market, token_in=token_in, token_out=token_out, amount_in=amount_in,
                amount_out=amount_out)


class PriceGain(unittest.TestCase):
    """Rule token_gain_eth: a gain in a token whose pool has no ETH leg, priced in ETH like direct_evidence does."""

    REF = sw.REFERENCES["eth"]
    MONEY = dict(base_token=TKN, other_token="0x" + "5d" * 20, gain_raw="10", gas_wei="100", net_raw=None,
                 payout_wei=None)

    def test_front_transaction_swaps_to_weth(self):
        """The front transaction also sold TKN for WETH (4 wei per TKN raw): its execution rate prices the gain."""
        front = [real_leg(3, TKN, self.MONEY["other_token"], 1000, 50), real_leg(5, ETH_WETH, TKN, 400, 100, POOL2)]
        p = sw.price_gain(self.MONEY, 10, front, ETH_WETH, self.REF, stable_rate=lambda: self.fail("no reference"))
        self.assertEqual((p["wei_per_raw"], p["gain_wei"], p["net_wei"]), ("4", "40", "-60"))
        self.assertEqual(p["source"], dict(front_log_indices=[5], to=ETH_WETH))
        self.assertEqual(p["basis"], "front transaction's own swaps to WETH (log [5]), execution rate")
        self.assertNotIn("net_after_payout_wei", p)
        # native ETH counts as the chain's WETH
        p = sw.price_gain(self.MONEY, 10, [real_leg(5, ZERO, TKN, 400, 100)], ETH_WETH)
        self.assertEqual(p["wei_per_raw"], "4")
        # a measured payout is subtracted (a negative one counts 0, as for the base-token net)
        p = sw.price_gain(dict(self.MONEY, payout_wei="7"), 10, front, ETH_WETH)
        self.assertEqual((p["payout_wei"], p["net_after_payout_wei"]), ("7", "-67"))
        p = sw.price_gain(dict(self.MONEY, payout_wei="-7"), 10, front, ETH_WETH)
        self.assertEqual(p["net_after_payout_wei"], "-60")

    def test_reference_stable(self):
        """Base token is the reference stable (USDT on Ethereum): the reference pool's price; reached through the
        front transaction's swaps: that rate times the reference."""
        usdt = dict(self.MONEY, base_token=USDT_ETH)
        p = sw.price_gain(usdt, 10, [real_leg(3, USDT_ETH, TKN, 1000, 50)], ETH_WETH, self.REF,
                          stable_rate=lambda: Fraction(250_000_000), block=BLOCK)
        self.assertEqual((p["wei_per_raw"], p["gain_wei"], p["net_wei"]), ("250000000", "2500000000", "2499999900"))
        self.assertEqual(p["source"], dict(front_log_indices=[], to=USDT_ETH, reference_pool=self.REF["pool"],
                                           reference_block=BLOCK - 1, wei_per_stable="250000000"))
        self.assertEqual(p["basis"], "USDT by Uniswap V3 WETH/USDT 0.05% slot0 at previous block (marginal, fee excluded)")
        # TKN -> USDT at the front's own rate (2 USDT raw per TKN raw), then the reference
        p = sw.price_gain(self.MONEY, 10, [real_leg(3, TKN, USDT_ETH, 100, 200)], ETH_WETH, self.REF,
                          stable_rate=lambda: Fraction(3), block=BLOCK)
        self.assertEqual((p["wei_per_raw"], p["source"]["front_log_indices"]), ("6", [3]))
        self.assertTrue(p["basis"].startswith("front transaction's own swaps to USDT (log [3]), execution rate; then USDT"))
        # reference pool not confirmed: pending
        p = sw.price_gain(usdt, 10, [], ETH_WETH, self.REF, stable_rate=lambda: None, block=BLOCK)
        self.assertEqual(p, dict(reason="reference pool for USDT failed its identity check"))

    def test_no_weth_and_no_reference_stays_unpriced(self):
        """A pair without WETH whose token reaches neither WETH nor the reference stable (e.g. USDC on Ethereum)."""
        usdc = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
        p = sw.price_gain(dict(self.MONEY, base_token=usdc), 10, [real_leg(3, usdc, TKN, 1000, 50)], ETH_WETH, self.REF,
                          stable_rate=lambda: self.fail("no reference"), block=BLOCK)
        self.assertEqual(p, dict(reason="no swap of the front transaction leads from the base token to WETH or USDT; "
                                        "no reference price for it"))
        self.assertNotIn("or USDT", sw.price_gain(self.MONEY, 10, [], ETH_WETH)["reason"])

    def test_gain_eth_prices_only_confirmed_unconverted_gains(self):
        c = candidate(money=dict(self.MONEY), gain="10")
        self.assertEqual(sw.gain_eth(None, None, dict(c, transfer_matches_swaps=False), None, "eth", BLOCK, {}),
                         dict(reason="base-token gain not confirmed by the Transfer logs (swap_decoding not met)"))
        self.assertIsNone(sw.gain_eth(None, None, dict(c, gain="0"), None, "eth", BLOCK, {}))      # no gain: not_met anyway
        self.assertIsNone(sw.gain_eth(None, None, candidate(), None, "eth", BLOCK, {}))            # gas already converted
        self.assertIsNone(sw.gain_eth(None, None, candidate(money=None), None, "eth", BLOCK, {}))


class FakeChain:
    """JSON-RPC answers for one synthetic block: receipts, pool tokens, token metadata, block time."""

    def __init__(self, receipts, tokens, balances=None, reference=None):
        self.receipts, self.tokens, self.calls, self.reference = receipts, tokens, [], reference
        self.balances = balances or {}  # (address, block) -> wei

    def __call__(self, request):
        self.calls.append(request["method"])
        method, params = request["method"], request["params"]
        if method == "eth_getBlockReceipts":
            result = self.receipts
        elif method == "eth_getBalance":
            result = hex(self.balances.get((params[0], int(params[1], 16)), 0))
        elif method == "eth_getBlockByNumber":
            result = dict(timestamp=hex(1_800_000_000))
        elif method == "eth_call":
            to, data = params[0]["to"], params[0]["data"]
            if data in ("0x0dfe1681", "0xd21220a7"):
                result = "0x" + self.tokens[to][data == "0xd21220a7"][2:].rjust(64, "0")
            elif data.startswith("0x1698ee82"):  # Uniswap V3 factory getPool: the reference pool
                result = "0x" + self.reference[2:].rjust(64, "0")
            elif data == "0x3850c7bd":  # slot0 of the reference pool: sqrtPriceX96 = 2^82 (token1 per token0 = 2^-28)
                result = "0x" + word(2**82) + word(0) * 6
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
        # tokens are WETH (token0) / TKN (token1); the attacker's Transfers match the swap gain, and the bot unwraps
        # 3 of the 5 WETH gained in the back transaction; balances show that ETH left the group (EOA paid gas only)
        rec[0]["logs"] += [transfer(1, WETH, A_BOT, POOL, 100), transfer(2, TKN, POOL, A_BOT, 50)]
        rec[2]["logs"] += [transfer(21, TKN, A_BOT, POOL, 50), transfer(22, WETH, POOL, A_BOT, 105),
                           wrap_log(23, WETH, "withdrawal", A_BOT, 3)]
        balances = {(A_EOA, BLOCK - 1): 10_000_000, (A_EOA, BLOCK): 8_000_000}
        fake = FakeChain(rec, {POOL: (WETH, TKN)}, balances)
        with tempfile.TemporaryDirectory() as tmp:
            src = sw.ChainSource(Path(tmp), "base", transport=fake)
            swaps, stats, found, loose, backruns, candidates = sw.run_blocks(src, "base", [BLOCK], BLOCK, progress=None)
            self.assertEqual(stats["blocks"], 1)
            self.assertEqual(len(found), 1)
            t = found[0]
            self.assertEqual((t["front"]["token_in"], t["money"]["gain_raw"], t["money"]["profitable"]), (WETH, "5", False))
            self.assertEqual(t["money"]["gas_wei"], "2000000")
            self.assertTrue(t["transfer_matches_swaps"])
            self.assertEqual(t["wraps"], dict(deposit_wei="0", withdrawal_wei="3", unwrapped_wei="3", weth_change_wei="2"))
            self.assertEqual(t["eth_balance"], dict(group_transactions=2, balance_change_wei="-2000000",
                                                    fees_wei="2000000", kept_wei="0"))
            self.assertEqual((t["money"]["payout_wei"], t["money"]["payout_in_base"]), ("3", "3"))
            self.assertEqual(t["money"]["net_after_payout_raw"], str(5 - 2_000_000 - 3))
            self.assertFalse(t["money"]["profitable_after_payout"])
            self.assertEqual((t["front"]["gas_price_wei"], t["victims"][0]["gas_price_wei"]), ("10", "10"))
            self.assertEqual(t["money"]["other_token_meta"], dict(symbol="TKN", decimals=18))
            self.assertEqual(backruns, [])
            self.assertEqual(t["segments"], dict(front=0, victims=[0], back=0))  # equal fees: one segment
            self.assertTrue(t["front_victim_same_segment"])
            self.assertEqual(stats["segments_1"], 1)
            summary = sw.summarize("base", [BLOCK], swaps, stats, found, loose, backruns, [0, 1])
            self.assertEqual((summary["sandwiches"], summary["profit_priced"], summary["opportunities"]), (1, 1, 1))
            self.assertEqual(summary["profitable_after_gas"]["k"], 0)
            self.assertEqual((summary["unwrapped"], summary["payout_measured"], summary["payout_positive"]), (1, 1, 1))
            self.assertEqual(summary["profitable_after_payout"]["n"], 1)
            self.assertEqual(summary["sandwich_front_victim_same_segment"], 1)
            self.assertEqual(summary["segments_per_block"]["median"], 1)
            # v3: the strict triple is also the loose one, judged once
            self.assertEqual(len(candidates), 1)
            c = candidates[0]
            self.assertEqual((c["found_by"], c["band"], c["payout_check"]), (["loose", "strict"], "strict", "measured"))
            self.assertEqual({k: g["status"] for k, g in c["gates"].items()},
                             dict(closed_round_trip="met", victim_same_direction="met", attacker_identity="met",
                                  victim_distinct="met", swap_decoding="met", same_token_gain="met",
                                  profit_after_gas="not_met", ordering_feasible="pending"))
            self.assertEqual(c["status"], "hold")  # Base, victim in the front's segment: ordering cannot be told
            self.assertEqual(c["money"], t["money"])
            n = len(fake.calls)
            again = sw.ChainSource(Path(tmp), "base", offline=True)
            replay = sw.run_blocks(again, "base", [BLOCK], BLOCK, progress=None)
            self.assertEqual((replay[2], replay[5]), (found, candidates))
            self.assertEqual(again.requests, 0)
            self.assertEqual(len(fake.calls), n)
            # Ethereum answers are cached under another endpoint label: no cross-chain cache hit
            with self.assertRaises(RuntimeError):
                sw.ChainSource(Path(tmp), "eth", offline=True).call("eth_getBlockReceipts", [hex(BLOCK)])

    def test_token_gain_eth_by_reference_pool_online_then_offline(self):
        """Ethereum USDT/TKN pool (no WETH): the USDT gain is priced by the reference pool (factory-checked once, slot0
        at the previous block) and gas is subtracted in wei; an offline rerun repeats it without requests."""
        rec = sandwich_block()
        rec[0]["logs"] += [transfer(1, USDT_ETH, A_BOT, POOL, 100), transfer(2, TKN, POOL, A_BOT, 50)]
        rec[2]["logs"] += [transfer(21, TKN, A_BOT, POOL, 50), transfer(22, USDT_ETH, POOL, A_BOT, 105)]
        balances = {(A_EOA, BLOCK - 1): 10_000_000, (A_EOA, BLOCK): 8_000_000}
        fake = FakeChain(rec, {POOL: (USDT_ETH, TKN)}, balances, reference=sw.REFERENCES["eth"]["pool"])
        with tempfile.TemporaryDirectory() as tmp:
            src = sw.ChainSource(Path(tmp), "eth", transport=fake)
            candidates = sw.run_blocks(src, "eth", [BLOCK], BLOCK, progress=None)[5]
            c = candidates[0]
            self.assertIsNone(c["money"]["net_raw"])                       # no ETH leg: gas not converted in USDT
            p = c["gain_eth"]
            self.assertEqual((p["wei_per_raw"], p["gain_wei"], p["gas_wei"]), (str(2**28), str(5 * 2**28), "2000000"))
            self.assertEqual(p["source"]["reference_block"], BLOCK - 1)
            self.assertEqual((c["payout_check"], p["payout_wei"]), ("measured", "0"))
            self.assertEqual(c["gates"]["profit_after_gas"]["status"], "met")
            self.assertEqual(c["status"], "sandwich_validated")
            # v3 (every v4 rule off) left it pending and held
            self.assertEqual(sw.profit_gate(c, V3_ON)["status"], "pending")
            self.assertEqual(sw.decide_as(c, V3_ON), "hold")
            # the reference pool's identity is read once, slot0 once
            calls = len(fake.calls)
            again = sw.ChainSource(Path(tmp), "eth", offline=True)
            replay = sw.run_blocks(again, "eth", [BLOCK], BLOCK, progress=None)[5]
            self.assertEqual(replay, candidates)
            self.assertEqual((again.requests, len(fake.calls)), (0, calls))
            # rule off: no gain_eth field and no reference request
            fresh = FakeChain(rec, {POOL: (USDT_ETH, TKN)}, balances, reference=sw.REFERENCES["eth"]["pool"])
            v3 = sw.run_blocks(sw.ChainSource(Path(tmp) / "v3", "eth", transport=fresh), "eth", [BLOCK], BLOCK,
                               progress=None, rules=V3_ON)[5]
            self.assertNotIn("gain_eth", v3[0])
            self.assertEqual(v3[0]["status"], "hold")
            self.assertEqual(sum(m == "eth_call" for m in fresh.calls), sum(m == "eth_call" for m in fake.calls) - 2)
        # a factory answer that is not the reference pool: not priced, pending
        with tempfile.TemporaryDirectory() as tmp:
            wrong = FakeChain(rec, {POOL: (USDT_ETH, TKN)}, balances, reference=POOL2)
            c = sw.run_blocks(sw.ChainSource(Path(tmp), "eth", transport=wrong), "eth", [BLOCK], BLOCK, progress=None)[5][0]
            self.assertEqual(c["gain_eth"], dict(reason="reference pool for USDT failed its identity check"))
            self.assertEqual((c["gates"]["profit_after_gas"]["status"], c["status"]), ("pending", sw.PROFIT_UNKNOWN))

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

    def test_request_counts_survive_offline_reruns(self):
        fake = FakeChain(sandwich_block(), {POOL: (WETH, TKN)})
        tiny = dict(chain="base", label="t", start=BLOCK, end=BLOCK)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sw.RUNS, tiny=tiny), \
                mock.patch.object(sw.ChainSource, "fetch", lambda self, request: fake(request)):
            root = Path(tmp)
            online = sw.run(root, "tiny", "K", False, 1, progress=None)
            self.assertGreater(online["new_requests"], 0)
            self.assertEqual(len(online["online_requests"]), 1)
            self.assertEqual(online["online_requests"][0]["new_requests"], online["new_requests"])
            offline = sw.run(root, "tiny", None, True, 1, progress=None)
            self.assertEqual((offline["new_requests"], offline["http_requests"]), (0, 0))
            self.assertEqual(offline["online_requests"], online["online_requests"])  # offline adds no record
            self.assertEqual(len((root / "sandwich" / sw.REQUESTS_LOG).read_text().splitlines()), 1)

    def test_moving_tags_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                sw.ChainSource(Path(tmp), "eth", offline=True).call("eth_getBlockReceipts", ["latest"])

    def test_offline_cache_miss_leaves_gates_pending(self):
        fake = FakeChain(sandwich_block(), {POOL: (WETH, TKN)})
        with tempfile.TemporaryDirectory() as tmp:
            sw.ChainSource(Path(tmp), "eth", transport=fake).call("eth_getBlockReceipts", [hex(BLOCK)])
            src = sw.ChainSource(Path(tmp), "eth", offline=True)  # receipts cached, pool tokens not
            _, _, found, _, _, candidates = sw.run_blocks(src, "eth", [BLOCK], BLOCK, progress=None)
        self.assertIsNone(found[0]["money"])
        c = candidates[0]
        self.assertEqual([m["method"] for m in c["offline_cache_misses"]], ["eth_call", "eth_call"])
        self.assertEqual((c["gates"]["swap_decoding"]["status"], c["gates"]["profit_after_gas"]["status"]),
                         ("pending", "pending"))
        self.assertIn("offline cache miss", c["gates"]["profit_after_gas"]["detail"])
        # every shape gate met (Ethereum, contiguous): profit unknown; v3 held it
        self.assertEqual((c["status"], sw.decide_as(c, V3_ON)), (sw.PROFIT_UNKNOWN, "hold"))

    def test_v3_rules_off_repeat_v2_counts(self):
        """One block, three markets: a strict sandwich, a strict round trip without gain, a loose round trip."""
        pool3 = "0x" + "33" * 20
        rec = [swap(0, A_EOA, A_BOT, 100, -50), swap(1, V_EOA, V_APP, 200, -90), swap(2, A_EOA, A_BOT, -105, 50),
               swap(3, A_EOA, A_BOT, 100, -50, pool=POOL2), swap(4, V_EOA, V_APP, 20, -9, pool=POOL2),
               swap(5, A_EOA, A_BOT, -100, 50, pool=POOL2),
               swap(6, A_EOA, A_BOT, 100, -50, pool=pool3), swap(7, V_EOA, V_APP, 20, -9, pool=pool3),
               swap(8, A_EOA, A_BOT, -104, 49, pool=pool3)]
        fake = FakeChain(rec, {POOL: (WETH, TKN), POOL2: (WETH, TKN), pool3: (WETH, TKN)})
        with tempfile.TemporaryDirectory() as tmp:
            src = sw.ChainSource(Path(tmp), "eth", transport=fake)
            swaps, stats, found, loose, backruns, candidates = sw.run_blocks(src, "eth", [BLOCK], BLOCK, progress=None)
            v2 = sw.summarize("eth", [BLOCK], swaps, stats, found, loose, backruns, [0])
            self.assertEqual((v2["sandwiches"], v2["closed_round_trips_without_gain"], v2["loose_round_trips"]), (1, 1, 3))
            off = sw.verifier_summary(candidates, frozenset())["without_v3_rules"]
            self.assertEqual(off["statuses"], dict(sandwich_validated=1, sandwich_unprofitable=1, hold=0,
                                                   not_sandwich=1))
            self.assertEqual(off["loose_round_trips"], v2["loose_round_trips"])
            # the same with the rules off from the start
            again = sw.run_blocks(sw.ChainSource(Path(tmp), "eth", offline=True), "eth", [BLOCK], BLOCK,
                                  progress=None, rules=frozenset())[5]
            self.assertEqual(Counter(c["status"] for c in again),
                             Counter(sandwich_validated=1, sandwich_unprofitable=1, not_sandwich=1))
            # v3: no Transfer logs in these receipts. The gainful one's decoding is unconfirmed (delta 0 != gain 5):
            # held; the one without gain agrees (0 == 0): unprofitable; the loose one is not closed
            v3 = sw.run_blocks(sw.ChainSource(Path(tmp), "eth", offline=True), "eth", [BLOCK], BLOCK,
                               progress=None, rules=V3_ON)[5]
            self.assertEqual(sorted(c["status"] for c in v3), ["hold", "not_sandwich", "sandwich_unprofitable"])
            # v4: the loose one (49 of the 50 bought sold back, 2% off) closes; its decoding is unconfirmed too. Both
            # unconfirmed ones have every shape gate met: profit unknown (v3 held them)
            self.assertEqual(sorted(c["status"] for c in candidates),
                             ["sandwich_profit_unknown", "sandwich_profit_unknown", "sandwich_unprofitable"])
            self.assertEqual([sw.decide_as(c, V3_ON) for c in candidates], [c["status"] for c in v3])
            self.assertEqual([sw.decide_as(c, frozenset()) for c in candidates], [c["status"] for c in again])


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
    """mockup-data/sandwich.json: the sandwich-v4 runs made by the current sandwich.py, masked, equal to a fresh export;
    the human review only as counts."""

    def setUp(self):
        self.data = json.loads(SCREEN.read_text(encoding="utf-8"))

    def test_made_by_current_code(self):
        code = hashlib.sha256((ROOT / "data-pipeline" / "sandwich.py").read_bytes()).hexdigest()
        self.assertEqual({i["code_sha256"] for i in self.data["meta"]["inputs"].values()}, {code},
                         "sandwich.py changed: rerun it (--offline) and export_sandwich.py")
        self.assertEqual(self.data["meta"]["version"], sw.VERSION)
        self.assertEqual({i["file"].rsplit("/", 1)[0] for i in self.data["meta"]["inputs"].values()},
                         {"radius-data/sandwich/v4"})
        self.assertEqual(self.data["meta"]["closure_tolerance"],
                         dict(reference=str(sw.CLOSURE_TOLERANCE), decision=str(sw.LOOSE_TOLERANCE)))

    def test_statuses_exported_per_candidate(self):
        """Ethereum: every candidate is a case with its status; Base: every candidate a hit (status, no hashes)."""
        for name, run in self.data["runs"].items():
            v = run["verifier"]
            self.assertEqual(list(v["statuses"]), list(sw.status_names(sw.ALL_RULES)), name)
            self.assertEqual(sum(v["statuses"].values()), v["candidates"], name)
            rows = run["cases"] if run["chain"] == "eth" else run["hits"]
            self.assertEqual(Counter(r["status"] for r in rows), Counter({k: n for k, n in v["statuses"].items() if n}),
                             name)
        eth = self.data["runs"]["eth_1h"]
        self.assertEqual(eth["verifier"]["statuses"], dict(sandwich_validated=24, sandwich_unprofitable=8,
                                                          sandwich_profit_unknown=26, hold=0, not_sandwich=0))
        priced = [c for c in eth["cases"] if c["gain_eth"]]
        self.assertTrue(priced)
        for c in priced:
            self.assertIsNone(c["net"])
            self.assertTrue(c["gain_eth"]["net"] and "slot0" in c["gain_eth"]["basis"])

    def test_review_block_is_counts_only(self):
        rv = self.data["review"]
        if rv is None:
            self.skipTest("exported without --reviews")
        self.assertEqual(rv["candidates"] + rv["backruns"], rv["items"])
        self.assertEqual(sum(sum(row.values()) for row in rv["crosstab"].values()), rv["items"])
        self.assertEqual(rv["unclear"], sum(row["unclear"] for row in rv["crosstab"].values()))
        self.assertLessEqual(rv["agree"], rv["labeled"])
        self.assertTrue(set(rv["crosstab"]) <= set(sw.status_names(sw.ALL_RULES)))
        text = json.dumps(rv, ensure_ascii=False)
        self.assertNotRegex(text, r'0x[0-9a-fA-F]|labeler|tx_hash|"note"')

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
        c = lambda net, ok=True, sym="WETH": dict(net_after_payout=net, profitable_after_payout=ok, transfer_matches=ok,
                                                  base_symbol=sym)
        self.assertEqual(ex.pick_case([c("1"), c("3"), c("9", sym="USDT"), c("5", ok=False)])["net_after_payout"], "3")
        # payout not measured (None) is never the flow case
        self.assertEqual(ex.pick_case([c("1"), c("7", ok=None)])["net_after_payout"], "1")
        self.assertEqual(ex.pick_case([c("5", ok=False)])["net_after_payout"], "5")
        self.assertIsNone(ex.pick_case([]))
        self.assertEqual(ex.market_label("0x" + "00" * 18 + "8a90:0x" + "cd" * 32), "0xcdcd…cdcd")
        self.assertEqual(ex.gwei("148435502"), "0.148")

    def test_case_flow_shows_the_unwrap(self):
        """The flow case (Ethereum block 26,001,213) unwrapped 88.8% of its gain and that ETH left the attacker."""
        case = self.data["runs"]["eth_1h"]["case"]
        self.assertEqual((case["block"], case["unwrapped_share"]), (26001213, "0.888"))
        self.assertEqual(case["payout_eth"], case["unwrapped_eth"])
        self.assertLess(Fraction(case["net_after_payout"]), Fraction(case["net"]) / 5)

    def test_equal_to_fresh_export(self):
        """Content only: an --offline rerun rewrites generated_at (so file hashes), which is not a content change."""
        root = find_root()
        if root is None:
            self.skipTest("radius-data/sandwich not available")
        fresh = load_exporter().export(root)
        for d in (fresh, self.data):
            d.pop("review")     # from the review server's state (outside the repo): ReviewCounts checks the counting
            d["meta"].pop("exported_at")
            for i in d["meta"]["inputs"].values():
                i.pop("sha256")
                i.pop("generated_at")
        self.assertEqual(fresh, self.data)


    def test_eth_profit(self):
        ex = load_exporter()
        self.assertIsNone(ex.eth_profit(dict(gain_eth=None)))
        self.assertIsNone(ex.eth_profit(dict(gain_eth=dict(reason="no reference pool"))))
        self.assertEqual(ex.eth_profit(dict(gain_eth=dict(net_wei="-28155682764033.39", basis="USDT by pool"))),
                         dict(net="-0.0000281557", net_after_payout=None, basis="USDT by pool"))


class ReviewCounts(unittest.TestCase):
    """export_sandwich.review_counts on a tiny fixture: the later record of an id wins, only sandwich ids (SW...) count,
    and the result has counts only (no names, hashes or notes)."""

    def test_counts(self):
        ex = load_exporter()
        legs = lambda front: [dict(role="front")] * front + [dict(role="victim"), dict(role="back")]
        item = lambda i, status, front=1: dict(id=i, chain="eth", legs=legs(front), suggestion=dict(status=status))
        items = [item("SW001", "sandwich_validated"), item("SW002", "sandwich_profit_unknown"),
                 item("SW003", "not_sandwich", front=0), item("SW004", "hold"), item("SW005", "sandwich_unprofitable")]
        tx = "0x" + "ab" * 32
        rec = lambda i, label, at, note="": json.dumps(dict(id=i, tx_hash=tx, label=label, labeler="검토자A", note=note,
                                                            reviewed_at=at, set="sandwich"), ensure_ascii=False)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "review_sandwich.json").write_text(json.dumps(dict(verifier="sandwich-v4", items=items)))
            (d / "reviews").mkdir()
            (d / "reviews" / "2026-12-01.jsonl").write_text("\n".join([
                rec("SW001", "not_sandwich", "2026-12-01T00:00:00Z"),
                rec("SW002", "unclear", "2026-12-01T00:01:00Z", note="비밀 메모"),
                json.dumps(dict(id="RV001", tx_hash=tx, label="arbitrage", labeler="B", reviewed_at="2026-12-01T00:02:00Z")),
                rec("SW005", "sandwich", "2026-12-01T00:03:00Z")]) + "\n")
            (d / "reviews" / "2026-12-02.jsonl").write_text("\n".join([
                rec("SW001", "sandwich", "2026-12-02T00:00:00Z"),       # overrides the earlier not_sandwich
                rec("SW003", "not_sandwich", "2026-12-02T00:01:00Z"),
                rec("SW099", "sandwich", "2026-12-02T09:00:00Z")]) + "\n\n")   # not a screen item
            out = ex.review_counts(d / "reviews", d / "review_sandwich.json")
        row = lambda sandwich=0, not_sandwich=0, unclear=0, unlabeled=0: dict(
            sandwich=sandwich, not_sandwich=not_sandwich, unclear=unclear, unlabeled=unlabeled)
        self.assertEqual(out, dict(
            items=5, candidates=4, backruns=1, chains=dict(eth=5), labeled=4,
            crosstab=dict(sandwich_validated=row(sandwich=1), sandwich_unprofitable=row(sandwich=1),
                          sandwich_profit_unknown=row(unclear=1), hold=row(unlabeled=1), not_sandwich=row(not_sandwich=1)),
            unclear=1, agree=3, with_note=1, not_in_items=1, suggestions_version="sandwich-v4",
            reviewed_until="2026-12-02T00:01:00Z"))
        self.assertEqual(list(out["crosstab"]), list(ex.STATUS_ORDER))
        text = json.dumps(out, ensure_ascii=False)
        for secret in ("검토자", "0x", "비밀", "labeler", "tx_hash"):
            self.assertNotIn(secret, text)


class V3Results(unittest.TestCase):
    """The four --offline v3 runs (radius-data/sandwich/v3) against the sandwich-v2 files next to them."""

    def setUp(self):
        root = find_root()
        if root is None or not (root / "sandwich" / "v3" / "eth_1h.json").exists():
            self.skipTest("radius-data/sandwich/v3 not available")
        self.runs = {n: (json.loads((root / "sandwich" / f"{n}.json").read_text()),
                         json.loads((root / "sandwich" / "v3" / f"{n}.json").read_text())) for n in sw.RUNS}

    def test_rules_off_repeat_v2_counts(self):
        for name, (v2, v3) in self.runs.items():
            s, got = v2["summary"], Counter(sw.decide(c["gates"], frozenset()) for c in v3["candidates"])
            self.assertEqual((got["sandwich_validated"], got["sandwich_unprofitable"], got["hold"]),
                             (s["sandwiches"], s["closed_round_trips_without_gain"], 0), name)
            self.assertEqual(sum("loose" in c["found_by"] for c in v3["candidates"]), s["loose_round_trips"], name)
            self.assertEqual(v3["summary"]["verifier"]["without_v3_rules"]["statuses"],
                             {k: got.get(k, 0) for k in sw.status_names(frozenset())}, name)
        self.assertEqual({n: v2["summary"]["sandwiches"] for n, (v2, _) in self.runs.items()},
                         dict(answer_set=0, base_1h=1, eth_1h=43, random300_validated=1))

    def test_keeps_v2_fields(self):
        for name, (v2, v3) in self.runs.items():
            summary = dict(v3["summary"])
            summary.pop("verifier")
            self.assertEqual(summary, v2["summary"], name)
            for k in ("sandwiches", "loose", "backruns", "validated_check"):
                self.assertEqual(v3.get(k), v2.get(k), (name, k))

    def test_stored_status_follows_gates(self):
        for name, (_, v3) in self.runs.items():
            rules = frozenset(v3["rules"])
            self.assertEqual(v3["version"], sw.version(rules))
            for c in v3["candidates"]:
                self.assertEqual(c["status"], sw.decide(c["gates"], rules), (name, c["block"]))
                self.assertEqual(list(c["gates"]), list(sw.GATE_ORDER))


class V4Results(unittest.TestCase):
    """The four --offline v4 runs (radius-data/sandwich/v4) against the v3 runs: same candidates and v2 fields, the
    v3 statuses and gates again with the v4 rules off, closed_round_trip never pending. The v3 runs read an older cache:
    the money gates of the candidates whose requests were missing then (filled online for v4) may differ."""

    def setUp(self):
        root = find_root()
        if root is None or not (root / "sandwich" / "v4" / "eth_1h.json").exists():
            self.skipTest("radius-data/sandwich/v4 not available")
        self.runs = {n: (json.loads((root / "sandwich" / "v3" / f"{n}.json").read_text()),
                         json.loads((root / "sandwich" / "v4" / f"{n}.json").read_text())) for n in sw.RUNS}

    def test_v4_rules_off_repeat_v3(self):
        v3_rules = sw.ALL_V3_RULES
        for name, (v3, v4) in self.runs.items():
            self.assertEqual((v4["version"], v4["rules"]), ("sandwich-v4", sorted(sw.ALL_RULES)), name)
            self.assertEqual(len(v4["candidates"]), len(v3["candidates"]), name)
            self.assertEqual(sum(bool(c["offline_cache_misses"]) for c in v4["candidates"]), 0, name)  # all filled
            for a, b in zip(v3["candidates"], v4["candidates"]):
                self.assertEqual((a["block"], a["front"]["tx"], a["back"]["tx"]), (b["block"], b["front"]["tx"], b["back"]["tx"]))
                self.assertEqual(sw.decide_as(b, v3_rules), a["status"], (name, b["block"]))
                again = dict(b["gates"], closed_round_trip=sw.closure_gate(b, v3_rules),
                             profit_after_gas=sw.profit_gate(b, v3_rules))
                keys = [k for k in sw.GATE_ORDER
                        if not a["offline_cache_misses"] or k not in ("swap_decoding", "profit_after_gas")]
                self.assertEqual({k: again[k] for k in keys}, {k: a["gates"][k] for k in keys}, (name, b["block"]))
            self.assertEqual(v4["summary"]["verifier"]["without_v3_rules"], v3["summary"]["verifier"]["without_v3_rules"])

    def test_profit_unknown_only_with_every_shape_gate_met(self):
        """sandwich_profit_unknown: every shape gate met, not validated or unprofitable. hold: a shape gate pending."""
        n = Counter()
        for name, (_, v4) in self.runs.items():
            for c in v4["candidates"]:
                shape = {c["gates"][k]["status"] for k in sw.SHAPE_GATES}
                if c["status"] == sw.PROFIT_UNKNOWN:
                    self.assertEqual(shape, {"met"}, (name, c["block"]))
                    self.assertTrue({k for k in sw.GATE_ORDER if c["gates"][k]["status"] != "met"}
                                    <= {"swap_decoding", "same_token_gain", "profit_after_gas"})
                if c["status"] == "hold":
                    self.assertIn("pending", shape, (name, c["block"]))
                n[name, c["status"]] += 1
        self.assertEqual(n["eth_1h", sw.PROFIT_UNKNOWN], 26)
        self.assertEqual(n["eth_1h", "hold"], 0)

    def test_gain_priced_in_eth_records_its_basis(self):
        """token_gain_eth: every priced gain has its rate, basis and source; the gate reads it in wei."""
        priced = 0
        for name, (_, v4) in self.runs.items():
            for c in v4["candidates"]:
                p = c.get("gain_eth")
                if p and "net_wei" in p:
                    priced += 1
                    self.assertTrue(c["transfer_matches_swaps"], (name, c["block"]))
                    self.assertIsNone(c["money"]["net_raw"])
                    self.assertTrue(p["basis"] and p["source"]["to"], (name, c["block"]))
                    self.assertIn("(wei)", c["gates"]["profit_after_gas"]["detail"])
                    # decimal strings of 40 significant digits
                    self.assertLess(abs(Fraction(p["net_wei"]) - Fraction(p["gain_wei"]) + int(p["gas_wei"])), 1)
        self.assertGreater(priced, 0)

    def test_keeps_v2_fields_and_follows_gates(self):
        for name, (v3, v4) in self.runs.items():
            a, b = dict(v3["summary"]), dict(v4["summary"])
            a.pop("verifier"), b.pop("verifier")
            self.assertEqual(b, a, name)
            for k in ("sandwiches", "loose", "backruns", "validated_check"):
                self.assertEqual(v4.get(k), v3.get(k), (name, k))
            for c in v4["candidates"]:
                self.assertEqual(c["status"], sw.decide(c["gates"], frozenset(v4["rules"])), (name, c["block"]))
                within = abs(Fraction(c["closure"]) - 1) <= sw.LOOSE_TOLERANCE
                self.assertEqual(c["gates"]["closed_round_trip"]["status"], "met" if within else "not_met")


if __name__ == "__main__":
    unittest.main()
