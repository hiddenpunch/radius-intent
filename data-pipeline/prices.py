"""Point-in-time DEX prices on both chains, the input to the v2 profit-source decomposition.

The price at time t is the pool state after the latest block whose timestamp is strictly
before t. For a trade's own chain that is the previous block, so the trade never moves
its own reference price; earlier transactions in the same block are not replayed.
"""
import argparse
from fractions import Fraction
import json
from pathlib import Path

from pipeline import ROOT, RPC, Store, abi_address, encoded, integer, write_json
from verify_atomic import decimal, words

RPCS = {1: "https://eth.drpc.org", 8453: "https://mainnet.base.org"}
BLOCK_SECONDS = {1: 12, 8453: 2}
V4_STATE_VIEW = {1: "0x7ffe42c4a5deea5b0fec41c94c136cf115597227"}
GET_RESERVES, SLOT0, V3_FEE, V4_GET_SLOT0 = "0x0902f1ac", "0x3850c7bd", "0xddca3f43", "0xc815641c"
V2_FEE_PIPS = 3000  # Uniswap V2-family constant, not read from the pair
PIPS = 10**6
VERSION = "prices-v1"


def load_markets(path=ROOT / "markets.json"):
    config = json.loads(path.read_text())
    return config["assets"], {m["id"]: m for m in config["markets"]}


def v4_swap_fees(protocol, lp):
    """(zeroForOne, oneForZero) total fee in pips; protocol fee packs one direction per 12 bits."""
    return tuple(fee + lp - fee * lp // PIPS for fee in (protocol & 0xfff, protocol >> 12))


def human_price(market, raw):
    """raw is token1 per token0 in base units; return quote per one asset token."""
    ratio = raw * Fraction(10**market["decimals0"], 10**market["decimals1"])
    return ratio if market["asset_token"] == market["token0"] else 1 / ratio


class Prices:
    def __init__(self, store, offline=False):
        self.store = store
        self.rpcs = {chain: RPC(store, url, offline) for chain, url in RPCS.items()}
        self.timestamps = {}

    def timestamp(self, chain, number):
        key = (chain, number)
        if key not in self.timestamps:
            block, source = self.rpcs[chain].call("eth_getBlockByNumber", [hex(number), False])
            if integer(block["number"]) != number:
                raise ValueError("RPC returned a different block")
            self.store.block(chain, block, source)
            self.timestamps[key] = integer(block["timestamp"])
        return self.timestamps[key]

    def block_before(self, chain, t):
        """Latest block with timestamp < t, searched from the nearest stored block."""
        anchor = self.store.db.execute("""SELECT number,timestamp FROM blocks WHERE chain_id=?
            ORDER BY ABS(timestamp-?) LIMIT 1""", (chain, t)).fetchone()
        if not anchor:
            raise ValueError(f"No stored block on chain {chain} to start the search from")
        guess = anchor["number"] + (t - anchor["timestamp"]) // BLOCK_SECONDS[chain]
        step = 1
        if self.timestamp(chain, guess) < t:
            low, high = guess, guess + step
            while self.timestamp(chain, high) < t:
                low, step = high, step * 2
                high = low + step
        else:
            high, low = guess, guess - step
            while self.timestamp(chain, low) >= t:
                high, step = low, step * 2
                low = high - step
        while high - low > 1:
            middle = (low + high) // 2
            if self.timestamp(chain, middle) < t:
                low = middle
            else:
                high = middle
        return low

    def tokens_match(self, market, block):
        if market["kind"] == "v4":
            return  # pool id comes from the Swap event; currencies are recorded in markets.json
        rpc = self.rpcs[market["chain_id"]]
        observed = [abi_address(rpc.call("eth_call", [dict(to=market["address"], data=s), hex(block)])[0])
                    for s in ("0x0dfe1681", "0xd21220a7")]
        if observed != [market["token0"], market["token1"]]:
            raise ValueError(f"{market['id']}: on-chain tokens differ from markets.json")

    def observe(self, market, block):
        chain = market["chain_id"]
        row = self.store.db.execute("SELECT * FROM price_observations WHERE chain_id=? AND market=? "
                                    "AND state_block=?", (chain, market["id"], block)).fetchone()
        if row:
            return dict(row)
        self.tokens_match(market, block)
        rpc = self.rpcs[chain]
        if market["kind"] == "v2":
            answer, source = rpc.call("eth_call", [dict(to=market["address"], data=GET_RESERVES), hex(block)])
            reserve0, reserve1 = words(answer)[:2]
            raw, method = Fraction(reserve1, reserve0), "v2_getReserves; fee assumed 0.3%"
            fee_buy = fee_sell = V2_FEE_PIPS
        elif market["kind"] == "v3":
            answer, source = rpc.call("eth_call", [dict(to=market["address"], data=SLOT0), hex(block)])
            raw, method = Fraction(words(answer)[0] ** 2, 2**192), "v3_slot0+fee"
            fee_buy = fee_sell = words(rpc.call("eth_call", [dict(to=market["address"], data=V3_FEE),
                                                           hex(block)])[0])[0]
        elif market["kind"] == "v4":
            call = dict(to=V4_STATE_VIEW[chain], data=V4_GET_SLOT0 + market["pool_id"].removeprefix("0x"))
            answer, source = rpc.call("eth_call", [call, hex(block)])
            sqrt_price, _, protocol, lp = words(answer)[:4]
            raw, method = Fraction(sqrt_price ** 2, 2**192), "v4_StateView.getSlot0"
            zero_for_one, one_for_zero = v4_swap_fees(protocol, lp)
            asset_is_token0 = market["asset_token"] == market["token0"]
            fee_buy, fee_sell = ((one_for_zero, zero_for_one) if asset_is_token0
                                 else (zero_for_one, one_for_zero))
        else:
            raise ValueError("Unsupported market kind")
        price = human_price(market, raw)
        row = dict(chain_id=chain, market=market["id"], state_block=block,
                   state_timestamp=self.timestamp(chain, block), base_token=market["asset_token"],
                   quote_token=market["quote"], price=decimal(price), fee_buy_pips=fee_buy,
                   fee_sell_pips=fee_sell, method=method, source_id=source)
        self.store.db.execute("INSERT INTO price_observations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                              tuple(row.values()))
        self.store.db.commit()
        return row


def snapshot(prices, assets, markets, asset, times):
    """Every market of the asset (plus ETH conversions) at every episode time point."""
    tokens = assets[asset]["tokens"]
    chosen = [m for m in markets.values() if m["asset"] == asset]
    conversions = {m["chain_id"]: m for m in markets.values() if m["asset"] == "ETH"}
    for market in markets.values():
        market["asset_token"] = (tokens.get(str(market["chain_id"])) if market["asset"] == asset
                                 else market["token0"] if market["asset"] == "ETH" else None)
    points = []
    for t in times:
        for market in chosen:
            chain = market["chain_id"]
            block = prices.block_before(chain, t)
            row = prices.observe(market, block)
            price = Fraction(row["price"])
            if market["quote"] != "ETH":
                conversion = conversions[chain]
                if conversion["quote"] != market["quote"]:
                    raise ValueError(f"No {market['quote']} to ETH conversion on chain {chain}")
                eth = Fraction(prices.observe(conversion, block)["price"])
                price, row["conversion"] = price / eth, dict(market=conversion["id"], eth_price=decimal(eth))
            points.append(dict(row, time=t, price_eth=price,
                               ask_eth=price / (1 - Fraction(row["fee_buy_pips"], PIPS)),
                               bid_eth=price * (1 - Fraction(row["fee_sell_pips"], PIPS))))
    bps = lambda value: decimal((value - 1) * 10000)
    gaps = []
    for t in times:
        here = [p for p in points if p["time"] == t]
        for a in here:
            for b in here:
                if a["chain_id"] < b["chain_id"]:
                    gaps.append(dict(time=t, market_a=a["market"], market_b=b["market"],
                                     mid_gap_bps=bps(b["price_eth"] / a["price_eth"]),
                                     buy_a_sell_b_bps=bps(b["bid_eth"] / a["ask_eth"]),
                                     buy_b_sell_a_bps=bps(a["bid_eth"] / b["ask_eth"])))
    for p in points:
        for key in ("price_eth", "ask_eth", "bid_eth"):
            p[key] = decimal(p[key])
    return dict(version=VERSION, asset=asset, equivalence=assets[asset]["equivalence"],
                equivalence_note=assets[asset]["equivalence_note"], times=times, points=points,
                cross_chain_gaps=gaps,
                definition="price at t = pool state after the latest block with timestamp < t",
                limitations=["marginal price after LP fees; size impact is left to the execution component",
                             "USDT quotes are converted at the WETH/USDT mid; that hop's fee is not added",
                             "same-block transactions before the trade are not replayed",
                             "v4 currencies are not re-derived from the pool id on chain"])


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "output" / "base-pilot")
    ap.add_argument("--case", help="cross_chain_seed case id; default: all of them")
    ap.add_argument("--asset", default="POKT")
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    store = Store(args.out)
    try:
        assets, markets = load_markets()
        prices = Prices(store, args.offline)
        query = "SELECT * FROM cases WHERE " + ("id=?" if args.case else "kind='cross_chain_seed'")
        results = []
        for case in store.db.execute(query, (args.case,) if args.case else ()).fetchall():
            evidence = json.loads(case["evidence_json"])
            times = sorted({t["timestamp"] for t in evidence["transactions"]})
            results.append(dict(case_id=case["id"], **snapshot(prices, assets, markets, args.asset, times)))
        write_json(args.out / "price_snapshots.json", results)
        print(encoded([dict(case_id=r["case_id"], gaps=r["cross_chain_gaps"]) for r in results]))
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
