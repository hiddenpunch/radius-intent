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
  python3 data-pipeline/direct_evidence.py --targets ... --out ... --offline --disable-rules A,H   # v3 rules off by name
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
VERSION = "direct-evidence-v3"
V2_VERSION = "direct-evidence-v2"  # label of a run with every v3 rule off: its judgement is exactly v2's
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
V4_POOL_MANAGER = "0x498581ff718922c3f8e6a244956af099b2652b2b"
V4_KEY_MISSING = "V4 pool key unavailable or does not hash to the pool id"
OWNER = "0x8da5cb5b"  # owner()

PANCAKE_V3 = topic("Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)")
AERO_V2 = topic("Swap(address,address,uint256,uint256,uint256,uint256)")
V4_SWAP = topic("Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)")
SWAP_KINDS = {V2: "uniswap_v2", AERO_V2: "aerodrome_v2", V3: "v3_compatible", PANCAKE_V3: "pancake_v3",
              V4_SWAP: "uniswap_v4"}
# Balancer V3 Vault (same address on every chain): one Swap event per pool swap, settled by the Vault.
# Kept out of SWAP_KINDS so that collect_answer_set's selection (its swap topics) stays as it was.
BALANCER_V3_VAULT = "0xba1333333333a1ba1108e8412f11850a5c319ba9"
BALANCER_V3_SWAP = topic("Swap(address,address,address,uint256,uint256,uint256,uint256)")
VAULT_SWAP_KINDS = {BALANCER_V3_SWAP: "balancer_v3"}
SETTLEMENT_KINDS = ("uniswap_v4", "balancer_v3")  # one contract settles many pools: check its net per token
# Unidentified-by-name events that still move token balances (ERC-6909 claims, ERC-1155): never a side event.
TOKEN_MOVING_EVENTS = {topic("Transfer(address,address,address,uint256,uint256)"),
                       topic("TransferSingle(address,address,address,uint256,uint256)"),
                       topic("TransferBatch(address,address,address,uint256[],uint256[])")}
# Known side events: they carry no value, so they take part in no gate (kept apart from `unidentified`). Each was
# checked on every random300_v2 hold transaction that had it (docs/SPEC.md). KNOWN_SIDE_ZERO_WORD: the data word
# that must be 0 (Safe module call value; paymaster amount), otherwise the log stays unidentified.
KNOWN_SIDE_EVENTS = {topic(s): s for s in (
    "BeforeExecution()", "UserOperationSponsored(bytes32,uint128,address)", "ExecutionFromModuleSuccess(address)",
    "SafeModuleTransaction(address,address,uint256,bytes,uint8)", "MetadataUpdate(uint256)",
    # Second set: definitions read from Sourcify-verified sources on Base (AddOwner: the account the verified
    # CoinbaseSmartWalletFactory created); none has an amount field.
    "Settled()", "PriceRead(address,bytes32)", "ObservationRecorded(address,uint16,uint48)",
    "AccountDeployed(bytes32,address,address,address)", "AccountCreated(address,bytes[],uint256)",
    "AddOwner(uint256,bytes)", "ExecutedFromEntryPoint(address)",
    "UserOperationSponsored(bytes32,address,uint8,address,uint256,uint256)",
    # Third set, sources found behind proxies (EIP-1167 clones of SuperVaultStrategy and CLGauge, ERC-1967 StakingPool)
    # and SuperSponsorshipPaymaster; each emit site only writes storage: strategy hook frames (the hooks' calls log their
    # own moves), a gauge's reward index update called by its pool (no Transfer to or from the gauge on any of the 531),
    # an NFT put back in a pool's eligible set without moving it, and a paymaster's own budget ledger for a strategy's
    # gas (never below the UserOperationEvent gas cost; no Transfer of that amount).
    "HookExecuted(address,address,address,bool,bytes)", "HooksExecuted(address[])", "GaugeSettled(uint256,uint256)",
    "TokenReturned(address,uint256)", "StrategyDebited(address,uint256)")}
KNOWN_SIDE_ZERO_WORD = {topic("SafeModuleTransaction(address,address,uint256,bytes,uint8)"): 2,
                        topic("UserOperationSponsored(bytes32,uint128,address)"): 0,
                        topic("UserOperationSponsored(bytes32,address,uint8,address,uint256,uint256)"): 2}
# Logs that restate Transfers of the same receipt: a known side event only when every Transfer it states is there
# (restates_transfers); otherwise unidentified. MagicSpendWithdrawal of native ETH has no Transfer, so it stays.
BRIDGED_WITHDRAWAL = topic("BridgedWithdrawal(address,address,uint256,string)")
MAGIC_SPEND_WITHDRAWAL = topic("MagicSpendWithdrawal(address,address,uint256,uint256)")
WIN_RECYCLED = topic("WinRecycled(uint256,address,uint256,address,uint256)")
RESTATING_EVENTS = {BRIDGED_WITHDRAWAL: "BridgedWithdrawal(address,address,uint256,string)",
                    MAGIC_SPEND_WITHDRAWAL: "MagicSpendWithdrawal(address,address,uint256,uint256)",
                    WIN_RECYCLED: "WinRecycled(uint256,address,uint256,address,uint256)"}
# Logs that restate other logs of the same receipt (verified sources; restates_logs): a NonfungiblePositionManager
# Collect repeating its pool's V3 Collect, a CLGauge Withdraw repeating the position NFT sent back, and an IndexHook fee
# (HookFee, FeeSplitter FeeAccrued) repeating the PoolManager ERC-6909 claim it minted. The repeated log keeps its own
# class (liquidity, NFT transfer, unidentified ERC-6909), so these change no gate by themselves.
NPM_COLLECT = topic("Collect(uint256,address,uint256,uint256)")
GAUGE_WITHDRAW = topic("Withdraw(address,address,uint256,uint128)")
FEE_ACCRUED = topic("FeeAccrued(address,address,uint256,uint256,uint256,uint256)")
HOOK_FEE = topic("HookFee(bytes32,address,uint128,uint128)")
ERC6909_TRANSFER = topic("Transfer(address,address,address,uint256,uint256)")  # topics from, to, id; data caller, amount
RESTATING_LOGS = {NPM_COLLECT: "NonfungiblePositionManager Collect", GAUGE_WITHDRAW: "CLGauge Withdraw",
                  FEE_ACCRUED: "FeeSplitter FeeAccrued", HOOK_FEE: "IndexHook HookFee"}
# Logs that are part of a decoded swap of the same receipt (verified sources): a known side event only next to it.
LEG_FILLED = topic("LegFilled(address,address,bytes32,bool,uint256,uint256,uint256,uint8)")  # IndexHook: a pool swap
BIN_SWAPPED = topic("BinSwapped(int256,uint256,uint256)")  # MetricOmmPool: one bin of the pool's next Swap
ALTBC_FRAMES = {topic("FeesGenerated(uint256,uint256)"): "FeesGenerated(uint256,uint256)",  # ALTBCPool, with its Swap
                topic("ALTBCCurveState((uint256,uint256,uint256,uint256,uint256,uint256,uint256),uint256)"):
                    "ALTBCCurveState((uint256,uint256,uint256,uint256,uint256,uint256,uint256),uint256)"}
# A V4 hook's own Swap(sender, key, poolId, params, amount0, amount1, hookData): a side event only when it restates
# a PoolManager Swap of the same receipt exactly (see restates_v4_swap); otherwise unidentified.
V4_HOOK_SWAP = topic("Swap(address,(address,address,uint24,int24,address),bytes32,(bool,int256,uint160),int128,"
                     "int128,bytes)")
# Pools that log Swap(tokenIn, amountIn, amountOut, minAmountOut, recipient) next to ALTBCCurveState. The token out
# is not in the log; it is read from this transaction's Transfers (decode_altbc_swap). Out of SWAP_KINDS like
# Balancer V3 (no eth_call, collect_answer_set unchanged).
ALTBC_SWAP = topic("Swap(address,uint256,uint256,uint256,address)")
# More pool Swap logs read the same way (decode_pool_swap): (kind, topics, data words). Definitions from Sourcify-
# verified sources on Base: AlgebraPool, MetricOmmPool (amounts packed in one word), PropAmmV2 (Swapped: the tokens
# are in the log, the market is the pair's vault that pays out). PoolSwap has no verified source: decoded only when
# the pool's whole Transfer flow equals the log's two amounts.
POOL_SWAP_KINDS = {
    topic("Swap(address,address,int256,int256,uint160,uint128,int24,uint24,uint24)"): ("algebra", 3, 7),
    topic("Swap(address,address,uint256,uint256,uint256)"): ("metric_omm", 3, 3),
    topic("PoolSwap(address,address,(uint256,bool,bool,int32),uint256,uint256)"): ("pool_swap", 1, 8),
    topic("Swapped(address,address,address,uint256,uint256,address)"): ("prop_amm", 4, 3)}
# Public routers / aggregator entry points on Base. They act for anyone, so they are never the sender's side
# (adjudication: SwapRouter02 and a shared aggregator executor had been taken as helpers).
PUBLIC_ROUTERS = {
    "0x2626664c2603336e57b271c5c0b26f421741e481": "Uniswap SwapRouter02",
    "0x3fc91a3afd70395cd496c647d5a6cc9d4b2b7fad": "Uniswap Universal Router",
    "0x6ff5693b99212da76ad316178a184ab56d299b43": "Uniswap Universal Router (V4)",
    "0xcf77a3ba9a5ca399b7c97c74d54e5b1beb874e43": "Aerodrome Router",
    "0x111111125421ca6dc452d289314280a0f8842a65": "1inch Aggregation Router V6",
    "0x0000000000001ff3684f28c67538d4d072c22734": "0x AllowanceHolder",
    "0x6a000f20005980200259b80c5102003040001068": "ParaSwap Augustus V6.2",
    "0x1231deb6f5749ef6ce6943a275a1d3e7486f4eae": "LI.FI Diamond",
    "0x19ceead7105607cd444f5ad10dd51356436095a1": "Odos Router V2",
    "0x6131b5fae19ea4f9d964eac0408e4408b66337b5": "KyberSwap MetaAggregationRouterV2",
}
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
# Rules added in direct-evidence-v3 (review of 114 random300 transactions, 2026-12-04; usdc_valuation is a report only). Each can be switched off by name or
# letter (--disable-rules); with all of them off the verifier judges exactly as v2. The Verifier class itself starts with
# none of them, so modules that reuse it for decoding or balances (liquidation, sandwich, review_items) keep v2 behaviour;
# run(), run_tx_list() and main() use all of them unless told otherwise.
V3_RULES = {"A": "aerodrome_pool_fee", "B": "pool_overpaid_dust", "C": "residual_dust", "D": "v4_claims_as_transfers",
            "E": "destination_not_judged", "H": "no_cycle_non_market_events", "U": "usdc_valuation"}
ALL_V3_RULES = frozenset(V3_RULES.values())
POOL_SURPLUS_TOLERANCE = Fraction(1, 1000)  # pool_overpaid_dust: largest surplus seen on random300 was 9.55e-4, next 1.0
RESIDUAL_TOLERANCE = Fraction(1, 1000)  # residual_dust: largest leftover seen on random300 was 5.25e-4 of the cycle flow


def version(rules):
    """Version label of a run with these v3 rules enabled."""
    return VERSION if rules else V2_VERSION


def v3_rules(disabled=()):
    """Enabled v3 rules after switching off `disabled` (names, letters of V3_RULES, or "all").
    v4_claims_as_transfers needs destination_not_judged: a claim minted to an outside wallet is often the whole profit,
    and without the second rule it would be read as a loss."""
    names = {V3_RULES.get(x.strip(), x.strip()) for x in disabled if x.strip()}
    if "all" in names:
        names = set(ALL_V3_RULES)
    unknown = names - ALL_V3_RULES
    if unknown:
        raise ValueError("Unknown v3 rule(s): " + ", ".join(sorted(unknown)))
    rules = ALL_V3_RULES - names
    if "v4_claims_as_transfers" in rules and "destination_not_judged" not in rules:
        raise ValueError("v4_claims_as_transfers (D) needs destination_not_judged (E); switch both off or neither")
    return frozenset(rules)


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


class CacheMiss(RuntimeError):
    """An --offline request whose response is not in the cache (message kept as before for callers that match it)."""
    def __init__(self, method, params):
        super().__init__(f"Offline cache miss: {method} {encoded(params)[:120]}")
        self.method, self.params = method, params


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
                raise CacheMiss(method, params)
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


def known_side(head, data):
    """True for a KNOWN_SIDE_EVENTS log whose value word (if it has one) is 0."""
    if head not in KNOWN_SIDE_EVENTS:
        return False
    i = KNOWN_SIDE_ZERO_WORD.get(head)
    if i is None:
        return True
    try:
        w = words(data)
    except ValueError:
        return False
    return len(w) > i and w[i] == 0


def restates_v4_swap(echo, swap):
    """The hook Swap log `echo` repeats the PoolManager Swap log `swap`: pool id (topics 2 and 3 = the hashed key and
    the id), sender, and amount0/amount1 are the same."""
    t, s = echo["topics"], swap["topics"]
    try:
        w, v = words(echo["data"]), words(swap["data"])
    except ValueError:
        return False
    return (len(t) == 4 and len(s) == 3 and len(w) >= 7 and len(v) == 6 and t[2] == t[3] == s[1] and t[1] == s[2]
            and (w[3], w[4]) == (v[0], v[1]))


def restates_transfers(log, transfers):
    """A RESTATING_EVENTS log whose stated payouts are Transfers of this receipt: BridgedWithdrawal(recipient, token,
    amount, ..) and MagicSpendWithdrawal(account, asset; amount, ..) from the emitter; WinRecycled(.., recipient1;
    amount1, recipient2, amount2) both paid by one sender in one token."""
    t, head = log["topics"], log["topics"][0]
    try:
        w = words(log["data"])
    except ValueError:
        return False
    has = lambda **want: [x for x in transfers if all(x[k] == v for k, v in want.items())]
    if head == BRIDGED_WITHDRAWAL and len(t) == 1 and len(w) >= 3:
        return bool(has(sender=log["emitter"], recipient="0x%040x" % w[0], token="0x%040x" % w[1], amount=w[2]))
    if head == MAGIC_SPEND_WITHDRAWAL and len(t) == 3 and len(w) == 2:
        return bool(has(sender=log["emitter"], recipient=address_topic(t[1]), token=address_topic(t[2]), amount=w[0]))
    if head == WIN_RECYCLED and len(t) == 3 and len(w) == 3:
        first, second = has(recipient=address_topic(t[2]), amount=w[0]), has(recipient="0x%040x" % w[1], amount=w[2])
        return any((x["token"], x["sender"]) == (y["token"], y["sender"]) for x in first for y in second)
    return False


def restates_logs(log, logs, used):
    """A RESTATING_LOGS log and the log of this receipt it repeats (None if there is none): NonfungiblePositionManager
    Collect(tokenId; recipient, amount0, amount1) -> a pool V3 Collect with the same recipient and amounts (one Collect
    per pool Collect, `used` holds the ones taken); CLGauge Withdraw(caller, user, tokenId; liquidity) -> the ERC-721
    Transfer of tokenId from the gauge to the caller; FeeAccrued(vault, token; amount, toCreator, toTreasury,
    toStakers) with the three shares adding up to amount -> a PoolManager ERC-6909 mint of `token` to the splitter
    (the emitter) of amount; HookFee(poolId, sender; fee0, fee1) with one side 0 -> a PoolManager ERC-6909 mint of the
    other side's amount."""
    t, head, emitter = log["topics"], log["topics"][0], log["emitter"]
    try:
        w = words(log["data"])
    except ValueError:
        return None

    def first(match, once=False):
        for other in logs:
            o = [x.lower() for x in other["topics"]]
            try:
                v = words(other["data"]) if other["data"] not in ("0x", "") else []
            except ValueError:
                continue
            if o and not (once and integer(other["logIndex"]) in used) and match(o, v, other["address"].lower()):
                return integer(other["logIndex"])
        return None
    mint = lambda to, token, amount: first(lambda o, v, a: a == V4_POOL_MANAGER and o[0] == ERC6909_TRANSFER
                                           and len(o) == 4 and len(v) == 2 and address_topic(o[1]) == ZERO
                                           and (to is None or address_topic(o[2]) == to)
                                           and (token is None or int(o[3], 16) == int(token, 16)) and v[1] == amount)
    if head == NPM_COLLECT and len(t) == 2 and len(w) == 3:
        return first(lambda o, v, a: LIQUIDITY_EVENTS.get(o[0]) == "V3 Collect" and len(o) == 4 and len(v) == 3
                     and tuple(v) == tuple(w), once=True)
    if head == GAUGE_WITHDRAW and len(t) == 4 and len(w) == 1:
        return first(lambda o, v, a: o[0] == TRANSFER and len(o) == 4 and o[3] == t[3] and address_topic(o[1]) == emitter
                     and address_topic(o[2]) == address_topic(t[1]))
    if head == FEE_ACCRUED and len(t) == 3 and len(w) == 4 and w[0] > 0 and w[1] + w[2] + w[3] == w[0]:
        return mint(emitter, t[2], w[0])
    if head == HOOK_FEE and len(t) == 3 and len(w) == 2 and (w[0] == 0) != (w[1] == 0):
        return mint(None, None, w[0] or w[1])
    return None


def restates_pool_swap(leg, swap):
    """IndexHook LegFilled(vault, token, venueId; buy, amountIn, amountOut, ..) repeats the V3-style Swap log `swap`:
    venueId is that pool and the pool's signed amounts are +amountIn and -amountOut."""
    t = leg["topics"]
    try:
        w, v = words(leg["data"]), words(swap["data"])
    except ValueError:
        return False
    return (len(t) == 4 and len(w) == 5 and swap["kind"] in ("v3_compatible", "pancake_v3") and len(v) >= 2
            and int(t[3], 16) >> 160 == 0 and address_topic(t[3]) == swap["emitter"] and w[1] > 0 and w[2] > 0
            and sorted((signed(v[0]), signed(v[1]))) == sorted((w[1], -w[2])))


def classify_logs(logs, v4_claims=False):
    """Split receipt logs into transfers, WETH wraps, swaps (raw), flash/liquidation/liquidity, known side events
    and unknown. Aerodrome V2 Fees logs stay neutral but are kept in `aero_fees` (rule aerodrome_pool_fee).
    v4_claims (rule v4_claims_as_transfers): a V4 PoolManager ERC-6909 Transfer(from, to, id; caller, amount) of a token
    currency (id != 0) is read as a token movement of currency `id` (marked claim=True, with the `caller` that had it
    moved): a mint (from 0x0) is paid by the PoolManager, a burn (to 0x0) is paid to it. A native-ETH claim (id 0) stays
    unidentified."""
    out = dict(transfers=[], wraps=[], swap_logs=[], flash=[], liquidation=[], liquidity=[], lending=[], unidentified=[],
               non_erc20_transfer=[], vault_swap_logs=[], altbc_swap_logs=[], pool_swap_logs=[], known_side=[],
               aero_fees=[])
    echoes, deferred = [], []
    for log in logs:
        topics = [t.lower() for t in log["topics"]]
        index, emitter = integer(log["logIndex"]), log["address"].lower()
        head = topics[0] if topics else None
        if head == AERO_FEES and len(topics) == 2 and len(log["data"]) == 2 + 2 * 64:
            out["aero_fees"].append(dict(log_index=index, emitter=emitter, amounts=tuple(words(log["data"]))))
        if (v4_claims and head == ERC6909_TRANSFER and emitter == V4_POOL_MANAGER and len(topics) == 4
                and len(log["data"]) == 2 + 2 * 64 and 0 < int(topics[3], 16) < 2**160):
            sender, recipient = address_topic(topics[1]), address_topic(topics[2])
            out["transfers"].append(dict(log_index=index, token="0x%040x" % int(topics[3], 16),
                                         sender=V4_POOL_MANAGER if sender == ZERO else sender,
                                         recipient=V4_POOL_MANAGER if recipient == ZERO else recipient,
                                         amount=words(log["data"])[1], claim=True,
                                         caller="0x%040x" % (words(log["data"])[0] % 2**160)))
            continue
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
        elif head in VAULT_SWAP_KINDS and emitter == BALANCER_V3_VAULT:
            out["vault_swap_logs"].append(dict(log, kind=VAULT_SWAP_KINDS[head], log_index=index, emitter=emitter,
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
        elif head == ALTBC_SWAP and len(topics) == 1:
            out["altbc_swap_logs"].append(dict(log, kind="altbc", log_index=index, emitter=emitter, topics=topics))
        elif head in POOL_SWAP_KINDS and POOL_SWAP_KINDS[head][1:] == (len(topics), (len(log["data"]) - 2) / 64):
            out["pool_swap_logs"].append(dict(log, kind=POOL_SWAP_KINDS[head][0], log_index=index, emitter=emitter,
                                              topics=topics))
        elif (head in RESTATING_EVENTS or head in RESTATING_LOGS or head in (LEG_FILLED, BIN_SWAPPED)
              or head in ALTBC_FRAMES):
            deferred.append(dict(log_index=index, emitter=emitter, topics=topics, data=log["data"]))
        elif known_side(head, log["data"]):
            out["known_side"].append(dict(log_index=index, emitter=emitter, name=KNOWN_SIDE_EVENTS[head]))
        elif head == V4_HOOK_SWAP:
            echoes.append(dict(log_index=index, emitter=emitter, topics=topics, data=log["data"]))
        elif head not in NEUTRAL:
            out["unidentified"].append(dict(log_index=index, emitter=emitter, topic0=head))
    managed = [l for l in out["swap_logs"] if l["kind"] == "uniswap_v4" and l["emitter"] == V4_POOL_MANAGER]
    for echo in echoes:
        swap = next((l for l in managed if restates_v4_swap(echo, l)), None)
        if swap:
            managed.remove(swap)  # one hook log per PoolManager Swap
            out["known_side"].append(dict(log_index=echo["log_index"], emitter=echo["emitter"],
                                          name=f"V4 hook Swap restating PoolManager Swap log {swap['log_index']}"))
        else:
            out["unidentified"].append(dict(log_index=echo["log_index"], emitter=echo["emitter"], topic0=V4_HOOK_SWAP))
    pools = [l for l in out["swap_logs"] if l["kind"] in ("v3_compatible", "pancake_v3")]
    altbc = {l["emitter"] for l in out["altbc_swap_logs"]}
    used = set()
    for log in deferred:
        head, name = log["topics"][0], None
        if head in RESTATING_EVENTS and restates_transfers(log, out["transfers"]):
            name = f"{RESTATING_EVENTS[head]} restating Transfers"
        elif head in RESTATING_LOGS:
            other = restates_logs(log, logs, used)
            if other is not None:
                if head == NPM_COLLECT:
                    used.add(other)
                name = f"{RESTATING_LOGS[head]} restating log {other}"
        elif head == LEG_FILLED:
            swap = next((l for l in pools if restates_pool_swap(log, l)), None)
            if swap:
                pools.remove(swap)  # one LegFilled per pool Swap
                name = f"IndexHook LegFilled restating Swap log {swap['log_index']}"
        elif head == BIN_SWAPPED and len(log["topics"]) == 1 and any(
                l["kind"] == "metric_omm" and l["emitter"] == log["emitter"] and l["log_index"] > log["log_index"]
                for l in out["pool_swap_logs"]):
            name = "MetricOmmPool BinSwapped (part of the pool's Swap)"
        elif head in ALTBC_FRAMES and len(log["topics"]) == 1 and log["emitter"] in altbc:
            name = f"ALTBC {ALTBC_FRAMES[head]} (with the pool's Swap)"
        if name:
            out["known_side"].append(dict(log_index=log["log_index"], emitter=log["emitter"], name=name))
        else:
            out["unidentified"].append(dict(log_index=log["log_index"], emitter=log["emitter"], topic0=head))
    if echoes or deferred:
        out["unidentified"].sort(key=lambda u: u["log_index"])
        out["known_side"].sort(key=lambda u: u["log_index"])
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


def decode_vault_swap(log):
    """Balancer V3 Vault Swap(pool indexed, tokenIn indexed, tokenOut indexed, amountIn, amountOut, feePct, feeAmount).
    amountIn is what the Vault was paid (fee included). Market = the pool; settlement = the Vault."""
    topics, w = log["topics"], words(log["data"]) if log["data"] not in ("0x", "") else []
    if len(topics) != 4 or len(w) != 4 or not (w[0] > 0 and w[1] > 0):
        raise ValueError("Unsupported Balancer V3 Swap ABI")
    return dict(log_index=log["log_index"], kind=log["kind"], emitter=log["emitter"], market=address_topic(topics[1]),
                caller=None, recipient=None, token_in=address_topic(topics[2]), token_out=address_topic(topics[3]),
                amount_in=w[0], amount_out=w[1])


def v4_tokens_from_transfers(classified):
    """(log index, (currency0, currency1)) of the receipt's PoolManager Swap, fixed by Transfers alone (for a pool key
    that is not readable): only when it is the receipt's only PoolManager Swap, the PoolManager emitted no ERC-6909/1155
    event, and its net Transfer flow (out - in) is exactly two tokens equal to amount0 and amount1 (caller's view).
    V4 orders a pool's currencies by address, so the lower token is currency0. Native ETH has no Transfer, so a native
    leg is never fixed this way. None otherwise."""
    managed = [l for l in classified["swap_logs"] if l["kind"] == "uniswap_v4" and l["emitter"] == V4_POOL_MANAGER]
    if len(managed) != 1 or any(u["emitter"] == V4_POOL_MANAGER and u["topic0"] in TOKEN_MOVING_EVENTS
                                for u in classified["unidentified"]) or any(t.get("claim") for t in classified["transfers"]):
        return None
    try:
        w = words(managed[0]["data"])
    except ValueError:
        return None
    if len(w) != 6:
        return None
    a0, a1 = (v - 2**128 if v >= 2**127 else v for v in (w[0] & (2**128 - 1), w[1] & (2**128 - 1)))
    net = defaultdict(int)
    for t in classified["transfers"]:
        if t["sender"] == V4_POOL_MANAGER:
            net[t["token"]] += t["amount"]
        if t["recipient"] == V4_POOL_MANAGER:
            net[t["token"]] -= t["amount"]
    net = sorted((k, v) for k, v in net.items() if v)
    if len(net) != 2 or (net[0][1], net[1][1]) != (a0, a1) or not (a0 < 0 < a1 or a1 < 0 < a0):
        return None
    return managed[0]["log_index"], (net[0][0], net[1][0])


def decode_altbc_swap(log, transfers):
    """Swap(tokenIn, amountIn, amountOut, minAmountOut, recipient) of an ALTBC pool. The log has no token out: it is the
    one token other than tokenIn that the pool sent in this transaction's Transfers with exactly amountOut, and the
    pool must have received amountIn of tokenIn the same way. Native ETH, no such Transfer or two candidate tokens
    leave the log undecoded. Market = the pool (its boundary is still checked by market_boundaries)."""
    topics, w = log["topics"], words(log["data"]) if log["data"] not in ("0x", "") else []
    if len(topics) != 1 or len(w) != 5 or not (w[1] > 0 and w[2] > 0) or w[0] >> 160 or w[4] >> 160:
        raise ValueError("Unsupported ALTBC Swap ABI")
    pool, token_in = log["emitter"], "0x%040x" % w[0]
    received = any(t["recipient"] == pool and t["token"] == token_in and t["amount"] == w[1] for t in transfers)
    sent = {t["token"] for t in transfers if t["sender"] == pool and t["amount"] == w[2] and t["token"] != token_in}
    if not received or len(sent) != 1:
        raise ValueError("ALTBC Swap token out not fixed by this transaction's Transfers")
    return dict(log_index=log["log_index"], kind=log["kind"], emitter=pool, market=pool, caller=None,
                recipient="0x%040x" % w[4], token_in=token_in, token_out=sent.pop(), amount_in=w[1], amount_out=w[2])


def decode_pool_swap(log, transfers):
    """A POOL_SWAP_KINDS log as a swap; the tokens are fixed by this transaction's Transfers.
    algebra: Swap(sender, recipient; amount0, amount1, ..), metric_omm: Swap(sender, recipient; details, amountDeltas,
    fees) with amount0 in the high and amount1 in the low 128 bits. Both signed from the pool's side (+ received). The
    pool must have received amount-in of one token and sent amount-out of one other token in single Transfers; an
    Algebra pool's token0 is the lower address, so the signs must agree with that order.
    pool_swap: PoolSwap(..; .., amountIn, amountOut) with no verified source: the pool's whole Transfer flow in this
    transaction must be exactly amountIn of one token in and amountOut of another out.
    prop_amm: Swapped(sender, tokenIn, tokenOut; amountIn, amountOut, recipient). The market is the one address that
    received amountIn of tokenIn and paid amountOut of tokenOut to the recipient (the pair's vault).
    Anything else (native ETH, a fee taken in the token, two candidates) leaves the log undecoded."""
    kind, pool, t = log["kind"], log["emitter"], log["topics"]
    w = words(log["data"])
    if kind == "prop_amm":
        token_in, token_out, recipient = address_topic(t[2]), address_topic(t[3]), "0x%040x" % w[2]
        markets = ({x["recipient"] for x in transfers if x["token"] == token_in and x["amount"] == w[0]}
                   & {x["sender"] for x in transfers if x["token"] == token_out and x["amount"] == w[1]
                      and x["recipient"] == recipient})
        if not (w[0] > 0 and w[1] > 0) or token_in == token_out or len(markets) != 1:
            raise ValueError("Swapped market not fixed by this transaction's Transfers")
        market = markets.pop()
        return dict(log_index=log["log_index"], kind=kind, emitter=market, market=market, caller=address_topic(t[1]),
                    recipient=recipient, token_in=token_in, token_out=token_out, amount_in=w[0], amount_out=w[1])
    if kind == "pool_swap":
        a0, a1 = w[6], -w[7]
    elif kind == "algebra":
        a0, a1 = signed(w[0]), signed(w[1])
    else:
        a0, a1 = ((v & (2**128 - 1)) - 2**128 if v & (2**128 - 1) >= 2**127 else v & (2**128 - 1)
                  for v in (w[1] >> 128, w[1]))
    if not (a0 < 0 < a1 or a1 < 0 < a0):
        raise ValueError(f"Unsupported {kind} Swap amounts")
    amount_in, amount_out = (a0, -a1) if a0 > 0 else (a1, -a0)
    received = {x["token"] for x in transfers if x["recipient"] == pool and x["amount"] == amount_in}
    sent = {x["token"] for x in transfers if x["sender"] == pool and x["amount"] == amount_out} - received
    if len(received) != 1 or len(sent) != 1:
        raise ValueError(f"{kind} Swap tokens not fixed by this transaction's Transfers")
    token_in, token_out = received.pop(), sent.pop()
    if kind == "algebra" and (token_in < token_out) != (a0 > 0):
        raise ValueError("Algebra Swap amounts disagree with the token order")
    if kind == "pool_swap":
        inflow, outflow = defaultdict(int), defaultdict(int)
        for x in transfers:
            if x["recipient"] == pool:
                inflow[x["token"]] += x["amount"]
            if x["sender"] == pool:
                outflow[x["token"]] += x["amount"]
        if dict(inflow) != {token_in: amount_in} or dict(outflow) != {token_out: amount_out}:
            raise ValueError("PoolSwap pool flow is not exactly the logged amounts")
    return dict(log_index=log["log_index"], kind=kind, emitter=pool, market=pool, caller=address_topic(t[1]) if
                len(t) > 1 else None, recipient=address_topic(t[2]) if len(t) > 2 else None, token_in=token_in,
                token_out=token_out, amount_in=amount_in, amount_out=amount_out)


def asset(token):
    """ETH and WETH are one asset: native ETH (V4 currency 0x0) is counted under the WETH address."""
    return WETH if token == ZERO else token


def cycle_view(swaps):
    """Swaps as seen by the cycle finder: native ETH merged into WETH; a swap between the two (a wrap) is dropped."""
    out = []
    for s in swaps:
        a, b = asset(s["token_in"]), asset(s["token_out"])
        if a != b:
            out.append(dict(s, token_in=a, token_out=b))
    return out


def generic_legs(logs, classified, accounts, excluded):
    """Candidate legs on markets whose events are not decoded (PMM-style or unknown pools): an outside contract
    that, by the Transfers of this transaction, received exactly one token and sent exactly one other token, and
    emitted at least one log of its own. The leg is A -> B with the full amounts it received and sent, so its
    boundary is explained by construction; the Verifier still requires code and use by an unrelated sender
    (`public_market`) before it counts. Not candidates: the subject, decoded markets/settlement contracts, flash
    lenders, token contracts, public routers, the zero address."""
    tokens = {t["token"] for t in classified["transfers"]}
    own = defaultdict(list)
    for log in logs:
        head = log["topics"][0].lower() if log["topics"] else None
        if head not in (TRANSFER, APPROVAL):
            own[log["address"].lower()].append(integer(log["logIndex"]))
    inflow, outflow = defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for t in classified["transfers"]:
        inflow[t["recipient"]][t["token"]] += t["amount"]
        outflow[t["sender"]][t["token"]] += t["amount"]
    legs = []
    for m in sorted(set(inflow) | set(outflow)):
        if (m in accounts or m in excluded or m in tokens or m in PUBLIC_ROUTERS or m in ENTRYPOINTS or m == ZERO
                or not own.get(m) or len(inflow[m]) != 1 or len(outflow[m]) != 1):
            continue
        (a, amount_in), = inflow[m].items()
        (b, amount_out), = outflow[m].items()
        if asset(a) == asset(b):
            continue
        legs.append(dict(log_index=min(own[m]), kind="generic_market", emitter=m, market=m, caller=None,
                         recipient=None, token_in=a, token_out=b, amount_in=amount_in, amount_out=amount_out,
                         own_log_indices=sorted(own[m])))
    return legs


def code_contains(code, address):
    """True when the 20 address bytes appear byte-aligned in the bytecode (PUSH20 constant or immutable)."""
    body, needle = code.lower().removeprefix("0x"), address.lower().removeprefix("0x")
    start = body.find(needle)
    while start >= 0:
        if start % 2 == 0:
            return True
        start = body.find(needle, start + 1)
    return False


def delegation_target(code):
    """EIP-7702 delegated account: code is 0xef0100 || 20-byte implementation address."""
    body = code.lower().removeprefix("0x")
    return "0x" + body[6:46] if len(body) == 46 and body.startswith("ef0100") else None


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


def swap_path(token, swaps, targets, max_hops=3):
    """Shortest chain of this transaction's decoded swaps from `token` to one of `targets` (ETH and WETH one asset),
    read in either direction at each swap's own execution rate. Returns (target, target raw per token raw, log indices)
    or None. Ties go to the fewest hops, then the lowest log indices."""
    edges = defaultdict(list)
    for s in sorted(swaps, key=lambda s: s["log_index"]):
        a, b = asset(s["token_in"]), asset(s["token_out"])
        if a != b and s["amount_in"] > 0 and s["amount_out"] > 0:
            edges[a].append((b, Fraction(s["amount_out"], s["amount_in"]), s["log_index"]))
            edges[b].append((a, Fraction(s["amount_in"], s["amount_out"]), s["log_index"]))
    token = asset(token)
    frontier, seen = [(token, Fraction(1), [])], {token}
    for _ in range(max_hops):
        nxt = []
        for node, rate, legs in frontier:
            for other, r, i in edges[node]:
                if other in targets:
                    return other, rate * r, legs + [i]
                if other not in seen:
                    seen.add(other)
                    nxt.append((other, rate * r, legs + [i]))
        frontier = nxt
    return None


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


def helpers(classified, swaps, subject, protocol, exclude=(), dropped=None):
    """Executors the subject used inside this transaction (no traces, so linked by logs only):
    - pass_through: swap caller/recipient or flash borrower whose own token deltas (WETH wraps
      included) are exactly zero; it cannot carry token profit;
    - direct_link: the caller (msg.sender) of a decoded swap that also exchanged tokens directly
      with the EOA/contract in this transaction.
    Public routers (PUBLIC_ROUTERS) and `exclude` (helpers shared by unrelated senders, see shared_helpers)
    are never helpers; those that would have qualified are written to `dropped` (if given) with the reason.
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
            basis = "pass_through"
        elif c in callers and c in linked:
            basis = "direct_link"
        else:
            continue
        if c in PUBLIC_ROUTERS or c in exclude:
            if dropped is not None:
                dropped[c] = "public_router" if c in PUBLIC_ROUTERS else "shared_by_unrelated_senders"
        else:
            chosen[c] = basis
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


def subject_of(receipt):
    """The sender EOA and the contract it called; a public router called directly is not the sender's side."""
    eoa, contract = receipt["from"].lower(), (receipt.get("to") or "").lower()
    return {eoa} | ({contract} if contract and contract not in PUBLIC_ROUTERS else set())


def group_helpers(receipt, classified, exclude=(), dropped=None):
    subject = subject_of(receipt)
    parties = swap_parties(classified["swap_logs"])
    protocol = ({p["emitter"] for p in parties} | {t["token"] for t in classified["transfers"]}
                | {f["emitter"] for f in classified["flash"]} | set(ENTRYPOINTS)
                | {V4_POOL_MANAGER, BALANCER_V3_VAULT} | {l["emitter"] for l in classified["vault_swap_logs"]})
    return helpers(classified, parties, subject, protocol, exclude, dropped)


def transaction_group(receipt, classified, exclude=()):
    """Sender, called contract and helpers of a successful transaction (sender only if reverted)."""
    eoa = receipt["from"].lower()
    if integer(receipt["status"]) != 1:
        return {eoa}
    return subject_of(receipt) | set(group_helpers(receipt, classified, exclude))


def shared_helpers(helper_users):
    """Helpers used by more than one unrelated sender in the same window: {helper: [(eoa, called contract), ...]}.
    Senders are related when they are the same EOA or call the same contract, unless that contract is a public
    router (whose users are unrelated). A helper whose users fall into two or more unrelated groups is public
    infrastructure, not part of any one sender's side."""
    shared = set()
    for helper, users in helper_users.items():
        parent = {}

        def root(x):
            while parent.setdefault(x, x) != x:
                x = parent[x]
            return x
        for eoa, contract in users:
            if contract and contract not in PUBLIC_ROUTERS:
                parent[root(("eoa", eoa))] = root(("contract", contract))
            root(("eoa", eoa))
        if len({root(("eoa", eoa)) for eoa, _ in users}) >= 2:
            shared.add(helper)
    return shared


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


def pool_fee_transfers(classified, swaps, rules=frozenset()):
    """Rule aerodrome_pool_fee: log indices of Transfers by which an aerodrome_v2-style pool forwarded the fee its own
    Fees(sender; amount0, amount1) log states (exactly one amount nonzero) in the token its swap took in. The fee is
    part of the amount the pool was paid, so it is part of the swap's boundary, not a cost on top. Each Fees log
    matches one Transfer."""
    if "aerodrome_pool_fee" not in rules:
        return set()
    took = defaultdict(set)
    for s in swaps:
        if s["kind"] == "aerodrome_v2":
            took[s["emitter"]].add(s["token_in"])
    used = set()
    for f in classified.get("aero_fees", []):
        a0, a1 = f["amounts"]
        if f["emitter"] not in took or (a0 == 0) == (a1 == 0):
            continue
        t = next((t for t in classified["transfers"] if t["log_index"] not in used and t["sender"] == f["emitter"]
                  and t["amount"] == (a0 or a1) and t["token"] in took[f["emitter"]]), None)
        if t:
            used.add(t["log_index"])
    return used


def market_side_claims(classified, accounts):
    """Rule v4_claims_as_transfers: log indices of ERC-6909 claims moved at another party's call (caller outside the
    subject group) between two parties outside it, e.g. a V4 hook minting its fee to its own fee wallet. They still
    count in the PoolManager's boundary (with them its net equals the swap amounts: the swap's stated output minus what
    the subject received is the hook's take), but they are the market's, never a payout of the subject. One whose caller
    is no hook of this transaction's V4 swaps still counts as value left to an unlinked party (a loss is not final)."""
    return {t["log_index"] for t in classified["transfers"] if t.get("claim") and t["caller"] not in accounts
            and t["sender"] not in accounts and t["recipient"] not in accounts}


def market_boundaries(classified, swaps, v4_tokens_ok=True, redemptions=(), rules=frozenset()):
    """Which markets' token flows in this transaction equal their decoded swaps exactly.
    pool_ok: per pool-like market (V2/V3 pools, generic markets): what it received/sent equals the swap amounts
    (plus liquidity-removal amounts of `redemptions`). manager_ok: per settlement contract (V4 PoolManager,
    Balancer V3 Vault) that settled a decoded swap or appears in a Transfer: its net Transfer flow per token equals
    the net of the swaps it settled (zero when it settled none). Native ETH has no
    Transfer log, so a V4 native leg is left out here and must be confirmed by the native balance check
    (`v4_native_settlement`). v4_tokens_ok=False (v1 behaviour, kept for lp_redemption) refuses V4 managers.
    v3 rules: aerodrome_pool_fee adds the pool's stated fee forward to what it may send (pool_fee_transfers);
    pool_overpaid_dust accepts a pool that sent exactly its swap outputs and received at most POOL_SURPLUS_TOLERANCE
    more of a token it took in (the surplus stays in the pool; whoever paid it already shows the outflow)."""
    transfers = classified["transfers"]
    pools, extra_in, extra_out = {}, defaultdict(lambda: defaultdict(int)), defaultdict(lambda: defaultdict(int))
    for s in swaps:
        if s["kind"] not in SETTLEMENT_KINDS:
            pools.setdefault(s["emitter"], []).append(s)
    for leg in redemptions:
        pools.setdefault(leg["pool"], [])
        for token, amount in leg["outputs"].items():
            extra_out[leg["pool"]][token] += amount
        if leg["kind"] == "v2_burn":  # LP tokens go back to the pair, which burns them (pair -> 0x0)
            extra_in[leg["pool"]][leg["lp_token"]] += leg["lp_amount"]
            extra_out[leg["pool"]][leg["lp_token"]] += leg["lp_amount"]
    fees = pool_fee_transfers(classified, swaps, rules)
    for t in transfers:
        if t["log_index"] in fees:
            extra_out[t["sender"]][t["token"]] += t["amount"]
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
        if (not pool_ok[pool] and "pool_overpaid_dust" in rules and rows and dict(outflow) == dict(need_out)
                and set(inflow) == set(need_in) and all(need_in[k] <= inflow[k] <= need_in[k] * (1 + POOL_SURPLUS_TOLERANCE)
                                                        for k in need_in)):
            pool_ok[pool] = True
    # A settlement contract that only lent within its unlock callback (take + settle, no swap event) is checked the
    # same way: its net per token must be zero (v1 reached the same result by taking it as a pass-through helper).
    parties = {t["sender"] for t in transfers} | {t["recipient"] for t in transfers}
    managers = {s["emitter"] for s in swaps if s["kind"] in SETTLEMENT_KINDS} | ({V4_POOL_MANAGER, BALANCER_V3_VAULT} & parties)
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
        need.pop(ZERO, None)  # native ETH: no Transfer log; checked against balances instead
        uses_v4 = any(s["emitter"] == manager and s["kind"] == "uniswap_v4" for s in swaps)
        manager_ok[manager] = (v4_tokens_ok or not uses_v4) and ({k: v for k, v in net.items() if v} ==
                                                                 {k: v for k, v in need.items() if v})
    return pool_ok, manager_ok


def v4_native_settlement(swaps):
    """Native ETH the V4 PoolManager paid out (positive) or took in (negative) for the decoded V4 swaps."""
    return sum((s["amount_out"] if s["token_out"] == ZERO else 0) - (s["amount_in"] if s["token_in"] == ZERO else 0)
               for s in swaps if s["kind"] == "uniswap_v4")


def explain_transfers(classified, swaps, accounts, v4_tokens_ok, redemptions=(), rules=frozenset()):
    """Every token transfer between the subject group and an outside counterparty must be explained by a
    decoded swap whose pool boundary matches exactly, a flash loan repaid with its stated fee, or a settlement
    contract (V4 PoolManager, Balancer V3 Vault) whose per-token net equals the decoded swaps it settled. With
    `redemptions` (see redemption_legs) the liquidity-removal amounts join the pool boundary and the linked
    share-token burns are explained. Returns (explained, unexplained list)."""
    transfers = classified["transfers"]
    pool_ok, manager_ok = market_boundaries(classified, swaps, v4_tokens_ok, redemptions, rules)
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


def delivered_outside(classified, swaps, accounts, rules=frozenset()):
    """Market outputs delivered to an address that is neither in the subject group nor itself a market or flash
    lender of this transaction (e.g. a swap's proceeds taken straight to an unlinked wallet). The subject's
    balance does not show them, so a missing profit there is not evidence of no profit. A pool's own fee forward
    (rule aerodrome_pool_fee) and a claim moved at another party's call (market_side_claims) are not outputs."""
    markets = {s["emitter"] for s in swaps} | {f["emitter"] for f in classified["flash"]}
    fees = pool_fee_transfers(classified, swaps, rules) | market_side_claims(classified, accounts)
    return [dict(log_index=t["log_index"], token=t["token"], market=t["sender"], recipient=t["recipient"],
                 amount=str(t["amount"]))
            for t in classified["transfers"]
            if t["sender"] in markets and t["recipient"] not in accounts and t["recipient"] not in markets
            and t["recipient"] != ZERO and t["log_index"] not in fees]


def side_events(classified, accounts, exact_markets):
    """Unidentified events that cannot be another explanation once the cash flow is complete: emitted by the
    subject itself, by a market whose flows in this transaction are exactly its decoded swaps, or by a contract
    that takes part in no Transfer (as sender, recipient or token). Token-moving signatures (ERC-6909/1155) never
    qualify. Returns (accepted, rejected) lists of unidentified events."""
    parties = {t["sender"] for t in classified["transfers"]} | {t["recipient"] for t in classified["transfers"]} | \
              {t["token"] for t in classified["transfers"]}
    accepted, rejected = [], []
    for u in classified["unidentified"]:
        role = ("subject" if u["emitter"] in accounts else
                "exact_market" if u["emitter"] in exact_markets else
                "no_token_movement" if u["emitter"] not in parties else None)
        if u["topic0"] in TOKEN_MOVING_EVENTS or role is None:
            rejected.append(u)
        else:
            accepted.append(dict(u, role=role))
    return accepted, rejected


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
        rate = price if asset(leg["token_in"]) == asset(state["token0"]) else 1 / price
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


def decide(gates, liquidation, transfers_explained=False, native_settled=True, value_left_unlinked=False):
    """Liquidation first; all met -> validated. A failed gate only settles not_arbitrage when the cash
    flow is settled (reverted, nothing to explain, cash flow judged, or every token transfer of the
    subject explained by decoded markets); a failure seen on a partly unexplained cash flow may be an
    artefact of the missing part, so it stays on hold. Two more such gaps (v2):
    - native_settled=False: native balances were not reconciled, so a leftover-asset failure
      (same_asset_quantity) may be ETH/WETH the logs cannot show;
    - value_left_unlinked: value went to a party not linked to the subject (native ETH out of the group
      with no log, or market output delivered to an unlinked address), so a missing profit or a leftover
      asset (net_profit, same_asset_quantity) may be the part that left."""
    if liquidation:
        return "liquidation"
    states = {k: gates[k]["status"] for k in GATE_ORDER}
    if all(s == "met" for s in states.values()):
        return "arbitrage_validated"
    if states["successful_execution"] == "not_met":
        return "not_arbitrage"
    if "not_met" in states.values() and (states["complete_cash_flow"] in ("met", "not_met") or transfers_explained):
        failed = {k for k, v in states.items() if v == "not_met"}
        if value_left_unlinked and failed <= {"same_asset_quantity", "net_profit"}:
            return "hold"
        if not native_settled and "same_asset_quantity" in failed and failed <= {"same_asset_quantity", "net_profit"}:
            return "hold"
        return "not_arbitrage"
    return "hold"


# ------------------------------------------------------------------ evidence gathering per transaction

class Verifier:
    def __init__(self, src, to_block=DEFAULT_TO_BLOCK, rules=frozenset(), miss_as_pending=False):
        """rules: enabled v3 rules (none by default, see V3_RULES). miss_as_pending: with an --offline source, a
        response missing from the cache leaves the gate that needed it pending (listed in the episode's
        offline_cache_misses) instead of stopping the run."""
        self.src, self.to_block = src, to_block
        self.rules, self.miss_as_pending, self.misses = frozenset(rules), miss_as_pending, []
        self.tokens, self.v4_keys, self.stable = {}, {}, {}
        self.activity = {}  # account -> {block: [tx hashes]} from collected transfer lists
        self.values, self.list_values = {}, set()  # tx hash -> top-level ETH value (wei)
        self.reference_pool = None
        self.excluded_helpers = set()  # helpers shared by unrelated senders in the run's window (shared_helpers)
        self.market_checks, self.code_cache, self.owner_cache = {}, {}, {}

    def classify(self, logs):
        return classify_logs(logs, v4_claims="v4_claims_as_transfers" in self.rules)

    def missed(self, miss):
        """An offline cache miss the verifier may leave pending (re-raised unless miss_as_pending)."""
        if not self.miss_as_pending:
            raise miss
        self.misses.append(dict(method=miss.method, params=miss.params))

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
                        raise ValueError(V4_KEY_MISSING)
                    tokens = (key["currency0"], key["currency1"])
                    swap = decode_any_swap(log, tokens)
                    swap["v4_hooks"] = key["hooks"]
                else:
                    swap = decode_any_swap(log, self.pool_tokens(log["emitter"]))
                swaps.append(swap)
            except (ValueError, RPCError) as error:
                errors.append(dict(log_index=log["log_index"], kind=log["kind"], error=str(error)[:160]))
        return swaps, errors

    def decode_vault_swaps(self, classified):
        swaps, errors = [], []
        for log in classified["vault_swap_logs"]:
            try:
                swaps.append(decode_vault_swap(log))
            except ValueError as error:
                errors.append(dict(log_index=log["log_index"], kind=log["kind"], error=str(error)[:160]))
        return swaps, errors

    @staticmethod
    def v4_swaps_from_transfers(classified, swaps, errors):
        """A PoolManager Swap left undecoded only because its pool key is not readable is decoded with the currencies
        that v4_tokens_from_transfers fixes. Its hooks are unknown (v4_hooks None), so the hooked-pool checks apply."""
        found = v4_tokens_from_transfers(classified)
        if not found or not any(e["log_index"] == found[0] and e["error"] == V4_KEY_MISSING for e in errors):
            return swaps, errors
        log = next(l for l in classified["swap_logs"] if l["log_index"] == found[0])
        swap = dict(decode_any_swap(log, found[1]), v4_hooks=None, v4_key_source="transfers")
        return swaps + [swap], [e for e in errors if e["log_index"] != found[0]]

    def decode_altbc_swaps(self, classified):
        swaps, errors = [], []
        for log in classified["altbc_swap_logs"]:
            try:
                swaps.append(decode_altbc_swap(log, classified["transfers"]))
            except ValueError as error:
                errors.append(dict(log_index=log["log_index"], kind=log["kind"], error=str(error)[:160]))
        return swaps, errors

    def decode_pool_swaps(self, classified):
        swaps, errors = [], []
        for log in classified["pool_swap_logs"]:
            try:
                swaps.append(decode_pool_swap(log, classified["transfers"]))
            except ValueError as error:
                errors.append(dict(log_index=log["log_index"], kind=log["kind"], error=str(error)[:160]))
        return swaps, errors

    def public_market(self, market, block, tx_hash, eoa, contract):
        """Evidence that an undecoded market is public: it has code at the block, and it emitted logs in another
        transaction whose sender and called contract both differ from this one's. Searched in 10-block windows
        (the eth_getLogs limit) around the block, then just before and just after it (blocks -15..+14 in all),
        reading at most three other transactions per window."""
        key = (market, block, tx_hash)
        if key not in self.market_checks:
            try:
                self.market_checks[key] = self.read_public_market(market, block, tx_hash, eoa, contract)
            except CacheMiss as miss:
                self.missed(miss)
                return dict(market=market, sources=[], ok=False, reason="offline cache miss: " + miss.method)
        return self.market_checks[key]

    def read_public_market(self, market, block, tx_hash, eoa, contract):
        code_params = [market, hex(block)]
        out = dict(market=market, sources=[self.src.ref("eth_getCode", code_params)])
        if self.src.call("eth_getCode", code_params) in ("0x", ""):
            out.update(ok=False, reason="no code")
        else:
            out.update(ok=False, reason="no other unrelated sender used it in blocks -15..+14")
            for lo, hi in ((block - 5, block + 4), (block - 15, block - 6), (block + 5, block + 14)):
                params = [dict(address=market, fromBlock=hex(lo), toBlock=hex(hi))]
                logs = self.src.call("eth_getLogs", params)
                out["sources"].append(self.src.ref("eth_getLogs", params))
                others = []
                for l in sorted(logs, key=lambda l: (integer(l["blockNumber"]), integer(l["logIndex"]))):
                    h = l["transactionHash"].lower()
                    if h != tx_hash and h not in others:
                        others.append(h)
                for h in others[:3]:
                    tx = self.src.call("eth_getTransactionByHash", [h])
                    out["sources"].append(self.src.ref("eth_getTransactionByHash", [h]))
                    sender, to = tx["from"].lower(), (tx.get("to") or "").lower()
                    if sender != eoa and to not in (contract, eoa):
                        out.update(ok=True, reason=None, used_by=dict(tx_hash=h, sender=sender, to=to))
                        break
                if out["ok"]:
                    break
        return out

    def code_at(self, account, block):
        """Bytecode at the block; an EIP-7702 delegated account is followed one hop to its implementation."""
        if (account, block) not in self.code_cache:
            params = [account, hex(block)]
            code, sources = self.src.call("eth_getCode", params), [self.src.ref("eth_getCode", params)]
            target = delegation_target(code)
            if target:
                params = [target, hex(block)]
                code = self.src.call("eth_getCode", params)
                sources.append(self.src.ref("eth_getCode", params))
            self.code_cache[(account, block)] = (code, target, sources)
        return self.code_cache[(account, block)]

    def owner_of(self, account, block):
        if (account, block) not in self.owner_cache:
            params = [dict(to=account, data=OWNER), hex(block)]
            try:
                answer = self.src.call("eth_call", params)
                owner = "0x" + answer[-40:].lower() if len(answer) == 66 else None
            except (RPCError, ValueError):
                owner = None
            self.owner_cache[(account, block)] = (owner, self.src.ref("eth_call", params))
        return self.owner_cache[(account, block)]

    def linked_recipients(self, receipt, classified, accounts, candidates, block):
        """Rule recipient_hardcoded_or_owner (hard evidence only; a repeated-payment pattern is NOT enough): an
        outside address that only received tokens in this transaction joins the subject's token accounting
        when its 20 bytes are hard-coded in the called contract's bytecode (EIP-7702: the delegated
        implementation) or it equals the called contract's owner() at the block. Returns {address: evidence}."""
        contract = (receipt.get("to") or "").lower()
        if not contract or contract in PUBLIC_ROUTERS:
            return {}
        senders = {t["sender"] for t in classified["transfers"]}
        linked = {}
        for r in sorted(candidates):
            if r in accounts or r in senders or r == ZERO:
                continue
            try:
                code, delegate, sources = self.code_at(contract, block)
                owner, source = (None, None) if code_contains(code, r) else self.owner_of(contract, block)
            except CacheMiss as miss:
                self.missed(miss)
                continue
            if code_contains(code, r):
                linked[r] = dict(basis="hardcoded_in_called_code", delegate=delegate, sources=sources)
                continue
            if owner == r:
                linked[r] = dict(basis="owner_of_called_contract", sources=[source])
        return linked

    # --- pre-trade prices -----------------------------------------------------------------
    def pre_trade_state(self, leg, block, tx_index):
        """Pool state before the transaction: the last same-block log from an earlier transaction, else
        the previous block's state. Returns dict(token0, fee, sqrt_price_x96|reserves, sources) or reason."""
        sources = []
        if leg["kind"] in ("generic_market", "balancer_v3", "altbc", "algebra", "metric_omm", "pool_swap", "prop_amm"):
            return dict(reason="no_readable_pre_trade_state", execution_rate=True)
        if leg["kind"] == "uniswap_v4":
            # Hooked pools (v2): the pool's own slot0 before the transaction and the fee in this Swap event; the
            # caller checks that the execution did not beat that price (otherwise the hook changed the swap).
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
            # No readable key (v4_swaps_from_transfers): V4 orders currencies by address, so currency0 is the lower.
            token0 = key["currency0"] if key else min(leg["token_in"], leg["token_out"])
            return dict(token0=token0, sqrt_price_x96=sqrt, fee=Fraction(leg["fee_pips"], 10**6),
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
        try:
            return self.gas_in_read(token, fee_wei, block)
        except CacheMiss as miss:
            self.missed(miss)
            return None, dict(basis="offline cache miss: " + miss.method, sources=[])

    def gas_in_read(self, token, fee_wei, block):
        if token == WETH:
            return Fraction(fee_wei), dict(basis="WETH = ETH 1:1 (wei)", sources=[])
        if token == USDC:
            price, params = self.reference_price(block)
            if price is None:
                return None, dict(basis="reference pool identity check failed", sources=[])
            return fee_wei * price, dict(
                basis="Uniswap V3 WETH/USDC 0.05% slot0 at previous block (marginal, fee excluded)",
                pool=ETH_USDC_POOL, sources=[self.src.ref("eth_call", params)])
        return None, dict(basis="no gas conversion for this start token", sources=[])

    def reference_price(self, block):
        """USDC raw per WETH raw from the reference pool (ETH_USDC_POOL, identity checked once through the factory)
        slot0 at the previous block, with the eth_call params read; (None, None) if the identity check fails."""
        if self.reference_pool is None:
            data = ("0x1698ee82" + WETH[2:].zfill(64) + USDC[2:].zfill(64) + f"{500:064x}")
            found = self.src.call("eth_call", [dict(to=UNIV3_FACTORY, data=data), hex(self.to_block)])
            self.reference_pool = "0x" + found[-40:] == ETH_USDC_POOL
        if not self.reference_pool:
            return None, None
        params = [dict(to=ETH_USDC_POOL, data=SLOT0), hex(block - 1)]
        sqrt = words(self.src.call("eth_call", params))[0]
        return Fraction(sqrt * sqrt, 2**192), params  # token0=WETH

    def usdc_view(self, record, start, profit, leftover, swaps, fee_wei, block):
        """Rule usdc_valuation (a report; no gate reads it): the start-token profit, the other tokens left with the
        subject and the gas, each in USDC (USDC counts 1), and their sum net_usdc (net profit after gas). ETH/WETH is
        priced like the gas (ETH_USDC_POOL slot0 at the previous block); any other token through this transaction's own
        swaps to USDC or WETH (swap_path, recorded). A start token without a price leaves net_usdc null; another token
        without one counts 0 and is listed in `unpriced`, with net_usdc_uncertain when its unknown value could flip
        net_usdc's sign."""
        try:
            per_wei, _ = self.reference_price(block)
        except CacheMiss as miss:
            self.missed(miss)
            per_wei = None
        basis = dict(usdc="1 (unit of account)")
        if per_wei is not None:
            basis.update(source="uniswap_v3_slot0", pool=ETH_USDC_POOL, block=block - 1,
                         usdc_per_eth=decimal(per_wei * 10**12))
        else:
            basis.update(source=None, reason="ETH price unavailable (reference pool unread or not identified)")
        per_raw = {USDC: Fraction(1, 10**6)}
        if per_wei is not None:
            per_raw[WETH] = per_wei / 10**6
        paths = {}

        def usdc_per_raw(token):
            token = asset(token)
            if token == WETH and token not in per_raw:
                return None  # ETH is priced by the reference pool only, never through this transaction's swaps
            if token not in per_raw:
                found = swap_path(token, swaps, set(per_raw))
                if not found:
                    return None
                target, rate, legs = found
                paths[token] = dict(to=target, log_indices=legs, rate=decimal(rate))
                per_raw[token] = rate * per_raw[target]
            return per_raw[token]
        p = usdc_per_raw(start)
        start_usdc = None if p is None else Fraction(profit) * p
        others, unpriced = {}, []
        for k, v in sorted(leftover.items()):
            q = usdc_per_raw(k)
            if q is None:
                unpriced.append(dict(token=k, raw=str(v)))
            else:
                others[k] = v * q
        gas_usdc = None if per_wei is None else fee_wei * per_wei / 10**6
        net = None if start_usdc is None or gas_usdc is None else start_usdc + sum(others.values()) - gas_usdc
        fmt = lambda x: None if x is None else decimal(Fraction(x))
        out = dict(start_token=start, start_profit_usdc=fmt(start_usdc),
                   other_tokens_usdc={k: fmt(v) for k, v in others.items()}, gas_usdc=fmt(gas_usdc), net_usdc=fmt(net),
                   unpriced=unpriced, price_basis=dict(basis, paths=paths))
        if net is not None and any((net <= 0 < int(u["raw"])) or (int(u["raw"]) < 0 < net) for u in unpriced):
            out["net_usdc_uncertain"] = True
        record["usdc"] = out

    # --- native ETH -----------------------------------------------------------------------
    def tx_value(self, tx_hash):
        if tx_hash not in self.values:
            tx = self.src.call("eth_getTransactionByHash", [tx_hash])
            self.values[tx_hash] = integer(tx["value"])
        return self.values[tx_hash]

    def native_reconciliation(self, tx_hash, block, accounts, extra_native=0, attribute_shortfall=False):
        try:
            return self.reconcile_native(tx_hash, block, accounts, extra_native, attribute_shortfall)
        except CacheMiss as miss:
            self.missed(miss)
            return dict(status="pending", reason="offline cache miss: " + miss.method, accounts=sorted(accounts),
                        sources=[])

    def reconcile_native(self, tx_hash, block, accounts, extra_native=0, attribute_shortfall=False):
        """Block-level check: the native balance change of the subject group over the block must equal,
        summed over every collected transaction of the group in that block, WETH withdrawals minus
        deposits by the group, minus fees the group paid, minus ETH value sent out of the group, plus
        ETH value received, plus `extra_native` for this transaction (native ETH the V4 PoolManager paid
        the group, which has no log). Exact integers; any unseen native flow makes it pending, never met.
        attribute_shortfall (rule native_outflow_as_cost): when the group ends with LESS native ETH than the
        logs say, every other collected group transaction in the block reverted, and no other successful
        transaction in the full block was sent by or to a group account, the shortfall is ETH that left the
        group in this transaction to an address the logs cannot show (no trace). It is reported as
        shortfall_wei and counted as paid out (a cost), never as profit. A surplus is always pending."""
        accounts, txs, groups = set(accounts), {tx_hash}, {}
        for _ in range(4):
            found = txs | {h for a in accounts for h in self.activity.get(a, {}).get(block, [])}
            for h in sorted(found - set(groups)):
                receipt = self.src.call("eth_getTransactionReceipt", [h])
                if integer(receipt["blockNumber"]) != block:
                    raise ValueError("Collected transaction list and receipt disagree on the block")
                classified = self.classify(receipt["logs"])
                groups[h] = (receipt, classified, transaction_group(receipt, classified, self.excluded_helpers))
            grown = accounts.union(*(g[2] for g in groups.values()))
            if grown == accounts and found == txs:
                break
            accounts, txs = grown, found
        else:
            return dict(status="pending", reason="subject group in this block did not stabilise")
        checked = sorted(accounts)
        delta, sources, expected, value_net = 0, [], extra_native, 0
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
                if h == tx_hash:
                    value_net = -value if sender in accounts else value
                if value:
                    sources.append(self.src.ref("eth_getTransactionByHash", [h]) if h not in self.list_values
                                   else dict(method="alchemy_getAssetTransfers", note="external value"))
        ok = delta == expected
        out = dict(status="met" if ok else "pending",
                   reason=None if ok else "native balance change not explained by logs",
                   observed_delta_wei=str(delta), expected_delta_wei=str(expected), accounts=checked,
                   block_transactions=sorted(txs), sources=sources)
        if extra_native or attribute_shortfall:  # v2 fields; absent in the v1-shaped call
            out.update(v4_native_wei=str(extra_native), value_net_wei=str(value_net), shortfall_wei="0")
        others_reverted = all(integer(groups[h][0]["status"]) != 1 for h in txs if h != tx_hash)
        if not ok and attribute_shortfall and delta < expected and others_reverted:
            # The collected lists only hold the frame's own transactions: read the whole block, and refuse when any
            # other successful transaction in it was sent by or to an account of the group (it may have moved ETH).
            params = [hex(block), True]
            touching = sorted(t["hash"].lower() for t in self.src.call("eth_getBlockByNumber", params)["transactions"]
                              if t["hash"].lower() not in txs and
                              (t["from"].lower() in accounts or (t.get("to") or "").lower() in accounts))
            busy = [h for h in touching if integer(self.src.call("eth_getTransactionReceipt", [h])["status"]) == 1]
            out["sources"] = sources + [self.src.ref("eth_getBlockByNumber", params)]
            if busy:
                out.update(reason="native balance short, but other successful transactions in the block touch the "
                                  "subject", other_block_transactions=busy)
            else:
                out.update(status="met", reason=None, rule="native_outflow_as_cost", shortfall_wei=str(expected - delta))
        return out

    # --- one transaction ------------------------------------------------------------------
    def assess(self, tx_hash, timestamp=None):
        self.misses = []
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
        classified = self.classify(receipt["logs"])
        record["events"] = dict(flash=[dict(log_index=f["log_index"], name=f["name"], emitter=f["emitter"])
                                       for f in classified["flash"]],
                                liquidation=classified["liquidation"],
                                liquidity=[{k: l[k] for k in ("log_index", "emitter", "name")}
                                           for l in classified["liquidity"]],
                                lending_or_reward=classified["lending"],
                                unidentified=classified["unidentified"],
                                non_erc20_transfer=classified["non_erc20_transfer"],
                                known_side=classified["known_side"])
        liquidation = bool(classified["liquidation"])
        swaps, errors = ([], []) if not success else self.decode_swaps(classified)
        if success:
            swaps, errors = self.v4_swaps_from_transfers(classified, swaps, errors)
        altbc, altbc_errors = ([], []) if not success else self.decode_altbc_swaps(classified)
        pool, pool_errors = ([], []) if not success else self.decode_pool_swaps(classified)
        swaps, errors = swaps + altbc + pool, errors + altbc_errors + pool_errors  # pool-like legs, kept with the DEX swaps
        vault_swaps, vault_errors = ([], []) if not success else self.decode_vault_swaps(classified)
        record["swaps"] = swaps
        record["vault_swaps"] = vault_swaps
        record["swap_decode_errors"] = errors + vault_errors
        subject = subject_of(receipt)
        helper_map = group_helpers(receipt, classified, self.excluded_helpers) if success else {}
        accounts = subject | set(helper_map)
        record["subject"] = dict(eoa=eoa, contract=contract, helpers=sorted(helper_map), helper_basis=helper_map)
        if contract in PUBLIC_ROUTERS:
            record["subject"]["public_router_called"] = PUBLIC_ROUTERS[contract]
        if success:
            dropped = {}
            group_helpers(receipt, classified, self.excluded_helpers, dropped)
            if dropped:
                record["subject"]["excluded_helpers"] = dict(sorted(dropped.items()))
        generic = self.generic_markets(record, receipt, classified, swaps + vault_swaps, accounts) if success else []
        all_swaps = swaps + vault_swaps + generic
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
                                         + (" (plus known side events)" if classified["known_side"] else "")
                                         + flash_note, [where([], "all logs")] + flash_where)
        record["flash_loan_funding"] = funded
        deltas = net_deltas(classified["transfers"], accounts)
        record["net_token_deltas"] = {k: str(v) for k, v in sorted(deltas.items())}
        cycles = find_cycles(cycle_view(all_swaps)) if success else []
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
            unidentified = classified["unidentified"]
            if "no_cycle_non_market_events" in self.rules:
                # Rule no_cycle_non_market_events: an unidentified event can only hide a market leg if its emitter moved
                # tokens; one emitted by an EntryPoint, the subject, or a contract in no Transfer (token-moving
                # signatures excluded) cannot close a cycle (same roles as side_events).
                parties = ({t["sender"] for t in classified["transfers"]} | {t["recipient"] for t in classified["transfers"]}
                           | {t["token"] for t in classified["transfers"]})
                unidentified = [u for u in unidentified if u["topic0"] in TOKEN_MOVING_EVENTS or not (
                    u["emitter"] in ENTRYPOINTS or u["emitter"] in subject or u["emitter"] not in parties)]
            undecodable = bool(errors or vault_errors) or (moved and bool(unidentified or classified["liquidity"]
                                                          or classified["lending"]))
            for k in ("distinct_markets", "same_asset_quantity", "complete_cash_flow", "net_profit", "price_gap_source"):
                gates[k] = gate("pending" if undecodable else "not_met",
                                "swaps not fully decoded; a cycle cannot be excluded" if undecodable else
                                "no closed swap cycle among decoded swaps" if all_swaps else
                                "no supported swap event" + ("" if moved else " and no token movement"),
                                [where([s["log_index"] for s in all_swaps])])
            gains = {k: v for k, v in deltas.items() if v}
            record["reasons"].append(
                "gain_closes_outside_swaps_via_liquidity_redemption" if undecodable and classified["liquidity"]
                and len(gains) == 1 and next(iter(gains.values())) > 0 else
                "undecoded_swaps_or_events" if undecodable else
                "no_closed_cycle" if all_swaps else "no_swap" if moved else "no_token_movement")
        context = dict(native_settled=True, value_left_unlinked=False)
        if success and cycles:
            context = self.judge_cycle(record, gates, cycles, all_swaps, errors + vault_errors, classified, accounts,
                                       deltas, receipt, block, tx_index, fee_wei, where)
            if gates["alternatives"]["status"] == "pending" and not alternatives and context["cash_met"]:
                # Rule side_events_not_alternatives: with every token and native movement accounted for, an
                # unidentified event that moves nothing (see side_events) cannot be where the profit came from.
                accepted, rejected = side_events(classified, context["token_accounts"], context["exact_markets"])
                record["side_events"] = dict(accepted=accepted, rejected=rejected)
                if not rejected:
                    roles = Counter(u["role"] for u in accepted)
                    gates["alternatives"] = gate(
                        "met", "cash flow complete; unidentified events move no tokens and are not an alternative ("
                        + ", ".join(f"{k} {v}" for k, v in sorted(roles.items())) + ")" + flash_note,
                        [where([u["log_index"] for u in accepted], "side_events_not_alternatives")] + flash_where)
        record["gates"] = {k: gates[k] for k in GATE_ORDER}
        record["status"] = decide(record["gates"], liquidation,
                                  bool(cycles) and not record.get("unexplained_transfers"),
                                  context["native_settled"], context["value_left_unlinked"])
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
        if self.misses:
            record["offline_cache_misses"] = self.misses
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
        explained, unexplained = explain_transfers(classified, swaps, accounts, v4_ok, legs, self.rules)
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

    def destination_not_judged(self, record, classified, cycles, swaps, token_accounts, explained, unexplained, outside,
                               deltas):
        """Rule destination_not_judged (where the profit went is not judged): among the cycle tokens, the start token
        (chosen as judge_cycle does, counting what pure receivers got and native ETH the V4 PoolManager paid) that the
        subject, a cycle market or a settlement contract paid to a pure receiver joins the subject's accounting (the
        receiver gets nothing else, sends nothing, is no market, token or 0x0); judge_cycle caps the profit at the
        cycle's own surplus. A claim moved at another party's call (market_side_claims, e.g. a V4 hook's fee) never
        joins. A pure receiver paid another cycle token by the subject is a cost (payout_as_cost): the
        transfer is explained and stays an outflow. Updates token_accounts in place; returns explained, unexplained,
        outside and deltas."""
        fees = pool_fee_transfers(classified, swaps, self.rules) | market_side_claims(classified, token_accounts)
        transfers = classified["transfers"]
        senders, tokens = {t["sender"] for t in transfers}, {t["token"] for t in transfers}
        markets = {s["emitter"] for s in swaps} | {f["emitter"] for f in classified["flash"]}
        payers = ({l["emitter"] for c in cycles for l in c["legs"]}
                  | ({V4_POOL_MANAGER, BALANCER_V3_VAULT} & senders) | set(token_accounts))
        cycle_tokens = {c["start_token"] for c in cycles}
        pay = [t for t in transfers if t["log_index"] not in fees and t["sender"] in payers
               and t["recipient"] not in set(token_accounts) | senders | tokens | markets | {ZERO}
               and asset(t["token"]) in cycle_tokens]
        if not pay:
            return explained, unexplained, outside, deltas
        hyp = defaultdict(int, {WETH: v4_native_settlement(swaps)})
        for k, v in net_deltas(transfers, set(token_accounts) | {t["recipient"] for t in pay}).items():
            hyp[asset(k)] += v
        start = min(cycle_tokens, key=lambda k: (not hyp.get(k, 0) > 0, not hyp.get(k, 0), k))
        join = {t["recipient"] for t in pay if asset(t["token"]) == start}
        cost = {t["log_index"] for t in pay if asset(t["token"]) != start and t["sender"] in token_accounts
                and t["recipient"] not in join}
        if join:
            token_accounts |= join
            record["subject"]["profit_recipients"] = dict(record["subject"].get("profit_recipients", {}),
                                                          **{r: "destination_not_judged" for r in sorted(join)})
            record["profit_cap_token"] = start
        if cost:
            record["payouts_as_cost"] = sorted(cost)
        explained, unexplained = explain_transfers(classified, swaps, token_accounts, True, rules=self.rules)
        unexplained = [u for u in unexplained if u["log_index"] not in cost]
        outside = delivered_outside(classified, swaps, token_accounts, self.rules)
        deltas = net_deltas(transfers, token_accounts)
        record["net_token_deltas"] = {k: str(v) for k, v in sorted(deltas.items())}
        return not unexplained, unexplained, outside, deltas

    def generic_markets(self, record, receipt, classified, decoded, accounts):
        """Accepted generic-market legs (see generic_legs): only candidates that take part in a closed cycle
        are checked, and only those with code and an unrelated user in the window (public_market) count."""
        excluded = ({s["emitter"] for s in decoded} | {f["emitter"] for f in classified["flash"]}
                    | {V4_POOL_MANAGER, BALANCER_V3_VAULT} | self.excluded_helpers)
        candidates = generic_legs(receipt["logs"], classified, accounts, excluded)
        if not candidates:
            return []
        in_cycle = {l["emitter"] for c in find_cycles(cycle_view(decoded + candidates)) for l in c["legs"]
                    if l["kind"] == "generic_market"}
        accepted, checks = [], []
        block, eoa = integer(receipt["blockNumber"]), receipt["from"].lower()
        contract = (receipt.get("to") or "").lower()
        for leg in candidates:
            if leg["emitter"] not in in_cycle:
                continue
            check = self.public_market(leg["emitter"], block, record["tx_hash"], eoa, contract)
            checks.append(dict(market=leg["emitter"], token_in=leg["token_in"], token_out=leg["token_out"],
                               amount_in=str(leg["amount_in"]), amount_out=str(leg["amount_out"]),
                               own_log_indices=leg["own_log_indices"], public=check["ok"], reason=check.get("reason"),
                               used_by=check.get("used_by"), sources=check["sources"]))
            if check["ok"]:
                accepted.append(leg)
        if checks:
            record["generic_markets"] = checks
        return accepted

    def judge_cycle(self, record, gates, cycles, swaps, errors, classified, accounts, deltas, receipt,
                    block, tx_index, fee_wei, where):
        """Gates 2-6 for a transaction with a closed cycle. swaps: decoded DEX swaps, Balancer V3 swaps and
        accepted generic-market legs (original currencies; cycles use cycle_view). Returns the context decide()
        and the side-event rule need."""
        token_accounts = set(accounts)
        explained, unexplained = explain_transfers(classified, swaps, token_accounts, True, rules=self.rules)
        outside = delivered_outside(classified, swaps, token_accounts, self.rules)
        candidates = ({u["counterparty"] for u in unexplained if u["reason"] == "counterparty_not_a_decoded_market"
                       and any(t["log_index"] == u["log_index"] and t["sender"] in token_accounts
                               for t in classified["transfers"])} | {o["recipient"] for o in outside}
                      # a claim moved at another party's call is not an output, but its recipient may still be the
                      # subject's by hard evidence (then the claim is the subject's own)
                      | {t["recipient"] for t in classified["transfers"]
                         if t["log_index"] in market_side_claims(classified, token_accounts)})
        if candidates and not errors:
            linked = self.linked_recipients(receipt, classified, token_accounts, candidates, block)
            if linked:
                token_accounts |= set(linked)
                record["subject"]["profit_recipients"] = {r: v["basis"] for r, v in linked.items()}
                record["subject"]["profit_recipient_evidence"] = linked
                explained, unexplained = explain_transfers(classified, swaps, token_accounts, True, rules=self.rules)
                outside = delivered_outside(classified, swaps, token_accounts, self.rules)
                deltas = net_deltas(classified["transfers"], token_accounts)
                record["net_token_deltas"] = {k: str(v) for k, v in sorted(deltas.items())}
        if "destination_not_judged" in self.rules and not errors:
            explained, unexplained, outside, deltas = self.destination_not_judged(
                record, classified, cycles, swaps, token_accounts, explained, unexplained, outside, deltas)
        record["unexplained_transfers"] = unexplained
        market_claims = market_side_claims(classified, token_accounts)
        hooks = {s.get("v4_hooks") for s in swaps} - {None, ZERO}
        unlinked_claims = False  # a market-side claim called by no hook of this transaction's V4 swaps
        if market_claims:  # e.g. a V4 hook's fee: in the PoolManager's boundary, never the subject's
            record["market_side_claims"] = [dict(log_index=t["log_index"], token=t["token"], caller=t["caller"],
                                                 recipient=t["recipient"], amount=str(t["amount"]),
                                                 caller_is_v4_hook=t["caller"] in hooks)
                                            for t in classified["transfers"] if t["log_index"] in market_claims]
            unlinked_claims = any(not c["caller_is_v4_hook"] for c in record["market_side_claims"])
        if outside:
            record["delivered_outside"] = outside
        v4_native = v4_native_settlement(swaps)
        native = None
        if explained:  # native ETH of the sender side (linked profit recipients only received tokens)
            native = self.native_reconciliation(record["tx_hash"], block, accounts, v4_native, attribute_shortfall=True)
            record["native_reconciliation"] = native
        native_ok = native is not None and native["status"] == "met"
        shortfall = int(native.get("shortfall_wei", "0")) if native_ok else 0
        # ETH and WETH are one asset: WETH by Transfer logs, plus native ETH the V4 PoolManager paid, plus ETH value
        # crossing the group, minus native ETH that left with no log (wraps by the group cancel out).
        merged = defaultdict(int, deltas)
        merged[WETH] += v4_native + (int(native.get("value_net_wei", "0")) if native_ok else 0) - shortfall
        merged = {k: v for k, v in merged.items() if v}
        record["net_asset_deltas"] = {k: str(v) for k, v in sorted(merged.items())}
        cycle_tokens = {c["start_token"] for c in cycles}
        # The start token is where the closed cycle leaves the subject's balance changed: a gain first,
        # then any change, then (no change at all) the lowest address for a deterministic choice.
        start = min(cycle_tokens, key=lambda k: (not merged.get(k, 0) > 0, not merged.get(k, 0), k))
        # Prefer the cycle that spans the most markets, then the most legs.
        primary = max((c for c in cycles if c["start_token"] == start),
                      key=lambda c: (len(c["markets"]), len(c["legs"]), -c["legs"][0]["log_index"]))
        record["primary_cycle"] = dict(start_token=start, legs=[{k: (str(v) if isinstance(v, int) and k.startswith("amount") else v)
                                                                 for k, v in leg.items()} for leg in primary["legs"]])
        legs_idx = [l["log_index"] for l in primary["legs"]]
        markets = primary["markets"]
        gates["distinct_markets"] = gate("met" if len(markets) >= 2 else "not_met",
                                         f"{len(markets)} distinct market(s) in the cycle", [where(legs_idx)])
        residual = {k: v for k, v in merged.items() if k != start}
        leftover = dict(residual)  # before residual_dust: the USDC view still values the dust
        if residual and "residual_dust" in self.rules:
            # Rule residual_dust: a positive leftover of a cycle token no larger than RESIDUAL_TOLERANCE of the most
            # that token moved in the cycle counts as closed; the leftover is valued 0 (never a profit). A negative
            # leftover (inventory spent) is never dust.
            flow = defaultdict(int)
            for l in primary["legs"]:
                flow[asset(l["token_out"])] = max(flow[asset(l["token_out"])], l["amount_out"])
                flow[asset(l["token_in"])] = max(flow[asset(l["token_in"])], l["amount_in"])
            if all(0 < v <= RESIDUAL_TOLERANCE * flow.get(k, 0) for k, v in residual.items()):
                record["residual_dust"] = {k: str(v) for k, v in sorted(residual.items())}
                residual = {}
        # The subject must itself have exchanged tokens with a market of the cycle (or a helper must have).
        cycle_markets = {l["emitter"] for l in primary["legs"]}
        linked = any((t["sender"] in token_accounts and t["recipient"] in cycle_markets) or
                     (t["recipient"] in token_accounts and t["sender"] in cycle_markets) for t in classified["transfers"])
        if errors:
            gates["same_asset_quantity"] = gate("pending", "some swaps undecoded",
                                                [where([e["log_index"] for e in errors] + legs_idx)])
        elif not linked:
            gates["same_asset_quantity"] = gate("pending", "cycle executed by an address not linked to the subject in the logs",
                                                [where(legs_idx)])
        elif residual and not native_ok and WETH in residual:
            gates["same_asset_quantity"] = gate("pending", "leftover ETH/WETH while native balances are not reconciled: "
                                                + ", ".join(f"{k}:{v}" for k, v in sorted(residual.items())),
                                                [where(legs_idx)])
        elif residual and record.get("profit_cap_token"):
            # Receivers joined by destination_not_judged and other tokens remain: which token the profit is in is open.
            gates["same_asset_quantity"] = gate("pending", "receivers joined by destination_not_judged; other tokens "
                                                "remain: " + ", ".join(f"{k}:{v}" for k, v in sorted(residual.items())),
                                                [where(legs_idx)])
        elif residual:
            gates["same_asset_quantity"] = gate("not_met", "subject keeps other tokens: " + ", ".join(
                f"{k}:{v}" for k, v in sorted(residual.items())), [where(legs_idx)])
        else:
            gates["same_asset_quantity"] = gate("met", f"cycle closes on {start}; no other token left with the subject"
                                                + (" (ETH and WETH counted as one asset)" if start == WETH else "")
                                                + ("; leftover dust valued 0 (rule residual_dust)"
                                                   if record.get("residual_dust") else ""),
                                                [where(legs_idx)])
        structural = gates["same_asset_quantity"]["status"] == "met" and gates["distinct_markets"]["status"] == "met"
        cash = False
        claims = [u["log_index"] for u in classified["unidentified"] if u["topic0"] in TOKEN_MOVING_EVENTS]
        if not explained:
            gates["complete_cash_flow"] = gate("pending", "token transfers not explained by decoded markets/flash loans",
                                               [where([u["log_index"] for u in unexplained])])
        elif claims:
            gates["complete_cash_flow"] = gate("pending", "balances moved by ERC-6909/1155 events that are not decoded",
                                               [where(claims)])
        elif gates["same_asset_quantity"]["status"] == "pending":
            gates["complete_cash_flow"] = gate("pending", "not checked: the cycle is not decoded or not linked to the subject")
        elif not native_ok:
            gates["complete_cash_flow"] = gate("pending", "transfers explained; " + native["reason"],
                                               [dict(s, tx_hash=record["tx_hash"]) for s in native.get("sources", [])])
        else:
            cash = True
            notes = []
            if v4_native:
                notes.append(f"native ETH {v4_native} wei settled by the V4 PoolManager, confirmed by balances")
            if shortfall:
                notes.append(f"native ETH {shortfall} wei left the subject with no log; counted as paid out "
                             "(rule native_outflow_as_cost)")
            if record["subject"].get("profit_recipients"):
                notes.append("profit recipient linked by " + ", ".join(sorted(set(record["subject"]["profit_recipients"].values()))))
            gates["complete_cash_flow"] = gate("met", "all subject transfers explained; native balances reconcile"
                                               + "".join("; " + n for n in notes),
                                               [where([t["log_index"] for t in classified["transfers"]])] +
                                               [dict(s, tx_hash=record["tx_hash"]) for s in native.get("sources", [])])
        profit = merged.get(start, 0)
        if record.get("profit_cap_token") == start:
            # Rule destination_not_judged: what joined receivers got counts, but never more than the cycle itself made.
            surplus = (sum(l["amount_out"] for l in primary["legs"] if asset(l["token_out"]) == start)
                       - sum(l["amount_in"] for l in primary["legs"] if asset(l["token_in"]) == start))
            if profit > surplus:
                record["profit_capped"] = dict(observed=str(profit), cycle_surplus=str(surplus))
                profit = surplus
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
                                                   if asset(t["token"]) == start]), *basis["sources"]])
            if "usdc_valuation" in self.rules:
                self.usdc_view(record, start, profit, leftover, swaps, fee_wei, block)
        else:
            record["provisional_start_token_delta"] = str(profit)
            gates["net_profit"] = gate("pending", "subject cash flow not fully verified")
        pool_ok, manager_ok = market_boundaries(classified, swaps, rules=self.rules)
        context = dict(cash_met=cash, native_settled=native_ok, token_accounts=token_accounts,
                       value_left_unlinked=bool(outside) or shortfall > 0 or unlinked_claims,
                       exact_markets={m for m, ok in {**pool_ok, **manager_ok}.items() if ok})
        if not structural or gates["net_profit"]["status"] == "not_met":
            gates["price_gap_source"] = gate("pending", "not computed: no closed profitable cycle")
            return context
        rates, states, by_execution = [], [], []
        for leg in primary["legs"]:
            try:
                state = self.pre_trade_state(leg, block, tx_index)
            except (RPCError, ValueError) as error:  # e.g. slot0 reverts at the previous block
                state = dict(reason="pre_trade_state_unreadable: " + str(error)[:80])
            except CacheMiss as miss:
                self.missed(miss)
                state = dict(reason="pre_trade_state_unreadable: " + str(miss)[:80])
            rate = marginal_rate(leg, state) if "reason" not in state else None
            if state.get("execution_rate"):
                # Rule execution_rate_for_opaque_markets: no readable pre-trade state (generic market, Balancer V3),
                # so the leg's own execution rate stands in for its price. On any market that cannot pay more than
                # its pre-trade price this is the conservative side, but it is not independent evidence.
                rate = Fraction(leg["amount_out"], leg["amount_in"])
                by_execution.append(leg["market"])
            elif rate is not None and leg["kind"] == "uniswap_v4" and leg.get("v4_hooks") != ZERO:
                # Rule v4_hook_price_check: the hooked pool's own pre-trade price counts only if this swap did not
                # execute better than it (fee included); a better execution means the hook changed the swap.
                if Fraction(leg["amount_out"], leg["amount_in"]) > rate:
                    state = dict(state, reason="v4_hook_execution_beats_pre_trade_price")
                    rate = None
                else:
                    state = dict(state, hook_check="execution not better than pre-trade price after fee")
            states.append(dict(log_index=leg["log_index"], market=leg["market"],
                               **{k: (str(v) if isinstance(v, (Fraction, tuple)) else v) for k, v in state.items()
                                  if k != "sources"}))
            rates.append(rate)
            for s in state.get("sources", []):
                s.setdefault("tx_hash", record["tx_hash"])
        record["pre_trade_states"] = states
        if any(r is None for r in rates):
            gates["price_gap_source"] = gate("pending", "pre-trade price unavailable for a leg: " + ", ".join(
                s.get("reason", "?") for s in states if "reason" in s and not s.get("execution_rate")))
            return context
        if len(by_execution) == len(rates):
            gates["price_gap_source"] = gate("pending", "no leg has a pre-trade price read from chain state")
            return context
        share = gap_share(primary, rates)
        record["price_gap"] = {k: (decimal(v) if isinstance(v, Fraction) else v) for k, v in share.items()}
        if by_execution:
            record["price_gap"]["execution_rate_markets"] = by_execution
        limit = THRESHOLDS["min_price_gap_share"]
        gates["price_gap_source"] = gate("met" if share["price_gap_share"] >= limit else "not_met",
                                         f"price_gap_share {decimal(share['price_gap_share'])} vs {decimal(limit)}; "
                                         f"rate product {decimal(share['pre_trade_rate_product'])}"
                                         + (f"; execution rate used for {len(by_execution)} opaque market(s)"
                                            if by_execution else ""),
                                         [where(legs_idx)])
        return context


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


def mark_shared_helpers(verifier, hashes):
    """Window-level pre-pass (rule shared_helper_not_subject): read every receipt of the run once, collect who
    used each helper, and keep helpers used by unrelated senders out of every subject (see shared_helpers)."""
    users = defaultdict(set)
    for h in hashes:
        receipt = verifier.src.call("eth_getTransactionReceipt", [h])
        if integer(receipt["status"]) != 1:
            continue
        for helper in group_helpers(receipt, verifier.classify(receipt["logs"])):
            users[helper].add((receipt["from"].lower(), (receipt.get("to") or "").lower()))
    verifier.excluded_helpers = shared_helpers(users)
    return {h: sorted(users[h]) for h in sorted(verifier.excluded_helpers)}


def run(src, targets, n, to_block, progress=print, rules=ALL_V3_RULES, miss_as_pending=None):
    """miss_as_pending: None follows src.offline (an offline cache miss leaves its gate pending instead of stopping)."""
    verifier = Verifier(src, to_block, rules, miss_as_pending=src.offline if miss_as_pending is None else miss_as_pending)
    episodes, frames, samples = [], [], []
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
        samples.append((target, frame, address, sample))
    mark_shared_helpers(verifier, [c["hash"] for *_, sample in samples for c in sample])
    for target, frame, address, sample in samples:
        for i, call in enumerate(sorted(sample, key=lambda c: (c["block"], c["hash"]))):
            record = verifier.assess(call["hash"], timestamp=call["timestamp"])
            record.update(target_label=target["label"], target_group=target["group"], frame=frame,
                          frame_address=address)
            episodes.append(record)
            if progress and (i + 1) % 25 == 0:
                progress(f"{target['label']}: {i + 1}/{len(sample)} (requests {src.requests})")
    return episodes, frames


def run_tx_list(src, hashes, to_block, progress=print, rules=ALL_V3_RULES, miss_as_pending=None):
    """Judge a given list of transactions (EOA frame). The sender's other transactions in the same block,
    read from the full block, enter the block-level native check, as the EOA frame's sent list does."""
    verifier = Verifier(src, to_block, rules, miss_as_pending=src.offline if miss_as_pending is None else miss_as_pending)
    episodes, noted = [], set()
    mark_shared_helpers(verifier, hashes)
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


# Rules added in direct-evidence-v2 and v3 (named in gate details and episode fields; v2 documented in DIRECT_EVIDENCE.md).
RULES = {
    "eth_weth_one_asset": "native ETH (V4 currency 0x0) and WETH are one asset for cycles and net deltas; wraps move value between them",
    "native_outflow_as_cost": "native ETH that left the group with no log (no other successful tx in the block sent by or to the group) is counted as paid out, never as profit",
    "v4_settlement_exact": "a hooked V4 pool's swap counts when the PoolManager's per-token settlement equals the swap amounts exactly",
    "v4_hook_price_check": "a hooked pool's pre-trade slot0 prices its leg only if the swap did not execute better than that price after fee",
    "balancer_v3_swap": "Balancer V3 Vault Swap events are decoded; the Vault's per-token settlement must equal them exactly",
    "generic_market": "an undecoded market counts as one leg A->B when its Transfers in this tx are exactly one token in and one out, it has code and emitted logs, and an unrelated sender used it within blocks -15..+14",
    "execution_rate_for_opaque_markets": "a leg without readable pre-trade state is priced at its own execution rate; at least one leg must be priced from chain state",
    "side_events_not_alternatives": "with the cash flow complete, unidentified events from the subject, an exactly settled market, or a contract in no Transfer are not alternatives (token-moving signatures excluded)",
    "shared_helper_not_subject": "public routers and helpers used by unrelated senders in the run window are never part of the subject",
    "recipient_hardcoded_or_owner": "an outside address that only received tokens joins the subject's token accounting if hard-coded in the called contract's code (EIP-7702: implementation) or equal to its owner()",
    "unlinked_value_blocks_negative": "if value left to an unlinked party, failed same_asset_quantity/net_profit gates give hold, not not_arbitrage",
    # direct-evidence-v3 (V3_RULES; each can be switched off with --disable-rules)
    "aerodrome_pool_fee": "an aerodrome_v2-style pool's Transfer of the fee its own Fees log states, in the token its swap took in, is part of that swap's boundary (not a cost on top, not an output)",
    "pool_overpaid_dust": "a pool that sent exactly its swap outputs and received at most 0.1% more of a token it took in still has an exact boundary; the surplus stays in the pool",
    "residual_dust": "a positive leftover of a cycle token of at most 0.1% of the most that token moved in the cycle counts as closed; it is valued 0",
    "v4_claims_as_transfers": "V4 PoolManager ERC-6909 transfers, mints and burns of a token currency are token movements (native-ETH claims stay unidentified); needs destination_not_judged",
    "destination_not_judged": "a pure receiver of the cycle's start token joins the subject's accounting (profit capped at the cycle's own surplus); another cycle token paid by the subject to a pure receiver is a cost; with other tokens left, same_asset_quantity stays pending",
    "no_cycle_non_market_events": "with no closed cycle, unidentified events from an EntryPoint, the subject or a contract in no Transfer do not keep the swap gates pending",
    "usdc_valuation": "report only (no gate reads it): with the cash flow complete, the start-token profit, leftover tokens and gas in USDC (USDC = 1, ETH by the gas reference pool, other tokens through this transaction's swaps) and net_usdc with its price basis",
}


def excluded_shared(episodes):
    return sorted({h for e in episodes for h, why in e["subject"].get("excluded_helpers", {}).items()
                   if why == "shared_by_unrelated_senders"})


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
    ap.add_argument("--tx-list", type=Path, help="file of transaction hashes to judge; writes <out>/<--predictions-name>")
    ap.add_argument("--predictions-name", default="predictions.json",
                    help="--tx-list output file name inside --out (keep earlier versions: e.g. predictions_v2.json)")
    ap.add_argument("--plan", type=Path, help="address file: write --targets from screen raw files and stop")
    ap.add_argument("--raw-dir", type=Path, help="screen_addresses raw directory for --plan")
    ap.add_argument("--group", default="unlabeled", help="group name recorded in --plan targets")
    ap.add_argument("--eoa-only", action="store_true", help="--plan: sample each address's own transactions")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cache", type=Path, help="response cache (default: <out>/../cache)")
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--to-block", type=lambda v: int(v, 0), default=DEFAULT_TO_BLOCK)
    ap.add_argument("--offline", action="store_true",
                    help="cache only; a missing response leaves the gate that needed it pending (offline_cache_misses)")
    ap.add_argument("--disable-rules", default="",
                    help="comma list of v3 rules to switch off, by name or letter (" +
                         ", ".join(f"{k}={v}" for k, v in V3_RULES.items()) + ") or 'all' (v2 judgement)")
    args = ap.parse_args()
    try:
        rules = v3_rules(args.disable_rules.split(","))
    except ValueError as error:
        raise SystemExit(str(error))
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
        episodes = run_tx_list(src, hashes, args.to_block, rules=rules)
        args.out.mkdir(parents=True, exist_ok=True)
        result = dict(verifier=version(rules), generated_at=now(), to_block=args.to_block,
                      tx_list_sha256=digest(args.tx_list.read_bytes()), cache=str(cache),
                      code_sha256=digest(Path(__file__).read_bytes()), new_requests=src.requests,
                      summary=summarize(episodes, []), rules=RULES, v3_rules_enabled=sorted(rules),
                      shared_helpers=excluded_shared(episodes),
                      episodes=episodes, scope="Verifier predictions for a given transaction list; not labels.")
        write_json(args.out / args.predictions_name, result)
        total = result["summary"]["total"]
        print(json.dumps({k: total[k] for k in ("transactions", *STATUSES)}), "new requests", src.requests)
        return
    targets = json.loads(args.targets.read_text())
    episodes, frames = run(src, targets, args.n, args.to_block, rules=rules)
    args.out.mkdir(parents=True, exist_ok=True)
    result = dict(verifier=version(rules), generated_at=now(), to_block=args.to_block, n_per_target=args.n,
                  targets_sha256=digest(args.targets.read_bytes()), cache=str(cache),
                  code_sha256=digest(Path(__file__).read_bytes()), new_requests=src.requests,
                  summary=summarize(episodes, frames), rules=RULES, v3_rules_enabled=sorted(rules),
                  shared_helpers=excluded_shared(episodes),
                  frames=frames, episodes=episodes,
                  scope="Atomic one-transaction episodes from receipts; not ground truth. Gates that cannot be "
                        "checked from raw responses are pending.")
    write_json(args.out / "results.json", result)
    (args.out / "masked-summary.md").write_text(masked_summary(result))
    total = result["summary"]["total"]
    print(json.dumps({k: total[k] for k in ("transactions", *STATUSES)}), "new requests", src.requests)


if __name__ == "__main__":
    main()
