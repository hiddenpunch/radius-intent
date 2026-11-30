"""Liquidation verifier: one liquidation transaction judged from raw receipts (liquidation-v1).

direct_evidence.py only marks a transaction `liquidation` when a liquidation event is in its receipt. This module
opens such a transaction and rebuilds the liquidation itself: protocol, liquidator (sender EOA / executing
contract), borrower, repaid debt asset and amount, seized collateral asset and amount. It values both sides at
the protocol's own oracle one block before the transaction (eth_call at block-1) in ETH, computes the
liquidation bonus (seized collateral value - repaid debt value) and the gas (L2 execution + L1 data fee), and
checks the liquidator side's final net change with the full token flow (selling the collateral back into the
debt asset and flash loans included). Seven named gates, like the verifier's seven for arbitrage:

  successful_execution, liquidation_event, repay_seize_recovered, complete_cash_flow, net_profit,
  bonus_source, alternatives

A gate that cannot be checked from raw responses is `pending`, never `met`.
Supported events: Aave V3 LiquidationCall (and forks with the same layout), Compound V2 LiquidateBorrow (forks),
Morpho Blue Liquidate. Compound III (Comet) absorb/buy events are recognised but not decoded (pending).

Input is a verifier result (direct_evidence.py results.json / predictions*.json). Only episodes whose receipt has a
liquidation event are judged; the subject (EOA, called contract, helpers) and the run's shared helpers are taken
from that result so both judgements see the same subject. New RPC responses go byte-for-byte to --cache; existing
verifier caches given by --base-cache are read only. --offline recomputes the same result without network.

Usage:
  python3 data-pipeline/liquidation.py --results radius-data/direct_evidence/known_arb5_v2/results.json \
      --out radius-data/liquidation/known_arb5 --cache radius-data/liquidation/cache \
      --base-cache radius-data/direct_evidence/cache [--offline]
Results contain full addresses and stay outside the repository (radius-data/).
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import json
from pathlib import Path

import direct_evidence as de
from pipeline import TRANSFER, digest, integer, now, write_json
from verify_atomic import decimal, words
from verify_pokt import keccak256

VERSION = "liquidation-v1"
GATE_ORDER = ("successful_execution", "liquidation_event", "repay_seize_recovered", "complete_cash_flow",
              "net_profit", "bonus_source", "alternatives")
STATUSES = ("liquidation_validated", "liquidation_unprofitable", "liquidation_not_subject", "hold")
# The realized gain must come mostly from the bonus: same share as criteria_v2's min_price_gap_share (exploratory).
MIN_BONUS_SHARE = Fraction(7, 10)

AAVE_LIQUIDATION = de.topic("LiquidationCall(address,address,address,uint256,uint256,address,bool)")
COMPOUND_LIQUIDATION = de.topic("LiquidateBorrow(address,address,uint256,address,uint256)")
MORPHO_LIQUIDATION = de.topic("Liquidate(bytes32,address,address,uint256,uint256,uint256,uint256,uint256)")
COMPOUND_REDEEM = de.topic("Redeem(address,uint256,uint256)")
MORPHO_BLUE = "0xbbbbbbbbbb9cc5e90e3b3af64bdaf62c37eeffcb"  # Morpho Blue singleton (same address on Base)
PROTOCOLS = {AAVE_LIQUIDATION: "aave_v3", COMPOUND_LIQUIDATION: "compound_v2", MORPHO_LIQUIDATION: "morpho_blue"}
PROTOCOL_NAMES = {"aave_v3": "Aave V3 계열", "compound_v2": "Compound V2 계열", "morpho_blue": "Morpho Blue"}


def selector(signature):
    return "0x" + keccak256(signature.encode()).hex()[:8]


SEL = {name: selector(name) for name in (
    "ADDRESSES_PROVIDER()", "getPriceOracle()", "getAssetPrice(address)", "getReserveData(address)",
    "UNDERLYING_ASSET_ADDRESS()", "underlying()", "comptroller()", "oracle()", "getUnderlyingPrice(address)",
    "getAllMarkets()", "exchangeRateStored()", "idToMarketParams(bytes32)", "price()", "decimals()", "symbol()")}

RULES = {
    "liquidator_in_subject_group": "the event's liquidator must be the sender, the called contract, a helper of the verifier's subject, or a contract that exchanged tokens with them in this tx (a transfer with a liquidated borrower does not link: Compound seizes from the borrower); otherwise liquidation_not_subject",
    "aave_v3_reserve_legs": "Aave V3: debtToCover of the debt asset goes from the liquidator to the debt reserve's aToken and liquidatedCollateralAmount of the collateral comes from the collateral aToken (getReserveData at block-1, aToken UNDERLYING_ASSET_ADDRESS checked); receiveAToken=true is not decoded",
    "compound_v2_seize_redeem_legs": "Compound V2: repayAmount of the borrowed cToken's underlying goes to that cToken; the liquidator's seized cTokens are the collateral cToken Transfer borrower->liquidator (at most seizeTokens); a Redeem by the liquidator of that cToken in the same tx turns them into underlying",
    "morpho_blue_market_legs": "Morpho Blue: seizedAssets of the market's collateral token from Morpho to the caller, repaidAssets of the loan token from the caller to Morpho (idToMarketParams)",
    "oracle_price_previous_block": "both sides are valued with the protocol's own oracle by eth_call at block-1 (Aave getAssetPrice, Compound getUnderlyingPrice, Morpho market oracle price())",
    "eth_unit_from_protocol_oracle": "ETH value = oracle value / the same oracle's WETH price (Aave, Compound); Morpho loan token WETH = 1, USDC via the Uniswap V3 WETH/USDC 0.05% pool slot0 at block-1, other loan tokens are not converted",
    "protocol_internal_events": "lending and unnamed events emitted by the liquidated protocol's own contracts (pool, aTokens/debt tokens, cTokens, comptroller, Morpho) are part of the liquidation, not an alternative",
    "generic_market": "as direct_evidence: an undecoded market counts as one swap leg A->B when its Transfers in this tx are exactly one token in and one out, it has code and emitted logs, and an unrelated sender used it within blocks -15..+14 (eth_getLogs windows)",
    "reward_accounting_without_transfer": "with the cash flow complete, lending/reward events of a contract that takes part in no Transfer of this tx (e.g. a reward distributor called on seize) moved nothing and are not an alternative",
    "bonus_share_min": "the liquidator's realized gain before gas must be positive and at most bonus / 0.7 (at least 70% of it is the bonus); a larger gain came from somewhere else",
    "native_outflow_as_cost": "as direct_evidence: native ETH that left the group with no log is counted as paid out, never as profit",
    "unlinked_value_blocks_negative": "as direct_evidence: when native ETH left the group with no log, a failed net_profit gives hold, not liquidation_unprofitable",
    "side_events_not_alternatives": "as direct_evidence: with the cash flow complete, unidentified events from the subject, an exactly settled market, or a contract in no Transfer are not alternatives",
}


# ------------------------------------------------------------------ pure decoding (tested offline)

def address_word(value):
    return "0x%040x" % value


def decode_liquidation(log):
    """One liquidation log -> dict(protocol, log_index, emitter, liquidator, borrower, debt, collateral, ...).
    protocol=None when the event is a liquidation the module does not decode (e.g. Comet)."""
    topics = [t.lower() for t in log["topics"]]
    index, emitter = integer(log["logIndex"]), log["address"].lower()
    base = dict(log_index=index, emitter=emitter, protocol=PROTOCOLS.get(topics[0]),
                name=de.LIQUIDATIONS.get(topics[0], topics[0]))
    try:
        w = words(log["data"])
    except ValueError:
        return dict(base, protocol=None, error="malformed data")
    if base["protocol"] == "aave_v3" and len(topics) == 4 and len(w) == 4:
        return dict(base, liquidator=address_word(w[2]), borrower=de.address_topic(topics[3]),
                    debt=dict(token=de.address_topic(topics[2]), amount=w[0]),
                    collateral=dict(token=de.address_topic(topics[1]), amount=w[1]), receive_atoken=bool(w[3]))
    if base["protocol"] == "compound_v2" and len(topics) == 1 and len(w) == 5:
        return dict(base, liquidator=address_word(w[0]), borrower=address_word(w[1]),
                    debt=dict(ctoken=emitter, amount=w[2]), collateral=dict(ctoken=address_word(w[3])),
                    seize_tokens=w[4])
    if base["protocol"] == "morpho_blue" and len(topics) == 4 and len(w) == 5 and emitter == MORPHO_BLUE:
        return dict(base, liquidator=de.address_topic(topics[2]), borrower=de.address_topic(topics[3]),
                    market_id=topics[1], debt=dict(amount=w[0]), collateral=dict(amount=w[2]),
                    bad_debt_assets=w[3])
    return dict(base, protocol=None, error="unsupported liquidation event layout")


def nearest_transfer(transfers, used, at, token, sender, recipient, amount=None, max_amount=None):
    """The unused Transfer log closest to log index `at` that matches token/sender/recipient (and the exact amount
    or an upper bound). Liquidation legs sit next to their event (before it for Aave and Compound, after it for Morpho)."""
    hits = [t for t in transfers if t["log_index"] not in used and t["token"] == token and t["sender"] == sender
            and t["recipient"] == recipient and (amount is None or t["amount"] == amount)
            and (max_amount is None or 0 < t["amount"] <= max_amount)]
    return min(hits, key=lambda t: (abs(t["log_index"] - at), t["log_index"])) if hits else None


def legs_of(liq, meta, transfers, used):
    """Repay and seize Transfer logs of one decoded liquidation. meta: token addresses resolved by the judge
    (aave: debt_atoken, collateral_atoken; compound: debt_underlying; morpho: loan_token, collateral_token).
    Returns dict(repay, seize) with the Transfer dicts (None when not found); marks found ones in `used`."""
    at, who, p = liq["log_index"], liq["liquidator"], liq["protocol"]
    if p == "aave_v3":
        repay = nearest_transfer(transfers, used, at, liq["debt"]["token"], who, meta["debt_atoken"], liq["debt"]["amount"])
        seize = None if liq["receive_atoken"] else nearest_transfer(
            transfers, used, at, liq["collateral"]["token"], meta["collateral_atoken"], who, liq["collateral"]["amount"])
    elif p == "compound_v2":
        repay = nearest_transfer(transfers, used, at, meta["debt_underlying"], who, liq["emitter"], liq["debt"]["amount"])
        seize = nearest_transfer(transfers, used, at, liq["collateral"]["ctoken"], liq["borrower"], who,
                                 max_amount=liq["seize_tokens"])
    elif p == "morpho_blue":
        seize = nearest_transfer(transfers, used, at, meta["collateral_token"], liq["emitter"], who, liq["collateral"]["amount"])
        repay = nearest_transfer(transfers, used, at, meta["loan_token"], who, liq["emitter"], liq["debt"]["amount"])
    else:
        return dict(repay=None, seize=None)
    used.update(t["log_index"] for t in (repay, seize) if t)
    return dict(repay=repay, seize=seize)


def redeem_events(logs, ctokens, accounts):
    """Compound V2 Redeem(redeemer, redeemAmount, redeemTokens) emitted by one of `ctokens` for a group account."""
    out = []
    for log in logs:
        topics = [t.lower() for t in log["topics"]]
        if topics and topics[0] == COMPOUND_REDEEM and log["address"].lower() in ctokens:
            try:
                w = words(log["data"])
            except ValueError:
                continue
            if len(w) == 3 and address_word(w[0]) in accounts:
                out.append(dict(log_index=integer(log["logIndex"]), ctoken=log["address"].lower(),
                                redeemer=address_word(w[0]), underlying_amount=w[1], ctoken_amount=w[2]))
    return out


def redeem_legs(redeems, underlying_of, transfers, used):
    """Each Redeem's two Transfers: cTokens redeemer -> cToken (burnt) and underlying cToken -> redeemer."""
    legs = []
    for r in redeems:
        shares = nearest_transfer(transfers, used, r["log_index"], r["ctoken"], r["redeemer"], r["ctoken"], r["ctoken_amount"])
        under = underlying_of(r["ctoken"])
        paid = under and nearest_transfer(transfers, used, r["log_index"], under, r["ctoken"], r["redeemer"],
                                          r["underlying_amount"])
        if shares and paid:
            used.update((shares["log_index"], paid["log_index"]))
            legs.append(dict(r, underlying=under, log_indices=[shares["log_index"], paid["log_index"], r["log_index"]]))
    return legs


def explain_rest(classified, swaps, accounts, leg_indices):
    """direct_evidence.explain_transfers on the Transfers that are not liquidation/redeem legs (swaps with exact pool
    boundaries, settlement contracts, repaid flash loans)."""
    rest = dict(classified, transfers=[t for t in classified["transfers"] if t["log_index"] not in leg_indices])
    return de.explain_transfers(rest, swaps, accounts, True)


def realized_value(deltas, prices):
    """Sum of token deltas valued in wei. Returns (wei Fraction or None, tokens without a price)."""
    missing = sorted(k for k in deltas if k not in prices)
    if missing:
        return None, missing
    return sum((Fraction(v) * prices[k] for k, v in deltas.items()), Fraction(0)), []


def bonus_gate(bonus, gross):
    """bonus_share_min. bonus, gross: wei (Fraction) or None."""
    if bonus is None:
        return "pending", "bonus not valued (asset or price missing)"
    if bonus <= 0:
        return "not_met", f"seized collateral value - repaid debt value = {decimal(bonus)} wei <= 0"
    if gross is None:
        return "pending", f"bonus {decimal(bonus)} wei; liquidator gain not verified"
    if gross <= 0:
        return "pending", f"bonus {decimal(bonus)} wei; no realized gain before gas to attribute"
    share = min(bonus, gross) / gross
    detail = f"bonus {decimal(bonus)} wei covers {decimal(share)} of the realized gain {decimal(gross)} wei (min {decimal(MIN_BONUS_SHARE)})"
    return ("met" if share >= MIN_BONUS_SHARE else "not_met"), detail


def decide(gates, value_left_unlinked=False):
    """liquidation_not_subject when no decoded liquidation is the subject's; all met -> liquidation_validated;
    every structural gate met but no profit after gas -> liquidation_unprofitable, unless value left the group with
    no log (rule unlinked_value_blocks_negative: the missing profit may be that value) -> hold; otherwise hold."""
    s = {k: gates[k]["status"] for k in GATE_ORDER}
    if s["successful_execution"] != "met":
        return "hold"
    if s["liquidation_event"] == "not_met":
        return "liquidation_not_subject"
    if all(v == "met" for v in s.values()):
        return "liquidation_validated"
    if s["net_profit"] == "not_met" and not value_left_unlinked and all(s[k] == "met" for k in (
            "liquidation_event", "repay_seize_recovered", "complete_cash_flow")):
        return "liquidation_unprofitable"
    return "hold"


def price_basis_text(protocol, token, liq, meta):
    """Where one token's wei-per-raw price came from (prices_wei_per_raw[].basis)."""
    name = PROTOCOL_NAMES[protocol]
    if protocol == "compound_v2" and token == liq["collateral"]["ctoken"]:
        return f"{name} exchangeRateStored() at block-1 x underlying oracle price"
    if protocol == "morpho_blue":
        if token == meta.get("loan_token"):
            return "Uniswap V3 WETH/USDC 0.05% slot0 at block-1" if token == de.USDC else "WETH = ETH 1:1"
        return f"{name} market oracle price() at block-1 x loan token in ETH"
    return f"{name} oracle at block-1 / the same oracle's WETH price"


def wei_text(value):
    return None if value is None else decimal(Fraction(value))


# ------------------------------------------------------------------ evidence gathering per transaction

class LayeredSource(de.Source):
    """direct_evidence.Source whose lookups first read existing caches (`bases`, read only). Responses not found there
    are fetched and stored under `out` (byte-for-byte, same file names), so --offline replays both."""

    def __init__(self, out, bases=(), key=None, offline=False, transport=None):
        super().__init__(out, key, offline, transport)
        self.bases = [Path(b) for b in bases]
        self.by_method = Counter()

    def _base(self, method, params):
        _, own = self.path(method, params)
        for base in self.bases:
            body = base / "responses" / own.name
            if body.exists() and body.with_suffix(".meta.json").exists():
                return base, body
        return None, None

    def call(self, method, params):
        base, body_path = self._base(method, params)
        if base is None:
            before = self.requests
            try:
                return super().call(method, params)
            finally:  # error answers (reverts) are stored and counted too
                if self.requests > before:
                    self.by_method[method] += 1
        body = body_path.read_bytes()
        if digest(body) != json.loads(body_path.with_suffix(".meta.json").read_text())["sha256"]:
            raise ValueError("Cached response checksum mismatch")
        answer = json.loads(body)
        if "error" in answer:
            raise de.RPCError(method, answer["error"])
        return answer["result"]

    def ref(self, method, params):
        base, body_path = self._base(method, params)
        if base is None:
            return super().ref(method, params)
        return dict(method=method, response=str(body_path.relative_to(base)), cache=base.name if base.name != "cache"
                    else base.parent.name + "/cache")


class Judge:
    def __init__(self, src, to_block=de.DEFAULT_TO_BLOCK, shared_helpers=()):
        self.src, self.to_block = src, to_block
        self.v = de.Verifier(src, to_block)
        self.v.excluded_helpers = set(shared_helpers)
        self.memo, self.noted = {}, set()
        self.weth_market = {}

    # --- raw calls ----------------------------------------------------------------------
    def call(self, to, data, block):
        """eth_call -> (hex result or None on revert/error, source ref). Memoised."""
        params = [dict(to=to, data=data), hex(block)]
        key = json.dumps(params, sort_keys=True)
        if key not in self.memo:
            try:
                result = self.src.call("eth_call", params)
            except de.RPCError:  # revert or refusal; a cache checksum mismatch (ValueError) is not swallowed
                result = None
            self.memo[key] = (result if result not in ("0x", "") else None, self.src.ref("eth_call", params))
        return self.memo[key]

    def word(self, to, data, block, index=0):
        result, ref = self.call(to, data, block)
        try:
            return (words(result)[index] if result else None), ref
        except (ValueError, IndexError):
            return None, ref

    def address(self, to, data, block, index=0):
        value, ref = self.word(to, data, block, index)
        return (address_word(value) if value is not None and value < 2**160 and value else None), ref

    def decimals(self, token):
        value, _ = self.word(token, SEL["decimals()"], self.to_block)
        return value if value is not None and value <= 36 else None

    def symbol(self, token):
        result, _ = self.call(token, SEL["symbol()"], self.to_block)
        if not result:
            return None
        try:
            w = words(result)
            if len(w) >= 3 and w[0] == 32:
                return bytes.fromhex(result[2 + 128:2 + 128 + 2 * w[1]]).decode("utf-8", "replace")
            return bytes.fromhex(result[2:66]).rstrip(b"\0").decode("utf-8", "replace") or None
        except (TypeError, ValueError):
            return None

    # --- protocol metadata and oracle prices ---------------------------------------------
    def aave(self, liq, block):
        """Reserve tokens and wei-per-raw prices for one Aave V3 liquidation. Returns (meta, prices, sources, problem)."""
        pool, prev, sources, meta = liq["emitter"], block - 1, [], {}
        for side, asset in (("debt", liq["debt"]["token"]), ("collateral", liq["collateral"]["token"])):
            atoken, ref = self.address(pool, SEL["getReserveData(address)"] + asset[2:].zfill(64), prev, 8)
            vdebt, _ = self.address(pool, SEL["getReserveData(address)"] + asset[2:].zfill(64), prev, 10)
            under, ref2 = self.address(atoken, SEL["UNDERLYING_ASSET_ADDRESS()"], self.to_block) if atoken else (None, None)
            sources += [ref] + ([ref2] if ref2 else [])
            if not atoken or under != asset:
                return None, {}, sources, f"{side} reserve aToken not confirmed (getReserveData/UNDERLYING_ASSET_ADDRESS)"
            meta[side + "_atoken"], meta[side + "_vdebt"] = atoken, vdebt
        provider, ref = self.address(pool, SEL["ADDRESSES_PROVIDER()"], prev)
        oracle, ref2 = self.address(provider, SEL["getPriceOracle()"], prev) if provider else (None, None)
        sources += [r for r in (ref, ref2) if r]
        if not oracle:
            return meta, {}, sources, "price oracle not readable"
        meta["oracle"] = oracle
        raw = {}
        for asset in dict.fromkeys((liq["debt"]["token"], liq["collateral"]["token"], de.WETH)):  # ordered: set order changes with the hash seed
            raw[asset], ref = self.word(oracle, SEL["getAssetPrice(address)"] + asset[2:].zfill(64), prev)
            sources.append(ref)
        if not raw[de.WETH]:
            return meta, {}, sources, "oracle has no WETH price"
        prices = {}
        for asset, p in raw.items():
            dec = self.decimals(asset)
            if p and dec is not None:
                prices[asset] = Fraction(p * 10**18, 10**dec * raw[de.WETH])
        return meta, prices, sources, None

    def compound_market(self, ctoken):
        under, _ = self.address(ctoken, SEL["underlying()"], self.to_block)
        comptroller, _ = self.address(ctoken, SEL["comptroller()"], self.to_block)
        return under, comptroller

    def compound_weth(self, comptroller):
        """The comptroller's market whose underlying is WETH (getAllMarkets, underlying())."""
        if comptroller not in self.weth_market:
            result, _ = self.call(comptroller, SEL["getAllMarkets()"], self.to_block)
            found = None
            try:
                w = words(result) if result else []
                markets = [address_word(x) for x in w[2:2 + w[1]]] if len(w) >= 2 else []
            except ValueError:
                markets = []
            for m in markets:
                if self.compound_market(m)[0] == de.WETH:
                    found = m
                    break
            self.weth_market[comptroller] = found
        return self.weth_market[comptroller]

    def compound(self, liq, block):
        prev, sources, meta = block - 1, [], {}
        debt_under, comptroller = self.compound_market(liq["emitter"])
        coll_under, comptroller2 = self.compound_market(liq["collateral"]["ctoken"])
        meta.update(debt_underlying=debt_under, collateral_underlying=coll_under, comptroller=comptroller)
        if not (debt_under and coll_under and comptroller and comptroller == comptroller2):
            return meta, {}, sources, "underlying or comptroller not readable (native cToken or different comptrollers)"
        oracle, ref = self.address(comptroller, SEL["oracle()"], prev)
        sources.append(ref)
        weth = self.compound_weth(comptroller)
        if not (oracle and weth):
            return meta, {}, sources, "oracle or WETH market not found"
        meta.update(oracle=oracle, weth_market=weth)
        raw = {}
        for ctoken in dict.fromkeys((liq["emitter"], liq["collateral"]["ctoken"], weth)):
            raw[ctoken], ref = self.word(oracle, SEL["getUnderlyingPrice(address)"] + ctoken[2:].zfill(64), prev)
            sources.append(ref)
        if not raw[weth]:
            return meta, {}, sources, "oracle has no WETH price"
        prices = {}
        for ctoken, under in ((liq["emitter"], debt_under), (liq["collateral"]["ctoken"], coll_under), (weth, de.WETH)):
            if raw[ctoken]:
                prices[under] = Fraction(raw[ctoken], raw[weth])  # USD x 1e36 per raw unit on both sides
        rate, ref = self.word(liq["collateral"]["ctoken"], SEL["exchangeRateStored()"], prev)
        sources.append(ref)
        if rate and coll_under in prices:
            meta["exchange_rate_prev_block"] = rate
            prices[liq["collateral"]["ctoken"]] = Fraction(rate, 10**18) * prices[coll_under]
        return meta, prices, sources, None

    def usdc_wei(self, block):
        """wei per raw USDC from the verifier's reference pool (slot0 at block-1), or (None, basis)."""
        try:
            usdc_per_wei, basis = self.v.gas_in(de.USDC, 1, block)
        except de.RPCError:  # slot0 refused at block-1: no conversion (pending), as the verifier's gas conversion
            return None, dict(basis="reference pool slot0 not readable", sources=[])
        return (None if not usdc_per_wei else 1 / Fraction(usdc_per_wei)), basis

    def morpho(self, liq, block):
        prev, sources = block - 1, []
        result, ref = self.call(MORPHO_BLUE, SEL["idToMarketParams(bytes32)"] + liq["market_id"][2:], self.to_block)
        sources.append(ref)
        try:
            w = words(result) if result else []
        except ValueError:
            w = []
        if len(w) != 5:
            return None, {}, sources, "market params not readable"
        meta = dict(loan_token=address_word(w[0]), collateral_token=address_word(w[1]), oracle=address_word(w[2]),
                    lltv=w[4])
        price, ref = self.word(meta["oracle"], SEL["price()"], prev)
        sources.append(ref)
        loan = meta["loan_token"]
        if loan == de.WETH:
            unit = Fraction(1)
        elif loan == de.USDC:
            unit, basis = self.usdc_wei(block)
            sources += basis["sources"]
        else:
            unit = None
        prices = {}
        if unit:
            prices[loan] = unit
            if price:
                prices[meta["collateral_token"]] = Fraction(price, 10**36) * unit
        meta["oracle_price"] = price
        if not price:
            return meta, prices, sources, "market oracle price() not readable"
        return meta, prices, sources, None if unit else "loan token has no ETH conversion"

    def generic_markets(self, record, receipt, classified, decoded, accounts, protocol_contracts):
        """Rule generic_market for the swaps that sell the collateral: direct_evidence.generic_legs on the transfers
        that are not liquidation legs, kept only when Verifier.public_market finds code and an unrelated user."""
        excluded = ({s["emitter"] for s in decoded} | {f["emitter"] for f in classified["flash"]} | set(protocol_contracts)
                    | {de.V4_POOL_MANAGER, de.BALANCER_V3_VAULT} | self.v.excluded_helpers)
        block, eoa = integer(receipt["blockNumber"]), receipt["from"].lower()
        contract = (receipt.get("to") or "").lower()
        accepted, checks = [], []
        for leg in de.generic_legs(receipt["logs"], classified, accounts, excluded):
            check = self.v.public_market(leg["emitter"], block, record["tx_hash"], eoa, contract)
            checks.append(dict(market=leg["emitter"], token_in=leg["token_in"], token_out=leg["token_out"],
                               amount_in=str(leg["amount_in"]), amount_out=str(leg["amount_out"]), public=check["ok"],
                               reason=check.get("reason"), used_by=check.get("used_by"), sources=check["sources"]))
            if check["ok"]:
                accepted.append(leg)
        if checks:
            record["generic_markets"] = checks
        return accepted

    # --- block activity (other transactions of the group in the same block) --------------
    def note_block(self, block):
        if block in self.noted:
            return
        self.noted.add(block)
        for tx in self.src.call("eth_getBlockByNumber", [hex(block), True])["transactions"]:
            for account in {tx["from"].lower(), (tx.get("to") or "").lower()} - {""}:
                self.v.note(account, dict(block=block, hash=tx["hash"].lower(), value=None))

    # --- one transaction ------------------------------------------------------------------
    def judge(self, episode):
        tx_hash = episode["tx_hash"]
        receipt = self.src.call("eth_getTransactionReceipt", [tx_hash])
        ref = self.src.ref("eth_getTransactionReceipt", [tx_hash])
        block, success = integer(receipt["blockNumber"]), integer(receipt["status"]) == 1
        l2 = integer(receipt["gasUsed"]) * integer(receipt["effectiveGasPrice"])
        l1 = integer(receipt.get("l1Fee") or 0)
        where = lambda indices, note=None: dict(tx_hash=tx_hash, log_indices=sorted(indices), response=ref["response"],
                                                **({"note": note} if note else {}))
        subject = episode["subject"]
        accounts = {subject["eoa"]} | ({subject["contract"]} if subject.get("contract") and not
                                       subject.get("public_router_called") else set()) | set(subject.get("helpers", []))
        record = dict(tx_hash=tx_hash, block_number=block, tx_index=integer(receipt["transactionIndex"]),
                      timestamp=episode.get("timestamp"), eoa=subject["eoa"], contract=subject.get("contract"),
                      frame_address=episode.get("frame_address"), target_label=episode.get("target_label"),
                      receipt=ref, verifier_status=episode.get("status"),
                      gas=dict(fee_wei=str(l2 + l1), l2_execution_wei=str(l2), l1_data_wei=str(l1), payer=subject["eoa"]))
        gates, rules = {}, set()
        gates["successful_execution"] = de.gate("met" if success else "not_met", f"receipt.status={receipt['status']}",
                                                [where([], "receipt.status")])
        classified = de.classify_logs(receipt["logs"])
        liqs = [decode_liquidation(log) for log in receipt["logs"]
                if log["topics"] and log["topics"][0].lower() in de.LIQUIDATIONS]
        transfers = classified["transfers"]
        # Rule liquidator_in_subject_group: a liquidator outside the subject joins it only by exchanging tokens with it.
        # The seize Transfer comes from the borrower, so a borrower inside the subject never links a third party.
        linked, linking = {}, accounts - {l.get("borrower") for l in liqs}
        for liq in liqs:
            who = liq.get("liquidator")
            if who and who not in accounts and any(
                    (t["sender"] == who and t["recipient"] in linking) or (t["recipient"] == who and t["sender"] in linking)
                    for t in transfers):
                linked[who] = "exchanged_tokens_with_subject"
        accounts |= set(linked)
        decoded = [l for l in liqs if l["protocol"]]
        ours = [l for l in decoded if l["liquidator"] in accounts]
        record["subject"] = dict(eoa=subject["eoa"], contract=subject.get("contract"), helpers=subject.get("helpers", []),
                                 linked_liquidators=linked, accounts=sorted(accounts))
        rules.add("liquidator_in_subject_group")
        idx = [l["log_index"] for l in liqs]
        if not decoded:
            gates["liquidation_event"] = de.gate("pending", "liquidation event layout not decoded: " + ", ".join(
                sorted({l["name"] for l in liqs})), [where(idx)])
        elif not ours:
            gates["liquidation_event"] = de.gate("not_met", "every decoded liquidator is outside the subject: " + ", ".join(
                sorted({l["liquidator"] for l in decoded})), [where(idx)])
        elif len(ours) < len(liqs):
            gates["liquidation_event"] = de.gate("pending", f"{len(ours)} of {len(liqs)} liquidation events decoded "
                                                 "with a liquidator in the subject", [where(idx)])
        else:
            gates["liquidation_event"] = de.gate("met", f"{len(ours)} liquidation event(s); liquidator in the subject "
                                                 "group" + (" (linked by token exchange)" if linked else ""), [where(idx)])
        # --- repay / seize legs and oracle prices ---------------------------------------
        prices, sources, problems, used = {de.WETH: Fraction(1)}, [], [], set()
        price_basis = {de.WETH: "WETH = ETH 1:1"}
        protocol_contracts = {MORPHO_BLUE} & {l["emitter"] for l in liqs}
        events_out, ctokens_seized = [], set()
        for liq in ours:
            p = liq["protocol"]
            meta, found, srcs, problem = (self.aave if p == "aave_v3" else self.compound if p == "compound_v2"
                                          else self.morpho)(liq, block)
            rules.add({"aave_v3": "aave_v3_reserve_legs", "compound_v2": "compound_v2_seize_redeem_legs",
                       "morpho_blue": "morpho_blue_market_legs"}[p])
            rules.add("oracle_price_previous_block")
            sources += [s for s in srcs if s]
            for token, wei in found.items():
                if token not in prices:
                    prices[token] = wei
                    price_basis[token] = price_basis_text(p, token, liq, meta or {})
            if found:
                rules.add("eth_unit_from_protocol_oracle")
            protocol_contracts.add(liq["emitter"])
            meta = meta or {}
            for k in ("debt_atoken", "collateral_atoken", "debt_vdebt", "collateral_vdebt", "comptroller", "oracle"):
                if meta.get(k):
                    protocol_contracts.add(meta[k])
            if p == "compound_v2":
                protocol_contracts.add(liq["collateral"]["ctoken"])
                ctokens_seized.add(liq["collateral"]["ctoken"])
            needs = dict(aave_v3=("debt_atoken", "collateral_atoken"), compound_v2=("debt_underlying",),
                         morpho_blue=("loan_token", "collateral_token"))[p]
            legs = legs_of(liq, meta, transfers, used) if all(meta.get(k) for k in needs) else dict(repay=None, seize=None)
            if p == "aave_v3":
                debt_token, coll_token, coll_amount = liq["debt"]["token"], liq["collateral"]["token"], liq["collateral"]["amount"]
            elif p == "morpho_blue":
                debt_token, coll_token = meta.get("loan_token"), meta.get("collateral_token")
                coll_amount = liq["collateral"]["amount"]
            else:
                debt_token, coll_token = meta.get("debt_underlying"), liq["collateral"]["ctoken"]
                coll_amount = legs["seize"]["amount"] if legs["seize"] else None
            events_out.append(dict(liq, meta={k: (str(v) if isinstance(v, int) and v > 2**53 else v) for k, v in meta.items()},
                                   problem=problem, repay_log=legs["repay"] and legs["repay"]["log_index"],
                                   seize_log=legs["seize"] and legs["seize"]["log_index"],
                                   debt_token=debt_token, debt_amount=liq["debt"]["amount"],
                                   collateral_token=coll_token, collateral_amount=coll_amount))
            if problem:
                problems.append(f"log {liq['log_index']}: {problem}")
        # Compound: seized cTokens redeemed in this transaction become underlying at the in-transaction rate.
        underlying_of = lambda c: next((e["meta"].get("collateral_underlying") for e in events_out
                                        if e["protocol"] == "compound_v2" and e["collateral"]["ctoken"] == c), None)
        redeems = redeem_legs(redeem_events(receipt["logs"], ctokens_seized, accounts), underlying_of, transfers, used)
        record["redeems"] = redeems
        # The redeem rate only prices a seized cToken that exchangeRateStored (block-1) could not price.
        for r in redeems:
            if r["ctoken"] not in prices and r["underlying"] in prices:
                prices[r["ctoken"]] = Fraction(r["underlying_amount"], r["ctoken_amount"]) * prices[r["underlying"]]
                price_basis[r["ctoken"]] = "redeem rate in this transaction x underlying oracle price"
        bonus, bonus_parts = Fraction(0), []
        for e in events_out:
            cv = (Fraction(e["collateral_amount"]) * prices[e["collateral_token"]]
                  if e["collateral_amount"] is not None and e["collateral_token"] in prices else None)
            dv = Fraction(e["debt_amount"]) * prices[e["debt_token"]] if e["debt_token"] in prices else None
            e.update(collateral_value_wei=wei_text(cv), debt_value_wei=wei_text(dv),
                     bonus_wei=None if cv is None or dv is None else wei_text(cv - dv))
            if cv is None or dv is None:
                bonus = None
            elif bonus is not None:
                bonus += cv - dv
            bonus_parts.append(e["log_index"])
        if not ours:
            bonus = None
        record["liquidations"] = events_out
        record["unsupported_liquidations"] = [l for l in liqs if not l["protocol"]]
        missing = [f"log {e['log_index']}: {k} leg" for e in events_out for k in ("repay", "seize") if e[k + "_log"] is None]
        if not ours:
            gates["repay_seize_recovered"] = de.gate("pending", "no decoded liquidation of the subject")
        elif missing or problems:
            gates["repay_seize_recovered"] = de.gate("pending", "; ".join(problems + missing), [where(idx)] + sources)
        else:
            leg_idx = [e[k] for e in events_out for k in ("repay_log", "seize_log")]
            gates["repay_seize_recovered"] = de.gate(
                "met", "; ".join(f"log {e['log_index']}: repaid {e['debt_amount']} of {e['debt_token']}, seized "
                                 f"{e['collateral_amount']} of {e['collateral_token']}" for e in events_out),
                [where(idx + leg_idx)] + sources)
        # --- swaps, flash loans, every transfer of the group ------------------------------
        swaps, errors = self.v.decode_swaps(classified) if success else ([], [])
        vault, vault_errors = self.v.decode_vault_swaps(classified) if success else ([], [])
        altbc, altbc_errors = self.v.decode_altbc_swaps(classified) if success else ([], [])
        pool, pool_errors = self.v.decode_pool_swaps(classified) if success else ([], [])
        swaps += vault + altbc + pool
        vault_errors += altbc_errors + pool_errors
        record["swaps"] = [{k: (str(v) if k.startswith("amount") else v) for k, v in s.items()} for s in swaps]
        record["swap_decode_errors"] = errors + vault_errors
        for f in classified["flash"]:
            if f["name"] == "Uniswap V3 Flash":
                try:
                    f["tokens"] = self.v.pool_tokens(f["emitter"])
                except (de.RPCError, ValueError):
                    pass
        leg_indices = used
        # Flash loans are checked on the transfers that are not liquidation legs (Morpho lends and liquidates).
        rest_transfers = dict(classified, transfers=[t for t in transfers if t["log_index"] not in leg_indices])
        if success and not errors:
            generic = self.generic_markets(record, receipt, rest_transfers, swaps, accounts, protocol_contracts)
            if generic:
                rules.add("generic_market")
                swaps += generic
        funded = bool(classified["flash"]) and de.flash_repaid(rest_transfers, accounts)
        record["flash_loan_funding"] = funded
        record["flash"] = [dict(log_index=f["log_index"], name=f["name"], emitter=f["emitter"]) for f in classified["flash"]]
        explained, unexplained = explain_rest(classified, swaps, accounts, leg_indices)
        record["unexplained_transfers"] = unexplained
        claims = [u["log_index"] for u in classified["unidentified"] if u["topic0"] in de.TOKEN_MOVING_EVENTS]
        native = None
        if success and explained and not errors and not vault_errors:
            self.note_block(block)
            native = self.v.native_reconciliation(tx_hash, block, accounts, de.v4_native_settlement(swaps),
                                                  attribute_shortfall=True)
            record["native_reconciliation"] = native
        native_ok = native is not None and native["status"] == "met"
        shortfall = int(native.get("shortfall_wei", "0")) if native_ok else 0
        deltas = de.net_deltas(transfers, accounts)
        record["net_token_deltas"] = {k: str(v) for k, v in sorted(deltas.items())}
        merged = defaultdict(int, deltas)
        merged[de.WETH] += de.v4_native_settlement(swaps) + (int(native.get("value_net_wei", "0")) if native_ok else 0) - shortfall
        merged = {k: v for k, v in merged.items() if v}
        record["net_asset_deltas"] = {k: str(v) for k, v in sorted(merged.items())}
        cash = False
        if errors or vault_errors:
            gates["complete_cash_flow"] = de.gate("pending", "some swaps undecoded", [where([e["log_index"] for e in errors + vault_errors])])
        elif gates["repay_seize_recovered"]["status"] != "met":
            gates["complete_cash_flow"] = de.gate("pending", "not checked: liquidation legs not recovered")
        elif not explained:
            gates["complete_cash_flow"] = de.gate("pending", "transfers not explained by liquidation legs, redeems, "
                                                  "decoded swaps or repaid flash loans: " + ", ".join(
                                                      f"log {u['log_index']} {u['reason']}" for u in unexplained[:6]),
                                                  [where([u["log_index"] for u in unexplained])])
        elif claims:
            gates["complete_cash_flow"] = de.gate("pending", "balances moved by ERC-6909/1155 events", [where(claims)])
        elif not native_ok:
            gates["complete_cash_flow"] = de.gate("pending", "transfers explained; " + (native or {}).get(
                "reason", "native balances not checked"), [dict(s, tx_hash=tx_hash) for s in (native or {}).get("sources", [])])
        else:
            cash = True
            note = f"; native ETH {shortfall} wei left with no log, counted as paid out" if shortfall else ""
            if shortfall:
                rules.add("native_outflow_as_cost")
            gates["complete_cash_flow"] = de.gate(
                "met", f"all subject transfers explained ({len(leg_indices)} liquidation/redeem legs, {len(swaps)} swaps"
                + (", flash loan repaid" if funded else "") + "); native balances reconcile" + note,
                [where([t["log_index"] for t in transfers])] + [dict(s, tx_hash=tx_hash) for s in native.get("sources", [])])
        gross, unpriced = realized_value(merged, prices)
        fee = l2 + l1
        record["prices_wei_per_raw"] = {k: dict(wei=decimal(v), basis=price_basis.get(k)) for k, v in sorted(prices.items())}
        record["money"] = dict(bonus_wei=wei_text(bonus), gross_wei=wei_text(gross), gas_wei=str(fee),
                               net_wei=wei_text(None if gross is None else gross - fee), verified=cash and gross is not None)
        if not cash:
            gates["net_profit"] = de.gate("pending", "liquidator cash flow not fully verified"
                                          + (f"; provisional gain {decimal(gross)} wei" if gross is not None else ""))
        elif gross is None:
            gates["net_profit"] = de.gate("pending", "no ETH price for: " + ", ".join(unpriced))
        else:
            gates["net_profit"] = de.gate("met" if gross - fee > 0 else "not_met",
                                          f"liquidator net {decimal(gross)} wei (all tokens at oracle prices) - gas "
                                          f"{fee} wei (L2 {l2} + L1 {l1}) = {decimal(gross - fee)} wei",
                                          [where([t["log_index"] for t in transfers])] + sources)
        status, detail = bonus_gate(bonus, gross if cash else None)
        record["money"]["bonus_share"] = (decimal(min(bonus, gross) / gross) if status in ("met", "not_met")
                                          and gross and gross > 0 and bonus and bonus > 0 else None)
        rules.add("bonus_share_min")
        gates["bonus_source"] = de.gate(status, detail, [where(idx)] + sources if status != "pending" else [where(idx)])
        # --- alternatives ----------------------------------------------------------------
        others = []
        if classified["flash"] and not funded:
            others.append(("flash_loan", [f["log_index"] for f in classified["flash"]]))
        if classified["liquidity"]:
            others.append(("liquidity_add_remove_or_fee_claim", [l["log_index"] for l in classified["liquidity"]]))
        parties = {t[k] for t in transfers for k in ("sender", "recipient", "token")}
        foreign = [l for l in classified["lending"] if l["emitter"] not in protocol_contracts]
        silent = [l for l in foreign if l["emitter"] not in parties]   # reward bookkeeping that moved no token
        if len(silent) < len(foreign):
            others.append(("lending_or_reward_event_of_another_contract",
                           [l["log_index"] for l in foreign if l not in silent]))
        if classified["non_erc20_transfer"]:
            others.append(("nft_or_non_erc20_transfer", [l["log_index"] for l in classified["non_erc20_transfer"]]))
        if record["unsupported_liquidations"]:
            others.append(("undecoded_liquidation_event", [l["log_index"] for l in record["unsupported_liquidations"]]))
        internal = [u for u in classified["unidentified"] if u["emitter"] in protocol_contracts
                    and u["topic0"] not in de.TOKEN_MOVING_EVENTS]
        rest = dict(classified, unidentified=[u for u in classified["unidentified"] if u not in internal])
        if any(l["emitter"] in protocol_contracts for l in classified["lending"]) or internal:
            rules.add("protocol_internal_events")
        if others:
            gates["alternatives"] = de.gate("alternative_observed", "; ".join(a for a, _ in others),
                                            [where(i, a) for a, i in others])
        elif (rest["unidentified"] or silent) and not cash:
            gates["alternatives"] = de.gate("pending", "unidentified events or reward bookkeeping cannot be excluded "
                                            "before the cash flow is verified",
                                            [where([u["log_index"] for u in rest["unidentified"]] + [l["log_index"] for l in silent])])
        else:
            pool_ok, manager_ok = de.market_boundaries(rest, swaps)
            accepted, rejected = de.side_events(rest, accounts, {m for m, ok in {**pool_ok, **manager_ok}.items() if ok})
            record["side_events"] = dict(accepted=accepted, rejected=rejected,
                                         protocol_internal=[dict(u, role="protocol_internal") for u in internal])
            if rejected:
                gates["alternatives"] = de.gate("pending", "unidentified events cannot be excluded",
                                                [where([u["log_index"] for u in rejected])])
            else:
                if accepted:
                    rules.add("side_events_not_alternatives")
                if silent:
                    rules.add("reward_accounting_without_transfer")
                gates["alternatives"] = de.gate(
                    "met", "events are transfers, approvals, swaps, wraps, the liquidation and its protocol's own events"
                    + (", repaid flash loan" if funded else "") + (f"; {len(accepted)} side event(s)" if accepted else "")
                    + (f"; {len(silent)} reward/lending event(s) of a contract that moved no token" if silent else ""),
                    [where([l["log_index"] for l in classified["lending"]] + [u["log_index"] for u in internal + accepted],
                           "protocol_internal_events")])
        shown = {t for e in events_out for t in (e["debt_token"], e["collateral_token"]) if t} | set(merged) | set(deltas)
        record["tokens"] = {t: dict(symbol=self.symbol(t), decimals=self.decimals(t)) for t in sorted(shown)}
        record["gates"] = {k: gates[k] for k in GATE_ORDER}
        record["value_left_unlinked_wei"] = str(shortfall)
        if shortfall and gates["net_profit"]["status"] == "not_met":
            rules.add("unlinked_value_blocks_negative")
        record["status"] = decide(record["gates"], shortfall > 0)
        record["reasons"] = [f"{k}:{gates[k]['status']}" for k in GATE_ORDER if gates[k]["status"] != "met"]
        record["rules_applied"] = sorted(rules)
        return record


# ------------------------------------------------------------------ batch over a verifier result

def liquidation_episodes(result):
    """Verifier episodes whose receipt has a liquidation event (direct_evidence status `liquidation`)."""
    return [e for e in result["episodes"] if e.get("events", {}).get("liquidation")]


def judge_result(src, result, progress=None):
    """Judge every liquidation-event episode of a verifier result. Returns the list of liquidation records."""
    judge = Judge(src, result.get("to_block", de.DEFAULT_TO_BLOCK), result.get("shared_helpers", []))
    out = []
    for i, e in enumerate(sorted(liquidation_episodes(result), key=lambda e: (e["block_number"], e["tx_index"]))):
        out.append(judge.judge(e))
        if progress and (i + 1) % 10 == 0:
            progress(f"{i + 1} (requests {src.requests})")
    return out


def summarize(records, scanned):
    def block(rows):
        status = Counter(r["status"] for r in rows)
        bonus = [Fraction(r["money"]["bonus_wei"]) for r in rows if r["money"]["bonus_wei"] is not None]
        net = [Fraction(r["money"]["net_wei"]) for r in rows if r["status"] == "liquidation_validated"]
        return dict(transactions=len(rows), **{s: status.get(s, 0) for s in STATUSES},
                    gate_status={k: dict(Counter(r["gates"][k]["status"] for r in rows)) for k in GATE_ORDER},
                    reasons=dict(Counter(x for r in rows for x in r["reasons"]).most_common()),
                    protocols=dict(Counter(l["protocol"] for r in rows for l in r["liquidations"])),
                    liquidation_events=sum(len(r["liquidations"]) + len(r["unsupported_liquidations"]) for r in rows),
                    bonus_wei_sum=decimal(sum(bonus, Fraction(0))), bonus_valued=len(bonus),
                    validated_net_wei_sum=decimal(sum(net, Fraction(0))),
                    gas_wei_sum=str(sum(int(r["gas"]["fee_wei"]) for r in rows)))
    by_eoa = defaultdict(list)
    for r in records:
        by_eoa[r["eoa"]].append(r)
    return dict(scanned_transactions=scanned, total=block(records),
                by_eoa={k: block(v) for k, v in sorted(by_eoa.items())})


def mask(address):
    return de.mask(address)


def masked_summary(doc):
    t = doc["summary"]["total"]
    lines = [f"# 청산 판정 요약 ({doc['version']})", "",
             f"입력 `{doc['source']['name']}` (검증기 {doc['source']['verifier']}) · 검사한 거래 {doc['summary']['scanned_transactions']} · "
             f"청산 이벤트가 있는 거래 {t['transactions']}", "",
             "| 상태 | 건수 |", "| --- | --- |"] + [f"| {s} | {t[s]} |" for s in STATUSES]
    lines += ["", "| 송신 EOA | 거래 | 검증 | 순수익 없음 | 청산자 아님 | 보류 |", "| --- | --- | --- | --- | --- | --- |"]
    for eoa, b in doc["summary"]["by_eoa"].items():
        lines.append(f"| `{mask(eoa)}` | {b['transactions']} | {b['liquidation_validated']} | {b['liquidation_unprofitable']} | "
                     f"{b['liquidation_not_subject']} | {b['hold']} |")
    lines += ["", "| 근거 | met | not_met | pending | alternative_observed |", "| --- | --- | --- | --- | --- |"]
    for k in GATE_ORDER:
        g = t["gate_status"][k]
        lines.append(f"| {k} | " + " | ".join(str(g.get(s, 0)) for s in ("met", "not_met", "pending", "alternative_observed")) + " |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", type=Path, required=True, help="direct_evidence.py results.json or predictions*.json")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cache", type=Path, help="own response cache (default: <out>/../cache)")
    ap.add_argument("--base-cache", type=Path, action="append", default=[], help="existing verifier cache, read only")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--min-interval", type=float, default=0.25, help="seconds between requests (<= 4 per second)")
    args = ap.parse_args()
    raw = args.results.read_bytes()
    result = json.loads(raw)
    cache = args.cache or args.out.parent / "cache"
    transport = None
    if not args.offline:
        import live_screen  # Alchemy transport with exponential backoff on 429; the key never leaves it
        transport = live_screen.Transport(live_screen.api_key(), min_interval=args.min_interval, retries=8, backoff=2)
    src = LayeredSource(cache, args.base_cache, None, args.offline, transport.post if transport else None)
    records = judge_result(src, result, progress=print)
    args.out.mkdir(parents=True, exist_ok=True)
    doc = dict(version=VERSION, generated_at=now(),
               source=dict(name="/".join(args.results.resolve().parts[-3:]), sha256=digest(raw), verifier=result.get("verifier"),
                           to_block=result.get("to_block")),
               code_sha256={p: digest((Path(__file__).parent / p).read_bytes()) for p in ("liquidation.py", "direct_evidence.py")},
               cache=str(cache), base_caches=[str(b) for b in args.base_cache],
               new_requests=src.requests, new_requests_by_method=dict(src.by_method.most_common()),
               http=dict(requests=transport.http_requests, retried=transport.retried) if transport else None,
               summary=summarize(records, len(result["episodes"])), rules=RULES, gates=list(GATE_ORDER),
               min_bonus_share=decimal(MIN_BONUS_SHARE), episodes=records,
               scope="Liquidation transactions judged from receipts and oracle eth_calls at block-1; not ground truth. "
                     "Gates that cannot be checked from raw responses are pending.")
    write_json(args.out / "results.json", doc)
    (args.out / "masked-summary.md").write_text(masked_summary(doc))
    t = doc["summary"]["total"]
    print(json.dumps({k: t[k] for k in ("transactions", *STATUSES)}), "scanned", len(result["episodes"]),
          "new requests", src.requests)


if __name__ == "__main__":
    main()
