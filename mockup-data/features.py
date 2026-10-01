"""주소 하나 -> 특징값. 목업·발표용 실측 스크립트 (Blockscout Base API v2)."""
import json, urllib.request, urllib.parse, urllib.error, time, statistics, math, collections
from datetime import datetime

BASE = "https://base.blockscout.com/api/v2"

def get(path, params=None):
    u = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
    for i in range(6):
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "curl/8"})
            return json.load(urllib.request.urlopen(req, timeout=30))
        except urllib.error.HTTPError as e:
            if e.code == 429: time.sleep(2 * (i + 1)); continue
            return None
        except Exception:
            time.sleep(1.5)
    return None

def fetch_txs(addr, pages=4):
    out, p = [], None
    for _ in range(pages):
        d = get(f"/addresses/{addr}/transactions", p)
        if not d: break
        out += d.get("items", [])
        p = d.get("next_page_params")
        if not p: break
        time.sleep(0.4)
    return out

def features(addr, txs):
    a = addr.lower()
    sent = [t for t in txs if (t.get("from") or {}).get("hash", "").lower() == a]
    if len(sent) < 3: return None
    ts = sorted(datetime.fromisoformat(t["timestamp"].replace("Z", "+00:00")) for t in sent)
    gaps = [(ts[i+1] - ts[i]).total_seconds() for i in range(len(ts) - 1)]
    hrs = collections.Counter(t.hour for t in ts)
    tot = sum(hrs.values())
    ent = -sum((c/tot) * math.log(c/tot) for c in hrs.values())
    peers = collections.Counter((t.get("to") or {}).get("hash", "") for t in sent if t.get("to"))
    ctr_peers = sum(1 for t in sent if (t.get("to") or {}).get("is_contract"))
    meth = collections.Counter((t.get("method") or "transfer") for t in sent)
    nonces = [t.get("nonce") for t in sent if t.get("nonce") is not None]
    return {
        "addr": addr,
        "sent": len(sent),
        "nonce": max(nonces) if nonces else None,
        "span_days": round((ts[-1] - ts[0]).total_seconds() / 86400, 1),
        "gap_median_s": int(statistics.median(gaps)) if gaps else None,
        "hour_evenness": round(ent / math.log(24), 2),
        "peers": len(peers),
        "contract_call_share": round(ctr_peers / len(sent), 2),
        "methods": len(meth),
        "top3_method_share": round(sum(n for _, n in meth.most_common(3)) / len(sent), 2),
        "top_methods": meth.most_common(3),
    }
