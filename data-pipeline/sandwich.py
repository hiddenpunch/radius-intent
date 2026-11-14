"""Sandwich detector: front / victim / back triples and plain back-runs, judged from one block's receipts.

A sandwich (same block, same market, ordered by transaction index then log index):
  F  attacker A swaps X -> Y on market M
  V  one or more other parties swap X -> Y on M, strictly between F and B
  B  attacker A swaps Y -> X on M (it sells what it bought)
  closure: the Y sold at B equals the Y bought at F within CLOSURE_TOLERANCE (a closed round trip)
  gain:    A got more X back at B than it paid at F (same-token net increase); gas is then deducted.
Attacker identity is checked twice, by the sending EOA and by the called contract (front and back may use
different EOAs behind one bot contract); public routers are never an identity. A back-run is the next
transaction after a swap on the same market, from another party, trading the opposite direction; it is
counted as a back-run arbitrage when that transaction holds a closed token cycle over 2+ markets through it.

Swap decoding reuses direct_evidence (classify_logs, decode_any_swap, decode_vault_swap). Detection needs only
direction inside one market, so it runs on placeholder tokens ("token0"/"token1"); real tokens are read
(Verifier.decode_swaps, eth_call at a fixed block) only for the transactions of a detected pattern.

Every RPC response is stored byte-for-byte (direct_evidence.Source format) under <root>/sandwich/cache/<chain>,
so --offline recomputes the same results without network or API key. Free Alchemy plan: eth_getBlockReceipts,
eth_getBlockByNumber and eth_call at past blocks work on Base and Ethereum mainnet with the same key.

Usage:
  RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/sandwich.py --root <radius-data>
  python3 data-pipeline/sandwich.py --root <radius-data> --offline [--only base_1h eth_1h]
Results contain full addresses and stay outside the repository (<radius-data>/sandwich/).
"""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
import json
import random
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from pipeline import digest, encoded, integer, now, write_json
from direct_evidence import (PUBLIC_ROUTERS, V4_POSITION_MANAGER, VAULT_SWAP_KINDS, WETH, ZERO, RPCError, Source,
                             Verifier, classify_logs, decode_any_swap, decode_vault_swap, env_key, find_cycles,
                             net_deltas)
from evaluate_answer_set import wilson
from verify_atomic import decimal, words
from verify_pokt import keccak256

ROOT = Path(__file__).resolve().parent.parent
VERSION = "sandwich-v1"
# The Y sold back must equal the Y bought within 1e-4. In the 2026-09-18 Ethereum hour (base-mev-check.md 4.2)
# the closure ratio of same-block round trips had an empty bin at 1 +/- 1e-3 between closed round trips and
# large directional traders; the cut sits inside that gap.
CLOSURE_TOLERANCE = Fraction(1, 10_000)
LOOSE_TOLERANCE = Fraction(1, 10)  # +/-10%: the "strong signature" of arXiv:2601.19570, reported for comparison only
MIN_INTERVAL = 0.2  # seconds between request starts over all threads (<= 5 requests per second)
RETRIES = 10
PLACEHOLDER = ("token0", "token1")
NULL_ROUNDS, NULL_SEED = 10, 20261114

CHAINS = {
    "base": dict(endpoint="alchemy:base-mainnet", host="base-mainnet", weth=WETH, block_seconds=2,
                 position_manager=V4_POSITION_MANAGER, explorer="https://basescan.org/tx/"),
    "eth": dict(endpoint="alchemy:eth-mainnet", host="eth-mainnet", weth="0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
                block_seconds=12, position_manager="0xbd216513d74c8cf14cf4747e6aaa6420ff64ee9e",
                explorer="https://etherscan.io/tx/"),
}
# Entry points anyone can call: never an attacker identity under the contract key. Base list from
# direct_evidence; Ethereum: Uniswap Universal Router (v2), V2 Router02, SwapRouter02.
ENTRY_POINTS = frozenset(PUBLIC_ROUTERS) | {
    "0x66a9893cc07d91d95644aedd05d03f95e1dba8af", "0x7a250d5630b4cf539739df2c5dacb4c659f2488d",
    "0x68b3465833fb72a70ecdf485e0e4c7bd8665fc45"}

# Fixed samples (RUNS). Base 1h and Ethereum 1h are the ranges of base-mev-check.md (2026-09-18), so the old
# script's counts can be compared; the answer-set windows come from answer_set/candidates.json; the validated
# run reads the blocks of the 521 verified arbitrage transactions of the 300 random addresses.
RUNS = {
    "answer_set": dict(chain="base", label="정답셋 3개 구간 (60블록)"),
    "base_1h": dict(chain="base", label="Base 연속 1시간", start=51_454_088, end=51_455_913),
    "eth_1h": dict(chain="eth", label="이더리움 같은 시간대 1시간", start=26_001_213, end=26_001_512),
    "random300_validated": dict(chain="base", label="300개 주소의 검증된 아비트라지 거래가 있는 블록"),
}
VALIDATED_RESULTS = "direct_evidence/random300_v2/results.json"
ANSWER_SET = "answer_set/candidates.json"


class ChainSource(Source):
    """direct_evidence.Source for one chain: same byte-for-byte cache, chain endpoint label in the cache key,
    one shared throttle over threads (<= 5 requests/s) and exponential backoff on 429/5xx."""

    def __init__(self, out, chain, key=None, offline=False, transport=None):
        super().__init__(out, None, offline, transport)
        self.chain = chain
        self.endpoint = CHAINS[chain]["endpoint"]
        self.url = None if key is None else f"https://{CHAINS[chain]['host']}.g.alchemy.com/v2/" + key
        self.lock = threading.Lock()
        self.http_requests = 0

    def path(self, method, params):
        request = dict(jsonrpc="2.0", id=1, method=method, params=params)
        return request, self.out / "responses" / (digest((self.endpoint + encoded(request)).encode()) + ".json")

    def fetch(self, request):
        data = encoded(request).encode()
        for attempt in range(RETRIES):
            with self.lock:
                time.sleep(max(0.0, self.last + MIN_INTERVAL - time.monotonic()))
                self.last = time.monotonic()
                self.http_requests += 1
            try:
                req = urllib.request.Request(self.url, data, {"content-type": "application/json",
                                                             "user-agent": "radius-intent-research/1.0"})
                with urllib.request.urlopen(req, timeout=120) as response:
                    body = response.read()
                answer = json.loads(body)
                if isinstance(answer, dict) and (answer.get("error") or {}).get("code") in (429, -32005):
                    raise urllib.error.HTTPError("", 429, "rate", None, None)
                return body
            except urllib.error.HTTPError as error:
                if error.code in (429, 500, 502, 503, 504):
                    if attempt == RETRIES - 1:  # transient: never cached, so a rerun asks again
                        raise RuntimeError(f"{request['method']}: HTTP {error.code} after {RETRIES} tries") from None
                    time.sleep(min(60.0, 2.0 ** attempt) * (0.5 + random.random() / 2))
                    continue
                # Refusals are kept as an error body (evidence of the limit); the URL is never stored.
                text = error.read().decode(errors="replace") if error.fp else ""
                return encoded(dict(jsonrpc="2.0", id=1, error=dict(code=f"http_{error.code}",
                                                                    message=text[:300]))).encode()
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if attempt == RETRIES - 1:
                    raise RuntimeError(f"{request['method']}: network unavailable") from None
                time.sleep(min(60.0, 2.0 ** attempt))


class ChainVerifier(Verifier):
    """Verifier whose V4 pool keys come from the chain's PositionManager (same keccak(abi.encode(key)) == id check)."""

    def __init__(self, src, to_block, position_manager):
        super().__init__(src, to_block)
        self.position_manager = position_manager

    def v4_key(self, pool_id):
        if pool_id not in self.v4_keys:
            data = "0x" + keccak256(b"poolKeys(bytes25)").hex()[:8] + pool_id[2:52] + "0" * 14
            key = None
            try:
                raw = self.src.call("eth_call", [dict(to=self.position_manager, data=data),
                                                 hex(self.to_block)]).removeprefix("0x")
                if len(raw) == 5 * 64 and "0x" + keccak256(bytes.fromhex(raw)).hex() == pool_id:
                    w = words("0x" + raw)
                    key = dict(currency0="0x%040x" % w[0], currency1="0x%040x" % w[1], fee=w[2],
                               hooks="0x%040x" % w[4])
            except RPCError:
                key = None
            self.v4_keys[pool_id] = key
        return self.v4_keys[pool_id]


# ------------------------------------------------------------------ pure detection (tested offline)

def block_swaps(block, receipts):
    """Successful swaps of one block, one record per Swap log, with the sending EOA, the called contract and the
    transaction fee (gasUsed x effectiveGasPrice + l1Fee). Tokens are placeholders (direction inside a market)."""
    swaps, stats = [], Counter(transactions=len(receipts))
    for r in receipts:
        if integer(r["status"]) != 1:
            stats["failed"] += 1
            continue
        classified = classify_logs(r["logs"])
        logs = classified["swap_logs"] + classified["vault_swap_logs"]
        if not logs:
            continue
        stats["swap_transactions"] += 1
        party = dict(block=block, tx_index=integer(r["transactionIndex"]), tx=r["transactionHash"].lower(),
                     eoa=r["from"].lower(), contract=(r.get("to") or "").lower(),
                     fee_wei=integer(r["gasUsed"]) * integer(r.get("effectiveGasPrice") or "0x0")
                     + integer(r.get("l1Fee") or "0x0"))
        for log in logs:
            stats["swap_logs"] += 1
            try:
                s = (decode_vault_swap(log) if log["kind"] in VAULT_SWAP_KINDS.values()
                     else decode_any_swap(log, PLACEHOLDER))
            except ValueError:
                stats["decode_errors"] += 1
                continue
            swaps.append(dict(party, log_index=s["log_index"], kind=s["kind"], market=s["market"],
                              token_in=s["token_in"], token_out=s["token_out"],
                              amount_in=s["amount_in"], amount_out=s["amount_out"]))
    return swaps, dict(stats)


def order(s):
    return s["block"], s["tx_index"], s["log_index"]


def same_party(a, b, excluded=ENTRY_POINTS):
    """Same sender EOA, or the same called contract unless that contract is a public entry point."""
    return a["eoa"] == b["eoa"] or (a["contract"] == b["contract"] and a["contract"] not in excluded
                                    and a["contract"] != "")


def by_market(swaps):
    groups = defaultdict(list)
    for s in swaps:
        groups[(s["block"], s["market"])].append(s)
    for rows in groups.values():
        rows.sort(key=order)
    return groups


def find_sandwiches(swaps, key="eoa", tolerance=CLOSURE_TOLERANCE, excluded=ENTRY_POINTS):
    """Front/victim/back triples in one block and market whose round trip closes within `tolerance`.
    Each swap is used once; for a front the first matching back is taken. Returns every closed triple with its
    same-token gain; `is_sandwich` is gain > 0."""
    out = []
    for (block, market), rows in sorted(by_market(swaps).items()):
        used = set()
        for i, f in enumerate(rows):
            who = f[key]
            if i in used or not who or who in excluded:
                continue
            for j in range(i + 1, len(rows)):
                b = rows[j]
                if (j in used or b[key] != who or b["tx_index"] <= f["tx_index"]
                        or (b["token_in"], b["token_out"]) != (f["token_out"], f["token_in"])):
                    continue
                victims = [v for v in rows[i + 1:j]
                           if f["tx_index"] < v["tx_index"] < b["tx_index"]
                           and (v["token_in"], v["token_out"]) == (f["token_in"], f["token_out"])
                           and not same_party(v, f, excluded) and not same_party(v, b, excluded)]
                if not victims or not f["amount_out"]:
                    continue
                closure = Fraction(b["amount_in"], f["amount_out"])
                if abs(closure - 1) > tolerance:
                    continue
                gain = b["amount_out"] - f["amount_in"]
                out.append(dict(block=block, market=market, kind=f["kind"], detected_by=key, attacker=who,
                                front=f, back=b, victims=victims, closure=closure, gain=gain, is_sandwich=gain > 0,
                                index_gap=b["tx_index"] - f["tx_index"]))
                used.update((i, j))
                break
    return out


def union_sandwiches(swaps, tolerance=CLOSURE_TOLERANCE, excluded=ENTRY_POINTS):
    """EOA pass, then contract pass; a (front tx, back tx, market) found by both is kept once (first key)."""
    seen, out = set(), []
    for key in ("eoa", "contract"):
        for t in find_sandwiches(swaps, key, tolerance, excluded):
            k = (t["front"]["tx"], t["back"]["tx"], t["market"])
            if k not in seen:
                seen.add(k)
                out.append(t)
    return out


def find_backruns(swaps, excluded=ENTRY_POINTS, skip_backs=()):
    """Adjacent pairs on one market: B is in the very next transaction after A, from another party, trading the
    opposite direction. Back legs of detected sandwiches (`skip_backs`: tx hashes) are not back-runs."""
    seen, out = set(), []
    for (block, market), rows in sorted(by_market(swaps).items()):
        for a, b in zip(rows, rows[1:]):
            if (b["tx_index"] == a["tx_index"] + 1 and not same_party(a, b, excluded) and b["tx"] not in skip_backs
                    and (b["token_in"], b["token_out"]) == (a["token_out"], a["token_in"])):
                k = (a["tx"], b["tx"], market)
                if k not in seen:
                    seen.add(k)
                    out.append(dict(block=block, market=market, kind=b["kind"], target=a, backrun=b))
    return out


def opportunities(swaps):
    """(block, market) groups with 2+ transactions from 2+ sender EOAs: a bot could have wrapped one of them."""
    return sum(1 for rows in by_market(swaps).values()
               if len({s["tx"] for s in rows}) >= 2 and len({s["eoa"] for s in rows}) >= 2)


def fee_segments(receipts):
    """Ordering segments of one block: a new segment starts where effectiveGasPrice rises between consecutive
    user transactions (deposit type 0x7e skipped). The base fee is fixed inside a block, so this is a rise of the
    priority fee. On Base a 2 s block is 10 Flashblocks of 200 ms, each ordered by priority fee, and the
    2026-09-18 sample showed exactly 9 rises per block (base-mev-check.md 5.2): a segment estimates a Flashblock.
    On Ethereum a block is one auction and segments carry no timing meaning. Returns {tx_index: segment}."""
    seg, last, out = 0, None, {}
    for r in sorted(receipts, key=lambda r: integer(r["transactionIndex"])):
        i = integer(r["transactionIndex"])
        if r.get("type") != "0x7e":
            price = integer(r.get("effectiveGasPrice") or "0x0")
            if last is not None and price > last:
                seg += 1
            last = price
        out[i] = seg
    return out


def shuffled_control(swaps, rounds=NULL_ROUNDS, seed=NULL_SEED, excluded=ENTRY_POINTS):
    """Null model: permute transaction order inside each block (swaps, markets, parties and directions unchanged)
    and count sandwiches again. What survives the permutation is coincidence, not ordering strategy."""
    rng, blocks, counts = random.Random(seed), defaultdict(list), []
    for s in swaps:
        blocks[s["block"]].append(s)
    for _ in range(rounds):
        perm = []
        for block in sorted(blocks):
            rows = blocks[block]
            idx = sorted({s["tx_index"] for s in rows})
            new = idx[:]
            rng.shuffle(new)
            m = dict(zip(idx, new))
            perm.extend(dict(s, tx_index=m[s["tx_index"]]) for s in rows)
        counts.append(sum(t["is_sandwich"] for t in union_sandwiches(perm, excluded=excluded)))
    return counts


def is_eth(token, weth):
    return token in (ZERO, weth)


def cycle_view_for(swaps, weth):
    """direct_evidence.cycle_view with the chain's WETH: native ETH merged into WETH, wraps dropped."""
    out = []
    for s in swaps:
        a = weth if s["token_in"] == ZERO else s["token_in"]
        b = weth if s["token_out"] == ZERO else s["token_out"]
        if a != b:
            out.append(dict(s, token_in=a, token_out=b))
    return out


def money(front, back, weth):
    """Attacker's same-token result with real tokens. base = token paid at F and received at B.
    gas = both fees. Gas is converted when base is (W)ETH, or when the other token is (W)ETH (at F's execution
    rate); otherwise net stays None."""
    base, other = front["token_in"], front["token_out"]
    gain = back["amount_out"] - front["amount_in"]
    gas = front["fee_wei"] + back["fee_wei"]
    if is_eth(base, weth):
        gas_in_base, basis = Fraction(gas), "base token is ETH/WETH"
    elif is_eth(other, weth) and front["amount_out"]:
        gas_in_base, basis = Fraction(gas * front["amount_in"], front["amount_out"]), "front execution rate"
    else:
        gas_in_base, basis = None, "no ETH leg: gas not converted"
    net = None if gas_in_base is None else gain - gas_in_base
    return dict(base_token=base, other_token=other, gain_raw=gain, gas_wei=gas, gas_in_base=gas_in_base,
                gas_basis=basis, net_raw=net, profitable=None if net is None else net > 0,
                leftover_other_raw=front["amount_out"] - back["amount_in"])


def attacker_delta(receipts, accounts, token):
    """Token delta of the attacker group over the given receipts from ERC-20 Transfer logs (WETH wraps ignored)."""
    total = 0
    for r in receipts:
        total += net_deltas(classify_logs(r["logs"])["transfers"], accounts).get(token, 0)
    return total


def swap_view(s):
    return dict(tx=s["tx"], tx_index=s["tx_index"], log_index=s["log_index"], eoa=s["eoa"], contract=s["contract"],
                token_in=s["token_in"], token_out=s["token_out"], amount_in=str(s["amount_in"]),
                amount_out=str(s["amount_out"]), fee_wei=str(s["fee_wei"]))


def ratio(k, n):
    return dict(k=k, n=n, value=round(k / n, 6) if n else None, ci=wilson(k, n))


# ------------------------------------------------------------------ token metadata and runs (RPC, cached)

def token_meta(src, token, block, weth):
    """Symbol and decimals read with eth_call at a fixed block (display only). Native ETH is ETH/18."""
    if token == ZERO:
        return dict(symbol="ETH", decimals=18)
    meta = dict(symbol=None, decimals=None)
    try:
        meta["decimals"] = words(src.call("eth_call", [dict(to=token, data="0x313ce567"), hex(block)]))[0]
    except (RPCError, ValueError):
        pass
    try:
        raw = src.call("eth_call", [dict(to=token, data="0x95d89b41"), hex(block)]).removeprefix("0x")
        if len(raw) >= 192:  # ABI string: offset, length, bytes
            n = int(raw[64:128], 16)
            meta["symbol"] = bytes.fromhex(raw[128:128 + 2 * n]).decode(errors="replace")
        elif len(raw) == 64:  # bytes32 symbol (old tokens)
            meta["symbol"] = bytes.fromhex(raw).rstrip(b"\0").decode(errors="replace")
    except (RPCError, ValueError):
        pass
    if token == weth and meta["symbol"] is None:
        meta["symbol"] = "WETH"
    return meta


def real_swaps(verifier, receipt):
    """Swaps of one receipt with real tokens (Verifier.decode_swaps), by log index."""
    classified = classify_logs(receipt["logs"])
    swaps, _ = verifier.decode_swaps(classified)
    vault, _ = verifier.decode_vault_swaps(classified)
    return {s["log_index"]: s for s in swaps + vault}


def with_real(s, real):
    r = real.get(s["log_index"])
    if r is None or r["market"] != s["market"]:
        return None
    return dict(s, token_in=r["token_in"], token_out=r["token_out"])


def prefetch(src, blocks, workers, progress=print):
    """Fill the cache with block receipts using a few threads (the source's throttle keeps <= 5 requests/s)."""
    if src.offline or src.url is None or workers <= 1:
        return

    def one(block):
        src.call("eth_getBlockReceipts", [hex(block)])

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for _ in pool.map(one, blocks):
            done += 1
            if progress and done % 200 == 0:
                progress(f"{src.chain}: receipts {done}/{len(blocks)} (http {src.http_requests})")


def run_blocks(src, chain, blocks, to_block, progress=print, workers=1):
    """Detect sandwiches and back-runs block by block. Real tokens and money only for detected patterns."""
    cfg = CHAINS[chain]
    weth = cfg["weth"]
    verifier = ChainVerifier(src, to_block, cfg["position_manager"])
    prefetch(src, blocks, workers, progress)
    all_swaps, stats, sandwiches, loose, backruns = [], Counter(), [], [], []
    for n, block in enumerate(blocks):
        receipts = src.call("eth_getBlockReceipts", [hex(block)])
        swaps, s = block_swaps(block, receipts)
        stats.update(s)
        stats["blocks"] += 1
        segs = fee_segments(receipts)
        stats[f"segments_{max(segs.values(), default=-1) + 1}"] += 1
        all_swaps.extend(swaps)
        by_tx = {r["transactionHash"].lower(): r for r in receipts}
        found = union_sandwiches(swaps)
        loose.extend(dict(block=t["block"], market=t["market"], front=t["front"]["tx"], back=t["back"]["tx"],
                          victims=[v["tx"] for v in t["victims"]], closure=decimal(t["closure"]), gain=str(t["gain"]),
                          detected_by=t["detected_by"])
                     for t in union_sandwiches(swaps, tolerance=LOOSE_TOLERANCE))
        for t in found:
            real_f = with_real(t["front"], real_swaps(verifier, by_tx[t["front"]["tx"]]))
            real_b = with_real(t["back"], real_swaps(verifier, by_tx[t["back"]["tx"]]))
            m = money(real_f, real_b, weth) if real_f and real_b else None
            accounts = {t["front"]["eoa"], t["back"]["eoa"]} | ({t["front"]["contract"], t["back"]["contract"]}
                                                                - ENTRY_POINTS - {""})
            delta = (attacker_delta([by_tx[t["front"]["tx"]], by_tx[t["back"]["tx"]]], accounts, m["base_token"])
                     if m else None)
            sandwiches.append(dict(
                block=t["block"], market=t["market"], kind=t["kind"], detected_by=t["detected_by"],
                attacker=t["attacker"], closure=decimal(t["closure"]), index_gap=t["index_gap"],
                segments=dict(front=segs[t["front"]["tx_index"]], victims=[segs[v["tx_index"]] for v in t["victims"]],
                              back=segs[t["back"]["tx_index"]]),
                front_victim_same_segment=any(segs[v["tx_index"]] == segs[t["front"]["tx_index"]]
                                              for v in t["victims"]),
                is_sandwich=t["is_sandwich"], front=swap_view(real_f or t["front"]),
                back=swap_view(real_b or t["back"]),
                # victims trade the front's direction on the same market, so they take its real tokens
                victims=[swap_view(dict(v, token_in=real_f["token_in"], token_out=real_f["token_out"]) if real_f else v)
                         for v in t["victims"]],
                money=None if m is None else dict(
                    base_token=m["base_token"], other_token=m["other_token"], gain_raw=str(m["gain_raw"]),
                    gas_wei=str(m["gas_wei"]), gas_basis=m["gas_basis"],
                    gas_in_base=None if m["gas_in_base"] is None else decimal(m["gas_in_base"]),
                    net_raw=None if m["net_raw"] is None else decimal(m["net_raw"]), profitable=m["profitable"],
                    leftover_other_raw=str(m["leftover_other_raw"])),
                transfer_delta_base=None if delta is None else str(delta),
                transfer_matches_swaps=None if delta is None else delta == m["gain_raw"],
                explorer=cfg["explorer"]))
        backs = {t["back"]["tx"] for t in found}
        for p in find_backruns(swaps, skip_backs=backs):
            real = real_swaps(verifier, by_tx[p["backrun"]["tx"]])
            cycles = [c for c in find_cycles(cycle_view_for(list(real.values()), weth))
                      if len(c["markets"]) >= 2 and p["market"] in c["markets"]]
            backruns.append(dict(block=p["block"], market=p["market"], kind=p["kind"],
                                 target=swap_view(p["target"]), backrun=swap_view(p["backrun"]),
                                 cycle=bool(cycles), cycle_markets=cycles[0]["markets"] if cycles else []))
        if progress and (n + 1) % 100 == 0:
            progress(f"{chain}: {n + 1}/{len(blocks)} blocks, sandwiches {sum(t['is_sandwich'] for t in sandwiches)}, "
                     f"backruns {len(backruns)} (new {src.requests}, http {src.http_requests})")
    for t in sandwiches:
        if t["money"]:
            for k in ("base_token", "other_token"):
                t["money"][k + "_meta"] = token_meta(src, t["money"][k], to_block, weth)
    return all_swaps, dict(stats), sandwiches, loose, backruns


def segment_spread(stats):
    """Fee segments per block over the run: {median, min, max, blocks_with_10}."""
    counts = sorted(int(k.split("_")[1]) for k, n in stats.items() if k.startswith("segments_") for _ in range(n))
    if not counts:
        return None
    return dict(median=counts[len(counts) // 2], min=counts[0], max=counts[-1],
                blocks_with_10=sum(c == 10 for c in counts))


def summarize(chain, blocks, swaps, stats, sandwiches, loose, backruns, null_counts):
    hits = [t for t in sandwiches if t["is_sandwich"]]
    priced = [t for t in hits if t["money"] and t["money"]["profitable"] is not None]
    nblocks, opp = stats.get("blocks", 0), opportunities(swaps)
    return dict(
        blocks=nblocks, transactions=stats.get("transactions", 0), failed=stats.get("failed", 0),
        swap_transactions=stats.get("swap_transactions", 0), swap_logs=stats.get("swap_logs", 0),
        decoded_swaps=len(swaps), decode_errors=stats.get("decode_errors", 0),
        markets=len({s["market"] for s in swaps}), opportunities=opp,
        sandwiches=len(hits), closed_round_trips_without_gain=len(sandwiches) - len(hits),
        sandwich_by_key=dict(Counter(t["detected_by"] for t in hits)),
        sandwich_attackers=len({t["attacker"] for t in hits}),
        sandwich_victims=sum(len({v["tx"] for v in t["victims"]}) for t in hits),  # victim transactions
        sandwich_adjacent=sum(t["index_gap"] == 2 for t in hits),
        sandwich_front_victim_same_segment=sum(t["front_victim_same_segment"] for t in hits),
        segments_per_block=segment_spread(stats),
        sandwich_split_eoa=sum(t["front"]["eoa"] != t["back"]["eoa"] for t in hits),
        sandwich_kinds=dict(Counter(t["kind"] for t in hits)),
        transfer_matches_swaps=sum(bool(t["transfer_matches_swaps"]) for t in hits),
        profit_priced=len(priced), profitable_after_gas=ratio(sum(t["money"]["profitable"] for t in priced), len(priced)),
        loose_round_trips=len(loose),
        backruns_adjacent=len(backruns), backrun_arbitrage=sum(b["cycle"] for b in backruns),
        per_block=ratio(len(hits), nblocks), per_opportunity=ratio(len(hits), opp),
        backrun_per_block=round(len(backruns) / nblocks, 4) if nblocks else None,
        null_model=dict(rounds=len(null_counts), seed=NULL_SEED, counts=null_counts,
                        mean=round(sum(null_counts) / len(null_counts), 2) if null_counts else None),
        per_day_upper=None if not nblocks else round(wilson(len(hits), nblocks)[1] * 86400 / CHAINS[chain]["block_seconds"], 1))


def membership(hashes, sandwiches, loose, backruns):
    """Role of each given transaction in the detected patterns (alternative-explanation check)."""
    roles = defaultdict(set)
    for t in sandwiches:
        tag = "sandwich" if t["is_sandwich"] else "closed_round_trip"
        roles[t["front"]["tx"]].add(tag + "_front")
        roles[t["back"]["tx"]].add(tag + "_back")
        for v in t["victims"]:
            roles[v["tx"]].add(tag + "_victim")
    for t in loose:
        roles[t["front"]].add("loose_front")
        roles[t["back"]].add("loose_back")
        for v in t["victims"]:
            roles[v].add("loose_victim")
    for b in backruns:
        roles[b["backrun"]["tx"]].add("backrun_arbitrage" if b["cycle"] else "backrun_adjacent")
        roles[b["target"]["tx"]].add("backrun_target")
    hits = {h: sorted(roles[h]) for h in hashes if roles.get(h)}
    return dict(transactions=len(hashes), with_role=len(hits),
                roles=dict(sorted(Counter(r for v in hits.values() for r in v).items())), examples=hits)


def block_times(src, blocks):
    out = {}
    for b in (blocks[0], blocks[-1]):
        out[str(b)] = integer(src.call("eth_getBlockByNumber", [hex(b), False])["timestamp"])
    return out


def plan_blocks(root, name):
    cfg = RUNS[name]
    if "start" in cfg:
        return list(range(cfg["start"], cfg["end"] + 1)), cfg["end"], None
    if name == "answer_set":
        c = json.loads((root / ANSWER_SET).read_text())
        return sorted(b for w in c["windows"] for b in range(w["start"], w["end"] + 1)), c["to_block"], None
    d = json.loads((root / VALIDATED_RESULTS).read_text())
    hashes = sorted({e["tx_hash"].lower() for e in d["episodes"] if e["status"] == "arbitrage_validated"})
    blocks = sorted({e["block_number"] for e in d["episodes"] if e["status"] == "arbitrage_validated"})
    return blocks, d["to_block"], hashes


def run(root, name, key, offline, workers, progress=print):
    cfg = RUNS[name]
    out = root / "sandwich"
    src = ChainSource(out / "cache" / cfg["chain"], cfg["chain"], key, offline)
    blocks, to_block, hashes = plan_blocks(root, name)
    swaps, stats, sandwiches, loose, backruns = run_blocks(src, cfg["chain"], blocks, to_block, progress, workers)
    null_counts = shuffled_control(swaps)
    result = dict(version=VERSION, generated_at=now(), name=name, label=cfg["label"], chain=cfg["chain"],
                  first_block=blocks[0], last_block=blocks[-1], to_block=to_block, block_times=block_times(src, blocks),
                  code_sha256=digest(Path(__file__).read_bytes()), new_requests=src.requests,
                  http_requests=src.http_requests, closure_tolerance=str(CLOSURE_TOLERANCE),
                  loose_tolerance=str(LOOSE_TOLERANCE),
                  summary=summarize(cfg["chain"], blocks, swaps, stats, sandwiches, loose, backruns, null_counts),
                  sandwiches=sandwiches, loose=loose, backruns=backruns,
                  scope="Same-block, same-market patterns from receipts; not labels. Internal ETH transfers "
                        "(e.g. builder payments) are not observed.")
    if hashes is not None:
        result["validated_check"] = membership(hashes, sandwiches, loose, backruns)
    write_json(out / f"{name}.json", result)
    return result


def cache_requests(out):
    """Responses ever stored in each chain's cache, by method (each one was one successful new request).
    Retries are not stored; the http_requests of an online run counts them."""
    counts = {}
    for chain_dir in sorted((out / "cache").glob("*")):
        counts[chain_dir.name] = dict(sorted(Counter(json.loads(m.read_text())["request"]["method"]
                                                     for m in (chain_dir / "responses").glob("*.meta.json")).items()))
    return counts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, default=ROOT / "radius-data", help="radius-data folder (outside the repo)")
    ap.add_argument("--only", nargs="*", choices=sorted(RUNS), help="runs to do (default: all)")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--workers", type=int, default=3, help="threads for block receipts (online only)")
    args = ap.parse_args()
    key = None if args.offline else env_key("ALCHEMY_API_KEY")
    totals = {}
    for name in args.only or RUNS:
        r = run(args.root, name, key, args.offline, args.workers)
        s = r["summary"]
        totals[name] = dict(new_requests=r["new_requests"], http_requests=r["http_requests"])
        print(json.dumps(dict(run=name, blocks=s["blocks"], sandwiches=s["sandwiches"],
                              backruns_adjacent=s["backruns_adjacent"], backrun_arbitrage=s["backrun_arbitrage"],
                              new_requests=r["new_requests"], http_requests=r["http_requests"])))
    summary_path = args.root / "sandwich" / "summary.json"
    runs = {n: json.loads((args.root / "sandwich" / f"{n}.json").read_text()) for n in RUNS
            if (args.root / "sandwich" / f"{n}.json").exists()}
    write_json(summary_path, dict(version=VERSION, generated_at=now(),
                                  runs={n: dict(label=r["label"], chain=r["chain"], first_block=r["first_block"],
                                                last_block=r["last_block"], block_times=r["block_times"],
                                                new_requests=r["new_requests"], http_requests=r["http_requests"],
                                                summary=r["summary"]) for n, r in runs.items()},
                                  this_invocation=totals, cache_responses=cache_requests(args.root / "sandwich")))


if __name__ == "__main__":
    main()
