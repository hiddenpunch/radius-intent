"""Own event decoder for the blind labelling pass. Topic hashes are computed from signatures."""
from keccak import topic, keccak256
import rpc

WETH = "0x4200000000000000000000000000000000000006"
USDC = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
NATIVE = "0x0000000000000000000000000000000000000000"
V4_PM = "0x498581ff718922c3f8e6a244956af099b2652b2b"       # Uniswap V4 PoolManager (Base)
V4_POSM = "0x7c5f5a4bbd8fd63184577525326123b519429bdc"     # Uniswap V4 PositionManager (poolKeys lookup)
BAL_VAULT = "0xba12222222228d8ba445958a75a0704d566bf2c8"   # Balancer V2 Vault
ENTRYPOINTS = {"0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789",  # ERC-4337 v0.6
               "0x0000000071727de22e5e9d8baf0edac6f37da032"}  # ERC-4337 v0.7

SIG = {
    "Transfer": "Transfer(address,address,uint256)",
    "Deposit": "Deposit(address,uint256)",
    "Withdrawal": "Withdrawal(address,uint256)",
    "SwapV2": "Swap(address,uint256,uint256,uint256,uint256,address)",
    "SwapAero": "Swap(address,address,uint256,uint256,uint256,uint256)",
    "SwapV3": "Swap(address,address,int256,int256,uint160,uint128,int24)",
    "SwapPcsV3": "Swap(address,address,int256,int256,uint160,uint128,int24,uint128,uint128)",
    "SwapV4": "Swap(bytes32,address,int128,int128,uint160,uint128,int24,uint24)",
    "SwapBalV2": "Swap(bytes32,address,address,uint256,uint256)",
    "LiquidationCall": "LiquidationCall(address,address,address,uint256,uint256,address,bool)",
    "MorphoLiquidate": "Liquidate(bytes32,address,address,uint256,uint256,uint256,uint256,uint256)",
    "LiquidateBorrow": "LiquidateBorrow(address,address,uint256,address,uint256)",
    "AbsorbCollateral": "AbsorbCollateral(address,address,address,uint256,uint256)",
    "FlashBalV2": "FlashLoan(address,address,uint256,uint256)",
    "FlashMorpho": "FlashLoan(address,address,uint256)",
    "FlashAave": "FlashLoan(address,address,address,uint256,uint8,uint256,uint16)",
    "FlashV3": "Flash(address,address,uint256,uint256,uint256,uint256)",
    "BurnV2": "Burn(address,uint256,uint256,address)",
    "BurnAero": "Burn(address,address,uint256,uint256)",
    "BurnV3": "Burn(address,int24,int24,uint128,uint256,uint256)",
    "CollectV3": "Collect(address,address,int24,int24,uint128,uint128)",
    "ModifyLiquidityV4": "ModifyLiquidity(bytes32,address,int24,int24,int256,bytes32)",
    "MintV3": "Mint(address,address,int24,int24,uint128,uint256,uint256)",
    "MintV2": "Mint(address,uint256,uint256)",
    "UserOp": "UserOperationEvent(bytes32,address,address,uint256,bool,uint256,uint256)",
    "Transfer6909": "Transfer(address,address,address,uint256,uint256)",
    "CowTrade": "Trade(address,address,address,uint256,uint256,uint256,bytes)",
}
T = {k: topic(v) for k, v in SIG.items()}
BY_TOPIC = {v: k for k, v in T.items()}
LIQ_KINDS = {"LiquidationCall", "MorphoLiquidate", "LiquidateBorrow", "AbsorbCollateral"}
FLASH_KINDS = {"FlashBalV2", "FlashMorpho", "FlashAave", "FlashV3"}
SWAP_KINDS = {"SwapV2", "SwapAero", "SwapV3", "SwapPcsV3", "SwapV4", "SwapBalV2"}
LPOUT_KINDS = {"BurnV2", "BurnAero", "BurnV3", "CollectV3", "ModifyLiquidityV4"}


def sel(sig):
    return "0x" + keccak256(sig.encode())[:4].hex()


SEL_TOKEN0, SEL_TOKEN1 = sel("token0()"), sel("token1()")
SEL_POOLKEYS = sel("poolKeys(bytes25)")


def _words(data):
    d = data[2:]
    return [int(d[i:i + 64], 16) for i in range(0, len(d), 64)]


def _s(v, bits=256):
    return v - (1 << bits) if v >> (bits - 1) else v


def _addr(t):
    return "0x" + t[-40:].lower()


def decode(receipt):
    """Returns a list of decoded events (dicts). Unknown events get kind=None."""
    out = []
    for l in receipt["logs"]:
        tp = l["topics"]
        idx = int(l["logIndex"], 16)
        a = l["address"].lower()
        kind = BY_TOPIC.get(tp[0]) if tp else None
        e = {"idx": idx, "addr": a, "kind": kind}
        w = _words(l["data"]) if len(l["data"]) > 2 else []
        try:
            if kind == "Transfer":
                if len(tp) != 3 or len(w) != 1:   # ERC-721 or malformed
                    e["kind"] = "Transfer721" if len(tp) == 4 else None
                else:
                    e.update(token=a, src=_addr(tp[1]), dst=_addr(tp[2]), amt=w[0])
            elif kind in ("Deposit", "Withdrawal"):
                if a != WETH or len(tp) != 2:
                    e["kind"] = None
                else:
                    e.update(who=_addr(tp[1]), amt=w[0])
            elif kind == "SwapV2":
                e.update(a0in=w[0], a1in=w[1], a0out=w[2], a1out=w[3])
                e["d0"], e["d1"] = w[0] - w[2], w[1] - w[3]   # pool-side delta
            elif kind == "SwapAero":
                e.update(a0in=w[0], a1in=w[1], a0out=w[2], a1out=w[3])
                e["d0"], e["d1"] = w[0] - w[2], w[1] - w[3]
            elif kind in ("SwapV3", "SwapPcsV3"):
                e["d0"], e["d1"] = _s(w[0]), _s(w[1])           # pool-side delta (+ = pool received)
            elif kind == "SwapV4":
                e["pool_id"] = tp[1]
                # V4 emits the swapper's delta (negative = swapper paid in); flip to pool side
                e["d0"], e["d1"] = -_s(w[0]), -_s(w[1])
            elif kind == "SwapBalV2":
                e.update(pool_id=tp[1], tin=_addr(tp[2]), tout=_addr(tp[3]), ain=w[0], aout=w[1])
            elif kind == "FlashBalV2":
                e.update(recipient=_addr(tp[1]), token=_addr(tp[2]), amt=w[0], fee=w[1])
            elif kind == "FlashMorpho":
                e.update(token=_addr(tp[2]), amt=w[0])
            elif kind == "FlashAave":
                e.update(token=_addr(tp[2]), amt=w[1])
            elif kind == "FlashV3":
                e.update(amt0=w[0], amt1=w[1])
            elif kind == "ModifyLiquidityV4":
                e.update(pool_id=tp[1], sender=_addr(tp[2]), liq_delta=_s(w[2]))
            elif kind == "CollectV3":
                e.update(owner=_addr(tp[1]), recipient="0x%040x" % w[0], amt0=w[1], amt1=w[2])
            elif kind == "BurnV3":
                e.update(owner=_addr(tp[1]), liq=w[0], amt0=w[1], amt1=w[2])
            elif kind in ("BurnV2", "BurnAero"):
                e.update(to=_addr(tp[2]) if len(tp) > 2 else None)
            elif kind == "UserOp":
                e.update(sender=_addr(tp[2]), success=w[1])
            elif kind == "CowTrade":
                e.update(owner=_addr(tp[1]))
            elif kind == "Transfer6909":
                if len(tp) == 4 and len(w) == 2:
                    e.update(src=_addr(tp[1]), dst=_addr(tp[2]), id=tp[3], amt=w[1])
                else:
                    e["kind"] = None
        except (IndexError, ValueError):
            e["kind"] = None
        out.append(e)
    return out


_pool_cache = {}


def pool_tokens(pool, block_hex):
    """token0/token1 of a V2/V3-style pool via eth_call at the tx block."""
    k = (pool, block_hex)
    if k not in _pool_cache:
        t0 = rpc.result("eth_call", [{"to": pool, "data": SEL_TOKEN0}, block_hex])
        t1 = rpc.result("eth_call", [{"to": pool, "data": SEL_TOKEN1}, block_hex])
        if t0 and t1 and len(t0) >= 66 and len(t1) >= 66:
            _pool_cache[k] = (_addr(t0[:66]), _addr(t1[:66]))
        else:
            _pool_cache[k] = None
    return _pool_cache[k]


def v4_pool_key(pool_id, block_hex):
    """(currency0, currency1, fee, tickSpacing, hooks) via PositionManager.poolKeys(bytes25)."""
    res = rpc.result("eth_call", [{"to": V4_POSM, "data": SEL_POOLKEYS + pool_id[2:52] + "0" * 14}, block_hex])
    if not res or len(res) < 2 + 64 * 5:
        return None
    w = _words(res)
    c0, c1 = "0x%040x" % w[0], "0x%040x" % w[1]
    if c0 == NATIVE and c1 == NATIVE:
        return None
    return (c0, c1, w[2], w[3], "0x%040x" % w[4])


_sym = {WETH: "WETH", NATIVE: "ETH"}


def symbol(token):
    """Human-readable symbol (eth_call symbol() at latest; only used for notes)."""
    if token in _sym:
        return _sym[token]
    if not token.startswith("0x") or len(token) != 42:
        return token[:14]
    res = rpc.result("eth_call", [{"to": token, "data": sel("symbol()")}, "latest"])
    s = None
    try:
        if res and len(res) > 2:
            b = bytes.fromhex(res[2:])
            if len(b) >= 96:
                n = int.from_bytes(b[32:64], "big")
                s = b[64:64 + n].decode("utf-8", "replace")
            else:
                s = b.rstrip(b"\0").decode("utf-8", "replace")
    except Exception:
        s = None
    s = (s or token[:8]).strip().replace(",", "").replace("\n", "")[:16] or token[:8]
    _sym[token] = s
    return s
