"""Per-transaction fact extraction: token flows, swap edges, sending side, native ETH, gas."""
from collections import defaultdict
import rpc
from decode import (decode, pool_tokens, v4_pool_key, WETH, NATIVE, V4_PM, BAL_VAULT, ENTRYPOINTS,
                    LIQ_KINDS, FLASH_KINDS, SWAP_KINDS)

ZERO = NATIVE
LP_EVENT_KINDS = {"BurnV2", "BurnAero", "BurnV3", "CollectV3", "MintV3", "MintV2"}


def norm(tok):
    """ETH and WETH are one asset for cycle/profit purposes."""
    return WETH if tok == NATIVE else tok


def gas_of(rc):
    return int(rc["gasUsed"], 16) * int(rc["effectiveGasPrice"], 16) + int(rc.get("l1Fee") or "0x0", 16)


def has_code(addr, bh):
    c = rpc.result("eth_getCode", [addr, bh])
    return bool(c and c != "0x")


def visible_native(rc, tx, S):
    """Native ETH change of the set S in one tx that is visible from logs + tx fields:
    WETH Withdrawal/Deposit by S members, tx.value crossing the S boundary, gas if sender in S."""
    v = 0
    for e in decode(rc):
        if e["kind"] == "Withdrawal" and e["who"] in S:
            v += e["amt"]
        elif e["kind"] == "Deposit" and e["who"] in S:
            v -= e["amt"]
    frm, to, val = rc["from"].lower(), (rc["to"] or "").lower(), int(tx["value"], 16)
    if frm in S:
        v -= gas_of(rc)
        if to not in S:
            v -= val
    elif to in S:
        v += val
    return v


def analyze(h):
    rc = rpc.result("eth_getTransactionReceipt", [h])
    tx = rpc.result("eth_getTransactionByHash", [h])
    bn = int(rc["blockNumber"], 16)
    bh = rc["blockNumber"]
    ev = decode(rc)
    f = {"hash": h, "block": bn, "status": int(rc["status"], 16), "from": rc["from"].lower(),
         "to": (rc["to"] or "").lower(), "value": int(tx["value"], 16), "events": ev}
    f["gas"] = gas_of(rc)
    f["liq_events"] = [e["kind"] for e in ev if e["kind"] in LIQ_KINDS]
    f["flash_events"] = [(e["kind"], e["addr"]) for e in ev if e["kind"] in FLASH_KINDS]
    f["unknown_events"] = sum(1 for e in ev if e["kind"] is None)
    cow_owners = {e["owner"] for e in ev if e["kind"] == "CowTrade"}
    f["cow_owners"] = cow_owners

    # ---- token balance deltas per holder (ERC-20 Transfer + WETH Deposit/Withdrawal + V4 ERC-6909 claims,
    #      claims are booked as the underlying currency)
    bal = defaultdict(lambda: defaultdict(int))
    touched_in, touched_out = defaultdict(set), defaultdict(set)
    flows = []   # (idx, token, src, dst, amt) ; token already normalised (ETH->WETH)
    for e in ev:
        k = e["kind"]
        if k == "Transfer":
            if e["amt"] == 0:
                continue
            tok = e["token"]
            src, dst = e["src"], e["dst"]
        elif k == "Deposit":
            tok, src, dst = WETH, ZERO, e["who"]
        elif k == "Withdrawal":
            tok, src, dst = WETH, e["who"], ZERO
        elif k == "Transfer6909" and e["addr"] == V4_PM:
            if e["amt"] == 0:
                continue
            tok = norm("0x" + e["id"][-40:])
            src, dst = e["src"], e["dst"]
        else:
            continue
        amt = e["amt"]
        bal[src][tok] -= amt
        bal[dst][tok] += amt
        touched_out[src].add(tok)
        touched_in[dst].add(tok)
        flows.append((e["idx"], tok, src, dst, amt, k))
    f["flows"] = flows

    # ---- decoded swaps -> edges (venue, tin, tout, ain, aout, idx)
    edges = []
    decoded_venues = set()
    v4_native = False
    for e in ev:
        k = e["kind"]
        if k not in SWAP_KINDS:
            continue
        if k == "SwapBalV2":
            edges.append(("bal:" + e["pool_id"][:18], norm(e["tin"]), norm(e["tout"]), e["ain"], e["aout"], e["idx"]))
            decoded_venues.add(e["addr"])
            continue
        if k == "SwapV4":
            key = v4_pool_key(e["pool_id"], bh)
            decoded_venues.add(e["addr"])
            if key is None:
                # pool not registered in PositionManager: match the swap amounts against ERC-20 / claim
                # flows into and out of the PoolManager in this tx (native ETH legs cannot be matched)
                tin = tout = None
                pin, pout = (e["d0"], -e["d1"]) if e["d0"] > 0 else (e["d1"], -e["d0"])
                for _, tok, src, dst, amt, _k in flows:
                    if dst == V4_PM and amt == pin and tin is None:
                        tin = tok
                    if src == V4_PM and amt == pout and tout is None:
                        tout = tok
                if tin and tout and tin != tout:
                    edges.append(("v4:" + e["pool_id"][:18], tin, tout, pin, pout, e["idx"]))
                else:
                    edges.append(("v4:" + e["pool_id"][:18], "?", "?", 0, 0, e["idx"]))
                continue
            t0, t1 = key[0], key[1]
            v4_native = v4_native or t0 == NATIVE
            venue = "v4:" + e["pool_id"][:18]
        else:
            tk = pool_tokens(e["addr"], bh)
            if tk is None:
                continue  # emitter is not a token0/token1 pool; left to generic flow analysis
            t0, t1 = tk
            venue = e["addr"]
            decoded_venues.add(e["addr"])
        d0, d1 = e["d0"], e["d1"]
        if d0 > 0 and d1 < 0:
            edges.append((venue, norm(t0), norm(t1), d0, -d1, e["idx"]))
        elif d1 > 0 and d0 < 0:
            edges.append((venue, norm(t1), norm(t0), d1, -d0, e["idx"]))
        else:
            edges.append((venue, "?", "?", d0, d1, e["idx"]))
    f["v4_native_pool"] = v4_native
    lp_pools = {e["addr"] for e in ev if e["kind"] in LP_EVENT_KINDS}
    f["lp_pools"] = lp_pools

    # ---- sending side
    S = {f["from"]}
    if f["to"]:
        S.add(f["to"])
    if f["to"] in ENTRYPOINTS:
        S.update(e["sender"] for e in ev if e["kind"] == "UserOp")
    f["core_S"] = sorted(S)
    special = {V4_PM, BAL_VAULT, ZERO, WETH} | decoded_venues | lp_pools | cow_owners
    executors = []
    for a, toks in bal.items():
        if a in S or a in special:
            continue
        if touched_in[a] and touched_out[a] and all(v == 0 for v in toks.values()):
            executors.append(a)
    S.update(executors)
    f["executors"] = executors

    # ---- generic venues: undecoded contracts that net-receive one token and net-pay another
    sinks, sources = [], []
    for a, toks in bal.items():
        if a in S or a in decoded_venues or a in (ZERO, WETH, V4_PM, BAL_VAULT):
            continue
        pos = {t: v for t, v in toks.items() if v > 0}
        neg = {t: v for t, v in toks.items() if v < 0}
        if pos and neg and a not in lp_pools and a not in cow_owners and has_code(a, bh):
            for ti, vi in pos.items():
                for to, vo in neg.items():
                    edges.append((a, ti, to, vi, -vo, 10 ** 6))
        elif pos and not neg:
            sinks.append((a, pos))
        elif neg and not pos:
            sources.append((a, neg))
        elif pos and neg:
            sources.append((a, neg))
            sinks.append((a, pos))
    f["edges"] = sorted(edges, key=lambda x: x[5])
    f["sinks"], f["sources"] = sinks, sources
    f["bal"] = bal
    f["S"] = set(S)
    return f


def native_for(f, S, rc_tx_cache=None):
    """Native ETH change of S caused by this tx (gas excluded), and how it was obtained.
    Method: eth_getBalance(block-1) vs eth_getBalance(block) summed over S, plus gas added back.
    If other txs in the same block touch S, reconcile the whole block from logs; if the block-level
    balance change equals the sum of visible native flows, the visible flow of this tx is used."""
    h, bn = f["hash"], f["block"]
    bh = hex(bn)
    diff = 0
    for a in sorted(S):
        b0 = int(rpc.result("eth_getBalance", [a, hex(bn - 1)]), 16)
        b1 = int(rpc.result("eth_getBalance", [a, bh]), 16)
        diff += b1 - b0
    rc = rpc.result("eth_getTransactionReceipt", [h])
    tx = rpc.result("eth_getTransactionByHash", [h])
    vis_self = visible_native(rc, tx, S)
    gas_back = f["gas"] if f["from"] in S else 0
    blk = rpc.result("eth_getBlockByNumber", [bh, True])
    others = [t["hash"] for t in blk["transactions"]
              if t["hash"].lower() != h.lower()
              and (t["from"].lower() in S or (t.get("to") or "").lower() in S)]
    if not others:
        return {"native": diff + gas_back, "method": "balance", "visible": vis_self + gas_back,
                "invisible": diff - vis_self, "others": 0}
    vis_all = vis_self
    others_native = False   # could any other tx move native ETH of S in a way logs do not show?
    for oh in others:
        orc = rpc.result("eth_getTransactionReceipt", [oh])
        otx = rpc.result("eth_getTransactionByHash", [oh])
        v = visible_native(orc, otx, S)
        vis_all += v
        # only failed txs and plain value transfers are known to have no hidden (internal) ETH movement
        if not (orc["status"] == "0x0" or otx["input"] in ("0x", "")):
            others_native = True
    if vis_all == diff:
        return {"native": vis_self + gas_back, "method": "block-reconciled", "visible": vis_self + gas_back,
                "invisible": 0, "others": len(others)}
    if not others_native:
        # the other txs cannot hide ETH movements, so the unexplained remainder belongs to this tx
        return {"native": vis_self + gas_back + diff - vis_all, "method": "block-attributed",
                "visible": vis_self + gas_back, "invisible": diff - vis_all, "others": len(others)}
    return {"native": vis_self + gas_back, "method": "unreconciled", "visible": vis_self + gas_back,
            "invisible": diff - vis_all, "others": len(others)}
