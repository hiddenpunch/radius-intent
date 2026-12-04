"""Direct evidence verifier: synthetic receipts only (no real addresses), plus scoring linkage."""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import direct_evidence as de
from pipeline import V3, TRANSFER, encoded
from screen_scoring import ENTRYPOINTS, GATES, apply, score, validated_episodes

EOA, BOT, POOL_A, POOL_B = "0x" + "e0" * 20, "0x" + "c0" * 20, "0x" + "a1" * 20, "0x" + "b2" * 20
TKN, VAULT, AAVE, OTHER = "0x" + "7a" * 20, "0x" + "ba" * 20, "0x" + "aa" * 20, "0x" + "0d" * 20
TX = "0x" + "11" * 32
BLOCK, TO_BLOCK = 1000, 2000
REF_SQRT = 2**81  # reference pool slot0: 2**-30 USDC raw per wei (about 931 USDC per ETH)
REF_PER_WEI = Fraction(REF_SQRT * REF_SQRT, 2**192)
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
        self.put("eth_getBlockByNumber", [hex(BLOCK), True], dict(number=hex(BLOCK), transactions=[
            {"hash": TX, "from": EOA, "to": BOT}]))
        # The called contract has no hard-coded recipient and no owner() unless a test says otherwise.
        self.put("eth_getCode", [BOT, hex(BLOCK)], "0x6000")
        self.answers[self.key("eth_call", [dict(to=BOT, data=de.OWNER), hex(BLOCK)])] = \
            encoded(dict(jsonrpc="2.0", id=1, error=dict(code=-32000, message="execution reverted"))).encode()
        for account, before, after in ((EOA, 10**18, eoa_after), (BOT, 0, 0)):
            self.put("eth_getBalance", [account, hex(BLOCK - 1)], hex(before))
            self.put("eth_getBalance", [account, hex(BLOCK)], hex(after))
        # Gas reference pool (ETH_USDC_POOL): identity through the factory, slot0 at the previous block (REF_SQRT).
        self.put("eth_call", [dict(to=de.UNIV3_FACTORY, data="0x1698ee82" + de.WETH[2:].zfill(64) + de.USDC[2:].zfill(64)
                                   + f"{500:064x}"), hex(TO_BLOCK)], "0x" + word(int(de.ETH_USDC_POOL, 16)))
        self.put("eth_call", [dict(to=de.ETH_USDC_POOL, data=de.SLOT0), hex(BLOCK - 1)], "0x" + word(REF_SQRT) + word(0) * 6)

    @staticmethod
    def key(method, params):
        return encoded([method, params])

    def put(self, method, params, result):
        self.answers[self.key(method, params)] = encoded(dict(jsonrpc="2.0", id=1, result=result)).encode()

    def __call__(self, request):
        return self.answers[self.key(request["method"], request["params"])]


def assess(chain, cache=None, rules=frozenset()):
    """Verifier default: no v3 rule (v2 judgement). Pass rules=de.ALL_V3_RULES for the v3 judgement."""
    cache = cache or tempfile.mkdtemp()
    src = de.Source(cache, transport=chain)
    return de.Verifier(src, TO_BLOCK, rules).assess(TX), cache


ALL = de.ALL_V3_RULES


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
        # OTHER takes part in a Transfer, so its unidentified event is not a side event (v2 rule)
        unknown, _ = assess(Chain(base + [transfer(19, TKN, POOL_B, OTHER, 1),
                                          dict(address=OTHER, topics=["0x" + "99" * 32], data="0x", logIndex=hex(20))]))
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
        # The emitter is a token moved in this transaction (a party to the cash flow): not a side event, so the
        # gate stays pending even though the cash flow is complete.
        logs = arbitrage_logs() + [dict(address=TKN, topics=["0x" + "99" * 32], data="0x", logIndex=hex(20))]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "met")
        self.assertEqual(record["gates"]["alternatives"]["status"], "pending")
        self.assertEqual(record["side_events"]["rejected"][0]["emitter"], TKN)
        self.assertEqual(record["status"], "hold")
        # With incomplete cash flow (tokens leave to an outside party) the rule is not even applied.
        logs = arbitrage_logs() + [transfer(19, TKN, POOL_B, OTHER, 1),
                                   dict(address=OTHER, topics=["0x" + "99" * 32], data="0x", logIndex=hex(20))]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["gates"]["alternatives"]["status"], "pending")
        self.assertNotIn("side_events", record)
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
        # Without the second transaction the same balances do not reconcile exactly; the 50 wei shortfall is
        # then attributed to this (only) transaction as ETH paid out (rule native_outflow_as_cost), never as profit.
        alone, _ = assess(Chain(arbitrage_logs(), eoa_after=10**18 - 150))
        self.assertEqual(alone["native_reconciliation"]["shortfall_wei"], "50")
        self.assertEqual(alone["net_profit_start_token"], str(100_000 - 50 - 100))
        self.assertIn("native_outflow_as_cost", alone["gates"]["complete_cash_flow"]["detail"])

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


PM, HOOK, VAULT3, BPOOL, PMM = de.V4_POOL_MANAGER, "0x" + "4b" * 20, de.BALANCER_V3_VAULT, "0x" + "b3" * 20, \
    "0x" + "9e" * 20
EOA2, BOT2, RECIP, IMPL = "0x" + "e2" * 20, "0x" + "c2" * 20, "0x" + "5c" * 20, "0x" + "1f" * 20


def v4_pool(chain, sqrt, hooks=HOOK):
    """Registers an ETH/TKN V4 pool key (currency0 = native ETH) and its pre-trade slot0; returns the pool id."""
    raw = bytes.fromhex("".join(word(v) for v in (0, int(TKN, 16), 3000, 60, int(hooks, 16))))
    pool_id = "0x" + de.keccak256(raw).hex()
    data = "0x" + de.keccak256(b"poolKeys(bytes25)").hex()[:8] + pool_id[2:52] + "0" * 14
    chain.put("eth_call", [dict(to=de.V4_POSITION_MANAGER, data=data), hex(TO_BLOCK)], "0x" + raw.hex())
    chain.put("eth_getLogs", [dict(address=PM, topics=[de.V4_SWAP, pool_id], fromBlock=hex(BLOCK),
                                   toBlock=hex(BLOCK))], [])
    chain.put("eth_call", [dict(to=de.V4_STATE_VIEW, data=de.V4_GET_SLOT0 + pool_id[2:]), hex(BLOCK - 1)],
              "0x" + word(sqrt) + word(0) * 3)
    return pool_id


def v4_swap(i, pool_id, amount0, amount1, caller=BOT):
    """amounts from the caller's view (negative = paid to the PoolManager)."""
    return dict(address=PM, topics=[de.V4_SWAP, pool_id, addr_topic(caller)],
                data="0x" + "".join(word(v) for v in (amount0, amount1, 2**96, 10**18, 0, 3000)), logIndex=hex(i))


def first_leg():
    return [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, 500_000),
            v3_swap(2, POOL_A, 1_000_000, -500_000)]


def balances(chain, account, before, after):
    chain.put("eth_getBalance", [account, hex(BLOCK - 1)], hex(before))
    chain.put("eth_getBalance", [account, hex(BLOCK)], hex(after))


def pool_a_price(chain, sqrt=2**96 * 7 // 10):
    """Pool A at 0.49 TKN per WETH, consistent with the 0.5 it executes at."""
    chain.put("eth_call", [dict(to=POOL_A, data=de.SLOT0), hex(BLOCK - 1)], "0x" + word(sqrt) + word(0) * 6)


def v4_native_case(bot_after=1_100_000, tkn_paid=500_000, sqrt=2**96 * 9 // 20):
    """WETH -> TKN on V3 pool A, then TKN -> native ETH on a hooked V4 pool (ETH paid by the PoolManager, no log)."""
    chain = Chain([])
    pool_id = v4_pool(chain, sqrt)
    logs = first_leg() + [transfer(3, TKN, BOT, PM, tkn_paid), v4_swap(4, pool_id, 1_100_000, -500_000)]
    chain.answers.update(Chain(logs).answers)
    balances(chain, BOT, 0, bot_after)
    return assess(chain)[0]


class EthWethTests(unittest.TestCase):
    """Fix 1 (rule eth_weth_one_asset, native_outflow_as_cost): ETH and WETH are one asset."""

    def test_cycle_closing_in_native_eth_from_the_v4_pool_manager(self):
        record = v4_native_case()
        self.assertEqual(record["status"], "arbitrage_validated")
        self.assertEqual(record["net_asset_deltas"], {de.WETH: "100000"})  # -1.0M WETH + 1.1M native ETH
        self.assertEqual(record["native_reconciliation"]["v4_native_wei"], "1100000")
        self.assertIn("ETH and WETH counted as one asset", record["gates"]["same_asset_quantity"]["detail"])

    def test_native_eth_the_balances_do_not_show_is_never_profit(self):
        # The PoolManager's ETH did not reach the group: the shortfall is a cost, the loss is not final.
        record = v4_native_case(bot_after=0)
        self.assertEqual(record["native_reconciliation"]["shortfall_wei"], "1100000")
        self.assertEqual(record["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(record["status"], "hold")

    def test_weth_deposit_moves_value_between_eth_and_weth(self):
        logs = [dict(address=de.WETH, topics=[de.WETH_DEPOSIT, addr_topic(BOT)], data="0x" + word(1_000_000),
                     logIndex=hex(0))] + arbitrage_logs()
        logs = [dict(l, logIndex=hex(i)) for i, l in enumerate(logs)]
        chain = Chain(logs)
        balances(chain, BOT, 1_000_000, 0)
        record, _ = assess(chain)
        self.assertEqual(record["native_reconciliation"]["status"], "met")
        self.assertEqual(record["net_asset_deltas"], {de.WETH: "100000"})
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_shortfall_with_another_successful_group_tx_stays_pending(self):
        other = "0x" + "22" * 32
        chain = Chain(arbitrage_logs(), eoa_after=10**18 - 100 - 50 - 7)
        chain.put("eth_getTransactionReceipt", [other], dict(
            transactionHash=other, blockNumber=hex(BLOCK), transactionIndex="0x4", status="0x1", gasUsed=hex(50),
            effectiveGasPrice="0x1", l1Fee="0x0", logs=[], **{"from": EOA, "to": BOT}))
        verifier = de.Verifier(de.Source(tempfile.mkdtemp(), transport=chain), TO_BLOCK)
        verifier.note(EOA, dict(block=BLOCK, hash=other, value=0))
        record = verifier.assess(TX)
        self.assertEqual(record["native_reconciliation"]["status"], "pending")  # 7 wei could be either tx's
        self.assertEqual(record["status"], "hold")

    def test_shortfall_with_another_successful_block_tx_touching_the_bot_stays_pending(self):
        # Another sender's successful call to the same contract (not in the collected lists) may have moved its ETH.
        other = "0x" + "24" * 32
        chain = Chain(arbitrage_logs(), eoa_after=10**18 - 150)
        chain.put("eth_getBlockByNumber", [hex(BLOCK), True], dict(number=hex(BLOCK), transactions=[
            {"hash": TX, "from": EOA, "to": BOT}, {"hash": other, "from": EOA2, "to": BOT}]))
        for status, want in (("0x1", "pending"), ("0x0", "met")):
            chain.put("eth_getTransactionReceipt", [other], dict(transactionHash=other, status=status))
            record, _ = assess(chain)
            self.assertEqual(record["native_reconciliation"]["status"], want, status)
        self.assertEqual(record["native_reconciliation"]["shortfall_wei"], "50")

    def test_native_surplus_is_never_attributed(self):
        record, _ = assess(Chain(arbitrage_logs(), eoa_after=10**18 - 90))
        self.assertEqual(record["native_reconciliation"]["status"], "pending")
        self.assertEqual(record["status"], "hold")

    def test_leftover_token_with_unreconciled_native_is_not_final(self):
        # v3 (rule residual_dust): a leftover of 1 TKN in 500,001 is dust, so the case needs a leftover above 0.1% of
        # the cycle flow (600,000 kept 100,000) to still be a leftover; v2 judged the 1 TKN case the same way.
        for kept, rules in ((500_001, frozenset()), (600_000, frozenset()), (600_000, ALL)):
            logs = [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, kept),
                    v3_swap(2, POOL_A, 1_000_000, -kept),
                    transfer(3, TKN, BOT, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, BOT, 1_100_000),
                    v3_swap(5, POOL_B, -1_100_000, 500_000)]
            settled, _ = assess(Chain(logs), rules=rules)
            self.assertEqual(settled["gates"]["same_asset_quantity"]["status"], "not_met", (kept, rules))
            self.assertEqual(settled["status"], "not_arbitrage")
            unsettled, _ = assess(Chain(logs, eoa_after=10**18 - 90), rules=rules)
            self.assertEqual(unsettled["gates"]["same_asset_quantity"]["status"], "not_met")
            self.assertEqual(unsettled["status"], "hold")

    def test_cycle_view_merges_native_eth_and_drops_wraps(self):
        swaps = [dict(token_in=de.ZERO, token_out=TKN), dict(token_in=TKN, token_out=de.WETH),
                 dict(token_in=de.ZERO, token_out=de.WETH)]
        self.assertEqual([(s["token_in"], s["token_out"]) for s in de.cycle_view(swaps)],
                         [(de.WETH, TKN), (TKN, de.WETH)])


class HookedV4Tests(unittest.TestCase):
    """Fix 2 (rules v4_settlement_exact, v4_hook_price_check)."""

    def test_hooked_pool_with_exact_settlement_is_accepted(self):
        record = v4_native_case()
        self.assertEqual(record["swaps"][1]["v4_hooks"], HOOK)
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "met")
        self.assertEqual(record["gates"]["price_gap_source"]["status"], "met")
        self.assertEqual(record["pre_trade_states"][1]["hook_check"],
                         "execution not better than pre-trade price after fee")

    def test_settlement_mismatch_is_unexplained(self):
        record = v4_native_case(tkn_paid=500_001)
        self.assertEqual(record["unexplained_transfers"][0]["reason"], "v4_settlement_mismatch")
        self.assertEqual(record["status"], "hold")

    def test_hook_execution_better_than_pool_price_leaves_price_pending(self):
        record = v4_native_case(sqrt=2**96)  # 1 TKN per ETH: 2.2 ETH per TKN beats it
        self.assertEqual(record["gates"]["price_gap_source"]["status"], "pending")
        self.assertIn("v4_hook_execution_beats_pre_trade_price", record["gates"]["price_gap_source"]["detail"])
        self.assertEqual(record["status"], "hold")

    def test_manager_boundary_leaves_native_leg_to_balances(self):
        classified = de.classify_logs([transfer(0, TKN, BOT, PM, 500_000)])
        swaps = [dict(kind="uniswap_v4", emitter=PM, token_in=TKN, token_out=de.ZERO, amount_in=500_000,
                      amount_out=1_100_000)]
        _, manager_ok = de.market_boundaries(classified, swaps)
        self.assertEqual(manager_ok, {PM: True})
        self.assertEqual(de.v4_native_settlement(swaps), 1_100_000)
        self.assertEqual(de.market_boundaries(classified, swaps, v4_tokens_ok=False)[1], {PM: False})

    def test_pool_manager_lending_without_swap_must_net_to_zero(self):
        # take + settle inside unlock, no Swap event: explained only when the PoolManager's net is exactly zero
        logs = arbitrage_logs() + [transfer(6, TKN, PM, BOT, 7), transfer(7, TKN, BOT, PM, 7)]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["status"], "arbitrage_validated")
        self.assertEqual(record["subject"]["helpers"], [])  # never a helper of the sender
        logs = arbitrage_logs() + [transfer(6, TKN, PM, BOT, 7), transfer(7, TKN, BOT, PM, 6)]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["unexplained_transfers"][0]["reason"], "v4_settlement_mismatch")
        self.assertEqual(record["status"], "hold")


class OpaqueMarketTests(unittest.TestCase):
    """Fix 3 (rules balancer_v3_swap, generic_market, execution_rate_for_opaque_markets)."""

    def vault_swap(self, i, pool, token_in, token_out, amount_in, amount_out):
        return dict(address=VAULT3, topics=[de.BALANCER_V3_SWAP, addr_topic(pool), addr_topic(token_in),
                                            addr_topic(token_out)],
                    data="0x" + "".join(word(v) for v in (amount_in, amount_out, 10**15, 1)), logIndex=hex(i))

    def test_balancer_v3_leg_priced_at_execution_rate(self):
        chain = Chain(first_leg() + [transfer(3, TKN, BOT, VAULT3, 500_000), transfer(4, de.WETH, VAULT3, BOT, 1_100_000),
                                     self.vault_swap(5, BPOOL, TKN, de.WETH, 500_000, 1_100_000)])
        pool_a_price(chain)
        record, _ = assess(chain)
        self.assertEqual(record["vault_swaps"][0]["market"], BPOOL)
        self.assertEqual(record["price_gap"]["execution_rate_markets"], [BPOOL])
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_cycle_of_only_opaque_legs_leaves_price_pending(self):
        chain = Chain([transfer(0, de.WETH, BOT, VAULT3, 1_000_000),
                       self.vault_swap(1, BPOOL, de.WETH, TKN, 1_000_000, 500_000),
                       self.vault_swap(2, "0x" + "b4" * 20, TKN, de.WETH, 500_000, 1_100_000),
                       transfer(3, de.WETH, VAULT3, BOT, 1_100_000)])
        record, _ = assess(chain)
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "met")
        self.assertEqual(record["gates"]["price_gap_source"]["detail"],
                         "no leg has a pre-trade price read from chain state")
        self.assertEqual(record["status"], "hold")

    def generic_chain(self, code="0x6001", other_user=True):
        chain = Chain(first_leg() + [transfer(3, TKN, BOT, PMM, 500_000), transfer(4, de.WETH, PMM, BOT, 1_100_000),
                                     dict(address=PMM, topics=["0x" + "77" * 32], data="0x", logIndex=hex(5))])
        pool_a_price(chain)
        chain.put("eth_getCode", [PMM, hex(BLOCK)], code)
        other = "0x" + "44" * 32
        for lo, hi in ((BLOCK - 5, BLOCK + 4), (BLOCK - 15, BLOCK - 6), (BLOCK + 5, BLOCK + 14)):
            logs = [dict(transactionHash=TX, blockNumber=hex(BLOCK), logIndex="0x5")]
            if other_user and lo == BLOCK - 5:
                logs.append(dict(transactionHash=other, blockNumber=hex(BLOCK + 1), logIndex="0x0"))
            chain.put("eth_getLogs", [dict(address=PMM, fromBlock=hex(lo), toBlock=hex(hi))], logs)
        chain.put("eth_getTransactionByHash", [other], {"from": EOA2, "to": BOT2, "value": "0x0"})
        return chain

    def test_generic_market_with_exact_transfers_and_an_unrelated_user(self):
        record, _ = assess(self.generic_chain())
        self.assertTrue(record["generic_markets"][0]["public"])
        self.assertEqual(record["primary_cycle"]["legs"][1]["kind"], "generic_market")
        self.assertEqual(record["side_events"]["accepted"][0]["role"], "exact_market")
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_generic_market_without_code_or_other_user_is_not_a_leg(self):
        for chain, reason in ((self.generic_chain(code="0x"), "no code"),
                              (self.generic_chain(other_user=False),
                               "no other unrelated sender used it in blocks -15..+14")):
            record, _ = assess(chain)
            self.assertEqual(record["generic_markets"][0]["reason"], reason)
            self.assertEqual(record["status"], "hold")

    def test_generic_leg_requires_one_token_in_and_one_out(self):
        logs = first_leg() + [transfer(3, TKN, BOT, PMM, 500_000), transfer(4, de.WETH, PMM, BOT, 1_000_000),
                              transfer(5, USDC_LIKE, PMM, BOT, 9),
                              dict(address=PMM, topics=["0x" + "77" * 32], data="0x", logIndex=hex(6))]
        classified = de.classify_logs(logs)
        self.assertEqual(de.generic_legs(logs, classified, {EOA, BOT}, {POOL_A}), [])
        legs = de.generic_legs(logs[:5] + logs[6:], de.classify_logs(logs[:5] + logs[6:]), {EOA, BOT}, {POOL_A})
        self.assertEqual([(l["market"], l["token_in"], l["token_out"]) for l in legs], [(PMM, TKN, de.WETH)])


class SideEventTests(unittest.TestCase):
    """Fix 4 (rule side_events_not_alternatives)."""

    def test_subject_and_bystander_events_are_not_alternatives(self):
        logs = arbitrage_logs() + [dict(address=BOT, topics=["0x" + "98" * 32], data="0x", logIndex=hex(20)),
                                   dict(address=OTHER, topics=["0x" + "99" * 32], data="0x", logIndex=hex(21))]
        record, _ = assess(Chain(logs))
        self.assertEqual(sorted(u["role"] for u in record["side_events"]["accepted"]), ["no_token_movement", "subject"])
        self.assertEqual(record["gates"]["alternatives"]["status"], "met")
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_token_moving_signature_is_never_a_side_event(self):
        claim = dict(address=OTHER, topics=[next(iter(sorted(de.TOKEN_MOVING_EVENTS)))] + [addr_topic(BOT)] * 3,
                     data="0x" + word(0) + word(1), logIndex=hex(20))
        accepted, rejected = de.side_events(de.classify_logs(arbitrage_logs() + [claim]), {EOA, BOT}, set())
        self.assertEqual((accepted, [u["emitter"] for u in rejected]), ([], [OTHER]))

    def test_incomplete_native_balance_keeps_alternatives_pending(self):
        logs = arbitrage_logs() + [dict(address=OTHER, topics=["0x" + "99" * 32], data="0x", logIndex=hex(20))]
        record, _ = assess(Chain(logs, eoa_after=10**18 - 90))
        self.assertEqual(record["gates"]["alternatives"]["status"], "pending")
        self.assertEqual(record["status"], "hold")


ALT_POOL, ALT_POOL2 = "0x" + "a7" * 20, "0x" + "a8" * 20


def side_log(i, signature, address=TKN, topics=(), data="0x"):
    return dict(address=address, topics=[de.topic(signature), *topics], data=data, logIndex=hex(i))


def safe_module_tx(i, value):
    """SafeModuleTransaction(module, to, value, data, operation) with 4 bytes of call data."""
    return side_log(i, "SafeModuleTransaction(address,address,uint256,bytes,uint8)", address=OTHER,
                    data="0x" + word(int(BOT, 16)) + word(int(POOL_A, 16)) + word(value) + word(160) + word(0)
                    + word(4) + "12345678".ljust(64, "0"))


def hook_swap(i, pool_id, amount0, amount1, caller=BOT, hook=HOOK):
    """A V4 hook's own Swap(sender, key (hashed), poolId, params, amount0, amount1, hookData)."""
    return dict(address=hook, topics=[de.V4_HOOK_SWAP, addr_topic(caller), pool_id, pool_id],
                data="0x" + "".join(word(v) for v in (1, -1, 2**96, amount0, amount1, 192, 0)), logIndex=hex(i))


def altbc_swap(i, pool, token_in, amount_in, amount_out, recipient=BOT):
    return dict(address=pool, topics=[de.ALTBC_SWAP],
                data="0x" + "".join(word(v) for v in (int(token_in, 16), amount_in, amount_out, 1, int(recipient, 16))),
                logIndex=hex(i))


def pool_swap_log(i, pool, kind, *values, topics=(BOT, BOT)):
    """A POOL_SWAP_KINDS log of `kind` with the given data words."""
    head = next(t for t, k in de.POOL_SWAP_KINDS.items() if k[0] == kind)
    return dict(address=pool, topics=[head, *(addr_topic(a) for a in topics)], data="0x" + "".join(word(v) for v in values),
                logIndex=hex(i))


def packed(high, low):
    """MetricOmmPool amountDeltas: amount0 in the high and amount1 in the low 128 bits (two's complement halves)."""
    return (high % 2**128) << 128 | low % 2**128


def unreadable_v4_pool(chain, sqrt=2**96 * 9 // 20):
    """A pool id whose PositionManager key does not hash to it (key unavailable); pre-trade slot0 registered."""
    pool_id = "0x" + "45" * 32
    data = "0x" + de.keccak256(b"poolKeys(bytes25)").hex()[:8] + pool_id[2:52] + "0" * 14
    chain.put("eth_call", [dict(to=de.V4_POSITION_MANAGER, data=data), hex(TO_BLOCK)], "0x" + word(0) * 5)
    chain.put("eth_getLogs", [dict(address=PM, topics=[de.V4_SWAP, pool_id], fromBlock=hex(BLOCK),
                                   toBlock=hex(BLOCK))], [])
    chain.put("eth_call", [dict(to=de.V4_STATE_VIEW, data=de.V4_GET_SLOT0 + pool_id[2:]), hex(BLOCK - 1)],
              "0x" + word(sqrt) + word(0) * 3)
    return pool_id


class KnownEventTests(unittest.TestCase):
    """Known side events, V4 hook Swap restatements, V4 currencies from Transfers, ALTBC pool swaps."""

    def test_known_side_events_leave_unidentified(self):
        logs = [side_log(0, "BeforeExecution()"), side_log(1, "ExecutionFromModuleSuccess(address)",
                                                           topics=[addr_topic(BOT)]),
                side_log(2, "MetadataUpdate(uint256)", data="0x" + word(7)),
                side_log(3, "UserOperationSponsored(bytes32,uint128,address)", topics=["0x" + "33" * 32,
                                                                                       addr_topic(OTHER)],
                         data="0x" + word(0)), safe_module_tx(4, 0)]
        c = de.classify_logs(logs)
        self.assertEqual(c["unidentified"], [])
        self.assertEqual([k["log_index"] for k in c["known_side"]], [0, 1, 2, 3, 4])
        self.assertEqual({k["name"] for k in c["known_side"]}, {
            "BeforeExecution()", "ExecutionFromModuleSuccess(address)", "MetadataUpdate(uint256)",
            "UserOperationSponsored(bytes32,uint128,address)", "SafeModuleTransaction(address,address,uint256,bytes,uint8)"})

    def test_value_word_not_zero_stays_unidentified(self):
        sponsored = side_log(1, "UserOperationSponsored(bytes32,uint128,address)",
                             topics=["0x" + "33" * 32, addr_topic(OTHER)], data="0x" + word(5))
        c = de.classify_logs([safe_module_tx(0, 1), sponsored])
        self.assertEqual([u["log_index"] for u in c["unidentified"]], [0, 1])
        self.assertEqual(c["known_side"], [])

    def test_token_moving_events_stay_unidentified(self):
        logs = [dict(address=OTHER, topics=[t, addr_topic(BOT), addr_topic(BOT), addr_topic(BOT)],
                     data="0x" + word(1) + word(1), logIndex=hex(i)) for i, t in enumerate(sorted(de.TOKEN_MOVING_EVENTS))]
        c = de.classify_logs(logs)
        self.assertEqual({u["topic0"] for u in c["unidentified"]}, de.TOKEN_MOVING_EVENTS)
        self.assertEqual(c["known_side"], [])

    def test_known_side_event_of_a_cash_flow_party_does_not_block_validation(self):
        # As an unidentified event of TKN (a token moved here) it would be rejected as a side event (hold).
        record, _ = assess(Chain(arbitrage_logs() + [side_log(20, "MetadataUpdate(uint256)", data="0x" + word(1))]))
        self.assertEqual(record["events"]["unidentified"], [])
        self.assertEqual(record["events"]["known_side"][0]["name"], "MetadataUpdate(uint256)")
        self.assertIn("plus known side events", record["gates"]["alternatives"]["detail"])
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_hook_swap_restating_the_pool_manager_swap_is_a_side_event(self):
        pool_id = "0x" + "45" * 32
        c = de.classify_logs([v4_swap(3, pool_id, -1_000, 500), hook_swap(4, pool_id, -1_000, 500)])
        self.assertEqual(c["unidentified"], [])
        self.assertEqual(c["known_side"][0]["name"], "V4 hook Swap restating PoolManager Swap log 3")
        for logs in ([v4_swap(3, pool_id, -1_000, 500), hook_swap(4, pool_id, -1_000, 501)],  # amounts differ
                     [v4_swap(3, pool_id, -1_000, 500), hook_swap(4, "0x" + "46" * 32, -1_000, 500)],  # other pool
                     [v4_swap(3, pool_id, -1_000, 500), hook_swap(4, pool_id, -1_000, 500, caller=OTHER)],
                     [hook_swap(4, pool_id, -1_000, 500)]):  # no PoolManager Swap
            c = de.classify_logs(logs)
            self.assertEqual([(u["log_index"], u["topic0"]) for u in c["unidentified"]], [(4, de.V4_HOOK_SWAP)])
        # One hook log per PoolManager Swap: a second identical restatement stays unidentified.
        c = de.classify_logs([v4_swap(3, pool_id, -1_000, 500), hook_swap(4, pool_id, -1_000, 500),
                              hook_swap(5, pool_id, -1_000, 500)])
        self.assertEqual([u["log_index"] for u in c["unidentified"]], [5])

    def pm_logs(self, weth_in=1_000_000, tkn_out=500_000):
        """BOT pays WETH to the PoolManager and receives TKN (WETH < TKN by address, so WETH is currency0)."""
        pool_id = "0x" + "45" * 32
        return [transfer(0, de.WETH, BOT, PM, weth_in), transfer(1, TKN, PM, BOT, tkn_out),
                v4_swap(2, pool_id, -1_000_000, 500_000)]

    def test_v4_currencies_fixed_by_pool_manager_transfers(self):
        self.assertLess(de.WETH, TKN)
        self.assertEqual(de.v4_tokens_from_transfers(de.classify_logs(self.pm_logs())), (2, (de.WETH, TKN)))
        swap = de.decode_any_swap(de.classify_logs(self.pm_logs())["swap_logs"][0], (de.WETH, TKN))
        self.assertEqual((swap["token_in"], swap["amount_in"], swap["token_out"], swap["amount_out"]),
                         (de.WETH, 1_000_000, TKN, 500_000))

    def test_v4_currencies_not_fixed_without_exact_transfers(self):
        logs = self.pm_logs()
        claim = dict(address=PM, topics=[de.topic("Transfer(address,address,address,uint256,uint256)"),
                                         addr_topic(BOT), addr_topic(BOT), addr_topic(BOT)],
                     data="0x" + word(1) + word(1), logIndex=hex(9))
        second = v4_swap(8, "0x" + "46" * 32, -1, 1)
        for case in (logs[1:],                       # native ETH paid in: no Transfer for currency0
                     self.pm_logs(tkn_out=499_999),  # PoolManager flow differs from the swap amounts
                     logs + [claim],                 # ERC-6909 claim moved balances at the PoolManager
                     logs + [second]):               # two PoolManager swaps share one net flow
            self.assertIsNone(de.v4_tokens_from_transfers(de.classify_logs(case)))
        # v3 (rule v4_claims_as_transfers): the claim is read as a token movement, no longer an unidentified event;
        # currencies are still not fixed from a flow that includes a claim.
        claimed = de.classify_logs(logs + [claim], v4_claims=True)
        self.assertEqual(claimed["unidentified"], [])
        self.assertIsNone(de.v4_tokens_from_transfers(claimed))

    def test_unreadable_v4_key_is_read_from_transfers_or_stays_undecoded(self):
        chain = Chain([])
        pool_id = unreadable_v4_pool(chain)
        chain.answers.update(Chain(self.pm_logs()).answers)
        record, _ = assess(chain)
        self.assertEqual(record["swap_decode_errors"], [])
        self.assertEqual((record["swaps"][0]["v4_key_source"], record["swaps"][0]["v4_hooks"]), ("transfers", None))
        self.assertEqual(record["swaps"][0]["market"], PM + ":" + pool_id)
        self.assertEqual((record["reasons"], record["status"]), (["no_closed_cycle"], "not_arbitrage"))
        chain = Chain([])
        unreadable_v4_pool(chain)
        chain.answers.update(Chain(self.pm_logs()[1:]).answers)  # native ETH in: currency0 not fixed
        record, _ = assess(chain)
        self.assertEqual(record["swap_decode_errors"][0]["error"], de.V4_KEY_MISSING)
        self.assertEqual((record["reasons"], record["status"]), (["undecoded_swaps_or_events"], "hold"))

    def test_cycle_through_a_v4_leg_read_from_transfers(self):
        # WETH -> TKN on V3 pool A, TKN -> WETH on a V4 pool whose key is unreadable; its hook check still applies.
        chain = Chain([])
        pool_id = unreadable_v4_pool(chain)
        logs = first_leg() + [transfer(3, TKN, BOT, PM, 500_000), transfer(4, de.WETH, PM, BOT, 1_100_000),
                              v4_swap(5, pool_id, 1_100_000, -500_000), hook_swap(6, pool_id, 1_100_000, -500_000)]
        chain.answers.update(Chain(logs).answers)
        pool_a_price(chain)
        record, _ = assess(chain)
        self.assertEqual(record["events"]["unidentified"], [])
        self.assertEqual(record["pre_trade_states"][1]["hook_check"], "execution not better than pre-trade price after fee")
        self.assertEqual(record["net_profit_start_token"], str(100_000 - 100))
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_altbc_swap_token_out_from_the_pool_transfers(self):
        logs = [transfer(0, TKN, BOT, ALT_POOL, 500_000), transfer(1, de.WETH, ALT_POOL, BOT, 1_100_000),
                altbc_swap(2, ALT_POOL, TKN, 500_000, 1_100_000)]
        c = de.classify_logs(logs)
        self.assertEqual(c["unidentified"], [])
        swap = de.decode_altbc_swap(c["altbc_swap_logs"][0], c["transfers"])
        self.assertEqual((swap["market"], swap["token_in"], swap["amount_in"], swap["token_out"], swap["amount_out"]),
                         (ALT_POOL, TKN, 500_000, de.WETH, 1_100_000))

    def test_altbc_swap_without_a_fixed_token_out_is_undecoded(self):
        base = [transfer(0, TKN, BOT, ALT_POOL, 500_000), transfer(1, de.WETH, ALT_POOL, BOT, 1_100_000)]
        for logs in ([altbc_swap(2, ALT_POOL, de.ZERO, 500_000, 1_100_000)] + base,   # native ETH in: no Transfer
                     base[1:] + [altbc_swap(2, ALT_POOL, TKN, 500_000, 1_100_000)],    # nothing paid to the pool
                     base + [transfer(3, USDC_LIKE, ALT_POOL, OTHER, 1_100_000),      # two tokens with amountOut
                             altbc_swap(4, ALT_POOL, TKN, 500_000, 1_100_000)]):
            c = de.classify_logs(logs)
            with self.assertRaises(ValueError):
                de.decode_altbc_swap(c["altbc_swap_logs"][0], c["transfers"])
        record, _ = assess(Chain(base[1:] + [altbc_swap(2, ALT_POOL, TKN, 500_000, 1_100_000)]))
        self.assertEqual(record["swap_decode_errors"][0]["kind"], "altbc")
        self.assertEqual(record["status"], "hold")

    def test_cycle_through_an_altbc_pool_priced_at_execution_rate(self):
        curve_state = dict(address=ALT_POOL, topics=["0x" + "41" * 32], data="0x" + word(1), logIndex=hex(6))
        chain = Chain(first_leg() + [transfer(3, TKN, BOT, ALT_POOL, 500_000), transfer(4, de.WETH, ALT_POOL, BOT, 1_100_000),
                                     altbc_swap(5, ALT_POOL, TKN, 500_000, 1_100_000), curve_state])
        pool_a_price(chain)
        record, _ = assess(chain)
        self.assertEqual(record["swaps"][1]["kind"], "altbc")
        self.assertEqual(record["price_gap"]["execution_rate_markets"], [ALT_POOL])
        self.assertEqual(record["side_events"]["accepted"][0]["role"], "exact_market")  # the pool's own other event
        self.assertEqual(record["status"], "arbitrage_validated")


class SubjectTests(unittest.TestCase):
    """Guard (rule shared_helper_not_subject) and optional fix 5 (rule recipient_hardcoded_or_owner)."""

    def executor_logs(self, executor, eoa_bot=BOT):
        return [transfer(0, de.WETH, executor, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, executor, 500_000),
                v3_swap(2, POOL_A, 1_000_000, -500_000, caller=executor),
                transfer(3, TKN, executor, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, executor, 1_100_000),
                v3_swap(5, POOL_B, -1_100_000, 500_000, caller=executor),
                transfer(6, de.WETH, executor, eoa_bot, 100_000)]

    def test_public_router_is_never_a_helper_or_the_subject(self):
        router = "0x2626664c2603336e57b271c5c0b26f421741e481"
        record, _ = assess(Chain(self.executor_logs(router)))
        self.assertEqual(record["subject"]["helpers"], [])
        self.assertEqual(record["subject"]["excluded_helpers"], {router: "public_router"})
        self.assertEqual(record["status"], "hold")
        self.assertEqual(de.subject_of({"from": EOA, "to": router}), {EOA})

    def test_shared_helpers_groups_related_senders(self):
        router = "0x2626664c2603336e57b271c5c0b26f421741e481"
        self.assertEqual(de.shared_helpers({"h": {(EOA, BOT), (EOA2, BOT)}}), set())      # one contract: related
        self.assertEqual(de.shared_helpers({"h": {(EOA, BOT), (EOA, BOT2)}}), set())      # one EOA: related
        self.assertEqual(de.shared_helpers({"h": {(EOA, BOT), (EOA2, BOT2)}}), {"h"})
        self.assertEqual(de.shared_helpers({"h": {(EOA, router), (EOA2, router)}}), {"h"})  # a router links nobody

    def test_helper_used_by_unrelated_senders_is_dropped_from_both(self):
        executor, tx2 = "0x" + "3e" * 20, "0x" + "23" * 32
        chain = Chain(self.executor_logs(executor))
        chain.put("eth_getTransactionReceipt", [tx2], dict(
            transactionHash=tx2, blockNumber=hex(BLOCK + 1), transactionIndex="0x0", status="0x1", gasUsed="0x1",
            effectiveGasPrice="0x1", l1Fee="0x0", logs=self.executor_logs(executor, BOT2), **{"from": EOA2, "to": BOT2}))
        balances(chain, executor, 0, 0)
        verifier = de.Verifier(de.Source(tempfile.mkdtemp(), transport=chain), TO_BLOCK)
        shared = de.mark_shared_helpers(verifier, [TX, tx2])
        self.assertEqual(shared, {executor: sorted([(EOA, BOT), (EOA2, BOT2)])})
        record = verifier.assess(TX)
        self.assertEqual(record["subject"]["excluded_helpers"], {executor: "shared_by_unrelated_senders"})
        self.assertEqual(record["status"], "hold")
        alone = de.Verifier(de.Source(tempfile.mkdtemp(), transport=chain), TO_BLOCK)
        self.assertEqual(de.mark_shared_helpers(alone, [TX]), {})
        self.assertEqual(alone.assess(TX)["status"], "arbitrage_validated")

    def recipient_case(self, code="0x6000", owner=None, delegate_code=None, rules=frozenset()):
        logs = arbitrage_logs() + [transfer(6, de.WETH, BOT, RECIP, 100_000)]
        chain = Chain(logs)
        chain.put("eth_getCode", [BOT, hex(BLOCK)], code)
        if delegate_code is not None:
            chain.put("eth_getCode", [IMPL, hex(BLOCK)], delegate_code)
        if owner:
            chain.put("eth_call", [dict(to=BOT, data=de.OWNER), hex(BLOCK)], "0x" + word(int(owner, 16)))
        if rules:
            pool_a_price(chain)
        return assess(chain, rules=rules)[0]

    def test_recipient_with_hard_evidence_joins_the_token_accounts(self):
        for kw, basis in ((dict(code="0x73" + RECIP[2:] + "60"), "hardcoded_in_called_code"),
                          (dict(owner=RECIP), "owner_of_called_contract"),
                          (dict(code="0xef0100" + IMPL[2:], delegate_code="0x73" + RECIP[2:]),
                           "hardcoded_in_called_code")):
            record = self.recipient_case(**kw)
            self.assertEqual(record["subject"]["profit_recipients"], {RECIP: basis}, kw)
            self.assertEqual(record["net_token_deltas"], {de.WETH: "100000"})
            self.assertEqual(record["status"], "arbitrage_validated", kw)

    def test_recipient_without_hard_evidence_is_not_linked(self):
        # Not byte-aligned (shifted by one nibble) and no owner(): the payout stays unexplained (v2).
        record = self.recipient_case(code="0x7" + RECIP[2:] + "0")
        self.assertNotIn("profit_recipients", record["subject"])
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "pending")
        self.assertEqual(record["status"], "hold")
        # v3 policy (rule destination_not_judged, decided 2026-12-04): where the profit went is not judged, so a pure
        # receiver of the start token joins without hard evidence and the profit is counted.
        record = self.recipient_case(code="0x7" + RECIP[2:] + "0", rules=ALL)
        self.assertEqual(record["subject"]["profit_recipients"], {RECIP: "destination_not_judged"})
        self.assertEqual((record["net_token_deltas"], record["status"]), ({de.WETH: "100000"}, "arbitrage_validated"))

    def test_output_delivered_to_an_unlinked_address_is_not_a_loss(self):
        logs = [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, 500_000),
                v3_swap(2, POOL_A, 1_000_000, -500_000),
                transfer(3, TKN, BOT, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, OTHER, 1_100_000),
                v3_swap(5, POOL_B, -1_100_000, 500_000)]
        record, _ = assess(Chain(logs))
        self.assertEqual(record["delivered_outside"][0]["recipient"], OTHER)
        self.assertEqual(record["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(record["status"], "hold")
        # v3 policy (rule destination_not_judged): the cycle's output went to a pure receiver; it joins the accounting,
        # so the output is neither "delivered outside" nor a loss, and the cycle's 100,000 surplus is the profit.
        chain = Chain(logs)
        pool_a_price(chain)
        record, _ = assess(chain, rules=ALL)
        self.assertNotIn("delivered_outside", record)
        self.assertEqual(record["subject"]["profit_recipients"], {OTHER: "destination_not_judged"})
        self.assertEqual((record["net_profit_start_token"], record["status"]), (str(100_000 - 100), "arbitrage_validated"))

    def test_decide_keeps_unsettled_failures_on_hold(self):
        gates = {k: de.gate("met", "") for k in de.GATE_ORDER}
        gates["same_asset_quantity"] = de.gate("not_met", "")
        self.assertEqual(de.decide(gates, False), "not_arbitrage")
        self.assertEqual(de.decide(gates, False, native_settled=False), "hold")
        self.assertEqual(de.decide(gates, False, value_left_unlinked=True), "hold")
        gates["distinct_markets"] = de.gate("not_met", "")
        self.assertEqual(de.decide(gates, False, value_left_unlinked=True), "not_arbitrage")

    def test_rules_are_named(self):
        self.assertEqual(de.VERSION, "direct-evidence-v3")
        self.assertIn("recipient_hardcoded_or_owner", de.RULES)
        self.assertTrue(de.ALL_V3_RULES <= set(de.RULES))
        self.assertEqual(len(de.RULES), 11 + len(de.V3_RULES))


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
        # Records from the default Verifier (no v3 rule) are v2 judgements; screen_scoring accepts v1/v2 documents.
        return dict(verifier=de.V2_VERSION, episodes=episodes)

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
        self.assertEqual(validated_episodes(None, EOA, dict(verifier=de.V2_VERSION, episodes=[record])), [])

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
        for version in ("direct-evidence-v1", "direct-evidence-v2"):  # earlier results stay readable
            self.assertEqual(len(validated_episodes(None, EOA, dict(self.direct("arbitrage_validated"),
                                                                    verifier=version))), 1)
        empty = self.direct("arbitrage_validated")
        empty["episodes"][0]["gates"]["net_profit"]["evidence"] = []
        with self.assertRaises(ValueError):
            validated_episodes(None, EOA, empty)


class PoolSwapAndRestatementTests(unittest.TestCase):
    """Pool Swap logs read with Transfers (Algebra, MetricOmm, PoolSwap, PropAmm Swapped) and logs that restate a swap or
    Transfers of the same receipt (LegFilled, BinSwapped, ALTBC frames, BridgedWithdrawal, MagicSpendWithdrawal)."""
    # WETH (0x42..) < TKN (0x7a..): WETH is an Algebra pool's token0.
    flows = staticmethod(lambda pool: [transfer(0, de.WETH, BOT, pool, 1_000_000), transfer(1, TKN, pool, BOT, 500_000)])

    def decoded(self, logs):
        c = de.classify_logs(logs)
        self.assertEqual(c["unidentified"], [])
        return de.decode_pool_swap(c["pool_swap_logs"][0], c["transfers"])

    def test_algebra_swap_tokens_from_transfers_and_order(self):
        swap = self.decoded(self.flows(ALT_POOL) + [pool_swap_log(2, ALT_POOL, "algebra", 1_000_000, -500_000, 2**96, 1, 0, 0, 0)])
        self.assertEqual((swap["kind"], swap["market"], swap["token_in"], swap["amount_in"], swap["token_out"], swap["amount_out"]),
                         ("algebra", ALT_POOL, de.WETH, 1_000_000, TKN, 500_000))
        c = de.classify_logs(self.flows(ALT_POOL) + [pool_swap_log(2, ALT_POOL, "algebra", -500_000, 1_000_000, 2**96, 1, 0, 0, 0)])
        with self.assertRaises(ValueError):  # signs say token1 was paid in, but the lower address (token0) was
            de.decode_pool_swap(c["pool_swap_logs"][0], c["transfers"])

    def test_metric_omm_amounts_are_packed(self):
        swap = self.decoded(self.flows(ALT_POOL) + [pool_swap_log(2, ALT_POOL, "metric_omm", 0, packed(-500_000, 1_000_000), 0)])
        self.assertEqual((swap["token_in"], swap["amount_in"], swap["token_out"], swap["amount_out"]), (de.WETH, 1_000_000, TKN, 500_000))

    def test_pool_swap_needs_the_whole_pool_flow(self):
        log = pool_swap_log(2, ALT_POOL, "pool_swap", int(BOT, 16), int(BOT, 16), 1_000_000, 1, 0, 0, 1_000_000, 500_000, topics=())
        swap = self.decoded(self.flows(ALT_POOL) + [log])
        self.assertEqual((swap["token_in"], swap["token_out"], swap["caller"], swap["recipient"]), (de.WETH, TKN, None, None))
        c = de.classify_logs(self.flows(ALT_POOL) + [transfer(3, USDC_LIKE, ALT_POOL, OTHER, 7), log])  # pool paid a third token
        with self.assertRaises(ValueError):
            de.decode_pool_swap(c["pool_swap_logs"][0], c["transfers"])

    def test_prop_amm_market_is_the_vault_that_paid(self):
        logs = [transfer(0, de.WETH, BOT, VAULT, 1_000_000), transfer(1, TKN, VAULT, BOT, 500_000),
                pool_swap_log(2, OTHER, "prop_amm", 1_000_000, 500_000, int(BOT, 16), topics=(BOT, de.WETH, TKN))]
        swap = self.decoded(logs)
        self.assertEqual((swap["emitter"], swap["market"], swap["token_in"], swap["token_out"]), (VAULT, VAULT, de.WETH, TKN))
        c = de.classify_logs(logs[:1] + [transfer(1, TKN, VAULT, BOT, 499_000)] + logs[2:])  # received less than logged
        with self.assertRaises(ValueError):
            de.decode_pool_swap(c["pool_swap_logs"][0], c["transfers"])

    def test_cycle_through_an_algebra_pool_priced_at_execution_rate(self):
        logs = first_leg() + [transfer(3, TKN, BOT, ALT_POOL, 500_000), transfer(4, de.WETH, ALT_POOL, BOT, 1_100_000),
                              pool_swap_log(5, ALT_POOL, "algebra", -1_100_000, 500_000, 2**96, 1, 0, 0, 0)]
        chain = Chain(logs)
        pool_a_price(chain)
        record, _ = assess(chain)
        self.assertEqual(record["swaps"][1]["kind"], "algebra")
        self.assertEqual(record["price_gap"]["execution_rate_markets"], [ALT_POOL])
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_leg_filled_restating_a_pool_swap_is_a_side_event(self):
        leg = lambda i, pool, a, b: side_log(i, "LegFilled(address,address,bytes32,bool,uint256,uint256,uint256,uint8)", address=HOOK,
                                             topics=[addr_topic(OTHER), addr_topic(TKN), addr_topic(pool)],
                                             data="0x" + "".join(word(v) for v in (1, a, b, 10**18, 0)))
        c = de.classify_logs(arbitrage_logs()[:3] + [leg(3, POOL_A, 1_000_000, 500_000)])
        self.assertEqual((c["unidentified"], c["known_side"][0]["name"]), ([], "IndexHook LegFilled restating Swap log 2"))
        for other in (leg(3, POOL_A, 1_000_000, 500_001), leg(3, POOL_B, 1_000_000, 500_000)):  # amounts / pool differ
            self.assertEqual([u["log_index"] for u in de.classify_logs(arbitrage_logs()[:3] + [other])["unidentified"]], [3])
        two = de.classify_logs(arbitrage_logs()[:3] + [leg(3, POOL_A, 1_000_000, 500_000), leg(4, POOL_A, 1_000_000, 500_000)])
        self.assertEqual([u["log_index"] for u in two["unidentified"]], [4])  # one LegFilled per pool Swap

    def test_pool_frames_only_next_to_their_swap(self):
        bins = side_log(1, "BinSwapped(int256,uint256,uint256)", address=ALT_POOL, data="0x" + word(0) * 3)
        fees = side_log(4, "FeesGenerated(uint256,uint256)", address=ALT_POOL2, data="0x" + word(1) * 2)
        metric = pool_swap_log(2, ALT_POOL, "metric_omm", 0, packed(-500_000, 1_000_000), 0)
        altbc = altbc_swap(3, ALT_POOL2, TKN, 1, 1)
        c = de.classify_logs([bins, metric, altbc, fees])
        self.assertEqual((c["unidentified"], [k["log_index"] for k in c["known_side"]]), ([], [1, 4]))
        c = de.classify_logs([metric, dict(bins, logIndex=hex(5)), fees])  # bins after the Swap; no ALTBC Swap
        self.assertEqual([u["log_index"] for u in c["unidentified"]], [4, 5])

    def test_logs_restating_transfers(self):
        bridged = side_log(1, "BridgedWithdrawal(address,address,uint256,string)", address=VAULT,
                           data="0x" + word(int(BOT, 16)) + word(int(TKN, 16)) + word(500) + word(128) + word(0))
        spend = lambda token: side_log(2, "MagicSpendWithdrawal(address,address,uint256,uint256)", address=VAULT,
                                       topics=[addr_topic(BOT), addr_topic(token)], data="0x" + word(500) + word(9))
        c = de.classify_logs([transfer(0, TKN, VAULT, BOT, 500), bridged, spend(TKN)])
        self.assertEqual((c["unidentified"], len(c["known_side"])), ([], 2))
        c = de.classify_logs([transfer(0, TKN, VAULT, BOT, 499), bridged, spend(de.ZERO)])  # amount differs; native ETH
        self.assertEqual([u["log_index"] for u in c["unidentified"]], [1, 2])

    def test_second_set_of_value_free_events(self):
        logs = [side_log(0, "Settled()"), side_log(1, "PriceRead(address,bytes32)", topics=[addr_topic(BOT), "0x" + "22" * 32]),
                side_log(2, "UserOperationSponsored(bytes32,address,uint8,address,uint256,uint256)",
                         topics=["0x" + "33" * 32, addr_topic(BOT)], data="0x" + word(0) * 4),
                side_log(3, "UserOperationSponsored(bytes32,address,uint8,address,uint256,uint256)",
                         topics=["0x" + "33" * 32, addr_topic(BOT)], data="0x" + word(1) + word(int(TKN, 16)) + word(5) + word(1))]
        c = de.classify_logs(logs)
        self.assertEqual(([k["log_index"] for k in c["known_side"]], [u["log_index"] for u in c["unidentified"]]), ([0, 1, 2], [3]))

    def test_third_set_of_storage_only_events(self):
        logs = [side_log(0, "HookExecuted(address,address,address,bool,bytes)", address=VAULT,
                         topics=[addr_topic(HOOK), addr_topic(de.ZERO), addr_topic(TKN)], data="0x" + word(0) + word(64) + word(0)),
                side_log(1, "HooksExecuted(address[])", address=VAULT, data="0x" + word(32) + word(1) + word(int(HOOK, 16))),
                side_log(2, "GaugeSettled(uint256,uint256)", address=OTHER, data="0x" + word(10**20) + word(5)),
                side_log(3, "TokenReturned(address,uint256)", address=OTHER, topics=[addr_topic(TKN), "0x" + word(7)]),
                side_log(4, "StrategyDebited(address,uint256)", address=OTHER, topics=[addr_topic(VAULT)], data="0x" + word(9))]
        c = de.classify_logs(logs)
        self.assertEqual(([k["log_index"] for k in c["known_side"]], c["unidentified"]), ([0, 1, 2, 3, 4], []))

    def test_logs_restating_other_logs(self):
        pm = de.V4_POOL_MANAGER
        pool_collect = lambda i, a0: dict(address=POOL_A, logIndex=hex(i), data="0x" + word(int(BOT, 16)) + word(a0) + word(3),
                                          topics=[de.topic("Collect(address,address,int24,int24,uint128,uint128)"),
                                                  addr_topic(OTHER), "0x" + word(-10), "0x" + word(10)])
        npm = lambda i, a0: side_log(i, "Collect(uint256,address,uint256,uint256)", address=OTHER, topics=["0x" + word(42)],
                                     data="0x" + word(int(BOT, 16)) + word(a0) + word(3))
        nft = lambda i, src, dst: dict(address=OTHER, logIndex=hex(i), data="0x",
                                       topics=[TRANSFER, addr_topic(src), addr_topic(dst), "0x" + word(42)])
        withdraw = side_log(5, "Withdraw(address,address,uint256,uint128)", address=VAULT,
                            topics=[addr_topic(BOT), addr_topic(BOT), "0x" + word(42)], data="0x" + word(1000))
        claim = lambda i, to, amount: dict(address=pm, logIndex=hex(i), data="0x" + word(int(HOOK, 16)) + word(amount),
                                           topics=[de.ERC6909_TRANSFER, addr_topic(de.ZERO), addr_topic(to), addr_topic(TKN)])
        accrued = lambda i, shares: side_log(i, "FeeAccrued(address,address,uint256,uint256,uint256,uint256)", address=OTHER,
                                             topics=[addr_topic(VAULT), addr_topic(TKN)],
                                             data="0x" + word(100) + "".join(word(x) for x in shares))
        fee = lambda i, f0, f1: side_log(i, "HookFee(bytes32,address,uint128,uint128)", address=HOOK,
                                         topics=["0x" + "22" * 32, addr_topic(BOT)], data="0x" + word(f0) + word(f1))
        c = de.classify_logs([pool_collect(0, 7), npm(1, 7), nft(4, VAULT, BOT), withdraw, claim(6, OTHER, 100),
                              accrued(7, (20, 30, 50)), fee(8, 100, 0)])
        self.assertEqual(c["unidentified"], [u for u in c["unidentified"] if u["log_index"] == 6])  # the claim itself stays
        self.assertEqual(sorted(k["name"] for k in c["known_side"]),
                         ["CLGauge Withdraw restating log 4", "FeeSplitter FeeAccrued restating log 6",
                          "IndexHook HookFee restating log 6", "NonfungiblePositionManager Collect restating log 0"])
        c = de.classify_logs([pool_collect(0, 7), npm(1, 8), npm(2, 7), npm(3, 7), nft(4, BOT, VAULT), withdraw,
                              claim(6, BOT, 100), accrued(7, (20, 30, 49)), fee(8, 100, 1)])
        # amount differs, a second Collect for one pool Collect, the NFT went the other way, claim to someone else,
        # shares not adding up, both fee sides set
        self.assertEqual([u["log_index"] for u in c["unidentified"] if u["log_index"] != 6], [1, 3, 5, 7, 8])


TKN2, TKN3, POOL_C, POOL_D, FEE_SINK = "0x" + "2b" * 20, "0x" + "3c" * 20, "0x" + "c3" * 20, "0x" + "d4" * 20, \
    "0x" + "fe" * 20


def without(*names):
    return ALL - set(names)


def pool_tokens(chain, pool, token0, token1, sqrt=2**96):
    chain.put("eth_call", [dict(to=pool, data=de.TOKEN0), hex(TO_BLOCK)], "0x" + word(int(token0, 16)))
    chain.put("eth_call", [dict(to=pool, data=de.TOKEN1), hex(TO_BLOCK)], "0x" + word(int(token1, 16)))
    chain.put("eth_getLogs", [dict(address=pool, fromBlock=hex(BLOCK), toBlock=hex(BLOCK))], [])
    chain.put("eth_call", [dict(to=pool, data=de.FEE), hex(BLOCK - 1)], "0x" + word(3000))
    chain.put("eth_call", [dict(to=pool, data=de.SLOT0), hex(BLOCK - 1)], "0x" + word(sqrt) + word(0) * 6)


def claim(i, sender, recipient, currency, amount, caller=BOT):
    """V4 PoolManager ERC-6909 Transfer(from, to, id; caller, amount)."""
    return dict(address=PM, topics=[de.ERC6909_TRANSFER, addr_topic(sender), addr_topic(recipient),
                                    "0x" + word(int(currency, 16))],
                data="0x" + word(int(caller, 16)) + word(amount), logIndex=hex(i))


class V3RuleTests(unittest.TestCase):
    """direct-evidence-v3 rules (review of 114 random300 transactions, 2026-12-04). Each test also runs the case with
    the rule switched off and expects the v2 judgement."""

    def status(self, chain, rules):
        return assess(chain, rules=rules)[0]["status"]

    # --- switches ------------------------------------------------------------------------------
    def test_rules_switch_by_name_or_letter(self):
        self.assertEqual(de.v3_rules(), ALL)
        self.assertEqual(de.v3_rules([""]), ALL)
        self.assertEqual(de.v3_rules(["A", " no_cycle_non_market_events"]), without("aerodrome_pool_fee",
                                                                                     "no_cycle_non_market_events"))
        self.assertEqual(de.v3_rules(["D", "E"]), without("v4_claims_as_transfers", "destination_not_judged"))
        self.assertEqual(de.v3_rules(["all"]), frozenset())
        with self.assertRaises(ValueError):
            de.v3_rules(["Z"])
        with self.assertRaises(ValueError):  # claims read as transfers need destination_not_judged
            de.v3_rules(["E"])
        self.assertEqual((de.version(ALL), de.version(frozenset())), ("direct-evidence-v3", "direct-evidence-v2"))
        self.assertEqual(de.Verifier(None, TO_BLOCK).rules, frozenset())  # reused by other modules: v2 behaviour

    # --- A aerodrome_pool_fee ------------------------------------------------------------------
    def aero_case(self, fee_log=True, fee_sent=150, fee_stated=150):
        """Pool B is an aerodrome_v2 pool: it takes 500,000 TKN (fee included), pays 1.1M WETH and forwards the fee in
        TKN to its fee contract, stating it in its own Fees log."""
        logs = first_leg() + [
            transfer(3, TKN, BOT, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, BOT, 1_100_000),
            transfer(5, TKN, POOL_B, FEE_SINK, fee_sent),
            dict(address=POOL_B, topics=[de.AERO_V2, addr_topic(BOT), addr_topic(BOT)],
                 data="0x" + "".join(word(v) for v in (0, 500_000, 1_100_000, 0)), logIndex=hex(7))]
        if fee_log:
            logs.append(dict(address=POOL_B, topics=[de.AERO_FEES, addr_topic(BOT)],
                             data="0x" + word(0) + word(fee_stated), logIndex=hex(6)))
        chain = Chain(logs)
        pool_a_price(chain)
        chain.put("eth_call", [dict(to=POOL_B, data=de.STABLE), hex(TO_BLOCK)], "0x" + word(0))
        chain.put("eth_call", [dict(to=POOL_B, data=de.GET_RESERVES), hex(BLOCK - 1)],
                  "0x" + word(100_000_000) + word(44_819_000) + word(0))
        return chain

    def test_aerodrome_fee_forward_is_part_of_the_pool_boundary(self):
        record, _ = assess(self.aero_case(), rules=ALL)
        self.assertEqual(record["unexplained_transfers"], [])
        self.assertNotIn("delivered_outside", record)
        self.assertEqual((record["net_profit_start_token"], record["status"]), (str(100_000 - 100), "arbitrage_validated"))
        self.assertEqual(self.status(self.aero_case(), without("aerodrome_pool_fee")), "hold")
        self.assertEqual(self.status(self.aero_case(), frozenset()), "hold")

    def test_aerodrome_fee_needs_the_pools_own_matching_fees_log(self):
        for kw in (dict(fee_log=False), dict(fee_stated=149), dict(fee_sent=151)):
            record, _ = assess(self.aero_case(**kw), rules=ALL)
            self.assertNotEqual(record["gates"]["complete_cash_flow"]["status"], "met", kw)
            self.assertEqual(record["status"], "hold", kw)

    # --- B pool_overpaid_dust ------------------------------------------------------------------
    def overpaid_logs(self, paid=1_000_100, sent=500_000):
        return [transfer(0, de.WETH, BOT, POOL_A, paid), transfer(1, TKN, POOL_A, BOT, sent),
                v3_swap(2, POOL_A, 1_000_000, -500_000)] + arbitrage_logs()[3:]

    def test_pool_paid_slightly_more_than_its_swap_keeps_an_exact_boundary(self):
        record, _ = assess(Chain(self.overpaid_logs()), rules=ALL)
        self.assertEqual(record["unexplained_transfers"], [])
        # the 100 wei surplus left the subject: it is a cost, not hidden
        self.assertEqual((record["net_profit_start_token"], record["status"]),
                         (str(100_000 - 100 - 100), "arbitrage_validated"))
        self.assertEqual(self.status(Chain(self.overpaid_logs()), without("pool_overpaid_dust")), "hold")
        self.assertEqual(self.status(Chain(self.overpaid_logs()), frozenset()), "hold")

    def test_pool_overpaid_beyond_tolerance_or_overpaying_stays_unexplained(self):
        for kw in (dict(paid=1_000_000 + 1_001), dict(paid=1_000_000 + 11_000), dict(paid=1_000_000, sent=500_001)):
            record, _ = assess(Chain(self.overpaid_logs(**kw)), rules=ALL)
            self.assertNotEqual(record["gates"]["complete_cash_flow"]["status"], "met", kw)
            self.assertEqual(record["status"], "hold", kw)
        swaps = [dict(kind="v3_compatible", emitter=POOL_A, token_in=de.WETH, token_out=TKN, amount_in=1_000_000,
                      amount_out=500_000)]
        boundary = lambda paid: de.market_boundaries(de.classify_logs(self.overpaid_logs(paid)), swaps,
                                                     rules=ALL)[0][POOL_A]
        self.assertEqual([boundary(p) for p in (1_000_000, 1_001_000, 1_001_001, 999_999)], [True, True, False, False])

    # --- C residual_dust -----------------------------------------------------------------------
    def residual_logs(self, kept):
        return [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, kept),
                v3_swap(2, POOL_A, 1_000_000, -kept)] + arbitrage_logs()[3:]

    def test_leftover_dust_counts_as_closed_and_is_valued_zero(self):
        record, _ = assess(Chain(self.residual_logs(500_001)), rules=ALL)
        self.assertEqual(record["residual_dust"], {TKN: "1"})
        self.assertIn("rule residual_dust", record["gates"]["same_asset_quantity"]["detail"])
        self.assertEqual((record["net_profit_start_token"], record["status"]), (str(100_000 - 100), "arbitrage_validated"))
        self.assertEqual(self.status(Chain(self.residual_logs(500_001)), without("residual_dust")), "not_arbitrage")
        self.assertEqual(self.status(Chain(self.residual_logs(500_001)), frozenset()), "not_arbitrage")

    def test_leftover_above_tolerance_or_negative_is_not_dust(self):
        for kept in (501_000, 499_999):  # 0.2% of the flow kept; 1 TKN more spent than received
            record, _ = assess(Chain(self.residual_logs(kept)), rules=ALL)
            self.assertNotIn("residual_dust", record, kept)
            self.assertEqual(record["gates"]["same_asset_quantity"]["status"], "not_met", kept)

    # --- D v4_claims_as_transfers (with E) -----------------------------------------------------
    def claim_case(self, recipient=BOT, sqrt=2**96 * 9 // 20, caller=BOT, second_leg=None):
        """WETH -> TKN on V3 pool A, TKN -> WETH on a V4 WETH/TKN pool whose output is minted as an ERC-6909 claim
        (second_leg: logs 3-4 replacing the TKN payment and the claim)."""
        chain = Chain([])
        raw = bytes.fromhex("".join(word(v) for v in (int(de.WETH, 16), int(TKN, 16), 3000, 60, int(HOOK, 16))))
        pool_id = "0x" + de.keccak256(raw).hex()
        data = "0x" + de.keccak256(b"poolKeys(bytes25)").hex()[:8] + pool_id[2:52] + "0" * 14
        chain.put("eth_call", [dict(to=de.V4_POSITION_MANAGER, data=data), hex(TO_BLOCK)], "0x" + raw.hex())
        chain.put("eth_getLogs", [dict(address=PM, topics=[de.V4_SWAP, pool_id], fromBlock=hex(BLOCK),
                                       toBlock=hex(BLOCK))], [])
        chain.put("eth_call", [dict(to=de.V4_STATE_VIEW, data=de.V4_GET_SLOT0 + pool_id[2:]), hex(BLOCK - 1)],
                  "0x" + word(sqrt) + word(0) * 3)
        logs = first_leg() + (second_leg or [transfer(3, TKN, BOT, PM, 500_000),
                                             claim(4, de.ZERO, recipient, de.WETH, 1_100_000, caller)]) + \
            [v4_swap(5, pool_id, 1_100_000, -500_000)]
        chain.answers.update(Chain(logs).answers)
        pool_a_price(chain)
        return chain

    def test_claim_minted_to_the_bot_closes_the_cycle(self):
        record, _ = assess(self.claim_case(), rules=ALL)
        self.assertEqual(record["events"]["unidentified"], [])
        self.assertEqual(record["net_token_deltas"], {de.WETH: "100000"})
        self.assertEqual(record["status"], "arbitrage_validated")
        self.assertEqual(self.status(self.claim_case(), without("v4_claims_as_transfers", "destination_not_judged")),
                         "hold")
        self.assertEqual(self.status(self.claim_case(), frozenset()), "hold")

    def test_claim_minted_to_an_outside_address_joins_by_destination_not_judged(self):
        record, _ = assess(self.claim_case(recipient=RECIP), rules=ALL)
        self.assertEqual(record["subject"]["profit_recipients"], {RECIP: "destination_not_judged"})
        self.assertEqual(record["status"], "arbitrage_validated")

    def test_claim_to_the_subject_counts_whoever_called(self):
        # e.g. minted through a public router: the claim is still the subject's balance
        record, _ = assess(self.claim_case(caller=OTHER), rules=ALL)
        self.assertEqual((record["net_token_deltas"], record["status"]), ({de.WETH: "100000"}, "arbitrage_validated"))
        self.assertNotIn("market_side_claims", record)

    def test_claim_at_a_hard_linked_recipients_call_is_the_subjects(self):
        # The recipient is hard-coded in the called contract and had the claim minted to itself: it is linked first
        # (hard evidence), so the claim is the subject's own, not the market's.
        chain = self.claim_case(recipient=RECIP, caller=RECIP)
        chain.put("eth_getCode", [BOT, hex(BLOCK)], "0x73" + RECIP[2:] + "60")
        record, _ = assess(chain, rules=ALL)
        self.assertEqual(record["subject"]["profit_recipients"], {RECIP: "hardcoded_in_called_code"})
        self.assertNotIn("market_side_claims", record)
        self.assertEqual((record["net_token_deltas"], record["status"]), ({de.WETH: "100000"}, "arbitrage_validated"))
        # No hard evidence and the caller is no V4 hook: not the subject's profit, but value left to an unlinked
        # party, so the apparent loss is not final.
        record, _ = assess(self.claim_case(recipient=RECIP, caller=RECIP), rules=ALL)
        self.assertEqual([(c["recipient"], c["caller_is_v4_hook"]) for c in record["market_side_claims"]], [(RECIP, False)])
        self.assertNotIn("profit_recipients", record["subject"])
        self.assertEqual((record["gates"]["net_profit"]["status"], record["status"]), ("not_met", "hold"))

    def hook_fee_case(self, to_bot, take):
        """The V4 swap states 1.1M WETH out; the PoolManager pays the bot `to_bot` by Transfer and the hook (caller)
        mints its take as a claim to its own fee wallet: 1.1M = to_bot + take (v3_online 0x40afea37..., in USDC)."""
        second = [transfer(3, TKN, BOT, PM, 500_000), dict(transfer(4, de.WETH, PM, BOT, to_bot), logIndex=hex(4)),
                  dict(claim(6, de.ZERO, FEE_SINK, de.WETH, take, caller=HOOK), logIndex=hex(6))]
        return self.claim_case(second_leg=second)

    def test_hook_fee_claim_is_the_markets_not_profit(self):
        record, _ = assess(self.hook_fee_case(1_090_000, 10_000), rules=ALL)
        self.assertNotIn("profit_recipients", record["subject"])
        self.assertNotIn("delivered_outside", record)
        self.assertEqual(record["market_side_claims"], [dict(log_index=6, token=de.WETH, caller=HOOK, recipient=FEE_SINK,
                                                             amount="10000", caller_is_v4_hook=True)])
        self.assertEqual(record["gates"]["complete_cash_flow"]["status"], "met")  # PoolManager net = swap amounts
        self.assertEqual((record["net_profit_start_token"], record["status"]), (str(90_000 - 100), "arbitrage_validated"))

    def test_hook_fee_larger_than_the_gap_makes_it_a_loss(self):
        # Counted as the subject's (fee wallet joined), the 101,000 take would have shown +100,000; it is a loss, and
        # final: the hook of the swap is the caller, so nothing left to an unlinked party.
        record, _ = assess(self.hook_fee_case(999_000, 101_000), rules=ALL)
        self.assertNotIn("profit_recipients", record["subject"])
        self.assertEqual(record["net_token_deltas"], {de.WETH: "-1000"})
        self.assertEqual(record["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(record["status"], "not_arbitrage")
        self.assertEqual(self.status(self.hook_fee_case(999_000, 101_000), frozenset()), "hold")  # v2: claim undecoded

    def test_native_eth_or_malformed_claim_stays_unidentified(self):
        for currency in (de.ZERO, "0x01" + "00" * 20):  # id 0 (native ETH); id of 2**160 is no address
            log = dict(claim(0, de.ZERO, BOT, "0x00", 5), topics=claim(0, de.ZERO, BOT, "0x00", 5)["topics"][:3]
                       + ["0x" + word(int(currency, 16))])
            c = de.classify_logs([log], v4_claims=True)
            self.assertEqual((c["transfers"], len(c["unidentified"])), ([], 1), currency)
        c = de.classify_logs([claim(0, BOT, de.ZERO, TKN, 5)], v4_claims=True)  # burn: paid to the PoolManager
        self.assertEqual((c["transfers"][0]["sender"], c["transfers"][0]["recipient"]), (BOT, PM))

    # --- E destination_not_judged --------------------------------------------------------------
    def outside_logs(self, kept=500_000):
        return [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, TKN, POOL_A, BOT, kept),
                v3_swap(2, POOL_A, 1_000_000, -kept),
                transfer(3, TKN, BOT, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, OTHER, 1_100_000),
                v3_swap(5, POOL_B, -1_100_000, 500_000)]

    def test_other_cycle_token_paid_to_a_pure_receiver_is_a_cost(self):
        logs = self.residual_logs(500_100) + [transfer(6, TKN, BOT, RECIP, 100)]
        record, _ = assess(Chain(logs), rules=ALL)
        self.assertEqual(record["payouts_as_cost"], [6])
        self.assertNotIn("profit_recipients", record["subject"])
        self.assertEqual((record["net_profit_start_token"], record["status"]), (str(100_000 - 100), "arbitrage_validated"))
        self.assertEqual(self.status(Chain(logs), without("destination_not_judged", "v4_claims_as_transfers")), "hold")
        self.assertEqual(self.status(Chain(logs), frozenset()), "hold")

    def test_receiver_that_also_sends_is_not_joined(self):
        logs = self.outside_logs() + [transfer(6, TKN2, OTHER, RECIP, 5)]
        record, _ = assess(Chain(logs), rules=ALL)
        self.assertNotIn("profit_recipients", record["subject"])
        self.assertEqual(record["status"], "hold")

    def test_joined_receiver_with_another_token_left_stays_pending(self):
        record, _ = assess(Chain(self.outside_logs(kept=600_000)), rules=ALL)
        self.assertEqual(record["subject"]["profit_recipients"], {OTHER: "destination_not_judged"})
        self.assertEqual(record["gates"]["same_asset_quantity"]["status"], "pending")
        self.assertEqual(record["status"], "hold")

    def test_joined_receiver_profit_is_capped_at_the_primary_cycle_surplus(self):
        # Two WETH cycles: A/B pays the bot (surplus 100,000); C/D pays an outside receiver 50,000 more. The receiver
        # joins, but only the primary cycle's surplus counts.
        logs = arbitrage_logs() + [
            transfer(6, de.WETH, BOT, POOL_C, 1_000_000), transfer(7, TKN, POOL_C, BOT, 500_000),
            v3_swap(8, POOL_C, 1_000_000, -500_000),
            transfer(9, TKN, BOT, POOL_D, 500_000), transfer(10, de.WETH, POOL_D, RECIP, 1_050_000),
            v3_swap(11, POOL_D, -1_050_000, 500_000)]
        chain = Chain(logs)
        for pool in (POOL_C, POOL_D):
            pool_tokens(chain, pool, de.WETH, TKN, sqrt=2**96 // 2)
        record, _ = assess(chain, rules=ALL)
        self.assertEqual(record["subject"]["profit_recipients"], {RECIP: "destination_not_judged"})
        self.assertEqual(record["profit_capped"], dict(observed="150000", cycle_surplus="100000"))
        self.assertEqual(record["net_profit_start_token"], str(100_000 - 100))

    # --- H no_cycle_non_market_events ----------------------------------------------------------
    def no_cycle_logs(self, emitter):
        return first_leg() + [dict(address=emitter, topics=["0x" + "49" * 32], data="0x", logIndex=hex(3))]

    def test_entrypoint_event_without_a_cycle_does_not_keep_it_open(self):
        entrypoint = next(iter(sorted(ENTRYPOINTS)))
        for emitter in (entrypoint, BOT, OTHER):  # EntryPoint, the subject, a contract in no Transfer
            record, _ = assess(Chain(self.no_cycle_logs(emitter)), rules=ALL)
            self.assertEqual((record["reasons"], record["status"]), (["no_closed_cycle"], "not_arbitrage"), emitter)
            self.assertEqual(self.status(Chain(self.no_cycle_logs(emitter)), without("no_cycle_non_market_events")),
                             "hold")
            self.assertEqual(self.status(Chain(self.no_cycle_logs(emitter)), frozenset()), "hold")

    def test_unidentified_event_of_a_transfer_party_keeps_it_open(self):
        for emitter in (POOL_A, TKN):
            self.assertEqual(self.status(Chain(self.no_cycle_logs(emitter)), ALL), "hold", emitter)
        claim_like = dict(self.no_cycle_logs(OTHER)[-1], topics=[next(iter(sorted(de.TOKEN_MOVING_EVENTS)))])
        self.assertEqual(self.status(Chain(first_leg() + [claim_like]), ALL), "hold")

    # --- offline cache miss ---------------------------------------------------------------------
    def test_offline_cache_miss_leaves_the_gate_pending(self):
        _, cache = assess(Chain(arbitrage_logs()), rules=ALL)
        src = de.Source(cache, offline=True)
        _, body = src.path("eth_getBalance", [BOT, hex(BLOCK)])
        body.unlink()
        with self.assertRaises(de.CacheMiss):  # default: a miss stops the run, as before
            de.Verifier(src, TO_BLOCK, ALL).assess(TX)
        record = de.Verifier(src, TO_BLOCK, ALL, miss_as_pending=True).assess(TX)
        self.assertEqual(record["offline_cache_misses"], [dict(method="eth_getBalance", params=[BOT, hex(BLOCK)])])
        self.assertEqual(record["native_reconciliation"]["status"], "pending")
        self.assertIn("offline cache miss", record["native_reconciliation"]["reason"])
        self.assertEqual(record["status"], "hold")
        self.assertTrue(str(de.CacheMiss("eth_call", [])).startswith("Offline cache miss"))

    # --- usdc_valuation (report only) ------------------------------------------------------------
    def test_usdc_block_values_profit_and_gas_with_its_price_basis(self):
        record, _ = assess(Chain(arbitrage_logs()), rules=ALL)
        per_raw = REF_PER_WEI / 10**6
        usdc = record["usdc"]
        self.assertEqual(usdc["start_profit_usdc"], de.decimal(100_000 * per_raw))
        self.assertEqual(usdc["gas_usdc"], de.decimal(100 * per_raw))
        self.assertEqual(usdc["net_usdc"], de.decimal((100_000 - 100) * per_raw))
        self.assertEqual((usdc["other_tokens_usdc"], usdc["unpriced"]), ({}, []))
        self.assertEqual(usdc["price_basis"], dict(usdc="1 (unit of account)", source="uniswap_v3_slot0",
                                                   pool=de.ETH_USDC_POOL, block=BLOCK - 1,
                                                   usdc_per_eth=de.decimal(REF_PER_WEI * 10**12), paths={}))
        self.assertNotIn("net_usdc_uncertain", usdc)
        plain, _ = assess(Chain(arbitrage_logs()), rules=without("usdc_valuation"))
        self.assertNotIn("usdc", plain)
        self.assertEqual((plain["gates"], plain["status"]), (record["gates"], record["status"]))  # judgement unchanged

    def test_other_start_token_is_priced_through_this_transactions_swaps(self):
        # TKN -> WETH on pool A (2 WETH per TKN), WETH -> TKN on pool B: 50,000 TKN gained.
        logs = [transfer(0, TKN, BOT, POOL_A, 500_000), transfer(1, de.WETH, POOL_A, BOT, 1_000_000),
                v3_swap(2, POOL_A, -1_000_000, 500_000),
                transfer(3, de.WETH, BOT, POOL_B, 1_000_000), transfer(4, TKN, POOL_B, BOT, 550_000),
                v3_swap(5, POOL_B, 1_000_000, -550_000)]
        record, _ = assess(Chain(logs), rules=ALL)
        usdc = record["usdc"]
        self.assertEqual(usdc["start_token"], TKN)
        self.assertEqual(usdc["price_basis"]["paths"], {TKN: dict(to=de.WETH, log_indices=[2], rate="2")})
        self.assertEqual(usdc["start_profit_usdc"], de.decimal(50_000 * 2 * REF_PER_WEI / 10**6))
        self.assertEqual(usdc["net_usdc"], de.decimal((100_000 - 100) * REF_PER_WEI / 10**6))
        self.assertEqual(record["gates"]["net_profit"]["status"], "pending")  # pass rule unchanged: no gas conversion

    def test_eth_without_the_reference_price_is_not_priced_through_swaps(self):
        # WETH -> USDC on pool A, USDC -> WETH on pool B: an in-transaction WETH/USDC rate exists, but ETH is priced by
        # the reference pool only; with its slot0 missing (offline) nothing in ETH is valued.
        logs = [transfer(0, de.WETH, BOT, POOL_A, 1_000_000), transfer(1, de.USDC, POOL_A, BOT, 500_000),
                v3_swap(2, POOL_A, 1_000_000, -500_000),
                transfer(3, de.USDC, BOT, POOL_B, 500_000), transfer(4, de.WETH, POOL_B, BOT, 1_100_000),
                v3_swap(5, POOL_B, -1_100_000, 500_000)]
        chain = Chain(logs)
        for pool, sqrt in ((POOL_A, 2**96 // 2), (POOL_B, 2**96 * 9 // 20)):
            pool_tokens(chain, pool, de.WETH, de.USDC, sqrt)
        record, cache = assess(chain, rules=ALL)
        self.assertEqual(record["usdc"]["net_usdc"], de.decimal((100_000 - 100) * REF_PER_WEI / 10**6))
        src = de.Source(cache, offline=True)
        src.path("eth_call", [dict(to=de.ETH_USDC_POOL, data=de.SLOT0), hex(BLOCK - 1)])[1].unlink()
        record = de.Verifier(src, TO_BLOCK, ALL, miss_as_pending=True).assess(TX)
        usdc = record["usdc"]
        self.assertEqual((usdc["start_token"], usdc["start_profit_usdc"], usdc["gas_usdc"], usdc["net_usdc"]),
                         (de.WETH, None, None, None))
        self.assertEqual((usdc["price_basis"]["source"], usdc["price_basis"]["paths"]), (None, {}))
        self.assertEqual(record["status"], "arbitrage_validated")  # WETH start: gas needs no price; judgement unchanged

    def test_start_token_without_a_path_leaves_net_usdc_null(self):
        logs = [transfer(0, TKN, BOT, POOL_C, 500_000), transfer(1, TKN2, POOL_C, BOT, 1_000_000),
                v3_swap(2, POOL_C, -1_000_000, 500_000),
                transfer(3, TKN2, BOT, POOL_D, 1_000_000), transfer(4, TKN, POOL_D, BOT, 550_000),
                v3_swap(5, POOL_D, 1_000_000, -550_000)]
        chain = Chain(logs)
        for pool in (POOL_C, POOL_D):
            pool_tokens(chain, pool, TKN2, TKN)
        usdc = assess(chain, rules=ALL)[0]["usdc"]
        self.assertEqual((usdc["start_token"], usdc["start_profit_usdc"], usdc["net_usdc"]), (TKN, None, None))
        self.assertEqual(usdc["gas_usdc"], de.decimal(100 * REF_PER_WEI / 10**6))

    def test_unpriced_leftover_counts_zero_and_flags_a_possible_sign_change(self):
        # Besides the WETH cycle, the bot swaps 10 TKN3 for 20 TKN2 on pool C: neither reaches USDC or WETH.
        logs = arbitrage_logs() + [transfer(6, TKN3, BOT, POOL_C, 10), transfer(7, TKN2, POOL_C, BOT, 20),
                                   v3_swap(8, POOL_C, -20, 10)]
        chain = Chain(logs)
        pool_tokens(chain, POOL_C, TKN2, TKN3)
        record, _ = assess(chain, rules=ALL)
        usdc = record["usdc"]
        self.assertEqual(usdc["unpriced"], [dict(token=TKN2, raw="20"), dict(token=TKN3, raw="-10")])
        self.assertEqual(usdc["net_usdc"], de.decimal((100_000 - 100) * REF_PER_WEI / 10**6))
        self.assertTrue(usdc["net_usdc_uncertain"])  # TKN3 spent could be worth more than the profit
        self.assertEqual(record["status"], "not_arbitrage")  # judgement unchanged (other tokens kept)

    def test_swap_path_prefers_fewest_hops_and_reads_both_directions(self):
        swaps = [dict(token_in=TKN2, token_out=TKN, amount_in=4, amount_out=2, log_index=1),
                 dict(token_in=de.WETH, token_out=TKN, amount_in=10, amount_out=5, log_index=2),
                 dict(token_in=TKN2, token_out=de.USDC, amount_in=1, amount_out=3, log_index=3)]
        self.assertEqual(de.swap_path(TKN, swaps, {de.WETH, de.USDC}), (de.WETH, Fraction(2), [2]))
        self.assertEqual(de.swap_path(TKN2, swaps, {de.WETH, de.USDC}), (de.USDC, Fraction(3), [3]))
        self.assertIsNone(de.swap_path(TKN3, swaps, {de.WETH, de.USDC}))


class AllRulesOffReproducesV2(unittest.TestCase):
    """With every v3 rule off, random300 from the response cache (offline) gives the v2 result the review suggestions
    were read from before v3 (review_items.NEW_LAYER_RUN, which still fixes the added review layer): the same episodes
    and summary. With every rule on it gives the v3 result the suggestions and the screen read now (review_items.SUGGEST_RUN)."""

    def check(self, run, rules):
        import review_items
        de_dir = next((b / "radius-data" / "direct_evidence" for b in Path(__file__).resolve().parents
                       if (b / "radius-data" / "direct_evidence" / "cache" / "responses").is_dir()), None)
        if de_dir is None or not (de_dir / run / "results.json").exists():
            self.skipTest("radius-data/direct_evidence not available")
        saved = json.loads((de_dir / run / "results.json").read_text())
        targets_path = de_dir / "targets_random300.json"
        self.assertEqual(de.digest(targets_path.read_bytes()), saved["targets_sha256"])
        src = de.Source(de_dir / "cache", offline=True)
        episodes, frames = de.run(src, json.loads(targets_path.read_text()), saved["n_per_target"], saved["to_block"],
                                  progress=None, rules=rules)
        self.assertEqual(src.requests, 0)
        self.assertEqual(de.version(rules), saved["verifier"])
        self.assertEqual(de.summarize(episodes, frames), saved["summary"])
        self.assertEqual(json.loads(de.encoded(episodes)), saved["episodes"])

    def test_random300_matches_the_previous_suggestion_run(self):
        import review_items
        self.check(review_items.NEW_LAYER_RUN, de.v3_rules(["all"]))

    def test_random300_all_rules_matches_the_suggestion_run(self):
        import review_items
        self.check(review_items.SUGGEST_RUN, de.ALL_V3_RULES)

if __name__ == "__main__":
    unittest.main()
