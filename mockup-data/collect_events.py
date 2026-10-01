"""목업용 보충 수집: 예시 거래 상세 + 주소별 이벤트(거래+토큰이동 결합)."""
import json, time, collections
from features import get, fetch_txs

REAL = {  # 정품 토큰만 (가짜 토큰 28% 제외)
 "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": "USDC",
 "0x764a726d9ced0433a8d7643335919deb03a9a935": "POKT",
 "0x4200000000000000000000000000000000000006": "WETH",
 "0xac485391eb2d7d88253a7f1ef18c37f4242d1a24": "LSK",
 "0x940181a94a35a4569e4529a3cdfb74e38fd98631": "AERO",
 "0x50c5725949a6f0c72e6c4a641f24049a917db0cb": "DAI",
 "0xfde4c96c8593536e31f229ea8f37b2ada2699bb2": "USDT",
 "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca": "USDbC",
 "0x2ae3f1ec7f1f5012cfeab0185bfc7aa3cf0dec22": "cbETH",
 "0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf": "cbBTC",
}

def fetch_tt(addr, pages=4):
    out, p = [], None
    for _ in range(pages):
        d = get(f"/addresses/{addr}/token-transfers", p)
        if not d: break
        out += d.get("items", []); p = d.get("next_page_params")
        if not p: break
        time.sleep(0.4)
    return out

def events(addr, txs, tts):
    a = addr.lower()
    by_tx = collections.defaultdict(list)
    for x in tts:
        tok = (x.get("token") or {})
        ta = (tok.get("address_hash") or tok.get("address") or "").lower()
        sym = REAL.get(ta)
        if not sym: continue
        tot = x.get("total") or {}
        try: amt = int(tot.get("value") or 0) / 10 ** int(tot.get("decimals") or 18)
        except Exception: continue
        f = x["from"]["hash"].lower(); t = x["to"]["hash"].lower()
        if a not in (f, t): continue
        by_tx[x.get("transaction_hash") or x.get("tx_hash")].append(("+" if t == a else "-", sym, round(amt, 6)))
    ev = []
    for t in txs:
        f = (t.get("from") or {}); to = (t.get("to") or {})
        out = f.get("hash", "").lower() == a
        peer = to if out else f
        ev.append({
            "t": t["timestamp"][:19],
            "dir": "out" if out else "in",
            "m": t.get("method") or ("transfer" if int(t.get("value") or 0) > 0 else "call"),
            "eth": round(int(t.get("value") or 0) / 1e18, 6),
            "peer": (peer.get("hash") or ""),
            "peer_name": peer.get("name"),
            "peer_contract": peer.get("is_contract"),
            "ok": t.get("status") == "ok",
            "tok": by_tx.get(t["hash"], []),
            "h": t["hash"],
        })
    ev.sort(key=lambda e: e["t"])
    return ev

if __name__ == "__main__":
    out = {}
    # 1) 예시 주소: 저장된 전체 이력 사용
    full = json.load(open("../case_study_0xbCF1/txs.json")); full = full if isinstance(full, list) else full.get("items", [])
    ftt = json.load(open("../case_study_0xbCF1/token_transfers.json")); ftt = ftt if isinstance(ftt, list) else ftt.get("items", [])
    out["0xbcf1d8f8e1b11a85c99d780fc2ed2a42eda7a047"] = events("0xbCF1D8f8e1B11a85C99d780Fc2ED2A42eDa7a047", full, ftt)
    # 2) 나머지 셋: 새로 수집
    for a in ["0xf22cdb20645601f2a88e8cf33cd7aafdfa00f440",
              "0x5ad23b36897e13753d40a7d790d096ea40582c36",
              "0x27F85a583C8088E96dF72111FD23DCC154e00598"]:
        out[a.lower()] = events(a, fetch_txs(a, pages=4), fetch_tt(a, pages=4))
        print(" events", a[:12], len(out[a.lower()]))
    json.dump(out, open("events.json", "w"), ensure_ascii=False, separators=(",", ":"))

    # 3) 예시 거래 상세
    H = "0x1da88166bb5c9cba53ff9a94928138a9300570352890190e130f61773110a720"
    tx = get(f"/transactions/{H}") or {}
    tt = (get(f"/transactions/{H}/token-transfers") or {}).get("items", [])
    legs = []
    for x in tt:
        tok = x.get("token") or {}; tot = x.get("total") or {}
        legs.append({"sym": tok.get("symbol"),
                     "amt": int(tot.get("value") or 0) / 10 ** int(tot.get("decimals") or 18),
                     "from": x["from"]["hash"], "from_name": x["from"].get("name"),
                     "to": x["to"]["hash"], "to_name": x["to"].get("name"),
                     "log_index": x.get("log_index")})
    sd = next((p["value"] for p in (tx.get("decoded_input") or {}).get("parameters", []) if p.get("name") == "swapData"), None)
    json.dump({"hash": H, "block": tx.get("block_number"), "timestamp": tx.get("timestamp"),
               "from": (tx.get("from") or {}).get("hash"), "to": (tx.get("to") or {}).get("hash"),
               "to_name": (tx.get("to") or {}).get("name"), "method": tx.get("method"),
               "value_eth": int(tx.get("value") or 0) / 1e18, "gas_used": tx.get("gas_used"),
               "fee_eth": int((tx.get("fee") or {}).get("value") or 0) / 1e18,
               "swapData": sd, "legs": legs},
              open("example_tx.json", "w"), ensure_ascii=False, indent=1)
    print(" example_tx legs", len(legs))
