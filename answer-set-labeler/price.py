"""ETH price of a token from on-chain state at block-1 (state before the tx's block).
Source: Uniswap V3 (Base) factory pools token/WETH; among fee tiers 100/500/3000/10000 the pool with the
largest in-range liquidity() is used, price from slot0().sqrtPriceX96. If no WETH pool exists, the
token/USDC pool is used and USDC is converted with the same rule."""
import rpc
from decode import sel, WETH, USDC

UNI_V3_FACTORY = "0x33128a8fc17869897dce68ed026d694621f6fdfd"
SEL_GETPOOL = sel("getPool(address,address,uint24)")
SEL_SLOT0 = sel("slot0()")
SEL_LIQ = sel("liquidity()")
FEES = (100, 500, 3000, 10000)


def _call(to, data, blk):
    return rpc.result("eth_call", [{"to": to, "data": data}, blk])


def _best_pool(a, b, blk):
    best = None
    for fee in FEES:
        data = SEL_GETPOOL + a[2:].rjust(64, "0") + b[2:].rjust(64, "0") + hex(fee)[2:].rjust(64, "0")
        r = _call(UNI_V3_FACTORY, data, blk)
        if not r or int(r, 16) == 0:
            continue
        pool = "0x" + r[-40:]
        lq = _call(pool, SEL_LIQ, blk)
        lq = int(lq, 16) if lq and lq != "0x" else 0
        if lq > 0 and (best is None or lq > best[1]):
            best = (pool, lq, fee)
    return best


def _rate(token, quote, blk):
    """quote raw units per 1 raw unit of token (float), plus pool used."""
    bp = _best_pool(token, quote, blk)
    if not bp:
        return None, None
    pool = bp[0]
    s0 = _call(pool, SEL_SLOT0, blk)
    sqrtp = int(s0[2:66], 16)
    p = (sqrtp / 2 ** 96) ** 2          # token1 per token0 (raw)
    if int(token, 16) < int(quote, 16):  # token is token0
        return p, pool
    return 1 / p, pool


def wei_per_unit(token, block):
    """(wei per raw unit, description) at block-1."""
    if token == WETH:
        return 1.0, "WETH"
    blk = hex(block - 1)
    r, pool = _rate(token, WETH, blk)
    if r:
        return r, f"UniV3 {pool} @ {block - 1}"
    r1, pool1 = _rate(token, USDC, blk)
    r2, pool2 = _rate(USDC, WETH, blk)
    if r1 and r2:
        return r1 * r2, f"UniV3 {pool1}+{pool2} @ {block - 1}"
    return None, "no price"
