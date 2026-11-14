"""Liquidation verifier: synthetic receipts only (no real addresses), plus the address-stage link in screen_scoring."""
import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import direct_evidence as de
import liquidation as lq
from pipeline import TRANSFER, encoded
from screen_scoring import apply, liquidation_episodes, score

EOA, BOT, OTHER, BORROWER = "0x" + "e0" * 20, "0x" + "c0" * 20, "0x" + "0d" * 20, "0x" + "b0" * 20
TKN = "0x" + "7a" * 20                     # debt token, 6 decimals, 1 USD
POOL, PROVIDER, ORACLE = "0x" + "a0" * 20, "0x" + "a1" * 20, "0x" + "a2" * 20
ATOKEN_DEBT, ATOKEN_COLL, VDEBT = "0x" + "a3" * 20, "0x" + "a4" * 20, "0x" + "a5" * 20
CDEBT, CCOLL, COMPTROLLER, CORACLE = "0x" + "c1" * 20, "0x" + "c2" * 20, "0x" + "c3" * 20, "0x" + "c4" * 20
MORACLE, MARKET_ID = "0x" + "d1" * 20, "0x" + "ab" * 32
TX = "0x" + "11" * 32
BLOCK, TO_BLOCK, GAS = 1000, 2000, 100
ETH = 10**18
REVERT = dict(code=-32000, message="execution reverted")


def word(value):
    return f"{value % 2**256:064x}"


def addr_word(address):
    return address[2:].rjust(64, "0")


def addr_topic(address):
    return "0x" + addr_word(address)


def log(i, address, topics, values):
    return dict(address=address, topics=topics, logIndex=hex(i),
                data="0x" + "".join(addr_word(v) if isinstance(v, str) else word(v) for v in values))


def transfer(i, token, sender, recipient, amount):
    return log(i, token, [TRANSFER, addr_topic(sender), addr_topic(recipient)], [amount])


def aave_call(i, collateral, debt, debt_amount, collateral_amount, liquidator=BOT, receive_atoken=0):
    return log(i, POOL, [lq.AAVE_LIQUIDATION, addr_topic(collateral), addr_topic(debt), addr_topic(BORROWER)],
               [debt_amount, collateral_amount, liquidator, receive_atoken])


def aave_logs(debt_amount=2000 * 10**6, collateral_amount=105 * ETH // 100, liquidator=BOT, extra=()):
    """BOT repays 2000 TKN (= 1 ETH at the oracle) and receives 1.05 WETH of collateral."""
    return [transfer(0, de.WETH, ATOKEN_COLL, liquidator, collateral_amount),
            transfer(1, TKN, liquidator, ATOKEN_DEBT, debt_amount),
            log(2, POOL, [de.topic("ReserveDataUpdated(address,uint256,uint256,uint256,uint256,uint256)"),
                          addr_topic(TKN)], [0, 0, 0, 0, 0]),
            aave_call(3, de.WETH, TKN, debt_amount, collateral_amount, liquidator), *extra]


class Chain:
    """Synthetic JSON-RPC answers keyed by (method, params). An eth_call nobody set reverts; other gaps raise."""

    def __init__(self, logs, gas_used=GAS, eoa_before=ETH, eoa_after=None):
        self.answers = {}
        self.put("eth_getTransactionReceipt", [TX], dict(
            transactionHash=TX, blockNumber=hex(BLOCK), transactionIndex="0x3", status="0x1", gasUsed=hex(gas_used),
            effectiveGasPrice="0x1", l1Fee="0x0", logs=logs, **{"from": EOA, "to": BOT}))
        self.put("eth_getBlockByNumber", [hex(BLOCK), True], dict(number=hex(BLOCK), transactions=[
            {"hash": TX, "from": EOA, "to": BOT}]))
        for account, before, after in ((EOA, eoa_before, eoa_before - gas_used if eoa_after is None else eoa_after),
                                       (BOT, 0, 0)):
            self.put("eth_getBalance", [account, hex(BLOCK - 1)], hex(before))
            self.put("eth_getBalance", [account, hex(BLOCK)], hex(after))
        for token, decimals in ((TKN, 6), (de.WETH, 18)):
            self.call(token, "decimals()", TO_BLOCK, word(decimals))
        # Aave: reserves, aToken underlyings, oracle (USD 1e8): TKN 1, WETH 2000
        for asset, atoken in ((TKN, ATOKEN_DEBT), (de.WETH, ATOKEN_COLL)):
            reserve = [0] * 15
            reserve[8], reserve[10] = int(atoken, 16), int(VDEBT, 16)
            self.call(POOL, "getReserveData(address)", BLOCK - 1, "".join(word(v) for v in reserve), arg=asset)
            self.call(atoken, "UNDERLYING_ASSET_ADDRESS()", TO_BLOCK, addr_word(asset))
        self.call(POOL, "ADDRESSES_PROVIDER()", BLOCK - 1, addr_word(PROVIDER))
        self.call(PROVIDER, "getPriceOracle()", BLOCK - 1, addr_word(ORACLE))
        self.call(ORACLE, "getAssetPrice(address)", BLOCK - 1, word(10**8), arg=TKN)
        self.call(ORACLE, "getAssetPrice(address)", BLOCK - 1, word(2000 * 10**8), arg=de.WETH)
        # Compound V2: CDEBT lends TKN, CCOLL lends WETH; oracle USD x 1e36 per raw unit
        for ctoken, under in ((CDEBT, TKN), (CCOLL, de.WETH)):
            self.call(ctoken, "underlying()", TO_BLOCK, addr_word(under))
            self.call(ctoken, "comptroller()", TO_BLOCK, addr_word(COMPTROLLER))
        self.call(COMPTROLLER, "getAllMarkets()", TO_BLOCK, word(32) + word(2) + addr_word(CDEBT) + addr_word(CCOLL))
        self.call(COMPTROLLER, "oracle()", BLOCK - 1, addr_word(CORACLE))
        self.call(CORACLE, "getUnderlyingPrice(address)", BLOCK - 1, word(10**30), arg=CDEBT)
        self.call(CORACLE, "getUnderlyingPrice(address)", BLOCK - 1, word(2000 * 10**18), arg=CCOLL)
        self.call(CCOLL, "exchangeRateStored()", BLOCK - 1, word(2 * 10**26))
        # Morpho Blue: loan WETH, collateral TKN; price() = loan raw per collateral raw x 1e36 (1 TKN raw = 5e8 wei)
        self.call(lq.MORPHO_BLUE, "idToMarketParams(bytes32)", TO_BLOCK,
                  addr_word(de.WETH) + addr_word(TKN) + addr_word(MORACLE) + addr_word(OTHER) + word(86 * 10**16),
                  arg=MARKET_ID)
        self.call(MORACLE, "price()", BLOCK - 1, word(5 * 10**8 * 10**36))

    @staticmethod
    def key(method, params):
        return encoded([method, params])

    def put(self, method, params, result):
        self.answers[self.key(method, params)] = encoded(dict(jsonrpc="2.0", id=1, result=result)).encode()

    def call(self, to, signature, block, result_hex, arg=None):
        data = lq.SEL[signature] + (arg[2:].rjust(64, "0") if arg else "")
        self.put("eth_call", [dict(to=to, data=data), hex(block)], "0x" + result_hex)

    def __call__(self, request):
        key = self.key(request["method"], request["params"])
        if key in self.answers:
            return self.answers[key]
        if request["method"] == "eth_call":
            return encoded(dict(jsonrpc="2.0", id=1, error=REVERT)).encode()
        raise KeyError(key)


def episode(helpers=()):
    return dict(tx_hash=TX, timestamp="2026-11-01T00:00:00Z", status="liquidation", frame_address=EOA,
                subject=dict(eoa=EOA, contract=BOT, helpers=list(helpers)), events=dict(liquidation=[{}]))


def judge(chain, ep=None, cache=None):
    src = de.Source(cache or tempfile.mkdtemp(), transport=chain)
    return lq.Judge(src, TO_BLOCK).judge(ep or episode())


def statuses(record):
    return {k: record["gates"][k]["status"] for k in lq.GATE_ORDER}


class DecodeTests(unittest.TestCase):
    def test_aave_fields(self):
        liq = lq.decode_liquidation(aave_call(7, de.WETH, TKN, 5, 9))
        self.assertEqual((liq["protocol"], liq["liquidator"], liq["borrower"]), ("aave_v3", BOT, BORROWER))
        self.assertEqual((liq["debt"], liq["collateral"], liq["receive_atoken"]),
                         (dict(token=TKN, amount=5), dict(token=de.WETH, amount=9), False))

    def test_compound_and_morpho_fields(self):
        c = lq.decode_liquidation(log(1, CDEBT, [lq.COMPOUND_LIQUIDATION], [BOT, BORROWER, 7, CCOLL, 11]))
        self.assertEqual((c["protocol"], c["liquidator"], c["debt"], c["collateral"], c["seize_tokens"]),
                         ("compound_v2", BOT, dict(ctoken=CDEBT, amount=7), dict(ctoken=CCOLL), 11))
        m = lq.decode_liquidation(log(2, lq.MORPHO_BLUE, [lq.MORPHO_LIQUIDATION, MARKET_ID, addr_topic(BOT),
                                                          addr_topic(BORROWER)], [3, 1, 4, 0, 0]))
        self.assertEqual((m["protocol"], m["market_id"], m["debt"], m["collateral"]),
                         ("morpho_blue", MARKET_ID, dict(amount=3), dict(amount=4)))

    def test_morpho_layout_from_another_contract_is_not_decoded(self):
        m = lq.decode_liquidation(log(2, OTHER, [lq.MORPHO_LIQUIDATION, MARKET_ID, addr_topic(BOT),
                                                 addr_topic(BORROWER)], [3, 1, 4, 0, 0]))
        self.assertIsNone(m["protocol"])

    def test_nearest_transfer_prefers_the_closest_unused_match(self):
        ts = de.classify_logs([transfer(0, TKN, BOT, POOL, 5), transfer(4, TKN, BOT, POOL, 5),
                               transfer(9, TKN, BOT, POOL, 5)])["transfers"]
        self.assertEqual(lq.nearest_transfer(ts, set(), 5, TKN, BOT, POOL, 5)["log_index"], 4)
        self.assertEqual(lq.nearest_transfer(ts, {4}, 5, TKN, BOT, POOL, 5)["log_index"], 9)
        self.assertIsNone(lq.nearest_transfer(ts, set(), 5, TKN, BOT, POOL, 6))
        self.assertIsNone(lq.nearest_transfer(ts, set(), 5, TKN, BOT, POOL, max_amount=4))


class RuleTests(unittest.TestCase):
    def test_bonus_share_gate(self):
        self.assertEqual(lq.bonus_gate(Fraction(10), Fraction(8))[0], "met")      # gain below bonus: slippage, fees
        self.assertEqual(lq.bonus_gate(Fraction(7), Fraction(10))[0], "met")      # exactly 70%
        self.assertEqual(lq.bonus_gate(Fraction(6), Fraction(10))[0], "not_met")  # 40% came from elsewhere
        self.assertEqual(lq.bonus_gate(Fraction(0), Fraction(10))[0], "not_met")
        self.assertEqual(lq.bonus_gate(None, Fraction(10))[0], "pending")
        self.assertEqual(lq.bonus_gate(Fraction(5), None)[0], "pending")
        self.assertEqual(lq.bonus_gate(Fraction(5), Fraction(0))[0], "pending")

    def test_decide(self):
        g = lambda **over: {k: dict(status=over.get(k, "met")) for k in lq.GATE_ORDER}
        self.assertEqual(lq.decide(g()), "liquidation_validated")
        self.assertEqual(lq.decide(g(liquidation_event="not_met")), "liquidation_not_subject")
        self.assertEqual(lq.decide(g(net_profit="not_met", bonus_source="pending")), "liquidation_unprofitable")
        self.assertEqual(lq.decide(g(net_profit="not_met", bonus_source="pending"), value_left_unlinked=True), "hold")
        self.assertEqual(lq.decide(g(net_profit="not_met", complete_cash_flow="pending")), "hold")
        self.assertEqual(lq.decide(g(bonus_source="not_met")), "hold")
        self.assertEqual(lq.decide(g(alternatives="alternative_observed")), "hold")


class AaveTests(unittest.TestCase):
    def test_validated_with_oracle_values(self):
        r = judge(Chain(aave_logs()))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertEqual(set(statuses(r).values()), {"met"})
        liq, = r["liquidations"]
        self.assertEqual((liq["protocol"], liq["repay_log"], liq["seize_log"]), ("aave_v3", 1, 0))
        self.assertEqual((liq["debt_value_wei"], liq["collateral_value_wei"]), (str(ETH), str(105 * ETH // 100)))
        self.assertEqual(r["money"]["bonus_wei"], str(5 * ETH // 100))
        self.assertEqual(r["money"]["gross_wei"], str(5 * ETH // 100))   # collateral kept: gain = bonus
        self.assertEqual(r["money"]["net_wei"], str(5 * ETH // 100 - GAS))
        self.assertEqual((r["gas"]["l2_execution_wei"], r["gas"]["l1_data_wei"]), (str(GAS), "0"))
        self.assertIn("protocol_internal_events", r["rules_applied"])   # ReserveDataUpdated from the pool

    def test_liquidator_outside_the_subject(self):
        r = judge(Chain(aave_logs(liquidator=OTHER)))
        self.assertEqual(r["status"], "liquidation_not_subject")
        self.assertEqual(r["gates"]["liquidation_event"]["status"], "not_met")

    def test_unprofitable_after_gas(self):
        gas = 6 * ETH // 100
        r = judge(Chain(aave_logs(), gas_used=gas, eoa_before=ETH))
        self.assertEqual(r["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(r["status"], "liquidation_unprofitable")

    def test_gain_that_is_not_the_bonus_holds(self):
        # 0.5 WETH more arrives from an outside contract the logs cannot explain: cash flow pending, never validated
        r = judge(Chain(aave_logs(extra=[transfer(4, de.WETH, OTHER, BOT, ETH // 2)])))
        self.assertEqual(r["gates"]["complete_cash_flow"]["status"], "pending")
        self.assertEqual(r["status"], "hold")

    def test_wrong_reserve_token_is_not_recovered(self):
        logs = aave_logs()
        logs[1] = transfer(1, TKN, BOT, OTHER, 2000 * 10**6)   # repaid to an address that is not the debt aToken
        r = judge(Chain(logs))
        self.assertEqual(r["gates"]["repay_seize_recovered"]["status"], "pending")
        self.assertEqual(r["status"], "hold")

    def test_liquidity_event_is_an_alternative(self):
        mint = log(4, OTHER, [de.topic("Mint(address,address,int24,int24,uint128,uint256,uint256)"), addr_topic(BOT),
                              addr_topic(BOT), addr_topic(BOT)], [1, 1, 1])
        r = judge(Chain(aave_logs(extra=[mint])))
        self.assertEqual(r["gates"]["alternatives"]["status"], "alternative_observed")
        self.assertEqual(r["status"], "hold")

    def test_reward_bookkeeping_without_transfer_is_not_an_alternative(self):
        # a reward distributor logs a disbursement on seize but takes part in no Transfer: nothing moved
        reward = log(4, OTHER, [de.topic("DisbursedSupplierRewards(address,address,address,uint256)"), addr_topic(BORROWER),
                                addr_topic(BOT), addr_topic(TKN)], [0])
        r = judge(Chain(aave_logs(extra=[reward])))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertIn("reward_accounting_without_transfer", r["rules_applied"])

    def test_reward_event_of_a_contract_that_moved_tokens_is_an_alternative(self):
        reward = log(5, OTHER, [de.topic("DisbursedSupplierRewards(address,address,address,uint256)"), addr_topic(BORROWER),
                                addr_topic(BOT), addr_topic(TKN)], [0])
        r = judge(Chain(aave_logs(extra=[transfer(4, TKN, OTHER, BOT, 1), reward])))
        self.assertEqual(r["gates"]["alternatives"]["status"], "alternative_observed")
        self.assertEqual(r["status"], "hold")

    def test_receive_atoken_is_not_decoded(self):
        logs = aave_logs()
        logs[3] = aave_call(3, de.WETH, TKN, 2000 * 10**6, 105 * ETH // 100, receive_atoken=1)
        r = judge(Chain(logs))
        self.assertEqual(r["liquidations"][0]["seize_log"], None)
        self.assertEqual(r["gates"]["repay_seize_recovered"]["status"], "pending")
        self.assertEqual(r["status"], "hold")

    def test_several_liquidations_in_one_transaction(self):
        second = [transfer(4, de.WETH, ATOKEN_COLL, BOT, 21 * ETH // 100), transfer(5, TKN, BOT, ATOKEN_DEBT, 400 * 10**6),
                  aave_call(6, de.WETH, TKN, 400 * 10**6, 21 * ETH // 100)]
        r = judge(Chain(aave_logs(extra=second)))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertEqual([(l["repay_log"], l["seize_log"]) for l in r["liquidations"]], [(1, 0), (5, 4)])
        self.assertEqual([l["bonus_wei"] for l in r["liquidations"]], [str(5 * ETH // 100), str(ETH // 100)])
        self.assertEqual(r["money"]["bonus_wei"], str(6 * ETH // 100))
        self.assertEqual(r["money"]["gross_wei"], str(6 * ETH // 100))

    def test_eth_left_without_log_holds_instead_of_unprofitable(self):
        # gas 0.06 ETH > bonus, and 0.001 ETH more left the EOA with no log: unlinked_value_blocks_negative
        gas = 6 * ETH // 100
        r = judge(Chain(aave_logs(), gas_used=gas, eoa_before=ETH, eoa_after=ETH - gas - ETH // 1000))
        self.assertEqual(r["gates"]["complete_cash_flow"]["status"], "met", r["gates"])
        self.assertEqual(r["value_left_unlinked_wei"], str(ETH // 1000))
        self.assertEqual(r["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(r["status"], "hold")
        self.assertIn("native_outflow_as_cost", r["rules_applied"])
        self.assertIn("unlinked_value_blocks_negative", r["rules_applied"])

    def test_liquidator_that_exchanged_tokens_with_the_subject_is_linked(self):
        chain = Chain(aave_logs(liquidator=OTHER, extra=[transfer(4, TKN, BOT, OTHER, 1)]))
        for block in (BLOCK - 1, BLOCK):
            chain.put("eth_getBalance", [OTHER, hex(block)], "0x0")
        r = judge(chain)
        self.assertEqual(r["subject"]["linked_liquidators"], {OTHER: "exchanged_tokens_with_subject"})
        self.assertEqual(r["gates"]["liquidation_event"]["status"], "met")

    def test_price_basis_and_eth_unit_rule(self):
        r = judge(Chain(aave_logs()))
        self.assertIn("eth_unit_from_protocol_oracle", r["rules_applied"])
        self.assertEqual(r["prices_wei_per_raw"][TKN]["basis"], "Aave V3 계열 oracle at block-1 / the same oracle's WETH price")
        self.assertEqual(r["prices_wei_per_raw"][de.WETH]["basis"], "WETH = ETH 1:1")

    def test_undecoded_liquidation_event_is_pending(self):
        comet = log(0, OTHER, [de.topic("AbsorbDebt(address,address,uint256,uint256)"), addr_topic(BOT),
                               addr_topic(BORROWER)], [1, 1])
        r = judge(Chain([comet]))
        self.assertEqual(r["gates"]["liquidation_event"]["status"], "pending")
        self.assertEqual(r["status"], "hold")


def compound_logs(redeemed=105 * ETH // 100, liquidator=BOT):
    """BOT repays 2000 TKN to CDEBT, seizes 5.25e9 CCOLL (rate 2e8 -> 1.05 WETH) and redeems them."""
    return [transfer(0, TKN, liquidator, CDEBT, 2000 * 10**6),
            transfer(1, CCOLL, BORROWER, liquidator, 5_250_000_000),
            transfer(2, CCOLL, BORROWER, CCOLL, 100_000_000),          # protocol seize share
            log(3, CDEBT, [lq.COMPOUND_LIQUIDATION], [liquidator, BORROWER, 2000 * 10**6, CCOLL, 5_350_000_000]),
            transfer(4, CCOLL, liquidator, CCOLL, 5_250_000_000),
            transfer(5, de.WETH, CCOLL, liquidator, redeemed),
            log(6, CCOLL, [lq.COMPOUND_REDEEM], [liquidator, redeemed, 5_250_000_000]),
            log(7, CCOLL, [de.topic("AccrueInterest(uint256,uint256,uint256,uint256)")], [0, 0, 0, 0])]


class CompoundTests(unittest.TestCase):
    def test_seize_and_redeem_validated(self):
        r = judge(Chain(compound_logs()))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        liq, = r["liquidations"]
        self.assertEqual((liq["repay_log"], liq["seize_log"], liq["collateral_amount"]), (0, 1, 5_250_000_000))
        self.assertEqual(r["redeems"][0]["log_indices"], [4, 5, 6])
        self.assertEqual(r["money"]["bonus_wei"], str(5 * ETH // 100))
        self.assertEqual(r["money"]["gross_wei"], str(5 * ETH // 100))
        self.assertEqual(r["net_token_deltas"], {TKN: str(-2000 * 10**6), de.WETH: str(105 * ETH // 100)})

    def test_seized_ctokens_are_valued_at_the_stored_rate_not_the_redeem_rate(self):
        # the redeem pays 1.04 WETH (rate below exchangeRateStored): the bonus stays at the block-1 stored rate
        r = judge(Chain(compound_logs(redeemed=104 * ETH // 100)))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertEqual(r["money"]["bonus_wei"], str(5 * ETH // 100))
        self.assertEqual(r["money"]["gross_wei"], str(4 * ETH // 100))
        self.assertEqual(r["prices_wei_per_raw"][CCOLL]["basis"],
                         "Compound V2 계열 exchangeRateStored() at block-1 x underlying oracle price")

    def test_redeem_rate_prices_ctokens_when_the_stored_rate_is_unreadable(self):
        chain = Chain(compound_logs(redeemed=104 * ETH // 100))
        del chain.answers[chain.key("eth_call", [dict(to=CCOLL, data=lq.SEL["exchangeRateStored()"]), hex(BLOCK - 1)])]
        r = judge(chain)
        self.assertEqual(r["prices_wei_per_raw"][CCOLL]["basis"], "redeem rate in this transaction x underlying oracle price")
        self.assertEqual(r["money"]["bonus_wei"], str(4 * ETH // 100))

    def test_borrower_in_the_subject_does_not_link_a_third_party_liquidator(self):
        # the borrower is a helper of the subject and the seize Transfer goes borrower -> OTHER: OTHER stays outside
        r = judge(Chain(compound_logs(liquidator=OTHER)), episode(helpers=[BORROWER]))
        self.assertEqual(r["subject"]["linked_liquidators"], {})
        self.assertEqual(r["status"], "liquidation_not_subject")

    def test_seize_without_redeem_uses_previous_block_rate(self):
        r = judge(Chain(compound_logs()[:4]))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertEqual(r["redeems"], [])
        self.assertEqual(r["money"]["gross_wei"], str(5 * ETH // 100))  # cTokens valued at exchangeRateStored


def morpho_logs(seized=2100 * 10**6):
    """Morpho lends BOT 1 WETH (flash), BOT liquidates (repays 1 WETH, receives 2100 TKN = 1.05 ETH), repays the loan."""
    flash = log(0, lq.MORPHO_BLUE, [de.topic("FlashLoan(address,address,uint256)"), addr_topic(BOT),
                                    addr_topic(de.WETH)], [ETH])
    return [flash, transfer(1, de.WETH, lq.MORPHO_BLUE, BOT, ETH),
            log(2, lq.MORPHO_BLUE, [lq.MORPHO_LIQUIDATION, MARKET_ID, addr_topic(BOT), addr_topic(BORROWER)],
                [ETH, 1, seized, 0, 0]),
            transfer(3, TKN, lq.MORPHO_BLUE, BOT, seized),
            transfer(4, de.WETH, BOT, lq.MORPHO_BLUE, ETH),
            transfer(5, de.WETH, BOT, lq.MORPHO_BLUE, ETH),
            log(6, lq.MORPHO_BLUE, [de.topic("AccrueInterest(bytes32,uint256,uint256,uint256)"), MARKET_ID], [0, 0, 0])]


class MorphoTests(unittest.TestCase):
    def test_flash_funded_liquidation_validated(self):
        r = judge(Chain(morpho_logs()))
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertTrue(r["flash_loan_funding"])   # checked without the liquidation legs, which also go to Morpho
        self.assertEqual(r["money"]["bonus_wei"], str(5 * ETH // 100))
        self.assertEqual(r["money"]["gross_wei"], str(5 * ETH // 100))

    def test_bonus_not_positive(self):
        r = judge(Chain(morpho_logs(seized=1900 * 10**6)))
        self.assertEqual(r["gates"]["bonus_source"]["status"], "not_met")
        self.assertEqual(r["gates"]["net_profit"]["status"], "not_met")
        self.assertEqual(r["status"], "liquidation_unprofitable")


MARKET_USDC = "0x" + "ac" * 32


def usdc_chain(repaid=1000 * 10**6, seized=1050 * 10**6):
    """Morpho market lending USDC against TKN (oracle 1 TKN raw = 1 USDC raw). The reference pool slot0 gives
    sqrtPriceX96 = 2^80, i.e. 2^-32 USDC raw per wei, so 1 USDC raw = 2^32 wei."""
    chain = Chain([transfer(0, de.USDC, BOT, lq.MORPHO_BLUE, repaid),
                   log(1, lq.MORPHO_BLUE, [lq.MORPHO_LIQUIDATION, MARKET_USDC, addr_topic(BOT), addr_topic(BORROWER)],
                       [repaid, 1, seized, 0, 0]),
                   transfer(2, TKN, lq.MORPHO_BLUE, BOT, seized)])
    chain.call(lq.MORPHO_BLUE, "idToMarketParams(bytes32)", TO_BLOCK,
               addr_word(de.USDC) + addr_word(TKN) + addr_word(MORACLE) + addr_word(OTHER) + word(86 * 10**16), arg=MARKET_USDC)
    chain.call(MORACLE, "price()", BLOCK - 1, word(10**36))
    chain.put("eth_call", [dict(to=de.UNIV3_FACTORY, data="0x1698ee82" + de.WETH[2:].zfill(64) + de.USDC[2:].zfill(64)
                                + f"{500:064x}"), hex(TO_BLOCK)], "0x" + addr_word(de.ETH_USDC_POOL))
    chain.put("eth_call", [dict(to=de.ETH_USDC_POOL, data=de.SLOT0), hex(BLOCK - 1)], "0x" + word(2**80) + word(0))
    return chain


class MorphoUsdcTests(unittest.TestCase):
    def test_usdc_loan_converted_with_the_reference_pool(self):
        r = judge(usdc_chain())
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertEqual(r["prices_wei_per_raw"][de.USDC], dict(wei=str(2**32), basis="Uniswap V3 WETH/USDC 0.05% slot0 at block-1"))
        self.assertEqual(r["prices_wei_per_raw"][TKN]["basis"], "Morpho Blue market oracle price() at block-1 x loan token in ETH")
        self.assertEqual(r["money"]["bonus_wei"], str(50 * 10**6 * 2**32))
        self.assertEqual(r["money"]["gross_wei"], str(50 * 10**6 * 2**32))

    def test_without_the_reference_pool_the_bonus_is_pending(self):
        chain = usdc_chain()
        del chain.answers[chain.key("eth_call", [dict(to=de.ETH_USDC_POOL, data=de.SLOT0), hex(BLOCK - 1)])]
        r = judge(chain)
        self.assertNotIn(de.USDC, r["prices_wei_per_raw"])
        self.assertEqual(r["gates"]["repay_seize_recovered"]["status"], "pending")
        self.assertEqual(r["gates"]["bonus_source"]["status"], "pending")
        self.assertEqual(r["status"], "hold")


RFQ, USER, USER_TX = "0x" + "f5" * 20, "0x" + "f6" * 20, "0x" + "33" * 32


def rfq_chain(public=True):
    """Aave liquidation whose 1.05 WETH collateral is sold to an undecoded RFQ market for 2100 TKN."""
    sold = [transfer(4, de.WETH, BOT, RFQ, 105 * ETH // 100), transfer(5, TKN, RFQ, BOT, 2100 * 10**6),
            log(6, RFQ, [de.topic("OrderFilled(bytes32,uint256)"), "0x" + "44" * 32], [1])]
    chain = Chain(aave_logs(extra=sold))
    chain.put("eth_getCode", [RFQ, hex(BLOCK)], "0x6001")
    for lo, hi in ((BLOCK - 5, BLOCK + 4), (BLOCK - 15, BLOCK - 6), (BLOCK + 5, BLOCK + 14)):
        found = [dict(address=RFQ, blockNumber=hex(BLOCK + 1), logIndex="0x0", transactionHash=USER_TX)] \
            if public and lo == BLOCK - 5 else []
        chain.put("eth_getLogs", [dict(address=RFQ, fromBlock=hex(lo), toBlock=hex(hi))], found)
    chain.put("eth_getTransactionByHash", [USER_TX], {"hash": USER_TX, "from": USER, "to": RFQ})
    return chain


class GenericMarketTests(unittest.TestCase):
    def test_public_undecoded_market_counts_as_a_swap(self):
        r = judge(rfq_chain())
        self.assertEqual(r["status"], "liquidation_validated", r["gates"])
        self.assertIn("generic_market", r["rules_applied"])
        self.assertEqual([(g["market"], g["public"]) for g in r["generic_markets"]], [(RFQ, True)])
        self.assertEqual(r["net_token_deltas"], {TKN: str(100 * 10**6)})          # 2100 received - 2000 repaid
        self.assertEqual(r["money"]["gross_wei"], str(5 * ETH // 100))

    def test_market_nobody_else_used_is_not_explained(self):
        r = judge(rfq_chain(public=False))
        self.assertEqual(r["generic_markets"][0]["public"], False)
        self.assertEqual(r["gates"]["complete_cash_flow"]["status"], "pending")
        self.assertEqual(r["status"], "hold")


class SourceTests(unittest.TestCase):
    def test_layered_cache_reads_base_and_replays_offline(self):
        chain = Chain(aave_logs())
        base, own = tempfile.mkdtemp(), tempfile.mkdtemp()
        # The receipt is already in an existing verifier cache; everything else goes to the new cache.
        de.Source(base, transport=chain).call("eth_getTransactionReceipt", [TX])
        src = lq.LayeredSource(own, [base], transport=chain)
        first = lq.Judge(src, TO_BLOCK).judge(episode())
        self.assertFalse((Path(own) / "responses" / Path(src.ref("eth_getTransactionReceipt", [TX])["response"]).name).exists())
        self.assertGreater(src.requests, 0)
        self.assertEqual(sum(src.by_method.values()), src.requests)
        offline = lq.LayeredSource(own, [base], offline=True)
        again = lq.Judge(offline, TO_BLOCK).judge(episode())
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps(first, sort_keys=True))
        self.assertEqual(offline.requests, 0)

    def test_corrupt_cached_price_is_not_swallowed(self):
        chain, own = Chain(aave_logs()), tempfile.mkdtemp()
        lq.Judge(lq.LayeredSource(own, transport=chain), TO_BLOCK).judge(episode())
        params = [dict(to=ORACLE, data=lq.SEL["getAssetPrice(address)"] + TKN[2:].zfill(64)), hex(BLOCK - 1)]
        body = Path(own) / lq.LayeredSource(own, offline=True).ref("eth_call", params)["response"]
        body.write_bytes(body.read_bytes().replace(b"result", b"rezult"))
        with self.assertRaises(ValueError):   # checksum mismatch, not a silent missing price
            lq.Judge(lq.LayeredSource(own, offline=True), TO_BLOCK).judge(episode())

    def test_batch_only_takes_liquidation_episodes(self):
        result = dict(to_block=TO_BLOCK, episodes=[dict(episode(), block_number=BLOCK, tx_index=3),
                                                   dict(episode(), tx_hash="0x" + "22" * 32, events=dict(liquidation=[]))])
        self.assertEqual(len(lq.liquidation_episodes(result)), 1)
        records = lq.judge_result(de.Source(tempfile.mkdtemp(), transport=Chain(aave_logs())), result)
        self.assertEqual([r["status"] for r in records], ["liquidation_validated"])
        s = lq.summarize(records, 2)
        self.assertEqual((s["scanned_transactions"], s["total"]["liquidation_validated"]), (2, 1))
        self.assertEqual(s["total"]["bonus_wei_sum"], str(5 * ETH // 100))


def screen_result(address=EOA, score_signals=True):
    return dict(address=address, flags=dict(high_frequency=True, days_at_least_100=2 if score_signals else 0,
                                            one_contract_repeat=score_signals, top_peer="0x" + "b" * 40),
                rules=dict(allday=dict(hit=False), roundtrip=dict(hit=False)), inspection=dict(trade_check=dict(status="met")))


def liquidation_doc(n=2, status="liquidation_validated"):
    gate = dict(status="met", evidence=[dict(tx_hash=TX)])
    eps = [dict(tx_hash="0x" + f"{i + 1:02x}" * 32, eoa=EOA, status=status,
                gates={k: dict(gate) for k in lq.GATE_ORDER}) for i in range(n)]
    if status != "liquidation_validated":
        for e in eps:
            e["gates"]["net_profit"]["status"] = "not_met"
    return dict(version=lq.VERSION, episodes=eps)


class ScoringLinkTests(unittest.TestCase):
    def test_liquidation_stages(self):
        self.assertEqual(score(screen_result(), liquidation=liquidation_doc(2))["level"], "liquidation_strong")
        self.assertEqual(score(screen_result(), liquidation=liquidation_doc(1))["level"], "liquidation_episode")
        self.assertEqual(score(screen_result(score_signals=False), liquidation=liquidation_doc(2))["level"],
                         "liquidation_episode")
        self.assertEqual(score(screen_result(), liquidation=liquidation_doc(2, "liquidation_unprofitable"))["level"],
                         "automation_suspect")
        self.assertEqual(score(screen_result("0x" + "f1" * 20), liquidation=liquidation_doc(2))["level"],
                         "automation_suspect")

    def test_arbitrage_stage_comes_first(self):
        gate = dict(status="met", evidence=[dict(tx_hash=TX)])
        direct = dict(verifier="direct-evidence-v2", episodes=[
            dict(tx_hash="0x" + "99" * 32, eoa=EOA, status="arbitrage_validated", gates={k: dict(gate) for k in de.GATE_ORDER})])
        s = score(screen_result(), direct=direct, liquidation=liquidation_doc(2))
        self.assertEqual((s["level"], s["independent_liquidation_episodes"]), ("arbitrage_episode", 2))

    def test_without_input_output_is_unchanged(self):
        self.assertNotIn("independent_liquidation_episodes", score(screen_result()))
        r = apply(screen_result())
        self.assertNotIn("liquidation", r)
        r = apply(screen_result(), liquidation=liquidation_doc(1))
        self.assertEqual(r["liquidation"]["validated_tx_hashes"], ["0x" + "01" * 32])
        self.assertEqual(r["group"], "liquidation_episode")

    def test_inconsistent_documents_are_refused(self):
        bad = liquidation_doc(1)
        bad["episodes"][0]["gates"]["bonus_source"]["status"] = "pending"   # status says validated
        with self.assertRaises(ValueError):
            liquidation_episodes(bad, EOA)
        with self.assertRaises(ValueError):
            liquidation_episodes(dict(version="liquidation-v0", episodes=[]), EOA)
        no_evidence = liquidation_doc(1)
        no_evidence["episodes"][0]["gates"]["alternatives"]["evidence"] = []
        with self.assertRaises(ValueError):
            liquidation_episodes(no_evidence, EOA)


if __name__ == "__main__":
    unittest.main()
