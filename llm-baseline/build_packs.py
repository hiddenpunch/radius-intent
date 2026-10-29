"""주소별 근거 묶음(evidence pack)을 만든다.

LLM 기준선 실험용. 원자료에서 계산한 숫자와 거래만 넣고,
우리 판정·추측 라벨(예시 지갑, 중계 지갑, 위장 주소 등)은 넣지 않는다.
"""
import json, math, statistics, collections, pathlib, subprocess, tempfile
from datetime import datetime, timezone, timedelta

ROOT = pathlib.Path(__file__).resolve().parent
MOCK = ROOT.parent / "mockup-data"
PKG = ROOT.parent / "radius-data" / "pkg" / "data"
OUT = ROOT / "packs"
OUT.mkdir(exist_ok=True)

# 공개 라벨만 쓴다 (탐색기 컨트랙트 이름, 공개 태그). 우리 추론으로 붙인 이름은 쓰지 않는다.
PUBLIC_NAMES = {
    "0x3304e22ddaa22bcdc5fca2269b418046ae7b566a": "Binance hot wallet (public tag)",
    "0x6c49e1ecfbe1ab0184ddf5f2200b58827293940f": "Wormhole bridge contract",
}
KST = timezone(timedelta(hours=9))


def ts(t):
    return datetime.fromisoformat(t.replace("Z", "").split(".")[0]).replace(tzinfo=timezone.utc)


def rows_from_poc(addr):
    ev = json.load(open(MOCK / "events.json"))[addr.lower()]
    return [dict(t=e["t"], out=e["dir"] == "out", m=e["m"] or "", wei=str(e["wei"]), peer=e["peer"],
                 pn=e.get("peer_name") or "", pc=bool(e.get("peer_contract")), tok=e["tok"], ok=e["ok"], h=e["h"])
            for e in ev]


def rows_from_sample(sample, addr):
    """Blockscout 이력(거래 + 토큰 이동)을 같은 행 형식으로 바꾼다."""
    a = addr.lower()
    H = {}
    for h in sample["history"]:
        if h["address"].lower() == a:
            H[h["kind"]] = h["items"]
    rows, by_hash = [], {}
    for t in H.get("transactions", []):
        f, to = (t.get("from") or {}), (t.get("to") or {})
        out = (f.get("hash") or "").lower() == a
        peer = to if out else f
        r = dict(t=t["timestamp"].replace("Z", "").split(".")[0], out=out, m=t.get("method") or "",
                 wei=str(t.get("value") or "0"), peer=peer.get("hash") or "", pn=peer.get("name") or "",
                 pc=bool(peer.get("is_contract")), tok=[], ok=t.get("status") == "ok", h=t["hash"])
        rows.append(r); by_hash[t["hash"].lower()] = r
    for x in H.get("token-transfers", []):
        f, to = x["from"], x["to"]
        if (f.get("hash") or "").lower() != a and (to.get("hash") or "").lower() != a:
            continue
        sign = "-" if (f.get("hash") or "").lower() == a else "+"
        tk = x.get("token") or {}
        dec = int((x.get("total") or {}).get("decimals") or tk.get("decimals") or 18)
        val = int((x.get("total") or {}).get("value") or 0) / 10 ** dec
        leg = [sign, tk.get("symbol") or "?", val]
        r = by_hash.get(x["transaction_hash"].lower())
        if r is None:
            peer = f if sign == "+" else to
            r = dict(t=x["timestamp"].replace("Z", "").split(".")[0], out=False, m=x.get("method") or "",
                     wei="0", peer=peer.get("hash") or "", pn=peer.get("name") or "", pc=bool(peer.get("is_contract")),
                     tok=[], ok=True, h=x["transaction_hash"])
            rows.append(r); by_hash[x["transaction_hash"].lower()] = r
        r["tok"].append(leg)
    rows.sort(key=lambda r: r["t"])
    return rows


def peer_label(r):
    p = r["peer"].lower()
    if p in PUBLIC_NAMES:
        return PUBLIC_NAMES[p]
    if r["pn"]:
        return f"{r['pn']} (contract)" if r["pc"] else r["pn"]
    return f"{'contract' if r['pc'] else 'EOA'} {r['peer'][:6]}…{r['peer'][-4:]}"


def action(r):
    e = int(r["wei"]) / 1e18
    legs = ", ".join(f"{s}{v:,.6g} {sym}" for s, sym, v in r["tok"])
    parts = []
    if e:
        parts.append(f"{'-' if r['out'] else '+'}{e:.6g} ETH")
    if legs:
        parts.append(legs)
    return "; ".join(parts) or "no value"


def features(rows):
    out = [r for r in rows if r["out"]]
    sec = sorted(ts(r["t"]).timestamp() for r in out)
    gaps = [b - a for a, b in zip(sec, sec[1:])]
    hrs = collections.Counter(ts(r["t"]).astimezone(KST).hour for r in out)
    n = len(out)
    even = (-sum(c / n * math.log(c / n) for c in hrs.values()) / math.log(24)) if n else 0
    peers_out = collections.Counter(r["peer"].lower() for r in out)
    peers_in = collections.Counter(r["peer"].lower() for r in rows if not r["out"])
    methods = collections.Counter(r["m"] or "(none)" for r in out)
    val = [int(r["wei"]) for r in out if int(r["wei"]) > 0]
    same_amt = collections.Counter(val).most_common(1)
    first, last = ts(rows[0]["t"]), ts(rows[-1]["t"])
    return {
        "records": len(rows), "outgoing": n, "incoming": len(rows) - n,
        "span_days": round((last - first).total_seconds() / 86400, 1),
        "first_seen_utc": rows[0]["t"], "last_seen_utc": rows[-1]["t"],
        "outgoing_gap_seconds": {"median": statistics.median(gaps) if gaps else None,
                                 "p10": sorted(gaps)[len(gaps) // 10] if gaps else None,
                                 "p90": sorted(gaps)[len(gaps) * 9 // 10] if gaps else None},
        "outgoing_by_hour_kst": [hrs.get(h, 0) for h in range(24)],
        "hour_evenness_0to1": round(even, 2),
        "distinct_counterparties_out": len(peers_out), "distinct_counterparties_in": len(peers_in),
        "top_methods_out": methods.most_common(8),
        "most_common_eth_amount_out": ({"wei": str(same_amt[0][0]), "eth": same_amt[0][0] / 1e18, "count": same_amt[0][1],
                                        "share_of_valued_out": round(same_amt[0][1] / len(val), 2)} if same_amt else None),
        "failed_txs": sum(1 for r in rows if not r["ok"]),
    }


def counterparties(rows, k=15):
    agg = {}
    for r in rows:
        p = r["peer"].lower()
        a = agg.setdefault(p, {"address": r["peer"], "label": peer_label(r), "is_contract": r["pc"], "out": 0, "in": 0})
        a["out" if r["out"] else "in"] += 1
    return sorted(agg.values(), key=lambda a: -(a["out"] + a["in"]))[:k]


def sample_txs(rows, k=60):
    """대표 거래: 시간 순으로 고르게 + 가장 큰 금액 몇 개."""
    if len(rows) <= k:
        pick = rows
    else:
        step = len(rows) / k
        pick = [rows[int(i * step)] for i in range(k)]
    return [{"time_utc": r["t"], "direction": "out" if r["out"] else "in", "method": r["m"] or "(none)",
             "counterparty": peer_label(r), "counterparty_address": r["peer"], "assets": action(r),
             "status": "ok" if r["ok"] else "failed", "tx_hash": r["h"]} for r in pick]


def rule_results(rows, name, detail=False):
    with tempfile.NamedTemporaryFile(mode="w", prefix="radius_rows_", suffix=".json", delete=False) as stream:
        p = pathlib.Path(stream.name)
        json.dump(rows, stream)
    try:
        out = subprocess.run(["node", str(ROOT / "run_rules.js"), str(p)] + (["--detail"] if detail else []),
                             capture_output=True, text=True, check=True)
    finally:
        p.unlink(missing_ok=True)
    return json.loads(out.stdout)


def snapshot_flags(sample, addr):
    for pr in sample.get("profiles", []):
        if pr["address"].lower() == addr.lower():
            s = pr["snapshot"]
            return {"is_contract": s.get("is_contract"), "proxy_type": s.get("proxy_type"),
                    "public_tags": s.get("public_tags"), "is_scam_flag": s.get("is_scam")}
    return None


TARGETS = [
    # id, 주소, 원천, 우리가 이미 아는 사실(채점용 · LLM에 주지 않음)
    ("A1", "0xbCF1D8f8e1B11a85C99d780Fc2ED2A42eDa7a047", "poc", "체인 간 아비트라지 봇 (Radius 예시 · 브리지 반출 확인)"),
    ("A2", "0xf22cdb20645601f2a88e8cf33cd7aafdfa00f440", "poc", "사람 행동에 가까움 (새벽 0건 · 상대 76곳)"),
    ("A3", "0x5ad23b36897e13753d40a7d790d096ea40582c36", "poc", "왕복 스왑 봇 (CHEESE 매수/매도 번갈아)"),
    ("A4", "0x27f82210689e5edbdb66344daba90dbe82366598", "poc", "거래소 입출금 중계 (A1 수익을 바이낸스로)"),
    ("A5", "0x27F85a583C8088E96dF72111FD23DCC154e00598", "poc", "주소 위장 공격 (A4 흉내 · 먼지 금액 반복)"),
    ("B1", "0xbcf1d8f8e1b11a85c99d780fc2ed2a42eda7a047", "arb", "A1과 같은 주소의 다른 기간(9/23~9/30) · 매도 후 재매수 + 이더리움 브리지"),
    ("C1", "0x14c348ac49ca085d36cf8258bd7d9aeb7b4c9041", "inv", "도난 제보 주소 (미검증) · EIP-7702 위임 · 자금이 C2로 이동"),
    ("C2", "0xf111122404b8c2fc01dff89c65d3104fbb608008", "inv", "도난 제보 주소 (미검증) · C1에서 자금을 받아 크로스체인 반출"),
]

if __name__ == "__main__":
    samples = {"arb": json.load(open(PKG / "base-arbitrage/sample.json")),
               "inv": json.load(open(PKG / "base-investigation/sample.json"))}
    truth = {}
    for pid, addr, src, known in TARGETS:
        rows = rows_from_poc(addr) if src == "poc" else rows_from_sample(samples[src], addr)
        pack = {
            "address": addr,
            "chain": "Base (8453)",
            "data_window": {"poc": "recent public explorer history (up to full history for one address, otherwise ~200 latest)",
                            "arb": "2026-09-23 ~ 2026-09-30 UTC only",
                            "inv": "latest ~50 transactions and ~50 token transfers only (truncated history)"}[src],
            "account_flags": snapshot_flags(samples[src], addr) if src != "poc" else None,
            "features": features(rows),
            "top_counterparties": counterparties(rows),
            "transactions_sample": sample_txs(rows),
        }
        json.dump(pack, open(OUT / f"{pid}.json", "w"), ensure_ascii=False, indent=1)
        truth[pid] = {"address": addr, "source": src, "known": known, "rules": rule_results(rows, pid)}
        print(pid, src, len(rows), "rows ->", truth[pid]["rules"]["verdict"])
    json.dump(truth, open(ROOT / "reference.json", "w"), ensure_ascii=False, indent=1)
