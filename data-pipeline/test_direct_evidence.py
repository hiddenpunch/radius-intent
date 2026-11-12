"""Direct evidence verifier: synthetic receipts only (no real addresses), plus scoring linkage."""
import json
import tempfile
import unittest
from pathlib import Path

import direct_evidence as de
from pipeline import V3, TRANSFER, encoded
from screen_scoring import GATES, apply, score, validated_episodes

EOA, BOT, POOL_A, POOL_B = "0x" + "e0" * 20, "0x" + "c0" * 20, "0x" + "a1" * 20, "0x" + "b2" * 20
TKN, VAULT, AAVE, OTHER = "0x" + "7a" * 20, "0x" + "ba" * 20, "0x" + "aa" * 20, "0x" + "0d" * 20
TX = "0x" + "11" * 32
BLOCK, TO_BLOCK = 1000, 2000
AAVE_LIQUIDATION = "0xe413a321e8681d831f4dbccbca790d2952b56f977908e45be37335533e005286"


def word(value):
    return f"{value % 2**256:064x}"


def addr_topic(address):
    return "0x" + address[2:].rjust(64, "0")


def transfer(i, token, sender, recipient, amount):
    return dict(address=token, topics=[TRANSFER, addr_topic(sender), addr_topic(recipient)],
                data="0x" + word(amount), logIndex=hex(i))


def v3_swap(i, pool, amount0, amount1, caller=BOT):
    return dict(address=pool, topics=[V3, addr_topic(caller), addr_topic(caller)],
                data="0x" + "".join(word(v) for v in (amount0, amount1, 2**96, 10**18, 0)), logIndex=hex(i))


def arbitrage_logs(weth_back=1_100_000, pool_b=POOL_B):
    """BOT pays 1.0M WETH to pool A for 0.5M TKN, sells the TKN on pool B for weth_back WETH."""
    return [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, 500_000),
            v3_swap(2, POOL_A, 1_000_000, -500_000),
            transfer(3, TKN, BOT, pool_b, 500_000), transfer(4, de.WETH, pool_b, BOT, weth_back),
            v3_swap(5, pool_b, -weth_back, 500_000)]


def balancer_flash(fee=0, i=9):
    return dict(address=VAULT, topics=[next(k for k, v in de.FLASH_EVENTS.items() if v.startswith("Balancer")),
                                       addr_topic(BOT), addr_topic(de.WETH)],
                data="0x" + word(1_000_000) + word(fee), logIndex=hex(i))


CL_POOL, NPM, USDC_LIKE = "0x" + "c1" * 20, "0x" + "4e" * 20, "0x" + "5d" * 20
V3_BURN, V3_COLLECT = de.topic("Burn(address,int24,int24,uint128,uint256,uint256)"), \
    de.topic("Collect(address,address,int24,int24,uint128,uint128)")


def share_redemption_logs(weth_back=1_100_000, link_amounts=(500_000, 1_100_000), extra=()):
    """BOT buys 0.5M share token TKN for 1.0M WETH on pool A, burns it, and a V3 position behind the share
    token is reduced and collected to BOT (weth_back WETH). TKN's own event carries the burnt amount and
    the collected amount; the position manager NPM emits its own (unidentified) event."""
    return [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, 500_000),
            v3_swap(2, POOL_A, 1_000_000, -500_000),
            transfer(3, TKN, BOT, de.ZERO, 500_000),
            dict(address=CL_POOL, topics=[V3_BURN, addr_topic(NPM), "0x" + word(-10), "0x" + word(10)],
                 data="0x" + word(77) + word(weth_back) + word(0), logIndex=hex(4)),
            dict(address=NPM, topics=["0x" + "26" * 32], data="0x" + word(1), logIndex=hex(5)),
            transfer(6, de.WETH, CL_POOL, BOT, weth_back),
            dict(address=CL_POOL, topics=[V3_COLLECT, addr_topic(NPM), "0x" + word(-10), "0x" + word(10)],
                 data="0x" + word(int(BOT, 16)) + word(weth_back) + word(0), logIndex=hex(7)),
            dict(address=TKN, topics=["0x" + "d9" * 32, addr_topic(BOT)],
                 data="0x" + "".join(word(v) for v in link_amounts), logIndex=hex(8)), *extra]


def lp_chain(logs, **kw):
    chain = Chain(logs, **kw)
    chain.put("eth_call", [dict(to=CL_POOL, data=de.TOKEN0), hex(TO_BLOCK)], "0x" + word(int(de.WETH, 16)))
    chain.put("eth_call", [dict(to=CL_POOL, data=de.TOKEN1), hex(TO_BLOCK)], "0x" + word(int(USDC_LIKE, 16)))
    return chain


class Chain:
    """Synthetic JSON-RPC answers keyed by (method, params)."""

    def __init__(self, logs, status=1, eoa_after=10**18 - 100, fee_error=False):
        self.answers = {}
        receipt = dict(transactionHash=TX, blockNumber=hex(BLOCK), transactionIndex="0x3", status=hex(status),
                       gasUsed=hex(100), effectiveGasPrice="0x1", l1Fee="0x0", logs=logs,
                       **{"from": EOA, "to": BOT})
        self.put("eth_getTransactionReceipt", [TX], receipt)
        for pool in (POOL_A, POOL_B):
            self.put("eth_call", [dict(to=pool, data=de.TOKEN0), hex(TO_BLOCK)], "0x" + word(int(de.WETH, 16)))
            self.put("eth_call", [dict(to=pool, data=de.TOKEN1), hex(TO_BLOCK)], "0x" + word(int(TKN, 16)))
            self.put("eth_getLogs", [dict(address=pool, fromBlock=hex(BLOCK), toBlock=hex(BLOCK))], [])
            if fee_error:
                self.answers[self.key("eth_call", [dict(to=pool, data=de.FEE), hex(BLOCK - 1)])] = \
                    encoded(dict(jsonrpc="2.0", id=1, error=dict(code=-32000, message="execution reverted"))).encode()
            else:
                self.put("eth_call", [dict(to=pool, data=de.FEE), hex(BLOCK - 1)], "0x" + word(3000))
        # Pool A: 0.25 TKN per WETH, pool B: 0.2025 TKN per WETH -> buy TKN on A, sell on B.
        self.put("eth_call", [dict(to=POOL_A, data=de.SLOT0), hex(BLOCK - 1)], "0x" + word(2**96 // 2) + word(0) * 6)
        self.put("eth_call", [dict(to=POOL_B, data=de.SLOT0), hex(BLOCK - 1)],
                 "0x" + word(2**96 * 9 // 20) + word(0) * 6)
        for account, before, after in ((EOA, 10**18, eoa_after), (BOT, 0, 0)):
            self.put("eth_getBalance", [account, hex(BLOCK - 1)], hex(before))
            self.put("eth_getBalance", [account, hex(BLOCK)], hex(after))

    @staticmethod
    def key(method, params):
        return encoded([method, params])

    def put(self, method, params, result):
        self.answers[self.key(method, params)] = encoded(dict(jsonrpc="2.0", id=1, result=result)).encode()

    def __call__(self, request):
        return self.answers[self.key(request["method"], request["params"])]


def assess(chain, cache=None):
    cache = cache or tempfile.mkdtemp()
    src = de.Source(cache, transport=chain)
    return de.Verifier(src, TO_BLOCK).assess(TX), cache


class CycleTests(unittest.TestCase):
    def swaps(self, logs):
        swaps = []
        for log in de.classify_logs(logs)["swap_logs"]:
            swaps.append(de.decode_any_swap(log, (de.WETH, TKN)))
        return swaps

    def test_two_pool_cycle_found_regardless_of_event_order(self):
        swaps = self.swaps(arbitrage_logs())
        for ordered in (swaps, swaps[::-1]):
            cycles = de.find_cycles(ordered)
            weth = [c for c in cycles if c["start_token"] == de.WETH]
            self.assertEqual(len(weth), 1)
            self.assertEqual(weth[0]["markets"], sorted([POOL_A, POOL_B]))
            self.assertEqual([l["log_index"] for l in weth[0]["legs"]], [2, 5])

    def test_one_direction_route_is_not_a_cycle(self):
        swaps = self.swaps(arbitrage_logs())[:1]
        self.assertEqual(de.find_cycles(swaps), [])

    def test_same_pool_roundtrip_has_one_market(self):
        swaps = self.swaps(arbitrage_logs(pool_b=POOL_A))
        self.assertEqual({len(c["markets"]) for c in de.find_cycles(swaps)}, {1})

    def test_v4_amounts_are_caller_perspective(self):
        pool_id = "0x" + "44" * 32
        log = dict(kind="uniswap_v4", log_index=7, emitter=OTHER, topics=[de.V4_SWAP, pool_id, addr_topic(BOT)],
                   data="0x" + "".join(word(v) for v in (25, -100, 2**96, 1, 0, 500)))
        swap = de.decode_any_swap(log, (de.WETH, TKN))
        self.assertEqual((swap["token_in"], swap["amount_in"], swap["token_out"], swap["amount_out"]),
                         (TKN, 100, de.WETH, 25))
        self.assertEqual(swap["market"], OTHER + ":" + pool_id)


class GateTests(unittest.TestCase):
    def test_clean_two_pool_arbitrage_meets_all_gates(self):
        record, _ = assess(Chain(arbitrage_logs()))
        self.assertEqual({k: v["status"] for k, v in record["gates"].items()}, {k: "met" for k in de.GATE_ORDER})
        self.assertEqual(record["status"], "arbitrage_validated")
        self.assertEqual(record["net_profit_start_token"], str(100_000 - 100))
        for k, v in record["gates"].items():
            self.assertTrue(v["evidence"], k)
            self.assertEqual(v["evidence"][0]["tx_hash"], TX)

    def test_repaid_flash_loan_is_funding_not_an_alternative(self):
        logs = [transfer(10, de.WETH, VAULT, BOT, 1_000_000)] + arbitrage_logs() + \
               [transfer(11, de.WETH, BOT, VAULT, 1_000_000), balancer_flash()]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["gates"]["alternatives"]["status"], "met")
        self.assertIn("flash loan repaid", record["gates"]["alternatives"]["detail"])
        self.assertEqual(record["gates"]["alternatives"]["evidence"][-1]["log_indices"], [9])
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "met")  # loan repaid, fee 0
        self.assertTrue(record["flash_loan_funding"])
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_flash_fee_not_repaid_stays_an_alternative(self):
        logs = [transfer(10, de.WETH, VAULT, BOT, 1_000_000)] + arbitrage_logs() + \
               [transfer(11, de.WETH, BOT, VAULT, 1_000_000), balancer_flash(fee=10)]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["gates"]["alternatives"]["status"], "alternative_observed")
        self.assertFalse(record["flash_loan_funding"])
        self.assertEqual(record["status"], "hold")

    def test_repaid_flash_with_liquidation_or_lending_keeps_those(self):
        base = [transfer(10, de.WETH, VAULT, BOT, 1_000_000)] + arbitrage_logs() + \
               [transfer(11, de.WETH, BOT, VAULT, 1_000_000), balancer_flash()]
        liquidated, _ = assess(Chain(base + [dict(address=AAVE, topics=[AAVE_LIQUIDATION, addr_topic(de.WETH),
                                                                          addr_topic(TKN), addr_topic(OTHER)],
                                                  data="0x" + word(1) * 4, logIndex=hex(20))]))
        self.assertEqual(liquidated["status"], "liquidation")
        borrow = de.topic("Borrow(address,uint256,uint256,uint256)")
        lending, _ = assess(Chain(base + [dict(address=OTHER, topics=[borrow], data="0x" + word(1) * 4,
                                               logIndex=hex(20))]))
        self.assertEqual(lending["gates"]["alternatives"]["status"], "alternative_observed")
        self.assertEqual(lending["gates"]["alternatives"]["detail"], "lending_or_reward_event")
        self.assertEqual(lending["status"], "hold")
        unknown, _ = assess(Chain(base + [dict(address=OTHER, topics=["0x" + "99" * 32], data="0x", logIndex=hex(20))]))
        self.assertEqual(unknown["gates"]["alternatives"]["status"], "pending")

    def test_v3_flash_repaid_with_paid_fee_is_funding(self):
        flash_pool = "0x" + "f1" * 20
        flash = dict(address=flash_pool, topics=[next(k for k, v in de.FLASH_EVENTS.items() if v == "Uniswap V3 Flash"),
                                                 addr_topic(BOT), addr_topic(BOT)],
                     data="0x" + word(1_000_000) + word(0) + word(500) + word(0), logIndex=hex(9))
        logs = [transfer(10, de.WETH, flash_pool, BOT, 1_000_000)] + arbitrage_logs() + \
               [transfer(11, de.WETH, BOT, flash_pool, 1_000_500), flash]
        chain = Chain(logs)
        chain.put("eth_call", [dict(to=flash_pool, data=de.TOKEN0), hex(TO_BLOCK)], "0x" + word(int(de.WETH, 16)))
        chain.put("eth_call", [dict(to=flash_pool, data=de.TOKEN1), hex(TO_BLOCK)], "0x" + word(int(TKN, 16)))
        record, _ = assess(chain)
        self.assertTrue(record["flash_loan_funding"])
        self.assertEqual(record["net_profit_start_token"], str(100_000 - 500 - 100))
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_unrepaid_flash_loan_leaves_cash_flow_unexplained(self):
        flash = dict(address=VAULT, topics=[next(k for k, v in de.FLASH_EVENTS.items() if v.startswith("Balancer")),
                                            addr_topic(BOT), addr_topic(de.WETH)],
                     data="0x" + word(1_000_000) + word(0), logIndex=hex(9))
        logs = [transfer(10, de.WETH, VAULT, BOT, 1_000_000)] + arbitrage_logs() + [flash]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "pending")
        self.assertNotEqual(record["status"], "arbitrage_validated")

    def test_liquidation_is_counted_separately(self):
        logs = arbitrage_logs() + [dict(address=AAVE, topics=[AAVE_LIQUIDATION, addr_topic(de.WETH),
                                                              addr_topic(TKN), addr_topic(OTHER)],
                                        data="0x" + word(1) * 4, logIndex=hex(20))]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["status"], "liquidation")
        self.assertEqual(record["gates"]["alternatives"]["status"], "alternative_observed")

    def test_compound_style_liquidation_detected(self):
        liquidate = de.topic("LiquidateBorrow(address,address,uint256,address,uint256)")
        logs = arbitrage_logs() + [dict(address=OTHER, topics=[liquidate], data="0x" + word(1) * 5, logIndex=hex(20))]
        self.assertEqual(assess(Chain(logs))[0]["status"], "liquidation")

    def test_unidentified_event_keeps_alternatives_pending(self):
        logs = arbitrage_logs() + [dict(address=OTHER, topics=["0x" + "99" * 32], data="0x", logIndex=hex(20))]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["gates"]["alternatives"]["status"], "pending")
        self.assertEqual(record["status"], "hold")

    def test_unexplained_native_balance_is_pending_not_met(self):
        record, _ = assess(Chain(arbitrage_logs(), eoa_after=10**18 - 100 + 5))
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "pending")
        self.assertEqual(record["gates"]["net_profit"]["status"], "pending")
        self.assertEqual(record["status"], "hold")

    def test_missing_price_source_is_pending(self):
        record, _ = assess(Chain(arbitrage_logs(), fee_error=True))
        self.assertEqual(record["gates"]["price_gap_source"]["status"], "pending")
        self.assertEqual(record["status"], "hold")

    def test_reverted_pre_trade_state_is_pending(self):
        chain = Chain(arbitrage_logs())
        chain.answers[chain.key("eth_call", [dict(to=POOL_B, data=de.SLOT0), hex(BLOCK - 1)])] = \
            encoded(dict(jsonrpc="2.0", id=1, error=dict(code=3, message="execution reverted"))).encode()
        record, _ = assess(chain)
        self.assertEqual(record["gates"]["price_gap_source"]["status"], "pending")
        self.assertIn("pre_trade_state_unreadable", record["gates"]["price_gap_source"]["detail"])
        self.assertEqual(record["status"], "hold")

    def test_gas_larger_than_gain_fails_net_profit(self):
        record, _ = assess(Chain(arbitrage_logs(weth_back=1_000_050)))
        self.assertEqual(record["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(record["status"], "not_arbitrage")

    def test_same_pool_roundtrip_is_not_arbitrage(self):
        record, _ = assess(Chain(arbitrage_logs(pool_b=POOL_A)))
        self.assertEqual(record["gates"]["distinct_markets"]["status"], "not_met")
        self.assertEqual(record["status"], "not_arbitrage")

    def test_reverted_transaction(self):
        record, _ = assess(Chain([], status=0))
        self.assertEqual(record["gates"]["successful_execution"]["status"], "not_met")
        self.assertEqual(record["status"], "not_arbitrage")

    def test_other_subject_transaction_in_block_enters_native_check(self):
        other = "0x" + "22" * 32
        chain = Chain(arbitrage_logs(), eoa_after=10**18 - 100 - 50)
        chain.put("eth_getTransactionReceipt", [other], dict(
            transactionHash=other, blockNumber=hex(BLOCK), transactionIndex="0x4", status="0x1", gasUsed=hex(50),
            effectiveGasPrice="0x1", l1Fee="0x0", logs=[], **{"from": EOA, "to": BOT}))
        verifier = de.Verifier(de.Source(tempfile.mkdtemp(), transport=chain), TO_BLOCK)
        verifier.note(EOA, dict(block=BLOCK, hash=other, value=0))
        record = verifier.assess(TX)
        self.assertEqual(record["native_reconciliation"]["block_transactions"], sorted([TX, other]))
        self.assertEqual(record["status"], "arbitrage_validated")
        # Without the second transaction the same balances do not reconcile.
        self.assertEqual(assess(Chain(arbitrage_logs(), eoa_after=10**18 - 150))[0]["status"], "hold")

    def test_tx_list_notes_the_senders_other_transactions_in_the_block(self):
        other = "0x" + "22" * 32
        chain = Chain(arbitrage_logs(), eoa_after=10**18 - 100 - 50)
        chain.put("eth_getTransactionReceipt", [other], dict(
            transactionHash=other, blockNumber=hex(BLOCK), transactionIndex="0x4", status="0x1", gasUsed=hex(50),
            effectiveGasPrice="0x1", l1Fee="0x0", logs=[], **{"from": EOA, "to": BOT}))
        chain.put("eth_getBlockByNumber", [hex(BLOCK), True], dict(number=hex(BLOCK), transactions=[
            {"hash": TX, "from": EOA}, {"hash": other, "from": EOA}, {"hash": "0x" + "33" * 32, "from": OTHER}]))
        episodes = de.run_tx_list(de.Source(tempfile.mkdtemp(), transport=chain), [TX], TO_BLOCK, progress=None)
        self.assertEqual(episodes[0]["native_reconciliation"]["block_transactions"], sorted([TX, other]))
        self.assertEqual((episodes[0]["status"], episodes[0]["frame"]), ("arbitrage_validated", "tx"))

    def test_executor_linked_by_direct_transfer_joins_subject(self):
        executor = "0x" + "3e" * 20
        logs = [transfer(0, de.WETH, executor, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, executor, 500_000),
                v3_swap(2, POOL_A, 1_000_000, -500_000, caller=executor),
                transfer(3, TKN, executor, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, executor, 1_100_000),
                v3_swap(5, POOL_B, -1_100_000, 500_000, caller=executor),
                transfer(6, de.WETH, executor, BOT, 100_007)]  # profit plus dust the executor held before
        chain = Chain(logs)
        chain.put("eth_getBalance", [executor, hex(BLOCK - 1)], "0x0")
        chain.put("eth_getBalance", [executor, hex(BLOCK)], "0x0")
        record, _ = assess(chain)
        self.assertEqual(record["subject"]["helper_basis"], {executor: "direct_link"})
        self.assertEqual(record["net_token_deltas"], {de.WETH: "100000"})  # dust stays inside the group
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_unlinked_executor_is_not_attributed(self):
        executor = "0x" + "3e" * 20
        logs = [transfer(0, de.WETH, executor, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, executor, 500_000),
                v3_swap(2, POOL_A, 1_000_000, -500_000, caller=executor),
                transfer(3, TKN, executor, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, executor, 1_100_000),
                v3_swap(5, POOL_B, -1_100_000, 500_000, caller=executor)]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["subject"]["helpers"], [])
        self.assertEqual(record["gates"]["same_asset_quantity"]["status"], "pending")
        self.assertEqual(record["status"], "hold")

    def test_failed_gate_on_unexplained_flow_stays_on_hold(self):
        gates = {k: de.gate("met", "") for k in de.GATE_ORDER}
        gates["distinct_markets"] = de.gate("not_met", "")
        gates["complete_cash_flow"] = de.gate("pending", "")
        self.assertEqual(de.decide(gates, False), "hold")
        gates["complete_cash_flow"] = de.gate("met", "")
        self.assertEqual(de.decide(gates, False), "not_arbitrage")
        self.assertEqual(de.decide(gates, True), "liquidation")


class RedemptionTests(unittest.TestCase):
    def test_share_burn_redeemed_through_v3_collect_is_lp_redemption(self):
        record, _ = assess(lp_chain(share_redemption_logs()))
        self.assertEqual(record["cycles"], [])  # swaps alone do not close
        self.assertEqual(record["status"], "lp_redemption")
        lp = record["lp_redemption"]
        self.assertEqual(lp["gain_token"], de.WETH)
        self.assertEqual(lp["net_profit_gain_token"], str(100_000 - 100))
        self.assertEqual([l["kind"] for l in lp["legs"]], ["share_burn_v3_collect"])
        self.assertEqual(lp["legs"][0]["log_indices"], [3, 7, 8])
        self.assertEqual([(p["token_in"], p["token_out"]) for p in lp["path"]], [(de.WETH, TKN), (TKN, de.WETH)])
        self.assertNotEqual(record["gates"]["alternatives"]["status"], "met")  # gates stay arbitrage gates

    def test_unlinked_share_burn_stays_on_hold(self):
        record, _ = assess(lp_chain(share_redemption_logs(link_amounts=(499_999, 1_100_000))))
        self.assertEqual(record["status"], "hold")
        self.assertEqual(record["lp_redemption"]["status"], "not_met")

    def test_loss_or_leftover_or_foreign_event_stays_on_hold(self):
        loss, _ = assess(lp_chain(share_redemption_logs(weth_back=1_000_050, link_amounts=(500_000, 1_000_050))))
        self.assertEqual((loss["status"], loss["lp_redemption"]["status"]), ("hold", "not_met"))
        leftover, _ = assess(lp_chain(share_redemption_logs(extra=[transfer(9, OTHER, POOL_B, BOT, 5)])))
        self.assertEqual(leftover["status"], "hold")
        foreign, _ = assess(lp_chain(share_redemption_logs(extra=[dict(address=OTHER, topics=["0x" + "99" * 32],
                                                                       data="0x", logIndex=hex(9))])))
        self.assertEqual(foreign["status"], "hold")
        self.assertEqual(foreign["lp_redemption"]["detail"], "events outside the redemption legs")

    def test_unexplained_native_balance_stays_on_hold(self):
        record, _ = assess(lp_chain(share_redemption_logs(), eoa_after=10**18 - 100 + 5))
        self.assertEqual(record["status"], "hold")

    def test_v2_burn_leg_closes_the_path(self):
        # TKN is itself a V2 pair (WETH/USDC_LIKE): BOT buys the LP token, returns it to the pair, which burns it.
        logs = [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, 500_000),
                v3_swap(2, POOL_A, 1_000_000, -500_000),
                transfer(3, TKN, BOT, TKN, 500_000), transfer(4, TKN, TKN, de.ZERO, 500_000),
                transfer(5, de.WETH, TKN, BOT, 1_100_000),
                dict(address=TKN, topics=[de.topic("Burn(address,uint256,uint256,address)"), addr_topic(BOT),
                                          addr_topic(BOT)], data="0x" + word(1_100_000) + word(0), logIndex=hex(6))]
        chain = Chain(logs)
        chain.put("eth_call", [dict(to=TKN, data=de.TOKEN0), hex(TO_BLOCK)], "0x" + word(int(de.WETH, 16)))
        chain.put("eth_call", [dict(to=TKN, data=de.TOKEN1), hex(TO_BLOCK)], "0x" + word(int(USDC_LIKE, 16)))
        record, _ = assess(chain)
        self.assertEqual(record["status"], "lp_redemption")
        self.assertEqual(record["lp_redemption"]["legs"][0]["kind"], "v2_burn")

    def test_pure_legs_and_extended_explanation(self):
        logs = share_redemption_logs()
        classified = de.classify_logs(logs)
        tokens = {CL_POOL: (de.WETH, USDC_LIKE)}
        legs = de.redemption_legs(logs, classified, {EOA, BOT}, tokens.__getitem__)
        self.assertEqual(legs[0]["outputs"], {de.WETH: 1_100_000})
        swaps = [de.decode_any_swap(l, (de.WETH, TKN)) for l in classified["swap_logs"]]
        self.assertFalse(de.explain_transfers(classified, swaps, {EOA, BOT}, True)[0])
        self.assertEqual(de.explain_transfers(classified, swaps, {EOA, BOT}, True, legs), (True, []))


class SourceTests(unittest.TestCase):
    def test_offline_replay_reproduces_record_and_detects_tampering(self):
        chain = Chain(arbitrage_logs())
        first, cache = assess(chain)
        offline = de.Source(cache, offline=True)
        replay = de.Verifier(offline, TO_BLOCK).assess(TX)
        self.assertEqual(json.dumps(first, sort_keys=True), json.dumps(replay, sort_keys=True))
        self.assertEqual(offline.requests, 0)
        body = next(p for p in Path(cache, "responses").glob("*.json") if not p.name.endswith(".meta.json"))
        body.write_bytes(body.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            de.Verifier(de.Source(cache, offline=True), TO_BLOCK).assess(TX)

    def test_offline_cache_miss_and_moving_tags_refused(self):
        src = de.Source(tempfile.mkdtemp(), offline=True)
        with self.assertRaises(RuntimeError):
            src.call("eth_getTransactionReceipt", [TX])
        with self.assertRaises(ValueError):
            src.call("eth_getBalance", [EOA, "latest"])

    def test_key_never_written(self):
        cache = tempfile.mkdtemp()
        src = de.Source(cache, key="SECRETKEY123", transport=Chain(arbitrage_logs()))
        de.Verifier(src, TO_BLOCK).assess(TX)
        for path in Path(cache).rglob("*"):
            if path.is_file():
                self.assertNotIn(b"SECRETKEY123", path.read_bytes())


def screen_result(address=EOA):
    return dict(address=address, flags=dict(high_frequency=True, days_at_least_100=2, one_contract_repeat=True,
                                            top_peer=BOT),
                rules=dict(allday=dict(hit=True), roundtrip=dict(hit=False)),
                inspection=dict(trade_check=dict(status='met')))


class ScoringLinkTests(unittest.TestCase):
    def direct(self, *statuses):
        episodes = []
        for i, status in enumerate(statuses):
            gates = {k: dict(status="met", evidence=[dict(tx_hash=f"0x{i:064x}")]) for k in GATES}
            if status != "arbitrage_validated":
                gates["alternatives"]["status"] = "alternative_observed"
            episodes.append(dict(tx_hash=f"0x{i:064x}", eoa=EOA, status=status, gates=gates))
        return dict(verifier=de.VERSION, episodes=episodes)

    def test_without_input_behaviour_is_unchanged(self):
        r = screen_result()
        self.assertEqual(validated_episodes(None, EOA), [])
        self.assertEqual(score(r)["level"], "automation_suspect")
        apply(r)
        self.assertNotIn("direct_evidence", r)

    def test_review_alone_still_never_promotes(self):
        review = dict(address=EOA, reviewer="r", rationale="x",
                      episodes=[dict(tx_hashes=["0x" + "1" * 64], checks={k: True for k in GATES},
                                     evidence={k: "text" for k in GATES})])
        self.assertEqual(validated_episodes(review, EOA), [])

    def test_verifier_episodes_activate_stages(self):
        one, two = self.direct("arbitrage_validated"), self.direct("arbitrage_validated", "arbitrage_validated")
        self.assertEqual(score(screen_result(), direct=one)["level"], "arbitrage_episode")
        self.assertEqual(score(screen_result(), direct=two)["level"], "arbitrage_strong")
        low = screen_result()
        low["flags"].update(days_at_least_100=0, one_contract_repeat=False, high_frequency=False)
        low["rules"]["allday"]["hit"] = False
        self.assertEqual(score(low, direct=two)["level"], "arbitrage_episode")  # score threshold still applies
        r = screen_result()
        apply(r, direct=two)
        self.assertEqual(len(r["direct_evidence"]["validated_tx_hashes"]), 2)
        self.assertEqual(r["arbitrage_status"], "unverified")  # not a ground-truth label

    def test_lp_redemption_never_counts_as_arbitrage(self):
        lp = self.direct("lp_redemption")  # as the verifier writes it: arbitrage gates left open
        self.assertEqual(validated_episodes(None, EOA, lp), [])
        self.assertEqual(score(screen_result(), direct=lp)["level"], "automation_suspect")
        for gate in lp["episodes"][0]["gates"].values():
            gate["status"] = "met"  # a document claiming lp_redemption with every gate met is rejected
        with self.assertRaises(ValueError):
            validated_episodes(None, EOA, lp)

    def test_verifier_lp_redemption_record_is_not_an_episode(self):
        record, _ = assess(lp_chain(share_redemption_logs()))
        self.assertEqual(validated_episodes(None, EOA, dict(verifier=de.VERSION, episodes=[record])), [])

    def test_only_fully_met_episodes_of_this_address_count(self):
        mixed = self.direct("arbitrage_validated", "hold")
        self.assertEqual(len(validated_episodes(None, EOA, mixed)), 1)
        self.assertEqual(validated_episodes(None, "0x" + "f0" * 20, mixed), [])
        duplicated = self.direct("arbitrage_validated")
        duplicated["episodes"] *= 2
        self.assertEqual(score(screen_result(), direct=duplicated)["level"], "arbitrage_episode")

    def test_inconsistent_or_foreign_documents_rejected(self):
        bad = self.direct("hold")
        bad["episodes"][0]["status"] = "arbitrage_validated"  # claims validation with an open gate
        with self.assertRaises(ValueError):
            validated_episodes(None, EOA, bad)
        with self.assertRaises(ValueError):
            validated_episodes(None, EOA, dict(self.direct("arbitrage_validated"), verifier="other"))
        empty = self.direct("arbitrage_validated")
        empty["episodes"][0]["gates"]["net_profit"]["evidence"] = []
        with self.assertRaises(ValueError):
            validated_episodes(None, EOA, empty)


if __name__ == "__main__":
    unittest.main()
