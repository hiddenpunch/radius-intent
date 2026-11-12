"""Direct evidence verifier: one-transaction (atomic) arbitrage episodes judged from raw receipts.

The subject is the EOA that sent the transaction and the contract it called (plus executors linked
by logs, see `helpers`). Inside one transaction we look for swaps across markets that start and
close on the same token, then judge the seven required gates of screen_scoring.GATES from raw
RPC responses only. A gate that cannot be checked from the raw data is `pending`, never `met`.

Free Alchemy plan (2026-11 probe): eth_getTransactionReceipt, eth_call at past blocks,
eth_getBalance, alchemy_getAssetTransfers work; trace_transaction / debug_traceTransaction are
refused ("not available on the Free tier"); eth_getLogs is limited to a 10-block range.
So internal calls and internal ETH transfers are not observed; native ETH is reconciled with
balances before/after the block instead (see `native_reconciliation`).

Every response is stored byte-for-byte with its request and SHA-256 (cache/responses), so
`--offline` recomputes the same results without network or API key.

Usage:
  RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/direct_evidence.py \
      --targets radius-data/direct_evidence/targets.json --out radius-data/direct_evidence/run
  python3 data-pipeline/direct_evidence.py --targets ... --out ... --offline
  python3 data-pipeline/direct_evidence.py --tx-list radius-data/answer_set/tx_hashes.txt \
      --out radius-data/answer_set --cache radius-data/answer_set/raw   # -> predictions.json
Results contain full addresses and stay outside the repository (radius-data/).
"""
import argparse
from collections import Counter, defaultdict
from fractions import Fraction
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from pipeline import V2, V3, TRANSFER, decode_swap, digest, encoded, integer, now, write_json
from analyze_cases import APPROVAL, LIQUIDATION_EVENTS
from criteria_v2 import THRESHOLDS, decompose
from screen_scoring import ENTRYPOINTS, GATES
from verify_atomic import decimal, words
from verify_pokt import keccak256

ROOT = Path(__file__).resolve().parent.parent
VERSION = "direct-evidence-v1"
ENDPOINT = "alchemy:base-mainnet"  # recorded label; the real URL carries the API key
DEFAULT_TO_BLOCK = 0x32B7F9A  # newest transaction in radius-data/known_arb5 raw (2026-10-28 02:21 UTC)


def topic(signature):
    return "0x" + keccak256(signature.encode()).hex()


ZERO = "0x" + "0" * 40
WETH = "0x4200000000000000000000000000000000000006"
USDC = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
# Uniswap V3 WETH/USDC 0.05% on Base; identity re-checked through the factory before use.
ETH_USDC_POOL = "0xd0b53d9277642d899df5c87a3966a349a798f224"
UNIV3_FACTORY = "0x33128a8fc17869897dce68ed026d694621f6fdfd"
V4_POSITION_MANAGER = "0x7c5f5a4bbd8fd63184577525326123b519429bdc"  # poolKeys(bytes25); key re-hashed to the id
V4_STATE_VIEW = "0xa3c0c9b65bad0b08107aa264b0f3db444b867a71"
SLOT0, GET_RESERVES, FEE, TOKEN0, TOKEN1, STABLE = ("0x3850c7bd", "0x0902f1ac", "0xddca3f43",
                                                    "0x0dfe1681", "0xd21220a7", "0x22be3de1")
V4_GET_SLOT0 = "0xc815641c"

PANCAKE_V3 = topic("Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)")
AERO_V2 = topic("Swap(address,address,uint256,uint256,uint256,uint256)")
V4_SWAP = topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
SWAP_KINDS = {V2: "uniswap_v2", AERO_V2: "aerodrome_v2", V3: "v3_compatible", PANCAKE_V3: "pancake_v3",
              V4_SWAP: "uniswap_v4"}
V2_SYNC = topic("Sync(uint112,uint112)")
AERO_SYNC = topic("Sync(uint256,uint256)")
WETH_DEPOSIT = topic("Deposit(address,uint256)")
WETH_WITHDRAWAL = topic("Withdrawal(address,uint256)")
FLASH_EVENTS = {
    topic("FlashLoan(address,address,uint256,uint256)"): "Balancer V2 FlashLoan",
    topic("FlashLoan(address,address,uint256)"): "Morpho Blue FlashLoan",
    topic("FlashLoan(address,address,address,uint256,uint8,uint256,uint16)"): "Aave V3 FlashLoan",
    topic("Flash(address,address,uint256,uint256,uint256,uint256)"): "Uniswap V3 Flash",
}
LIQUIDITY_EVENTS = {
    topic("Mint(address,address,int24,int24,uint128,uint256,uint256)"): "V3 Mint",
    topic("Burn(address,int24,int24,uint128,uint256,uint256)"): "V3 Burn",
    topic("Collect(address,address,int24,int24,uint128,uint128)"): "V3 Collect",
    topic("ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)"): "V4 ModifyLiquidity",
    topic("Mint(address,uint256,uint256)"): "V2 Mint",
    topic("Burn(address,uint256,uint256,address)"): "V2 Burn",
    topic("Claim(address,address,uint256,uint256)"): "Aerodrome V2 Claim",
}
# Aerodrome V2 pools emit Fees inside every swap (fee accrual), so it belongs to the swap itself.
AERO_FEES = topic("Fees(address,uint256,uint256)")
NEUTRAL = {TRANSFER, APPROVAL, V2_SYNC, AERO_SYNC, WETH_DEPOSIT, WETH_WITHDRAWAL, AERO_FEES}
# analyze_cases.LIQUIDATION_EVENTS plus Compound V2 forks (Moonwell on Base), seen in the known bots.
LIQUIDATIONS = dict(LIQUIDATION_EVENTS, **{
    topic("LiquidateBorrow(address,address,uint256,address,uint256)"):
        "Compound V2 LiquidateBorrow(address,address,uint256,address,uint256)"})
# Lending state changes and incentive payouts: profit could be a reward/interest, not a price gap.
LENDING_OR_REWARD_EVENTS = {topic(s): s for s in (
    "RepayBorrow(address,address,uint256,uint256,uint256)", "Borrow(address,uint256,uint256,uint256)",
    "Redeem(address,uint256,uint256)", "ReservesAdded(address,uint256,uint256)",
    "AccrueInterest(uint256,uint256,uint256,uint256)", "AccrueInterest(uint256,uint256,uint256)",
    "DistributedSupplierComp(address,address,uint256,uint256)",
    "DistributedBorrowerComp(address,address,uint256,uint256)",
    "DisbursedSupplierRewards(address,address,address,uint256)",
    "DisbursedBorrowerRewards(address,address,address,uint256)",
    "ReserveDataUpdated(address,uint256,uint256,uint256,uint256,uint256)",
    "Supply(address,address,address,uint256,uint16)", "Withdraw(address,address,address,uint256)",
    "Borrow(address,address,address,uint256,uint8,uint256,uint16)", "Repay(address,address,address,uint256,bool)",
    "Mint(address,address,uint256,uint256,uint256)", "Burn(address,address,uint256,uint256,uint256)",
    "BalanceTransfer(address,address,uint256,uint256)",
    "AccrueInterest(bytes32,uint256,uint256,uint256)", "Supply(bytes32,address,address,uint256,uint256)",
    "Withdraw(bytes32,address,address,address,uint256,uint256)",
    "Borrow(bytes32,address,address,address,uint256,uint256)", "Repay(bytes32,address,address,uint256,uint256)",
    "SupplyCollateral(bytes32,address,address,uint256)",
    "WithdrawCollateral(bytes32,address,address,address,uint256)")}
GATE_ORDER = ("successful_execution", "distinct_markets", "same_asset_quantity", "complete_cash_flow",
              "net_profit", "price_gap_source", "alternatives")
assert set(GATE_ORDER) == GATES
STATUSES = ("arbitrage_validated", "liquidation", "lp_redemption", "hold", "not_arbitrage")
MAX_CYCLE_LEGS = 6


def env_key(name):
    """Read a key from .env without printing it. RADIUS_ENV_FILE may point at the original checkout's .env."""
    path = Path(os.environ.get("RADIUS_ENV_FILE") or ROOT / ".env")
    for line in path.read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f".env 에 {name} 가 없습니다")


class RPCError(RuntimeError):
    def __init__(self, method, error):
        super().__init__(f"{method}: {encoded(error)[:200]}")
        self.error = error


class Source:
    """Immutable JSON-RPC response cache. Bodies are stored byte-for-byte with request and SHA-256.

    Requests must use fixed block numbers; moving tags would make the cache lie on replay.
    """
    METHODS = {"eth_getTransactionReceipt", "eth_getTransactionByHash", "eth_getBlockByNumber", "eth_getBlockReceipts",
               "eth_call", "eth_getLogs", "eth_getCode", "eth_getBalance", "alchemy_getAssetTransfers",
               "trace_transaction", "debug_traceTransaction"}

    def __init__(self, out, key=None, offline=False, transport=None):
        self.out, self.offline = Path(out), offline
        self.url = None if key is None else "https://base-mainnet.g.alchemy.com/v2/" + key
        self.transport = transport or self.fetch
        (self.out / "responses").mkdir(parents=True, exist_ok=True)
        self.last = 0.0
        self.requests = 0

    def path(self, method, params):
        request = dict(jsonrpc="2.0", id=1, method=method, params=params)
        return request, self.out / "responses" / (digest((ENDPOINT + encoded(request)).encode()) + ".json")

    def call(self, method, params):
        if method not in self.METHODS:
            raise ValueError("Only allowlisted read-only RPC methods are supported")
        if any(p in ("latest", "pending", "safe", "finalized") for p in params if isinstance(p, str)):
            raise ValueError("Moving block tags are not cacheable evidence")
        request, body_path = self.path(method, params)
        meta_path = body_path.with_suffix(".meta.json")
        if body_path.exists() and meta_path.exists():
            body = body_path.read_bytes()
            meta = json.loads(meta_path.read_text())
            if digest(body) != meta["sha256"]:
                raise ValueError("Cached response checksum mismatch")
        else:
            if self.offline or (self.url is None and self.transport == self.fetch):
                raise RuntimeError(f"Offline cache miss: {method} {encoded(params)[:120]}")
            body = self.transport(request)
            self.requests += 1
            meta = dict(endpoint=ENDPOINT, request=request, retrieved_at=now(), sha256=digest(body),
                        body_path=str(body_path.relative_to(self.out)))
            body_path.write_bytes(body)
            write_json(meta_path, meta)
        answer = json.loads(body)
        if "error" in answer:
            raise RPCError(method, answer["error"])
        return answer["result"]

    def ref(self, method, params):
        """Pointer to the stored raw response that backs a piece of evidence."""
        request, body_path = self.path(method, params)
        return dict(method=method, response=str(body_path.relative_to(self.out)))

    def fetch(self, request):
        data = encoded(request).encode()
        for attempt in range(6):
            time.sleep(max(0, 0.15 - (time.monotonic() - self.last)))
            self.last = time.monotonic()
            try:
                req = urllib.request.Request(self.url, data, {"content-type": "application/json",
                                                             "user-agent": "radius-intent-research/1.0"})
                with urllib.request.urlopen(req, timeout=60) as response:
                    body = response.read()
                answer = json.loads(body)
                if "error" in answer and answer["error"].get("code") == 429:
                    raise urllib.error.HTTPError("", 429, "rate", None, None)
                return body
            except urllib.error.HTTPError as error:
                if error.code in (429, 500, 502, 503, 504) and attempt < 5:
                    time.sleep(2 * (attempt + 1))
                    continue
                # Plan refusals are kept as an error body (evidence of the limit); the URL is never stored.
                text = error.read().decode(errors="replace") if error.fp else ""
                return encoded(dict(jsonrpc="2.0", id=1, error=dict(code=f"http_{error.code}",
                                                                    message=text[:300]))).encode()
            except (urllib.error.URLError, TimeoutError):
                if attempt == 5:
                    raise RuntimeError(f"{request['method']}: network unavailable") from None
                time.sleep(2 * (attempt + 1))


# ------------------------------------------------------------------ pure decoding (tested offline)

def signed(value):
    return value - 2**256 if value >= 2**255 else value


def address_topic(value):
    return "0x" + value[-40:].lower()


def classify_logs(logs):
    """Split receipt logs into transfers, WETH wraps, swaps (raw), flash/liquidation/liquidity and unknown."""
    out = dict(transfers=[], wraps=[], swap_logs=[], flash=[], liquidation=[], liquidity=[], lending=[], unidentified=[],
               non_erc20_transfer=[])
    for log in logs:
        topics = [t.lower() for t in log["topics"]]
        index, emitter = integer(log["logIndex"]), log["address"].lower()
        head = topics[0] if topics else None
        if head == TRANSFER:
            if len(topics) == 3 and len(log["data"]) == 66:
                out["transfers"].append(dict(log_index=index, token=emitter, sender=address_topic(topics[1]),
                                             recipient=address_topic(topics[2]), amount=integer(log["data"])))
            else:  # ERC-721 style (4 topics) or malformed: not an ERC-20 amount
                out["non_erc20_transfer"].append(dict(log_index=index, emitter=emitter))
        elif head in (WETH_DEPOSIT, WETH_WITHDRAWAL) and emitter == WETH and len(topics) == 2:
            out["wraps"].append(dict(log_index=index, kind="deposit" if head == WETH_DEPOSIT else "withdrawal",
                                     account=address_topic(topics[1]), amount=integer(log["data"])))
        elif head in SWAP_KINDS:
            out["swap_logs"].append(dict(log, kind=SWAP_KINDS[head], log_index=index, emitter=emitter,
                                         topics=topics))
        elif head in FLASH_EVENTS:
            out["flash"].append(dict(log_index=index, emitter=emitter, name=FLASH_EVENTS[head],
                                     topics=topics, data=log["data"]))
        elif head in LIQUIDATIONS:
            out["liquidation"].append(dict(log_index=index, emitter=emitter, name=LIQUIDATIONS[head]))
        elif head in LIQUIDITY_EVENTS:
            out["liquidity"].append(dict(log_index=index, emitter=emitter, name=LIQUIDITY_EVENTS[head],
                                         topics=topics, data=log["data"]))
        elif head in LENDING_OR_REWARD_EVENTS:
            out["lending"].append(dict(log_index=index, emitter=emitter, name=LENDING_OR_REWARD_EVENTS[head]))
        elif head not in NEUTRAL:
            out["unidentified"].append(dict(log_index=index, emitter=emitter, topic0=head))
    return out


def decode_any_swap(log, tokens):
    """Normalize a supported swap log. tokens: (token0, token1) of the market (V4: currencies).

    V2/V3 amounts are from the pool's view; V4 amounts are from the caller's view (negative = paid).
    """
    kind, topics = log["kind"], log["topics"]
    base = dict(log_index=log["log_index"], kind=kind, emitter=log["emitter"])
    if kind in ("uniswap_v2", "aerodrome_v2"):
        swap = decode_swap(dict(topics=[V2] + topics[1:], data=log["data"], logIndex=hex(log["log_index"]),
                                address=log["emitter"]), *tokens)
        base.update(market=log["emitter"], caller=address_topic(topics[1]), recipient=address_topic(topics[2]))
    elif kind in ("v3_compatible", "pancake_v3"):
        raw = log["data"].removeprefix("0x")
        if kind == "pancake_v3":
            if len(raw) != 7 * 64:
                raise ValueError("Unsupported Pancake V3 Swap ABI")
            raw = raw[:5 * 64]
        swap = decode_swap(dict(topics=[V3] + topics[1:], data="0x" + raw, logIndex=hex(log["log_index"]),
                                address=log["emitter"]), *tokens)
        base.update(market=log["emitter"], caller=address_topic(topics[1]), recipient=address_topic(topics[2]),
                    post_sqrt_price_x96=words("0x" + raw)[2])
    elif kind == "uniswap_v4":
        w = words(log["data"])
        if len(w) != 6 or len(topics) != 3:
            raise ValueError("Unsupported V4 Swap ABI")
        a0, a1 = (v - 2**128 if v >= 2**127 else v for v in (w[0] & (2**128 - 1), w[1] & (2**128 - 1)))
        if a0 < 0 < a1:
            swap = dict(token_in=tokens[0], token_out=tokens[1], amount_in_raw=str(-a0), amount_out_raw=str(a1))
        elif a1 < 0 < a0:
            swap = dict(token_in=tokens[1], token_out=tokens[0], amount_in_raw=str(-a1), amount_out_raw=str(a0))
        else:
            raise ValueError("V4 swap does not exchange two nonzero assets")
        swap.update(log_index=log["log_index"], pool=log["emitter"], event_family="v4")
        base.update(market=log["emitter"] + ":" + topics[1], caller=address_topic(topics[2]),
                    recipient=address_topic(topics[2]), pool_id=topics[1], fee_pips=w[5],
                    post_sqrt_price_x96=w[2])
    else:
        raise ValueError("Unsupported swap kind")
    return dict(base, token_in=swap["token_in"].lower(), token_out=swap["token_out"].lower(),
                amount_in=int(swap["amount_in_raw"]), amount_out=int(swap["amount_out_raw"]))


def find_cycles(swaps, max_legs=MAX_CYCLE_LEGS):
    """Order-independent token cycles (nested callbacks can reverse event order). Each swap used once."""
    by_in = defaultdict(list)
    for swap in swaps:
        by_in[swap["token_in"]].append(swap)
    found = {}

    def walk(start, path, used):
        last = path[-1]
        if last["token_out"] == start and len(path) >= 2:
            key = tuple(sorted(s["log_index"] for s in path))
            found.setdefault((start, key), list(path))
            return
        if len(path) >= max_legs:
            return
        for nxt in by_in[last["token_out"]]:
            if nxt["log_index"] not in used:
                walk(start, path + [nxt], used | {nxt["log_index"]})

    for swap in sorted(swaps, key=lambda s: s["log_index"]):
        walk(swap["token_in"], [swap], {swap["log_index"]})
    cycles = []
    for (start, _), path in sorted(found.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        # Rotate so the leg with the lowest log index comes first; the start token follows.
        cycles.append(dict(start_token=start, legs=path, markets=sorted({s["market"] for s in path})))
    return cycles


def net_deltas(transfers, accounts):
    """Token deltas of the account group from ERC-20 Transfer logs (transfers inside the group cancel)."""
    deltas = defaultdict(int)
    for t in transfers:
        inside_from, inside_to = t["sender"] in accounts, t["recipient"] in accounts
        if inside_from and not inside_to:
            deltas[t["token"]] -= t["amount"]
        elif inside_to and not inside_from:
            deltas[t["token"]] += t["amount"]
    return {k: v for k, v in deltas.items() if v}


def wrap_adjusted(deltas, wraps, accounts):
    """Deltas where WETH burnt by withdrawal / minted by deposit is counted (WETH9 emits no Transfer)."""
    out = defaultdict(int, deltas)
    for w in wraps:
        if w["account"] in accounts:
            out[WETH] += w["amount"] if w["kind"] == "deposit" else -w["amount"]
    return {k: v for k, v in out.items() if v}


def helpers(classified, swaps, subject, protocol):
    """Executors the subject used inside this transaction (no traces, so linked by logs only):
    - pass_through: swap caller/recipient or flash borrower whose own token deltas (WETH wraps
      included) are exactly zero; it cannot carry token profit;
    - direct_link: the caller (msg.sender) of a decoded swap that also exchanged tokens directly
      with the EOA/contract in this transaction.
    Returns {address: basis}. Unwrapped WETH only counts if native balances reconcile."""
    candidates, callers = set(), {s["caller"] for s in swaps}
    for s in swaps:
        candidates.update([s["caller"], s["recipient"]])
    for f in classified["flash"]:
        candidates.add(address_topic(f["topics"][1]))
    candidates -= set(subject) | set(protocol) | {ZERO}
    linked = {t["sender"] for t in classified["transfers"] if t["recipient"] in subject} | \
             {t["recipient"] for t in classified["transfers"] if t["sender"] in subject}
    chosen = {}
    for c in sorted(candidates):
        if not wrap_adjusted(net_deltas(classified["transfers"], {c}), classified["wraps"], {c}):
            chosen[c] = "pass_through"
        elif c in callers and c in linked:
            chosen[c] = "direct_link"
    return chosen


def swap_parties(swap_logs):
    """Caller (msg.sender) and recipient of each supported swap log, read from topics only."""
    parties = []
    for log in swap_logs:
        t = log["topics"]
        if len(t) < 3:
            continue
        caller = address_topic(t[2] if log["kind"] == "uniswap_v4" else t[1])
        parties.append(dict(emitter=log["emitter"], caller=caller, recipient=address_topic(t[2])))
    return parties


def group_helpers(receipt, classified):
    eoa, contract = receipt["from"].lower(), (receipt.get("to") or "").lower()
    subject = {eoa} | ({contract} if contract else set())
    parties = swap_parties(classified["swap_logs"])
    protocol = ({p["emitter"] for p in parties} | {t["token"] for t in classified["transfers"]}
                | {f["emitter"] for f in classified["flash"]} | set(ENTRYPOINTS))
    return helpers(classified, parties, subject, protocol)


def transaction_group(receipt, classified):
    """Sender, called contract and helpers of a successful transaction (sender only if reverted)."""
    eoa, contract = receipt["from"].lower(), (receipt.get("to") or "").lower()
    if integer(receipt["status"]) != 1:
        return {eoa}
    return {eoa} | ({contract} if contract else set()) | set(group_helpers(receipt, classified))


def flash_terms(flash):
    """(lender, borrower, token, amount, fee) when the event carries them; None for unsupported layouts."""
    t, w = flash["topics"], words(flash["data"]) if flash["data"] not in ("0x", "") else []
    if flash["name"] == "Balancer V2 FlashLoan" and len(t) == 3 and len(w) == 2:
        return [(flash["emitter"], address_topic(t[1]), address_topic(t[2]), w[0], w[1])]
    if flash["name"] == "Morpho Blue FlashLoan" and len(t) == 3 and len(w) == 1:
        return [(flash["emitter"], address_topic(t[1]), address_topic(t[2]), w[0], 0)]
    if flash["name"] == "Aave V3 FlashLoan" and len(t) == 4 and len(w) == 4:
        return [(flash["emitter"], address_topic(t[1]), address_topic(t[2]), w[1], w[3])]
    if flash["name"] == "Uniswap V3 Flash" and len(t) == 3 and len(w) == 4 and flash.get("tokens"):
        # amount0, amount1 lent; paid0, paid1 = fee actually paid back (pool tokens read by the Verifier)
        return [(flash["emitter"], address_topic(t[2]), token, amount, paid)
                for token, amount, paid in zip(flash["tokens"], w[:2], w[2:]) if amount or paid]
    return None


def lender_status(classified, accounts):
    """Per flash lender: True when the subject group's net payment to it equals the fees its events state."""
    lenders = {}
    for f in classified["flash"]:
        terms = flash_terms(f)
        for lender, _borrower, token, amount, fee in terms or []:
            lenders.setdefault(lender, []).append((token, amount, fee))
    lender_ok = {}
    for lender, loans in lenders.items():
        net = defaultdict(int)  # lender's net gain per token from the subject group
        for t in classified["transfers"]:
            if t["sender"] == lender and t["recipient"] in accounts:
                net[t["token"]] -= t["amount"]
            if t["recipient"] == lender and t["sender"] in accounts:
                net[t["token"]] += t["amount"]
        fees = defaultdict(int)
        for token, _amount, fee in loans:
            fees[token] += fee
        lender_ok[lender] = ({k: v for k, v in net.items() if v} == {k: v for k, v in fees.items() if v})
    return lender_ok


def flash_repaid(classified, accounts):
    """Every flash event decoded and every lender repaid exactly the stated fee by the subject group."""
    if any(flash_terms(f) is None for f in classified["flash"]):
        return False
    status = lender_status(classified, accounts)
    return bool(status) and all(status.values())


def explain_transfers(classified, swaps, accounts, v4_tokens_ok, redemptions=()):
    """Every token transfer between the subject group and an outside counterparty must be explained by a
    decoded swap whose pool boundary matches exactly, a flash loan repaid with its stated fee, or the V4
    PoolManager whose per-token net equals the decoded V4 swaps. With `redemptions` (see redemption_legs)
    the liquidity-removal amounts join the pool boundary and the linked share-token burns are explained.
    Returns (explained, unexplained list)."""
    transfers = classified["transfers"]
    pools, extra_in, extra_out = {}, defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for s in swaps:
        if s["kind"] != "uniswap_v4":
            pools.setdefault(s["emitter"], []).append(s)
    for leg in redemptions:
        pools.setdefault(leg["pool"], [])
        for token, amount in leg["outputs"].items():
            extra_out[leg["pool"]][token] += amount
        if leg["kind"] == "v2_burn":  # LP tokens go back to the pair, which burns them (pair -> 0x0)
            extra_in[leg["pool"]][leg["lp_token"]] += leg["lp_amount"]
            extra_out[leg["pool"]][leg["lp_token"]] += leg["lp_amount"]
    pool_ok = {}
    for pool, rows in pools.items():
        inflow, outflow = defaultdict(int), defaultdict(int)
        for t in transfers:
            if t["recipient"] == pool:
                inflow[t["token"]] += t["amount"]
            if t["sender"] == pool:
                outflow[t["token"]] += t["amount"]
        need_in, need_out = defaultdict(int, extra_in[pool]), defaultdict(int, extra_out[pool])
        for s in rows:
            need_in[s["token_in"]] += s["amount_in"]
            need_out[s["token_out"]] += s["amount_out"]
        # Exact boundary: what the pool received/sent equals the decoded swap amounts.
        pool_ok[pool] = (dict(inflow) == dict(need_in) and dict(outflow) == dict(need_out))
    managers = {s["emitter"] for s in swaps if s["kind"] == "uniswap_v4"}
    manager_ok = {}
    for manager in managers:
        net = defaultdict(int)  # manager outflow minus inflow per token
        for t in transfers:
            if t["sender"] == manager:
                net[t["token"]] += t["amount"]
            if t["recipient"] == manager:
                net[t["token"]] -= t["amount"]
        need = defaultdict(int)
        for s in swaps:
            if s["emitter"] == manager:
                need[s["token_out"]] += s["amount_out"]
                need[s["token_in"]] -= s["amount_in"]
        manager_ok[manager] = v4_tokens_ok and ({k: v for k, v in net.items() if v} ==
                                                {k: v for k, v in need.items() if v})
    lender_ok = lender_status(classified, accounts)
    burned = {leg["burn_log_index"] for leg in redemptions if "burn_log_index" in leg}
    unexplained = []
    for t in transfers:
        inside_from, inside_to = t["sender"] in accounts, t["recipient"] in accounts
        if inside_from == inside_to:
            continue
        other = t["recipient"] if inside_from else t["sender"]
        ok = pool_ok.get(other) or manager_ok.get(other) or lender_ok.get(other) or t["log_index"] in burned
        if not ok:
            reason = ("pool_boundary_mismatch" if other in pool_ok else
                      "v4_settlement_mismatch" if other in manager_ok else
                      "flash_repayment_mismatch" if other in lender_ok else
                      "mint_or_burn" if other == ZERO else "counterparty_not_a_decoded_market")
            unexplained.append(dict(log_index=t["log_index"], token=t["token"], counterparty=other, reason=reason))
    return not unexplained, unexplained


def redemption_legs(logs, classified, accounts, tokens_of):
    """Liquidity-removal legs that paid the subject group, as LP token -> underlying edges:
    - v2_burn: a V2 Burn whose `to` is in the group; the pair's own token (burnt by the pair) -> token0/token1;
    - share_burn_v3_collect: a token the group burnt (Transfer to 0x0) whose own event carries the burnt
      amount and both nonzero amounts of a V3 Collect paid to the group by a pool that also emitted a V3
      Burn in this transaction (no trace, so this log is the link between the burn and the collect).
    A Collect with no such share token (an NFT position) has no ERC-20 leg that could close a cycle.
    tokens_of(pool) -> (token0, token1)."""
    legs, collects, burnt_pools = [], [], set()
    for l in classified["liquidity"]:
        t = l["topics"]
        if l["name"] == "V3 Burn":
            burnt_pools.add(l["emitter"])
        if l["name"] == "V3 Collect" and len(t) == 4 and len(l["data"]) == 2 + 3 * 64:
            w = words(l["data"])
            if address_topic("%064x" % w[0]) in accounts:
                collects.append((l, dict(zip(tokens_of(l["emitter"]), w[1:]))))
        if l["name"] == "V2 Burn" and len(t) == 3 and len(l["data"]) == 2 + 2 * 64 and address_topic(t[2]) in accounts:
            pair, (a0, a1) = l["emitter"], words(l["data"])
            lp = sum(x["amount"] for x in classified["transfers"]
                     if x["token"] == pair and x["sender"] == pair and x["recipient"] == ZERO)
            legs.append(dict(kind="v2_burn", lp_token=pair, lp_amount=lp, pool=pair, log_indices=[l["log_index"]],
                             outputs={k: v for k, v in zip(tokens_of(pair), (a0, a1)) if v}))
    for burn in classified["transfers"]:
        if burn["recipient"] != ZERO or burn["sender"] not in accounts:
            continue
        own = [l for l in logs if l["address"].lower() == burn["token"] and l["topics"]
               and l["topics"][0].lower() != TRANSFER and len(l["data"]) > 2 and (len(l["data"]) - 2) % 64 == 0]
        for collect, amounts in collects:
            outputs = {k: v for k, v in amounts.items() if v}
            if collect["emitter"] not in burnt_pools or not outputs:
                continue
            link = next((l for l in own if {burn["amount"], *outputs.values()} <= set(words(l["data"]))), None)
            if link:
                legs.append(dict(kind="share_burn_v3_collect", lp_token=burn["token"], lp_amount=burn["amount"],
                                 pool=collect["emitter"], outputs=outputs, burn_log_index=burn["log_index"],
                                 log_indices=[burn["log_index"], collect["log_index"], integer(link["logIndex"])]))
                break
    return legs


def marginal_rate(leg, state):
    """Pre-trade token_out per token_in at the marginal price, after the LP fee. None if unsupported."""
    fee = state.get("fee")
    if fee is None:
        return None
    if "sqrt_price_x96" in state:
        sqrt = state["sqrt_price_x96"]
        if sqrt <= 0:
            return None
        price = Fraction(sqrt * sqrt, 2**192)  # token1 per token0
        rate = price if leg["token_in"] == state["token0"] else 1 / price
    elif "reserves" in state:
        r0, r1 = state["reserves"]
        if not r0 or not r1:
            return None
        rate = Fraction(r1, r0) if leg["token_in"] == state["token0"] else Fraction(r0, r1)
    else:
        return None
    return rate * (1 - fee)


def v2_fee(leg, reserves, token0):
    """Fee implied by a constant-product swap: out = in*(1-f)*R_out / (R_in + in*(1-f))."""
    r_in, r_out = reserves if leg["token_in"] == token0 else reserves[::-1]
    a, o = leg["amount_in"], leg["amount_out"]
    if not (a > 0 and 0 < o < r_out):
        return None
    effective = Fraction(o * r_in, r_out - o)  # = in*(1-f)
    fee = 1 - effective / a
    return fee if 0 <= fee < Fraction(1, 10) else None


def gap_share(cycle, rates):
    """criteria_v2 price-gap share for an atomic cycle. All legs share one timestamp, so the time
    component is zero; 2-leg cycles go through decompose(), longer ones use the product of rates."""
    legs = cycle["legs"]
    product = Fraction(1)
    for leg, rate in zip(legs, rates):
        product *= rate
    if len(legs) == 2:
        first, second = legs
        quote = cycle["start_token"]
        prices = {first["market"]: 1 / rates[0], second["market"]: rates[1]}  # quote per asset
        metrics = decompose([
            dict(tx_hash="tx", market=first["market"], side="buy", quantity=Fraction(first["amount_out"]),
                 value=Fraction(first["amount_in"]), time=0),
            dict(tx_hash="tx", market=second["market"], side="sell", quantity=Fraction(second["amount_in"]),
                 value=Fraction(second["amount_out"]), time=0)],
            lambda market, t, side: prices[market])
        share = metrics["price_gap_share"]
        basis = f"criteria_v2.decompose (quote={quote}, asset={first['token_out']})"
    else:
        share = Fraction(1) if product > 1 else Fraction(0)
        basis = "time component 0 in one transaction; share = 1 if fee-adjusted pre-trade rate product > 1"
    return dict(price_gap_share=share, pre_trade_rate_product=product, basis=basis)


def gate(status, detail, evidence=()):
    assert status in ("met", "not_met", "pending", "alternative_observed")
    return dict(status=status, detail=detail, evidence=list(evidence))


def decide(gates, liquidation, transfers_explained=False):
    """Liquidation first; all met -> validated. A failed gate only settles not_arbitrage when the cash
    flow is settled (reverted, nothing to explain, cash flow judged, or every token transfer of the
    subject explained by decoded markets); a failure seen on a partly unexplained cash flow may be an
    artefact of the missing part, so it stays on hold."""
    if liquidation:
        return "liquidation"
    states = {k: gates[k]["status"] for k in GATE_ORDER}
    if all(s == "met" for s in states.values()):
        return "arbitrage_validated"
    if states["successful_execution"] == "not_met":
        return "not_arbitrage"
    if "not_met" in states.values() and (states["complete_cash_flow"] in ("met", "not_met") or transfers_explained):
        return "not_arbitrage"
    return "hold"


# ------------------------------------------------------------------ evidence gathering per transaction

class Verifier:
    def __init__(self, src, to_block=DEFAULT_TO_BLOCK):
        self.src, self.to_block = src, to_block
        self.tokens, self.v4_keys, self.stable = {}, {}, {}
        self.activity = {}  # account -> {block: [tx hashes]} from collected transfer lists
        self.values, self.list_values = {}, set()  # tx hash -> top-level ETH value (wei)
        self.reference_pool = None

    def note(self, account, row):
        hashes = self.activity.setdefault(account, defaultdict(list))[row["block"]]
        if row["hash"] not in hashes:
            hashes.append(row["hash"])
        if row.get("value") is not None:
            self.values[row["hash"]] = row["value"]
            self.list_values.add(row["hash"])

    # --- metadata -------------------------------------------------------------------------
    def pool_tokens(self, pool):
        if pool not in self.tokens:
            # Immutable for V2/V3-style pools; read at the run's fixed block so replays hit the cache.
            values = []
            for selector in (TOKEN0, TOKEN1):
                values.append("0x" + self.src.call("eth_call", [dict(to=pool, data=selector),
                                                                hex(self.to_block)])[-40:])
            self.tokens[pool] = tuple(v.lower() for v in values)
        return self.tokens[pool]

    def v4_key(self, pool_id):
        """Currencies from PositionManager.poolKeys, accepted only if keccak(abi.encode(key)) == id."""
        if pool_id not in self.v4_keys:
            data = "0x" + keccak256(b"poolKeys(bytes25)").hex()[:8] + pool_id[2:52] + "0" * 14
            try:
                answer = self.src.call("eth_call", [dict(to=V4_POSITION_MANAGER, data=data), hex(self.to_block)])
                raw = answer.removeprefix("0x")
                key = None
                if len(raw) == 5 * 64 and "0x" + keccak256(bytes.fromhex(raw)).hex() == pool_id:
                    w = words(answer)
                    key = dict(currency0="0x%040x" % w[0], currency1="0x%040x" % w[1], fee=w[2],
                               hooks="0x%040x" % w[4])
            except RPCError:
                key = None
            self.v4_keys[pool_id] = key
        return self.v4_keys[pool_id]

    def is_stable(self, pool):
        if pool not in self.stable:
            try:
                self.stable[pool] = words(self.src.call("eth_call", [dict(to=pool, data=STABLE),
                                                                     hex(self.to_block)]))[0] != 0
            except (RPCError, ValueError):
                self.stable[pool] = None
        return self.stable[pool]

    def decode_swaps(self, classified):
        swaps, errors = [], []
        for log in classified["swap_logs"]:
            try:
                if log["kind"] == "uniswap_v4":
                    key = self.v4_key(log["topics"][1])
                    if key is None:
                        raise ValueError("V4 pool key unavailable or does not hash to the pool id")
                    tokens = (key["currency0"], key["currency1"])
                    swap = decode_any_swap(log, tokens)
                    swap["v4_hooks"] = key["hooks"]
                else:
                    swap = decode_any_swap(log, self.pool_tokens(log["emitter"]))
                swaps.append(swap)
            except (ValueError, RPCError) as error:
                errors.append(dict(log_index=log["log_index"], kind=log["kind"], error=str(error)[:160]))
        return swaps, errors

    # --- pre-trade prices -----------------------------------------------------------------
    def pre_trade_state(self, leg, block, tx_index):
        """Pool state before the transaction: the last same-block log from an earlier transaction, else
        the previous block's state. Returns dict(token0, fee, sqrt_price_x96|reserves, sources) or reason."""
        sources = []
        if leg["kind"] == "uniswap_v4":
            if leg.get("v4_hooks") != ZERO:
                return dict(reason="v4_hooked_pool_pricing_not_supported")
            key = self.v4_keys[leg["pool_id"]]
            params = [dict(address=leg["emitter"], topics=[V4_SWAP, leg["pool_id"]],
                           fromBlock=hex(block), toBlock=hex(block))]
            logs = self.src.call("eth_getLogs", params)
            sources.append(self.src.ref("eth_getLogs", params))
            earlier = [l for l in logs if integer(l["transactionIndex"]) < tx_index]
            if earlier:
                sqrt = words(max(earlier, key=lambda l: integer(l["logIndex"]))["data"])[2]
            else:
                params = [dict(to=V4_STATE_VIEW, data=V4_GET_SLOT0 + leg["pool_id"][2:]), hex(block - 1)]
                sqrt = words(self.src.call("eth_call", params))[0]
                sources.append(self.src.ref("eth_call", params))
            return dict(token0=key["currency0"], sqrt_price_x96=sqrt, fee=Fraction(leg["fee_pips"], 10**6),
                        fee_basis="fee field of this V4 Swap event", sources=sources)
        pool = leg["emitter"]
        token0 = self.tokens[pool][0]
        params = [dict(address=pool, fromBlock=hex(block), toBlock=hex(block))]
        logs = self.src.call("eth_getLogs", params)
        sources.append(self.src.ref("eth_getLogs", params))
        earlier = sorted((l for l in logs if integer(l["transactionIndex"]) < tx_index),
                         key=lambda l: integer(l["logIndex"]))
        if leg["kind"] in ("v3_compatible", "pancake_v3"):
            swaps = [l for l in earlier if l["topics"] and l["topics"][0].lower() in (V3, PANCAKE_V3)]
            if swaps:
                sqrt = words(swaps[-1]["data"])[2]
            else:
                params = [dict(to=pool, data=SLOT0), hex(block - 1)]
                sqrt = words(self.src.call("eth_call", params))[0]
                sources.append(self.src.ref("eth_call", params))
            params = [dict(to=pool, data=FEE), hex(block - 1)]
            try:
                fee = Fraction(words(self.src.call("eth_call", params))[0], 10**6)
            except (RPCError, ValueError):
                return dict(reason="fee_unreadable", sources=sources)
            sources.append(self.src.ref("eth_call", params))
            return dict(token0=token0, sqrt_price_x96=sqrt, fee=fee,
                        fee_basis="fee() at previous block", sources=sources)
        if leg["kind"] == "aerodrome_v2":
            stable = self.is_stable(pool)
            sources.append(self.src.ref("eth_call", [dict(to=pool, data=STABLE), hex(self.to_block)]))
            if stable is not False:
                return dict(reason="stable_or_unknown_curve_pool_not_constant_product", sources=sources)
        syncs = [l for l in earlier if l["topics"] and l["topics"][0].lower() in (V2_SYNC, AERO_SYNC)]
        if syncs:
            reserves = tuple(words(syncs[-1]["data"])[:2])
        else:
            params = [dict(to=pool, data=GET_RESERVES), hex(block - 1)]
            reserves = tuple(words(self.src.call("eth_call", params))[:2])
            sources.append(self.src.ref("eth_call", params))
        fee = v2_fee(leg, reserves, token0)
        if fee is None:
            return dict(reason="constant_product_fee_not_identifiable", sources=sources)
        return dict(token0=token0, reserves=reserves, fee=fee,
                    fee_basis="implied by this swap's amounts and pre-trade reserves", sources=sources)

    # --- gas in the start token -----------------------------------------------------------
    def gas_in(self, token, fee_wei, block):
        if token == WETH:
            return Fraction(fee_wei), dict(basis="WETH = ETH 1:1 (wei)", sources=[])
        if token == USDC:
            if self.reference_pool is None:
                data = ("0x1698ee82" + WETH[2:].zfill(64) + USDC[2:].zfill(64) + f"{500:064x}")
                found = self.src.call("eth_call", [dict(to=UNIV3_FACTORY, data=data), hex(self.to_block)])
                self.reference_pool = "0x" + found[-40:] == ETH_USDC_POOL
            if not self.reference_pool:
                return None, dict(basis="reference pool identity check failed", sources=[])
            params = [dict(to=ETH_USDC_POOL, data=SLOT0), hex(block - 1)]
            sqrt = words(self.src.call("eth_call", params))[0]
            price = Fraction(sqrt * sqrt, 2**192)  # USDC raw per WETH raw (token0=WETH)
            return fee_wei * price, dict(
                basis="Uniswap V3 WETH/USDC 0.05% slot0 at previous block (marginal, fee excluded)",
                pool=ETH_USDC_POOL, sources=[self.src.ref("eth_call", params)])
        return None, dict(basis="no gas conversion for this start token", sources=[])

    # --- native ETH -----------------------------------------------------------------------
    def tx_value(self, tx_hash):
        if tx_hash not in self.values:
            tx = self.src.call("eth_getTransactionByHash", [tx_hash])
            self.values[tx_hash] = integer(tx["value"])
        return self.values[tx_hash]

    def native_reconciliation(self, tx_hash, block, accounts):
        """Block-level check: the native balance change of the subject group over the block must equal,
        summed over every collected transaction of the group in that block, WETH withdrawals minus
        deposits by the group, minus fees the group paid, minus ETH value sent out of the group, plus
        ETH value received. Exact integers; any unseen native flow makes it pending, never met."""
        accounts, txs, groups = set(accounts), {tx_hash}, {}
        for _ in range(4):
            found = txs | {h for a in accounts for h in self.activity.get(a, {}).get(block, [])}
            for h in sorted(found - set(groups)):
                receipt = self.src.call("eth_getTransactionReceipt", [h])
                if integer(receipt["blockNumber"]) != block:
                    raise ValueError("Collected transaction list and receipt disagree on the block")
                classified = classify_logs(receipt["logs"])
                groups[h] = (receipt, classified, transaction_group(receipt, classified))
            grown = accounts.union(*(g[2] for g in groups.values()))
            if grown == accounts and found == txs:
                break
            accounts, txs = grown, found
        else:
            return dict(status="pending", reason="subject group in this block did not stabilise")
        checked = sorted(accounts)
        delta, sources, expected = 0, [], 0
        for account in checked:
            before, after = [account, hex(block - 1)], [account, hex(block)]
            delta += integer(self.src.call("eth_getBalance", after)) - integer(self.src.call("eth_getBalance", before))
            sources += [self.src.ref("eth_getBalance", before), self.src.ref("eth_getBalance", after)]
        for h in sorted(txs):
            receipt, classified, _ = groups[h]
            sender, to = receipt["from"].lower(), (receipt.get("to") or "").lower()
            expected += sum(w["amount"] * (1 if w["kind"] == "withdrawal" else -1)
                            for w in classified["wraps"] if w["account"] in accounts)
            if sender in accounts:
                expected -= (integer(receipt["gasUsed"]) * integer(receipt["effectiveGasPrice"])
                             + integer(receipt.get("l1Fee") or 0))
            if integer(receipt["status"]) == 1 and (sender in accounts) != (to in accounts):
                value = self.tx_value(h)
                expected += -value if sender in accounts else value
                if value:
                    sources.append(self.src.ref("eth_getTransactionByHash", [h]) if h not in self.list_values
                                   else dict(method="alchemy_getAssetTransfers", note="external value"))
        ok = delta == expected
        return dict(status="met" if ok else "pending",
                    reason=None if ok else "native balance change not explained by logs",
                    observed_delta_wei=str(delta), expected_delta_wei=str(expected), accounts=checked,
                    block_transactions=sorted(txs), sources=sources)

    # --- one transaction ------------------------------------------------------------------
    def assess(self, tx_hash, timestamp=None):
        receipt = self.src.call("eth_getTransactionReceipt", [tx_hash])
        ref = self.src.ref("eth_getTransactionReceipt", [tx_hash])
        eoa, contract = receipt["from"].lower(), (receipt.get("to") or "").lower() or None
        block, tx_index = integer(receipt["blockNumber"]), integer(receipt["transactionIndex"])
        fee_wei = (integer(receipt["gasUsed"]) * integer(receipt["effectiveGasPrice"])
                   + integer(receipt.get("l1Fee") or 0))
        record = dict(tx_hash=tx_hash, block_number=block, tx_index=tx_index, timestamp=timestamp,
                      eoa=eoa, contract=contract, receipt=ref, gas=dict(fee_wei=str(fee_wei),
                      l1_fee_wei=str(integer(receipt["l1Fee"])) if receipt.get("l1Fee") else None,
                      payer=eoa))
        where = lambda indices, note=None: dict(tx_hash=tx_hash, log_indices=list(indices),
                                                response=ref["response"], **({"note": note} if note else {}))
        gates = {}
        success = integer(receipt["status"]) == 1
        gates["successful_execution"] = gate("met" if success else "not_met", f"receipt.status={receipt['status']}",
                                             [where([], "receipt.status")])
        classified = classify_logs(receipt["logs"])
        record["events"] = dict(flash=[dict(log_index=f["log_index"], name=f["name"], emitter=f["emitter"])
                                       for f in classified["flash"]],
                                liquidation=classified["liquidation"],
                                liquidity=[{k: l[k] for k in ("log_index", "emitter", "name")}
                                           for l in classified["liquidity"]],
                                lending_or_reward=classified["lending"],
                                unidentified=classified["unidentified"],
                                non_erc20_transfer=classified["non_erc20_transfer"])
        liquidation = bool(classified["liquidation"])
        swaps, errors = ([], []) if not success else self.decode_swaps(classified)
        record["swaps"] = swaps
        record["swap_decode_errors"] = errors
        subject = {eoa} | ({contract} if contract else set())
        helper_map = group_helpers(receipt, classified) if success else {}
        accounts = subject | set(helper_map)
        record["subject"] = dict(eoa=eoa, contract=contract, helpers=sorted(helper_map), helper_basis=helper_map)
        for f in classified["flash"]:
            if f["name"] == "Uniswap V3 Flash":
                try:
                    f["tokens"] = self.pool_tokens(f["emitter"])
                except (RPCError, ValueError):
                    pass
        # A flash loan repaid with exactly its stated fee is funding, not another explanation of the profit.
        funded = bool(classified["flash"]) and success and flash_repaid(classified, accounts)
        flash_where = [where([f["log_index"] for f in classified["flash"]], "flash_loan_funding")] if funded else []
        flash_note = "; flash loan repaid with its stated fee (funding, not an alternative)" if funded else ""
        alternatives = []
        if liquidation:
            alternatives.append(("liquidation", [l["log_index"] for l in classified["liquidation"]]))
        if classified["flash"] and not funded:
            alternatives.append(("flash_loan", [f["log_index"] for f in classified["flash"]]))
        if classified["liquidity"]:
            alternatives.append(("liquidity_add_remove_or_fee_claim", [l["log_index"] for l in classified["liquidity"]]))
        if classified["lending"]:
            alternatives.append(("lending_or_reward_event", [l["log_index"] for l in classified["lending"]]))
        if classified["non_erc20_transfer"]:
            alternatives.append(("nft_or_non_erc20_transfer", [l["log_index"] for l in classified["non_erc20_transfer"]]))
        if alternatives:
            gates["alternatives"] = gate("alternative_observed", "; ".join(a for a, _ in alternatives),
                                         [where(i, a) for a, i in alternatives])
        elif classified["unidentified"]:
            gates["alternatives"] = gate("pending", "unidentified events cannot be excluded" + flash_note,
                                         [where([u["log_index"] for u in classified["unidentified"]])] + flash_where)
        else:
            gates["alternatives"] = gate("met", "all receipt events are transfers, approvals, swaps, syncs or WETH wraps"
                                         + flash_note, [where([], "all logs")] + flash_where)
        record["flash_loan_funding"] = funded
        deltas = net_deltas(classified["transfers"], accounts)
        record["net_token_deltas"] = {k: str(v) for k, v in sorted(deltas.items())}
        cycles = find_cycles(swaps) if success else []
        record["cycles"] = [dict(start_token=c["start_token"], log_indices=[l["log_index"] for l in c["legs"]],
                                 markets=c["markets"]) for c in cycles]
        record["reasons"] = []
        pending_rest = lambda why: {k: gate("pending" if success else "not_met", why) for k in
                                    ("distinct_markets", "same_asset_quantity", "complete_cash_flow",
                                     "net_profit", "price_gap_source")}
        if not success:
            gates.update(pending_rest("reverted transaction: no state change"))
            record["reasons"].append("reverted")
        elif not cycles:
            moved = bool(classified["transfers"] or classified["wraps"])
            # Unknown events or liquidity redemptions may close a cycle outside decoded swaps.
            undecodable = bool(errors) or (moved and bool(classified["unidentified"] or classified["liquidity"]
                                                          or classified["lending"]))
            for k in ("distinct_markets", "same_asset_quantity", "complete_cash_flow", "net_profit", "price_gap_source"):
                gates[k] = gate("pending" if undecodable else "not_met",
                                "swaps not fully decoded; a cycle cannot be excluded" if undecodable else
                                "no closed swap cycle among decoded swaps" if swaps else
                                "no supported swap event" + ("" if moved else " and no token movement"),
                                [where([s["log_index"] for s in swaps])])
            gains = {k: v for k, v in deltas.items() if v}
            record["reasons"].append(
                "gain_closes_outside_swaps_via_liquidity_redemption" if undecodable and classified["liquidity"]
                and len(gains) == 1 and next(iter(gains.values())) > 0 else
                "undecoded_swaps_or_events" if undecodable else
                "no_closed_cycle" if swaps else "no_swap" if moved else "no_token_movement")
        else:
            self.judge_cycle(record, gates, cycles, swaps, errors, classified, accounts, deltas, receipt,
                             block, tx_index, fee_wei, where)
        record["gates"] = {k: gates[k] for k in GATE_ORDER}
        record["status"] = decide(record["gates"], liquidation,
                                  bool(cycles) and not record.get("unexplained_transfers"))
        if record["status"] == "liquidation":
            record["reasons"].append("liquidation_event")
        elif cycles and record["status"] != "arbitrage_validated":
            record["reasons"] += [f"{k}:{gates[k]['status']}" for k in GATE_ORDER if gates[k]["status"] != "met"]
        flash_only = (record["status"] == "hold" and gates["alternatives"]["detail"] == "flash_loan"
                      and all(gates[k]["status"] == "met" for k in GATE_ORDER if k != "alternatives"))
        record["flash_loan_is_only_open_gate"] = flash_only
        if record["status"] == "hold" and classified["liquidity"]:
            record["lp_redemption"] = self.lp_redemption(record, receipt, classified, swaps, errors, accounts,
                                                         deltas, block, fee_wei)
            if record["lp_redemption"]["status"] == "met":
                record["status"] = "lp_redemption"
                record["reasons"].append("lp_redemption")
        return record

    def lp_redemption(self, record, receipt, classified, swaps, errors, accounts, deltas, block, fee_wei):
        """Separate type, never arbitrage: a token leaves the subject through decoded swaps and comes back
        through a liquidity-removal leg (redemption_legs) on a closed token path; the subject ends with a
        gain in exactly one token and no other change; every subject transfer is explained by swaps, flash
        repayments and those legs; native balances reconcile; the gain exceeds gas. Events other than swaps/transfers are allowed only when they belong to
        the legs (their Burn/Collect, the share token's and the Burn owner's own events) or are repaid flash
        loans. Returns dict(status=met|not_met, detail, ...)."""
        out = lambda ok, detail, **kw: dict(status="met" if ok else "not_met", detail=detail, **kw)
        if errors:
            return out(False, "swaps not fully decoded")
        try:
            legs = redemption_legs(receipt["logs"], classified, accounts, self.pool_tokens)
        except (RPCError, ValueError) as error:
            return out(False, "liquidity leg tokens unreadable: " + str(error)[:120])
        if not legs:
            return out(False, "no liquidity-removal leg paid the subject")
        if len(deltas) != 1 or next(iter(deltas.values())) <= 0:
            return out(False, "subject does not end with a gain in exactly one token", legs=legs)
        gain = next(iter(deltas))
        edges = [dict(log_index=-(i * 2 + j + 1), token_in=leg["lp_token"], token_out=token, amount_in=leg["lp_amount"],
                      amount_out=amount, market=leg["pool"], kind=leg["kind"])
                 for i, leg in enumerate(legs) for j, (token, amount) in enumerate(sorted(leg["outputs"].items()))]
        # Negative log indices mark redemption edges; the path must use at least one of them.
        paths = [c for c in find_cycles(swaps + edges)
                 if any(l["log_index"] < 0 for l in c["legs"]) and any(l["log_index"] >= 0 for l in c["legs"])]
        if not paths:
            return out(False, "no closed token path through a liquidity-removal leg", legs=legs)
        leg_logs = {i for leg in legs for i in leg["log_indices"]}
        leg_pools = {leg["pool"] for leg in legs}
        owners = {address_topic(l["topics"][1]) for l in classified["liquidity"]
                  if l["name"] == "V3 Burn" and l["emitter"] in leg_pools and len(l["topics"]) > 1}
        allowed = {leg["lp_token"] for leg in legs} | owners
        other = [l["log_index"] for l in classified["liquidity"]
                 if l["log_index"] not in leg_logs and not (l["emitter"] in leg_pools and l["name"] in ("V3 Burn", "V3 Collect"))]
        other += [u["log_index"] for u in classified["unidentified"] if u["emitter"] not in allowed]
        other += [l["log_index"] for k in ("lending", "non_erc20_transfer") for l in classified[k]]
        if classified["flash"] and not record["flash_loan_funding"]:
            other += [f["log_index"] for f in classified["flash"]]
        if other:
            return out(False, "events outside the redemption legs", legs=legs, log_indices=sorted(other))
        v4_ok = all(s.get("v4_hooks") == ZERO for s in swaps if s["kind"] == "uniswap_v4")
        explained, unexplained = explain_transfers(classified, swaps, accounts, v4_ok, legs)
        if not explained:
            return out(False, "transfers not explained by swaps, flash repayments and liquidity legs",
                       legs=legs, unexplained=unexplained)
        native = self.native_reconciliation(record["tx_hash"], block, accounts)
        if native["status"] != "met":
            return out(False, "transfers explained; " + native["reason"], legs=legs)
        gas, basis = self.gas_in(gain, fee_wei, block)
        if gas is None:
            return out(False, basis["basis"], legs=legs)
        net = deltas[gain] - gas
        path = max(paths, key=lambda c: (c["start_token"] == gain, len(c["markets"]), len(c["legs"])))
        return out(net > 0, f"subject net {deltas[gain]} {gain} raw - gas {decimal(gas)} = {decimal(Fraction(net))}",
                   gain_token=gain, path_start_token=path["start_token"], net_profit_gain_token=decimal(Fraction(net)),
                   path=[dict(log_index=l["log_index"], token_in=l["token_in"], token_out=l["token_out"],
                              market=l["market"], kind=l["kind"]) for l in path["legs"]],
                   legs=legs, native_reconciliation=native, gas_conversion=basis)

    def judge_cycle(self, record, gates, cycles, swaps, errors, classified, accounts, deltas, receipt,
                    block, tx_index, fee_wei, where):
        cycle_tokens = {c["start_token"] for c in cycles}
        # The start token is where the closed cycle leaves the subject's balance changed: a gain first,
        # then any change, then (no change at all) the lowest address for a deterministic choice.
        start = min(cycle_tokens, key=lambda k: (not deltas.get(k, 0) > 0, not deltas.get(k, 0), k))
        # Prefer the cycle that spans the most markets, then the most legs.
        primary = max((c for c in cycles if c["start_token"] == start),
                      key=lambda c: (len(c["markets"]), len(c["legs"]), -c["legs"][0]["log_index"]))
        record["primary_cycle"] = dict(start_token=start, legs=[{k: (str(v) if isinstance(v, int) and k.startswith("amount") else v)
                                                                 for k, v in leg.items()} for leg in primary["legs"]])
        legs_idx = [l["log_index"] for l in primary["legs"]]
        markets = primary["markets"]
        gates["distinct_markets"] = gate("met" if len(markets) >= 2 else "not_met",
                                         f"{len(markets)} distinct market(s) in the cycle", [where(legs_idx)])
        residual = {k: v for k, v in deltas.items() if k != start}
        native_leg = any(ZERO in (s["token_in"], s["token_out"]) for s in swaps)
        # The subject must itself have exchanged tokens with a market of the cycle (or a helper must have).
        cycle_markets = {l["emitter"] for l in primary["legs"]}
        linked = any((t["sender"] in accounts and t["recipient"] in cycle_markets) or
                     (t["recipient"] in accounts and t["sender"] in cycle_markets) for t in classified["transfers"])
        if errors or native_leg:
            gates["same_asset_quantity"] = gate("pending", "some swaps undecoded or a native-ETH V4 leg (no Transfer log)",
                                                [where([e["log_index"] for e in errors] + legs_idx)])
        elif not linked:
            gates["same_asset_quantity"] = gate("pending", "cycle executed by an address not linked to the subject in the logs",
                                                [where(legs_idx)])
        elif residual:
            gates["same_asset_quantity"] = gate("not_met", "subject keeps other tokens: " + ", ".join(
                f"{k}:{v}" for k, v in sorted(residual.items())), [where(legs_idx)])
        else:
            gates["same_asset_quantity"] = gate("met", f"cycle closes on {start}; no other token left with the subject",
                                                [where(legs_idx)])
        v4_ok = all(s.get("v4_hooks") == ZERO for s in swaps if s["kind"] == "uniswap_v4")
        explained, unexplained = explain_transfers(classified, swaps, accounts, v4_ok)
        record["unexplained_transfers"] = unexplained
        cash = None
        structural = gates["same_asset_quantity"]["status"] == "met" and gates["distinct_markets"]["status"] == "met"
        if not explained:
            gates["complete_cash_flow"] = gate("pending", "token transfers not explained by decoded markets/flash loans",
                                               [where([u["log_index"] for u in unexplained])])
        elif not structural:
            gates["complete_cash_flow"] = gate("pending", "not checked: cycle does not close across markets")
        else:
            native = self.native_reconciliation(record["tx_hash"], block, accounts)
            record["native_reconciliation"] = native
            ok = native["status"] == "met"
            cash = ok
            gates["complete_cash_flow"] = gate("met" if ok else "pending",
                                               "all subject transfers explained; native balances reconcile" if ok else
                                               "transfers explained; " + native["reason"],
                                               [where([t["log_index"] for t in classified["transfers"]])] +
                                               [dict(s, tx_hash=record["tx_hash"]) for s in native.get("sources", [])])
        profit = deltas.get(start, 0)
        if cash:
            gas, basis = self.gas_in(start, fee_wei, block)
            record["gas"].update(in_start_token=None if gas is None else decimal(Fraction(gas)), conversion=basis)
            if gas is None:
                gates["net_profit"] = gate("pending", basis["basis"])
            else:
                net = profit - gas
                record["net_profit_start_token"] = decimal(Fraction(net))
                gates["net_profit"] = gate("met" if net > 0 else "not_met",
                                           f"subject net {profit} {start} raw - gas {decimal(gas)} = {decimal(net)}",
                                           [where([t["log_index"] for t in classified["transfers"]
                                                   if t["token"] == start]), *basis["sources"]])
        else:
            record["provisional_start_token_delta"] = str(profit)
            gates["net_profit"] = gate("pending", "subject cash flow not fully verified")
        if not structural or gates["net_profit"]["status"] == "not_met":
            gates["price_gap_source"] = gate("pending", "not computed: no closed profitable cycle")
            return
        rates, states = [], []
        for leg in primary["legs"]:
            try:
                state = self.pre_trade_state(leg, block, tx_index)
            except (RPCError, ValueError) as error:  # e.g. slot0 reverts at the previous block
                state = dict(reason="pre_trade_state_unreadable: " + str(error)[:80])
            states.append(dict(log_index=leg["log_index"], market=leg["market"],
                               **{k: (str(v) if isinstance(v, (Fraction, tuple)) else v) for k, v in state.items()
                                  if k != "sources"}))
            rate = marginal_rate(leg, state) if "reason" not in state else None
            rates.append(rate)
            for s in state.get("sources", []):
                s.setdefault("tx_hash", record["tx_hash"])
        record["pre_trade_states"] = states
        if any(r is None for r in rates):
            gates["price_gap_source"] = gate("pending", "pre-trade price unavailable for a leg: " + ", ".join(
                s.get("reason", "?") for s in states if "reason" in s))
            return
        share = gap_share(primary, rates)
        record["price_gap"] = {k: (decimal(v) if isinstance(v, Fraction) else v) for k, v in share.items()}
        limit = THRESHOLDS["min_price_gap_share"]
        gates["price_gap_source"] = gate("met" if share["price_gap_share"] >= limit else "not_met",
                                         f"price_gap_share {decimal(share['price_gap_share'])} vs {decimal(limit)}; "
                                         f"rate product {decimal(share['pre_trade_rate_product'])}",
                                         [where(legs_idx)])


# ------------------------------------------------------------------ sampling

def top_peer(raw):
    """Most frequent called address in a screen_addresses raw file, excluding EntryPoints and the zero
    address (self-sent/zero-address transactions are housekeeping). Returns (peer, share, sends)."""
    sends = {}
    for t in raw.get("out", []):
        if t.get("category") == "external" and t.get("to"):
            sends[t["hash"]] = t["to"].lower()
    counts = Counter(v for v in sends.values() if v != ZERO and v != raw["address"].lower())
    total = sum(counts.values())
    peers = [(p, n) for p, n in counts.most_common() if p not in ENTRYPOINTS]
    if not peers:
        return None, 0.0, total
    return peers[0][0], peers[0][1] / total, total


def plan_targets(src, addresses, raw_dir, group, to_block, repeat_share=0.8, eoa_only=False):
    """EOA -> repeatedly called contract. Contract frame when the top peer (EntryPoint and zero address
    excluded) has code and takes >= repeat_share of the EOA's calls (screen's one-contract-repeat
    threshold); otherwise the EOA's own transactions. EOAs sharing a contract share one target.
    eoa_only keeps every address on its own transactions (controls whose top peer may be a public
    token or router, where a contract-level sample would mostly be other users)."""
    targets = {}
    for eoa in addresses:
        raw = json.loads((Path(raw_dir) / f"{eoa}.json").read_text())
        peer, share, sends = top_peer(raw)
        code = src.call("eth_getCode", [peer, hex(to_block)]) if peer else "0x"
        if peer and code not in ("0x", "") and share >= repeat_share and not eoa_only:
            t = targets.setdefault(peer, dict(label="contract:" + peer, group=group, frame="contract",
                                              address=peer, eoas=[], code_bytes=(len(code) - 2) // 2))
            t["eoas"].append(dict(eoa=eoa, share=round(share, 4), sends=sends))
        else:
            targets[eoa] = dict(label="eoa:" + eoa, group=group, frame="eoa", address=eoa,
                                eoas=[dict(eoa=eoa, top_peer=peer, share=round(share, 4), sends=sends,
                                           top_peer_code_bytes=(len(code) - 2) // 2)])
    return list(targets.values())


def transfer_list(src, direction, address, to_block, wanted, categories=("external",)):
    """Distinct transaction hashes (newest first) from alchemy_getAssetTransfers with a fixed toBlock."""
    seen, rows, key, pages = set(), [], None, 0
    while True:
        params = {direction: address, "category": list(categories), "withMetadata": True,
                  "excludeZeroValue": False, "maxCount": "0x3e8", "order": "desc", "toBlock": hex(to_block)}
        if key:
            params["pageKey"] = key
        answer = src.call("alchemy_getAssetTransfers", [params])
        pages += 1
        for t in answer["transfers"]:
            if t["hash"] not in seen:
                seen.add(t["hash"])
                rows.append(dict(hash=t["hash"], block=integer(t["blockNum"]), sender=t["from"].lower(),
                                 value=integer((t.get("rawContract") or {}).get("value") or "0x0")
                                 if t.get("category") == "external" else None,
                                 to=(t.get("to") or "").lower(), timestamp=t["metadata"]["blockTimestamp"]))
        key = answer.get("pageKey")
        if not key or len(rows) >= wanted or pages >= 10:
            return rows, dict(pages=pages, complete=not key)


def run(src, targets, n, to_block, progress=print):
    verifier = Verifier(src, to_block)
    episodes, frames = [], []
    for target in targets:
        frame, address = target["frame"], target["address"].lower()
        if frame == "contract":
            calls, info = transfer_list(src, "toAddress", address, to_block, n)
            calls = [c for c in calls if c["to"] == address]
        elif frame == "eoa":
            calls, info = transfer_list(src, "fromAddress", address, to_block, n)
            calls = [c for c in calls if c["sender"] == address]
        else:
            raise ValueError("frame must be contract or eoa")
        sample = calls[:n]
        frames.append(dict(target, address=address, collected_calls=len(calls), sample=len(sample),
                           list_pages=info, window=[sample[-1]["timestamp"], sample[0]["timestamp"]] if sample else None,
                           callers=dict(Counter(c["sender"] for c in sample).most_common())))
        # Other transactions of the subject in the same block enter the block-level native check.
        for c in calls:
            verifier.note(address, c)
        for sender in sorted({c["sender"] for c in sample} - {address}):
            sent, _ = transfer_list(src, "fromAddress", sender, to_block, n)
            for c in sent:
                if c["sender"] == sender:
                    verifier.note(sender, c)
        for i, call in enumerate(sorted(sample, key=lambda c: (c["block"], c["hash"]))):
            record = verifier.assess(call["hash"], timestamp=call["timestamp"])
            record.update(target_label=target["label"], target_group=target["group"], frame=frame,
                          frame_address=address)
            episodes.append(record)
            if progress and (i + 1) % 25 == 0:
                progress(f"{target['label']}: {i + 1}/{len(sample)} (requests {src.requests})")
    return episodes, frames


def run_tx_list(src, hashes, to_block, progress=print):
    """Judge a given list of transactions (EOA frame). The sender's other transactions in the same block,
    read from the full block, enter the block-level native check, as the EOA frame's sent list does."""
    verifier = Verifier(src, to_block)
    episodes, noted = [], set()
    for i, tx_hash in enumerate(hashes):
        receipt = src.call("eth_getTransactionReceipt", [tx_hash])
        block, sender = integer(receipt["blockNumber"]), receipt["from"].lower()
        if (block, sender) not in noted:
            noted.add((block, sender))
            for tx in src.call("eth_getBlockByNumber", [hex(block), True])["transactions"]:
                if tx["from"].lower() == sender:  # value left to eth_getTransactionByHash so its source is exact
                    verifier.note(sender, dict(block=block, hash=tx["hash"].lower(), value=None))
        record = verifier.assess(tx_hash)
        record.update(target_label="tx_list", target_group="tx_list", frame="tx", frame_address=sender)
        episodes.append(record)
        if progress and (i + 1) % 25 == 0:
            progress(f"tx list: {i + 1}/{len(hashes)} (requests {src.requests})")
    return episodes


def summarize(episodes, frames):
    def block(rows):
        status = Counter(r["status"] for r in rows)
        return dict(transactions=len(rows), **{s: status.get(s, 0) for s in STATUSES},
                    reasons=dict(Counter(x for r in rows for x in r["reasons"]).most_common()),
                    gate_status={k: dict(Counter(r["gates"][k]["status"] for r in rows)) for k in GATE_ORDER},
                    flash_loan_is_only_open_gate=sum(r["flash_loan_is_only_open_gate"] for r in rows),
                    flash_loan_funding=sum(r["flash_loan_funding"] for r in rows),
                    closed_cycles=sum(bool(r["cycles"]) for r in rows),
                    examples={s: [r["tx_hash"] for r in rows if r["status"] == s][:3] for s in STATUSES})
    by_frame = {f["label"]: dict(frame=f, **block([e for e in episodes if e["target_label"] == f["label"]]))
                for f in frames}
    by_eoa = {}
    for e in episodes:
        by_eoa.setdefault(e["eoa"], []).append(e)
    return dict(by_target=by_frame, by_eoa={k: block(v) for k, v in sorted(by_eoa.items())},
                total=block(episodes))


def mask(address):
    return address[:6] + "…" + address[-4:] if address and address.startswith("0x") and len(address) == 42 else address


def mask_hash(tx_hash):
    return tx_hash[:10] + "…" + tx_hash[-4:]


def masked_summary(result):
    """Markdown tables for the repository: addresses cut to first 6 / last 4, hashes to first 10 / last 4."""
    lines = ["| 대상(표본 틀) | 집단 | 수집 거래 | 아비트라지 검증 | 청산 | LP 회수 | 보류 | 비아비트라지 | 닫힌 순환 | 주요 사유 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for label, row in result["summary"]["by_target"].items():
        frame = row["frame"]
        reasons = ", ".join(f"{k} {v}" for k, v in list(row["reasons"].items())[:3])
        lines.append(f"| `{mask(frame['address'])}` ({frame['frame']}) | {frame['group']} | {row['transactions']} | "
                     f"{row['arbitrage_validated']} | {row['liquidation']} | {row['lp_redemption']} | {row['hold']} | "
                     f"{row['not_arbitrage']} | {row['closed_cycles']} | {reasons} |")
    lines += ["", "| 송신 EOA | 거래 | 아비트라지 검증 | 청산 | LP 회수 | 보류 | 비아비트라지 | 대표 거래 (상태별 첫 건) |",
              "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for eoa, row in result["summary"]["by_eoa"].items():
        examples = "; ".join(f"{s}: `{mask_hash(v[0])}`" for s, v in row["examples"].items() if v)
        lines.append(f"| `{mask(eoa)}` | {row['transactions']} | {row['arbitrage_validated']} | {row['liquidation']} | "
                     f"{row['lp_redemption']} | {row['hold']} | {row['not_arbitrage']} | {examples} |")
    gates = result["summary"]["total"]["gate_status"]
    lines += ["", "| 근거 | " + " | ".join(("met", "not_met", "pending", "alternative_observed")) + " |",
              "| --- | --- | --- | --- | --- |"]
    for k in GATE_ORDER:
        lines.append(f"| {k} | " + " | ".join(str(gates[k].get(s, 0)) for s in
                                              ("met", "not_met", "pending", "alternative_observed")) + " |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--targets", type=Path,
                    help="JSON list of {label, group, frame: contract|eoa, address}; written by --plan")
    ap.add_argument("--tx-list", type=Path, help="file of transaction hashes to judge; writes <out>/predictions.json")
    ap.add_argument("--plan", type=Path, help="address file: write --targets from screen raw files and stop")
    ap.add_argument("--raw-dir", type=Path, help="screen_addresses raw directory for --plan")
    ap.add_argument("--group", default="unlabeled", help="group name recorded in --plan targets")
    ap.add_argument("--eoa-only", action="store_true", help="--plan: sample each address's own transactions")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cache", type=Path, help="response cache (default: <out>/../cache)")
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--to-block", type=lambda v: int(v, 0), default=DEFAULT_TO_BLOCK)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    if not 0 < args.n <= 200:
        raise SystemExit("--n must be 1..200")
    if not (args.targets or args.tx_list):
        raise SystemExit("--targets or --tx-list is required")
    cache = args.cache or args.out.parent / "cache"
    src = Source(cache, None if args.offline else env_key("ALCHEMY_API_KEY"), args.offline)
    if args.plan:
        addresses = [a.strip().lower() for a in args.plan.read_text().split() if a.strip()]
        targets = plan_targets(src, addresses, args.raw_dir, args.group, args.to_block, eoa_only=args.eoa_only)
        args.targets.parent.mkdir(parents=True, exist_ok=True)
        write_json(args.targets, targets)
        print(len(targets), "targets ->", args.targets)
        return
    if args.tx_list:
        hashes = [h.strip().lower() for h in args.tx_list.read_text().split() if h.strip()]
        episodes = run_tx_list(src, hashes, args.to_block)
        args.out.mkdir(parents=True, exist_ok=True)
        result = dict(verifier=VERSION, generated_at=now(), to_block=args.to_block,
                      tx_list_sha256=digest(args.tx_list.read_bytes()), cache=str(cache),
                      code_sha256=digest(Path(__file__).read_bytes()), new_requests=src.requests,
                      summary=summarize(episodes, []), episodes=episodes,
                      scope="Verifier predictions for a given transaction list; not labels.")
        write_json(args.out / "predictions.json", result)
        total = result["summary"]["total"]
        print(json.dumps({k: total[k] for k in ("transactions", *STATUSES)}), "new requests", src.requests)
        return
    targets = json.loads(args.targets.read_text())
    episodes, frames = run(src, targets, args.n, args.to_block)
    args.out.mkdir(parents=True, exist_ok=True)
    result = dict(verifier=VERSION, generated_at=now(), to_block=args.to_block, n_per_target=args.n,
                  targets_sha256=digest(args.targets.read_bytes()), cache=str(cache),
                  code_sha256=digest(Path(__file__).read_bytes()), new_requests=src.requests,
                  summary=summarize(episodes, frames), frames=frames, episodes=episodes,
                  scope="Atomic one-transaction episodes from receipts; not ground truth. Gates that cannot be "
                        "checked from raw responses are pending.")
    write_json(args.out / "results.json", result)
    (args.out / "masked-summary.md").write_text(masked_summary(result))
    total = result["summary"]["total"]
    print(json.dumps({k: total[k] for k in ("transactions", *STATUSES)}), "new requests", src.requests)


if __name__ == "__main__":
    main()
