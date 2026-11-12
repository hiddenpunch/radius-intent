"""Independent labeller for the blind Base arbitrage answer set.

usage: python3 label.py [--offline] [--debug]
  --offline : use only cache/ (no network). A full online run must have happened once.
Outputs labels.csv next to this file.
"""
import csv
import os
import sys
from collections import defaultdict

import rpc
from analyze import analyze, native_for, norm, ZERO
from decode import SWAP_KINDS
from decode import WETH, V4_PM, V4_POSM, BAL_VAULT, ENTRYPOINTS, symbol
from price import wei_per_unit
from manual import MANUAL

HERE = os.path.dirname(os.path.abspath(__file__))
DUST_FRAC = 0.01        # leftover other tokens worth < 1% of the gain are treated as rounding dust
MAX_DEPTH = 8


def find_cycle(edges, X):
    """Closed swap path X -> ... -> X over >= 2 distinct venues; returns list of edge indices or None."""
    E = [e for e in edges if e[1] != "?"]

    def dfs(tok, used, venues, path):
        if len(path) >= MAX_DEPTH:
            return None
        for i, e in enumerate(E):
            if i in used or e[1] != tok:
                continue
            vs = venues | {e[0]}
            if e[2] == X and len(vs) >= 2:
                return path + [i]
            r = dfs(e[2], used | {i}, vs, path + [i])
            if r:
                return r
        return None

    p = dfs(X, frozenset(), frozenset(), [])
    return [E[i] for i in p] if p else None


def s_net(f, members):
    net = defaultdict(int)
    for a in sorted(members):
        for t, v in f["bal"].get(a, {}).items():
            net[t] += v
    return net


def lp_removal_by_S(f, S):
    """LP removals whose proceeds go to the sending side (zero-amount pokes are ignored)."""
    out = []
    for e in f["events"]:
        k = e["kind"]
        if k == "CollectV3" and (e.get("recipient") in S or e.get("owner") in S) and (e["amt0"] or e["amt1"]):
            out.append(("V3 Burn+Collect", e["addr"]))
        elif k in ("BurnV2", "BurnAero") and e.get("to") in S:
            out.append(("V2 Burn", e["addr"]))
        elif k == "ModifyLiquidityV4" and e["liq_delta"] < 0 and (e.get("sender") in S or e.get("sender") == V4_POSM):
            out.append(("V4 ModifyLiquidity(-)", e["pool_id"][:18]))
    return out


def value_wei(t, amt, f):
    """ETH value of amt of token t: on-chain price at block-1, else one hop through this tx's own swap rate."""
    px, _ = wei_per_unit(t, f["block"])
    if px is not None:
        return amt * px
    for v, ti, to, ai, ao, _ in f["edges"]:
        if ti == t and ai and to != t:
            p2, _ = wei_per_unit(to, f["block"])
            if p2 is not None:
                return amt * ao / ai * p2
        if to == t and ao and ti != t:
            p2, _ = wei_per_unit(ti, f["block"])
            if p2 is not None:
                return amt * ai / ao * p2
    return None


def fmt_tokens(d):
    return ";".join(f"{symbol(t)}:{v}" for t, v in sorted(d.items(), key=lambda x: x[0]))


def label_one(i, h, debug=False):
    f = analyze(h)
    S = set(f["S"])
    notes, flags = [], []
    row = {"id": f"B{i:03d}", "tx_hash": h, "liquidation": 1 if f["liq_events"] else 0,
           "flash_loan": 1 if f["flash_events"] else 0, "start_token": "", "net_gain_raw": "",
           "gas_wei": f["gas"], "net_after_gas_wei_or_eth": "", "markets": "", "note": "",
           "labeler": "independent-agent"}

    def done(label, why):
        if lp_out and label != "arbitrage":
            notes.insert(0, f"(규칙상 {label}: {why})")
            label, why = "lp_redemption", "보낸 쪽이 유동성을 회수해 토큰을 돌려받음(" + ",".join(sorted({k for k, _ in lp_out})) + "); 스왑만으로는 차익 조건 불충족"
        elif lp_out:
            flags.append("review_lp_arb")
        row["label"] = label
        notes.insert(0, why)
        row["note"] = " | ".join(notes)
        row["_flags"] = flags
        row["_facts"] = f
        return row

    lp_out = []
    if f["status"] != 1:
        return done("not_arbitrage", "실패 거래(status 0)")
    if f["liq_events"]:
        return done("liquidation", "청산 이벤트: " + ",".join(f["liq_events"]))

    nat = native_for(f, S)
    f["native"] = nat
    net = s_net(f, S)
    net[WETH] += nat["native"]
    native_relevant = (any(e["kind"] in ("Withdrawal", "Deposit") and e["who"] in S for e in f["events"])
                       or f["v4_native_pool"] or (f["value"] > 0 and f["to"] not in S))
    if nat["method"] == "unreconciled" and native_relevant:
        flags.append("native_unreconciled")
        notes.append(f"네이티브 ETH 블록 대조 불일치(잔차 {nat['invisible']} wei; 같은 블록 다른 거래 {nat['others']}건)")
    elif nat["method"] in ("balance", "block-attributed") and nat["invisible"] != 0:
        notes.append(f"로그로 안 보이는 네이티브 이동 {nat['invisible']} wei 를 잔액차로 반영({nat['method']})")
    native_left_S = nat["method"] in ("balance", "block-attributed") and nat["invisible"] < 0 and any(
        e["kind"] == "Withdrawal" and e["who"] in S for e in f["events"])
    net = {t: v for t, v in net.items() if v != 0}

    edges = f["edges"]
    if any(e[1] == "?" for e in edges):
        flags.append("undecoded_swap")
    tokens = list(dict.fromkeys(e[1] for e in edges if e[1] != "?"))   # first-appearance order
    first_out = next((tok for _, tok, src, dst, amt, k in f["flows"] if src in S and dst not in S), None)
    if first_out in tokens:   # the token the sending side pays out first is the natural start token
        tokens.remove(first_out)
        tokens.insert(0, first_out)
    cycles = {X: find_cycle(edges, X) for X in tokens}
    cycles = {X: c for X, c in cycles.items() if c}
    lp_out = lp_removal_by_S(f, S)
    if lp_out:
        flags.append("lp_removal_by_S")
        notes.append("S의 유동성 회수: " + ",".join(sorted({k for k, _ in lp_out})))
    if f["to"] in ENTRYPOINTS:
        notes.append("ERC-4337 번들(보낸 쪽에 UserOp sender 포함)")
    if f["cow_owners"]:
        notes.append(f"CoW 배치 정산(주문자 {len(f['cow_owners'])}명은 풀로 보지 않음)")

    # profit recipient: S forwarded everything; the single largest sink that received only one token,
    # all of it directly from S, is treated as the operator's profit wallet.
    recipient = None
    if cycles:
        cand = []
        for a, pos in f["sinks"]:
            if len(pos) != 1 or a in f["cow_owners"] or a in f["lp_pools"]:
                continue
            if any(v < 0 for v in f["bal"][a].values()):
                continue
            t = next(iter(pos))
            if net.get(t, 0) > 0:
                continue   # S itself kept a surplus in this token; other receivers are third parties
            srcs = {src for _, tok, src, dst, amt, k in f["flows"] if dst == a}
            sends = any(src == a for _, tok, src, dst, amt, k in f["flows"])
            # paid by S, taken from the V4 PoolManager / minted as a V4 claim, or the capital holder that
            # itself funds the first pool; pool-fee and transfer-tax receivers (paid by a pool) are excluded
            if t in cycles and (srcs <= S | {V4_PM, ZERO} or sends):
                cand.append((pos[t], a, t))
        cand = [c for c in cand if c[2] == first_out] or cand
        if cand and native_left_S:
            cand = []
        if cand:
            cand.sort(reverse=True)
            recipient = cand[0][1]
            S.add(recipient)
            net = {t: v for t, v in s_net(f, S).items() if v != 0}
            if nat["native"]:
                net[WETH] = net.get(WETH, 0) + nat["native"]
            flags.append("profit_recipient")
            notes.append(f"순환 잉여 전액이 {recipient} 로 송금됨 → 이익 수령 주소로 보아 보낸 쪽에 포함"
                         + (f"(다른 수령자 {len(cand) - 1}곳은 제3자 지급으로 처리)" if len(cand) > 1 else ""))

    if not cycles:
        return done("not_arbitrage", "같은 토큰으로 돌아오는 2개 이상 풀의 스왑 순환 없음")

    pos = {t: v for t, v in net.items() if v > 0}
    neg = {t: v for t, v in net.items() if v < 0}
    row["markets"] = ""
    if not pos and native_left_S:
        X = next(iter(cycles))
        row["start_token"] = symbol(X)
        row["markets"] = ";".join(e[0] for e in cycles[X])
        flags.append("native_profit_out")
        return done("unclear", f"순환 잉여를 WETH→ETH 로 바꿔 보낸 쪽 밖으로 {-nat['invisible']} wei 송금(수령 주소는 trace 없이 확인 불가)")
    if not pos:
        X = next(iter(cycles))
        if neg:
            X = next(iter(neg)) if next(iter(neg)) in cycles else X
        row["start_token"] = symbol(X)
        row["markets"] = ";".join(e[0] for e in cycles[X])
        row["net_gain_raw"] = net.get(X, 0)
        return done("not_arbitrage", "순환은 있으나 보낸 쪽 순증가 없음 (" + (fmt_tokens(net) or "전부 0") + ")")

    # pick profit token
    P = max(pos, key=lambda t: pos[t] * (wei_per_unit(t, f["block"])[0] or 0))
    others = {t: v for t, v in net.items() if t != P}
    px, psrc = wei_per_unit(P, f["block"])
    if px is None:
        flags.append("no_price")
    gain_wei = pos[P] * px if px else None
    if others:
        bad = {}
        for t, v in others.items():
            val = value_wei(t, abs(v), f)
            if val is None or gain_wei is None or val >= DUST_FRAC * gain_wei:
                bad[t] = v
        if bad:
            row["start_token"] = symbol(P)
            row["net_gain_raw"] = pos[P]
            X = P if P in cycles else next(iter(cycles))
            row["markets"] = ";".join(e[0] for e in cycles[X])
            return done("not_arbitrage", "보낸 쪽에 다른 토큰 잔류/손실: " + fmt_tokens(net))
        notes.append("먼지 잔량 무시: " + fmt_tokens(others))
    if P in cycles:
        X = P
    else:
        # cycle surplus converted to P inside the tx
        conv = [e for e in edges if e[2] == P and e[1] in cycles]
        if not conv:
            flags.append("profit_token_not_in_cycle")
            row["start_token"] = symbol(P)
            row["net_gain_raw"] = pos[P]
            return done("unclear", f"이익 토큰 {symbol(P)} 이 순환에 없고 환전 경로도 못 찾음")
        X = conv[0][1]
        flags.append("surplus_converted")
        notes.append(f"{symbol(X)} 순환 잉여를 같은 거래 안에서 {symbol(P)} 로 환전")
    cyc = cycles[X]
    row["start_token"] = symbol(X) if X == P else f"{symbol(X)}->{symbol(P)}"
    row["markets"] = ";".join(e[0] for e in cyc)
    row["net_gain_raw"] = pos[P]
    if gain_wei is None:
        return done("unclear", f"{symbol(P)} 가격을 온체인에서 못 구함")
    if P != WETH:
        notes.append(f"환산 {symbol(P)}→ETH: {psrc}")
    after = int(gain_wei) - f["gas"]
    row["net_after_gas_wei_or_eth"] = after
    if after > 0:
        return done("arbitrage", f"{len({e[0] for e in cyc})}개 풀 순환, 순증가 {pos[P]} {symbol(P)} (≈{int(gain_wei)} wei) > 가스 {f['gas']}")
    return done("not_arbitrage", f"순증가 ≈{int(gain_wei)} wei ≤ 가스 {f['gas']} wei")


def main():
    rpc.OFFLINE = "--offline" in sys.argv
    debug = "--debug" in sys.argv
    hashes = [l.strip() for l in open(os.path.join(HERE, "..", "blind_list.txt")) if l.strip()]
    rows = []
    for i, h in enumerate(hashes, 1):
        r = label_one(i, h, debug)
        r["auto_label"] = r["label"]
        if r["id"] in MANUAL:
            lab, why = MANUAL[r["id"]]
            if lab != r["label"] or why:
                r["note"] = f"[수동판정] {why} || 자동: {r['label']}: {r['note']}"
            r["label"] = lab
            r["_manual"] = True
        rows.append(r)
        if debug:
            print(r["id"], r["label"], r["_flags"], r["note"][:200])
    cols = ["id", "tx_hash", "label", "liquidation", "flash_loan", "start_token", "net_gain_raw", "gas_wei",
            "net_after_gas_wei_or_eth", "markets", "note", "labeler"]
    with open(os.path.join(HERE, "labels.csv"), "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    cnt = defaultdict(int)
    for r in rows:
        cnt[r["label"]] += 1
    print("labels:", dict(cnt), "manual:", sum(1 for r in rows if r.get("_manual")))
    print("network requests this run:", dict(rpc.STATS))
    print("cache hits this run:", dict(rpc.CACHE_HITS))
    return rows


if __name__ == "__main__":
    main()
