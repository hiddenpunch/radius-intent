"""Cached JSON-RPC client. Every raw response is stored in cache/<sha256(method+params)>.json
so that a rerun with OFFLINE=True is fully offline and deterministic."""
import hashlib
import json
import os
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "cache")
ENV = "/Volumes/CRUCIAL/cts/research/.env"

OFFLINE = False
STATS = Counter()        # network requests by method (this run)
CACHE_HITS = Counter()   # cache hits by method (this run)
_url = None
_session = None


def _load_url():
    global _url
    if _url is None:
        key = None
        with open(ENV) as f:
            for line in f:
                line = line.strip()
                if line.startswith("ALCHEMY_API_KEY"):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
        if not key:
            raise RuntimeError("ALCHEMY_API_KEY missing in .env")
        _url = "https://base-mainnet.g.alchemy.com/v2/" + key
    return _url


def _key(method, params):
    s = method + json.dumps(params, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode()).hexdigest()


def call(method, params):
    """Returns the raw JSON-RPC response dict ({'result':..} or {'error':..})."""
    global _session
    path = os.path.join(CACHE, _key(method, params) + ".json")
    if os.path.exists(path):
        CACHE_HITS[method] += 1
        with open(path) as f:
            return json.load(f)["response"]
    if OFFLINE:
        raise RuntimeError(f"offline cache miss: {method} {params}")
    import requests
    if _session is None:
        _session = requests.Session()
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    for attempt in range(8):
        try:
            r = _session.post(_load_url(), json=body, timeout=60)
        except Exception as e:  # network error; never echo the URL (contains key)
            time.sleep(1 + attempt)
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(1 + attempt * 2)
            continue
        resp = r.json()
        err = resp.get("error")
        if err and (err.get("code") in (429, -32005) or "rate" in str(err.get("message", "")).lower()):
            time.sleep(1 + attempt * 2)
            continue
        resp.pop("id", None)
        resp.pop("jsonrpc", None)
        STATS[method] += 1
        os.makedirs(CACHE, exist_ok=True)
        with open(path, "w") as f:
            json.dump({"method": method, "params": params, "response": resp}, f)
        return resp
    raise RuntimeError(f"rpc failed after retries: {method}")


def result(method, params):
    resp = call(method, params)
    if "error" in resp:
        return None
    return resp.get("result")
