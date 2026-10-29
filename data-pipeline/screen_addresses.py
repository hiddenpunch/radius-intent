"""주소 목록을 한 번에 훑어 '판정 나옴 / 판정 없음'으로 나눈다.

담당자가 준 무작위 활동 EOA 300개를 PoC 규칙과 단순 자동화 지표로 선별하고,
담당자 검토용 대표 사례를 뽑는다. 정답 라벨은 만들지 않는다.

데이터: Alchemy Base API (alchemy_getAssetTransfers, external·erc20, 주소당 송신·수신 최근 1,000건씩)
  - Blockscout 공개 API는 자동 요청을 막고(403), 공개 RPC 는 주소별 이력을 주지 않아 Alchemy 를 쓴다.
  - Base 에서는 내부 거래(internal) 범주를 주지 않으므로, 컨트랙트가 돌려준 ETH 는 보이지 않는다.
  - 호출 함수 이름도 없어서, 같은 거래에서 토큰이 오가면 swap 으로 본다 (근사).
  - 토큰만 나간 내 거래는 잔고 비교로 돌려받은 ETH 를 구해 토큰→ETH 매도를 보충한다 (최근 --eth-back-limit 건).
  - 송신·수신 목록은 기간이 다르게 끝나므로 짧은 쪽을 이어 받고, 그래도 남는 앞부분은 공통 구간 밖으로 뺀다.

사용:
  python3 data-pipeline/screen_addresses.py [주소파일] [--out 폴더] [--limit N] [--eth-back-limit N]
  키는 레포 루트 .env 의 ALCHEMY_API_KEY 에서 읽는다 (출력하지 않음).
결과(레포에 넣지 않음): <out>/raw/<주소>.json, <out>/results.json, <out>/summary.md
"""
import argparse, collections, hashlib, json, math, pathlib, re, statistics, sys, time, urllib.error, urllib.request
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "llm-baseline"))
import build_packs as bp  # noqa: E402  (규칙 엔진 실행·특징 계산 재사용)

DEFAULT_IN = ROOT / "radius-data" / "random300" / "addresses.txt"
DEFAULT_OUT = ROOT / "radius-data" / "random300"
PUBLIC_SUMMARY = ROOT / "data-pipeline" / "reports" / "random300_summary.md"  # 주소를 가린 요약본만 레포에 둔다
PATTERN_VERDICTS = {"아비트라지 후보 (대응 시장 미검증)", "왕복 스왑 봇", "거래소 중계 지갑", "주소 위장 공격"}
VERSION = "address-screen-v5-scoring"
SAFE_VERDICTS = {"왕복 스왑 봇": "매수·매도 교대 패턴", "거래소 중계 지갑": "수신 후 송신 패턴",
                 "주소 위장 공격": "소액 동일 금액 반복 송신", "사람 행동에 가까움": "관측 범위에서 근거 부족"}
UNEVALUABLE = ["cycle (브리지 식별 불가)"]  # Alchemy 에 함수·컨트랙트 이름이 없어 rules.js 의 isBridge 가 참이 될 수 없다
# 매수·매도 기준 자산 (Base 컨트랙트). ETH 는 wei 로 따로 본다
BASE_ASSETS = {"0x4200000000000000000000000000000000000006",  # WETH
               "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",  # USDC
               "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca"}  # USDbC
# rules.js 는 고치지 않고 m 값으로 방향을 알린다. 매수 값은 isBuy 의 /ETHForTokens/ 에 맞는다.
# 매도 값은 isSell 의 /TokensForETH/ 에 맞고, isBuy 의 /swap/ 에 걸리지 않게 "swap" 을 넣지 않는다
BUY_M, SELL_M = "swapExactETHForTokens", "sellTokensForETH"
DIRECTION = {"out": "fromAddress", "in": "toAddress"}


def env_key(name):
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    sys.exit(f".env 에 {name} 가 없습니다")


class Alchemy:
    def __init__(self, key):
        self.url = "https://base-mainnet.g.alchemy.com/v2/" + key
        self.to_block = "latest"
        self.request_lock = threading.Lock()
        self.last_request = 0.0

    def call(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        for i in range(6):
            try:
                with self.request_lock:
                    time.sleep(max(0, 0.4 - (time.monotonic() - self.last_request)))
                    self.last_request = time.monotonic()
                req = urllib.request.Request(self.url, body, {"content-type": "application/json", "user-agent": "curl/8"})
                res = json.load(urllib.request.urlopen(req, timeout=60))
                if "error" in res:
                    if res["error"].get("code") == 429:
                        raise urllib.error.HTTPError(self.url, 429, "rate", None, None)
                    raise RuntimeError(f"{method}: RPC error {res['error'].get('code')}")
                return res["result"]
            except urllib.error.HTTPError as e:
                if e.code == 403:
                    body = e.read().decode(errors="replace")
                    if any(w in body.lower() for w in ("not enabled", "not allowed", "permission")):  # 권한 문제는 재시도해도 안 된다
                        sys.exit(f"Alchemy 권한 오류로 멈춥니다 ({method}, HTTP 403)")
                if e.code in (403, 429, 500, 502, 503) and i < 5:  # 무료 등급은 처리량을 넘으면 403·429 를 돌려준다
                    time.sleep(3 * (i + 1))
                    continue
                raise RuntimeError(f"{method}: HTTP {e.code}") from None
            except (urllib.error.URLError, TimeoutError):
                if i == 5:
                    raise RuntimeError(f"{method}: network unavailable") from None
                time.sleep(3 * (i + 1))

    def transfers(self, addr, direction, page_key=None):
        p = {direction: addr, "category": ["external", "erc20"], "withMetadata": True,
             "excludeZeroValue": False, "maxCount": "0x3e8", "order": "desc"}
        p["toBlock"] = self.to_block
        if page_key:
            p["pageKey"] = page_key
        r = self.call("alchemy_getAssetTransfers", [p])
        return r["transfers"], r.get("pageKey")

    def batch(self, requests):
        """Small read-only JSON-RPC batch; match IDs, never expose endpoint secrets."""
        body = json.dumps([dict(jsonrpc="2.0", id=i, method=m, params=p)
                           for i, (m, p) in enumerate(requests)]).encode()
        for attempt in range(6):
            try:
                with self.request_lock:
                    time.sleep(max(0, 0.4 - (time.monotonic() - self.last_request)))
                    self.last_request = time.monotonic()
                request = urllib.request.Request(self.url, body, {"content-type": "application/json"})
                with urllib.request.urlopen(request, timeout=60) as response:
                    result = json.load(response)
                if not isinstance(result, list):
                    raise ValueError("Invalid batch response")
                by_id = {r.get("id"): r for r in result}
                if any(i not in by_id or "error" in by_id[i] or "result" not in by_id[i]
                       for i in range(len(requests))):
                    raise ValueError("Incomplete batch response")
                return [by_id[i]["result"] for i in range(len(requests))]
            except (urllib.error.URLError, TimeoutError, ValueError):
                if attempt == 5:
                    raise RuntimeError("RPC batch unavailable") from None
                time.sleep(3 * (attempt + 1))


def stamp(t):
    return t["metadata"]["blockTimestamp"].replace("Z", "").split(".")[0]


def oldest(ts):
    return min(stamp(t) for t in ts)


def fetch(al, addr, raw_dir, eth_back_limit=200):
    f = raw_dir / f"{addr}.json"
    d = json.loads(f.read_text()) if f.exists() else {}
    if "pages" not in d:  # 예전 캐시는 다음 페이지 키가 없어 처음부터 다시 받는다
        end = getattr(al, "to_block", "latest")
        d = {"address": addr, "nonce": int(al.call("eth_getTransactionCount", [addr, end]), 16),
             "code": al.call("eth_getCode", [addr, end]), "to_block": end}
        keys, pages = {}, {"out": 1, "in": 1}
        for k in ("out", "in"):
            d[k], keys[k] = al.transfers(addr, DIRECTION[k])
        # 송신은 스왑 한 번에 2줄, 수신은 1줄이라 같은 1,000건이라도 끝나는 시각이 다르다.
        # 더 짧은 기간에서 끝난 쪽이 잘렸으면 그쪽만 다른 쪽의 가장 오래된 시각까지 이어 받는다 (추가 최대 5페이지)
        if d["out"] and d["in"]:
            s = "out" if oldest(d["out"]) > oldest(d["in"]) else "in"
            o = "in" if s == "out" else "out"
            while keys[s] and pages[s] <= 5 and oldest(d[s]) > oldest(d[o]):
                more, keys[s] = al.transfers(addr, DIRECTION[s], keys[s])
                d[s] += more
                pages[s] += 1
        d.update(truncated={k: bool(keys[k]) for k in keys}, pages=pages,
                 fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        f.write_text(json.dumps(d))
    if fill_eth_back(al, d, eth_back_limit, checkpoint=lambda: f.write_text(json.dumps(d))):
        f.write_text(json.dumps(d))
    return d


def is_sell_candidate(r):
    """토큰만 나가고 들어온 토큰·보낸 ETH 가 없는 내 거래. 컨트랙트가 ETH 를 돌려줬다면 토큰→ETH 매도다.
    기준 자산만 나간 거래(USDC→ETH 등)는 매도로 보지 않는다."""
    raw = r.get("tok_raw") or []
    return (r["out"] and raw and all(s == "-" for s, _, _, _ in raw) and r["wei"] == "0"
            and any(c not in BASE_ASSETS for _, c, _, _ in raw))


def fill_eth_back(al, d, limit, checkpoint=lambda: None):
    """매도 후보가 받은 ETH = (블록 잔고 - 직전 블록 잔고) + 가스비. 최근 limit 건만, 새로 구한 것이 있으면 True."""
    block = {t["hash"]: int(t["blockNum"], 16) for t in d["out"] + d["in"]}
    busy = collections.Counter(block.values())
    eb = d.setdefault("eth_back", {})
    evidence = d.setdefault("eth_back_evidence", {})
    new = False
    for r in [r for r in reversed(to_rows(d)) if is_sell_candidate(r)][:limit]:
        h, b = r["h"], block[r["h"]]
        if h in evidence and evidence[h].get("status") != "unavailable":
            continue
        if busy[b] > 1:  # 같은 블록의 다른 이동과 섞여 판단 불가
            eb[h] = None
            evidence[h] = dict(status="ambiguous", block_number=b, reason="other_observed_transaction_in_block")
        else:
            requests = [("eth_getTransactionReceipt", [h]),
                        ("eth_getBalance", [d["address"], hex(b-1)]),
                        ("eth_getBalance", [d["address"], hex(b)])]
            try:
                rc, before, after = (al.batch(requests) if hasattr(al, "batch") else
                                     [al.call(m, params) for m, params in requests])
            except Exception as exc:
                eb[h] = None
                evidence[h] = dict(status="unavailable", block_number=b, reason=type(exc).__name__)
                new = True
                checkpoint()
                continue
            source = dict(block_number=b, receipt=rc, balance_before_raw=before, balance_after_raw=after,
                          fetched_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
            evidence[h] = source
            if not rc or rc.get("l1Fee") is None or rc.get("transactionHash", h).lower() != h.lower():
                eb[h] = None
                source.update(status="ambiguous", reason="receipt_or_l1_fee_missing_or_hash_mismatch")
                new = True
                checkpoint()
                continue
            fee = int(rc["gasUsed"], 16) * int(rc["effectiveGasPrice"], 16) + int(rc["l1Fee"], 16)
            eb[h] = str(int(after,16) - int(before,16) + fee)
            source.update(status="estimated", fee_wei=str(fee), estimated_received_wei=eb[h],
                          limitation="block_delta_not_transaction_trace")
        new = True
        checkpoint()
    return new


def common_start(d):
    """잘린 쪽의 경계 시각. 같은 시각도 불완전할 수 있어 엄격히 이후만 사용한다."""
    s = [oldest(d[k]) for k in ("out", "in") if d["truncated"][k] and d[k]]
    return max(s) if s else None


def raw_value(t):
    rc = t.get("rawContract") or {}
    v = rc.get("value")
    return int(v, 16) if v else 0


def to_rows(d):
    """Alchemy 이력을 규칙 엔진 행 형식으로 바꾼다 (build_packs.rows_from_sample 과 같은 모양)."""
    a = d["address"].lower()
    own = {t["hash"] for t in d["out"] if t["category"] == "external" and t["from"].lower() == a}
    eb = d.get("eth_back") or {}
    by_hash = {}
    for t in d["out"] + d["in"]:
        h = t["hash"]
        r = by_hash.get(h)
        if r is None:  # tok_raw: [부호, 컨트랙트, raw 정수 문자열, 상대 주소]. tok 는 rules.js 형식 그대로
            r = dict(t=stamp(t), out=h in own, m="",
                     wei="0", peer="", pn="", pc=False, tok=[], tok_raw=[], ok=True, h=h)
            by_hash[h] = r
        frm, to = t["from"].lower(), (t["to"] or "").lower()
        if t["category"] == "external":
            if frm == a:
                r["peer"], r["wei"] = t["to"] or "", str(raw_value(t))
            elif to == a and not r["out"]:
                r["peer"], r["wei"] = t["from"], str(raw_value(t))
        else:
            decimal = (t.get("rawContract") or {}).get("decimal")
            dec = int(decimal, 16) if decimal is not None else None
            amt = raw_value(t) / 10 ** dec if dec is not None else float(t.get("value") or 0)
            sym = t.get("asset") or (t.get("rawContract") or {}).get("address", "?")[:10]
            con = ((t.get("rawContract") or {}).get("address") or "").lower()
            if frm == a:
                r["tok"].append(["-", sym, amt])
                r["tok_raw"].append(["-", con, str(raw_value(t)), to])
            if to == a:
                r["tok"].append(["+", sym, amt])
                r["tok_raw"].append(["+", con, str(raw_value(t)), frm])
                if not r["peer"]:
                    r["peer"] = t["from"]
    rows = list(by_hash.values())
    for r in rows:  # 함수 이름이 없어서 내 거래의 토큰 이동으로 방향을 정한다
        if not r["out"]:
            continue
        ins = {c for s, c, _, _ in r["tok_raw"] if s == "+"}
        outs = {c for s, c, _, _ in r["tok_raw"] if s == "-"}
        paid = int(r["wei"]) > 0
        rcpt = {cp for s, _, _, cp in r["tok_raw"] if s == "-"}
        if (paid or outs & BASE_ASSETS) and ins - BASE_ASSETS:
            r["m"] = BUY_M
        elif outs - BASE_ASSETS and ins & BASE_ASSETS:
            r["m"] = SELL_M
        elif ins and (outs or paid):
            r["m"] = "swap"
        elif is_sell_candidate(r) and int(eb.get(r["h"]) or 0) > 0:  # 잔고 비교로 ETH 를 돌려받은 토큰 거래
            r["m"], r["eth_back"] = SELL_M, eb[r["h"]]
        elif len(rcpt) == 1:  # 토큰 송금: 컨트랙트가 아니라 받는 사람이 상대. 여럿이면(일괄 송금) 컨트랙트로 둔다
            r["peer"] = rcpt.pop()
    rows.sort(key=lambda r: r["t"])
    return rows


def extra_flags(rows, d):
    out = [r for r in rows if r["out"]]
    flags = {}
    if out:
        days = max((bp.ts(out[-1]["t"]) - bp.ts(out[0]["t"])).total_seconds() / 86400, 1 / 24)
        per_day = len(out) / days
        top_peer, top_n = collections.Counter(r["peer"].lower() for r in out).most_common(1)[0]
        flags["out_per_day"] = round(per_day, 1)
        flags["top_peer"] = top_peer
        flags["top_peer_share"] = round(top_n / len(out), 2)
        daily = collections.Counter(r["t"][:10] for r in out)
        peak_day, peak_count = max(daily.items(), key=lambda x: (x[1], x[0]))
        flags.update(daily_outgoing=dict(sorted(daily.items())), peak_day=peak_day,
                     peak_daily_outgoing=peak_count, days_at_least_100=sum(n >= 100 for n in daily.values()))
        if peak_count >= 100:
            flags["high_frequency"] = True
        if len(out) >= 20 and top_n / len(out) >= 0.8:
            flags["one_contract_repeat"] = True
    gains = []  # 토큰별 Transfer 순증가. 전체 자산 손익이나 아비트라지 증거로 승격하지 않는다.
    gain_evidence = []
    for r in out:  # 같은 심볼이라도 컨트랙트가 다르면 다른 토큰. raw 정수로 더해 오차를 없앤다
        net = collections.defaultdict(int)
        seen = collections.defaultdict(set)
        for s, con, v, _ in r["tok_raw"]:
            if int(v) <= 0:
                continue
            net[con] += int(v) if s == "+" else -int(v)
            seen[con].add(s)
        cyc = [con for con in net if seen[con] == {"+", "-"} and net[con] > 0]
        if cyc:
            gains.append(r["h"])
            gain_evidence.append(dict(tx_hash=r["h"], token_deltas_raw={c: str(net[c]) for c in cyc},
                                      native_sent_wei=r["wei"], profit_verified=False))
    if gains:
        flags["same_token_gain_txs"] = len(gains)
        flags["same_token_gain_example"] = gains[0]
        flags["same_token_gain_evidence"] = gain_evidence
    if d["code"] and d["code"] != "0x":
        flags["code"] = "eip7702_delegated" if d["code"].startswith("0xef0100") else "contract_code"
    return flags


def reasons(res):
    """(분류, 설명) 목록. 분류는 집계용, 설명은 사람이 읽는 근거."""
    rs = []
    v = res["rules"].get("legacy_verdict", res["rules"]["verdict"])
    if v in PATTERN_VERDICTS:
        label = SAFE_VERDICTS.get(v, "추가 검증이 필요한 패턴")
        rs.append((f"규칙: {label}", f"규칙: {label}"))
    f = res["flags"]
    if f.get("high_frequency"):
        rs.append(("고빈도 송신", f"고빈도 송신 (UTC 하루 최대 {f['peak_daily_outgoing']}건, 100건 이상 {f['days_at_least_100']}일)"))
    if f.get("one_contract_repeat"):
        rs.append(("상대 주소 집중", f"상대 주소 집중 ({int(f['top_peer_share'] * 100)}%, 호출 기능 미확인)"))
    if f.get("same_token_gain_txs"):
        rs.append(("한 거래 안 같은 토큰 순증가", f"한 거래 안 같은 토큰 순증가 {f['same_token_gain_txs']}건 (수익·아비트라지 미검증)"))
    if res["rules"].get("lookalike", {}).get("hit"):
        rs.append(("위장 주소 접촉", f"위장 주소 접촉 {res['rules']['lookalike']['n']}건"))
    if res["rules"].get("allday", {}).get("hit"):
        rs.append(("24시간 고른 활동", f"24시간 고른 활동 (시간대 균등도 {res['rules']['allday']['even']})"))
    return rs


def screen(addr, d):
    every = to_rows(d)
    start = common_start(d)
    rows = [r for r in every if start is None or r["t"] > start]
    if not rows:
        return {"address": addr, "nonce": d["nonce"], "records": 0, "group": "pending_data", "reasons": [],
                "reason_codes": [], "criteria_version": VERSION, "arbitrage_status": "unverified",
                "cut_rows": len(every), "note": "완전한 공통 구간 이력 없음", "common_start": start}
    rules = bp.rule_results(rows, "screen_" + addr[2:], detail=True)
    if len(rows) < len(every):  # 위장 주소 수신은 송신 기간과 상관없으니 전체 행으로 본다
        rules["lookalike"] = bp.rule_results(every, "screen_" + addr[2:], detail=True)["lookalike"]
    feat = bp.features(rows)
    outs = [r for r in rows if r["out"]]
    out_days = (bp.ts(outs[-1]["t"]) - bp.ts(outs[0]["t"])).total_seconds() / 86400 if len(outs) > 1 else 0
    if out_days < 7 and rules["verdict"] == "사람 행동에 가까움":  # 사이트와 같게: 송신 기록이 7일 미만이면 사람 판정을 내리지 않는다
        rules["raw_verdict"], rules["verdict"] = rules["verdict"], f"판정 보류 (송신 기록 {out_days:.1f}일치)"
    rules["legacy_verdict"] = rules["verdict"]
    rules["verdict"] = SAFE_VERDICTS.get(rules["verdict"], rules["verdict"])
    res = {"address": addr, "nonce": d["nonce"], "records": len(rows), "outgoing": feat["outgoing"],
           "span_days": feat["span_days"], "window": [rows[0]["t"], rows[-1]["t"]], "truncated": d["truncated"],
           "pages": d.get("pages"), "common_start": start, "cut_rows": len(every) - len(rows), "unevaluable": UNEVALUABLE,
           "hour_evenness": feat["hour_evenness_0to1"], "gap_median_s": feat["outgoing_gap_seconds"]["median"],
           "distinct_peers_out": feat["distinct_counterparties_out"], "rules": rules, "flags": extra_flags(rows, d)}
    res.update(criteria_version=VERSION, arbitrage_status="unverified", ground_truth_label=None,
               outgoing_by_hour_kst=feat["outgoing_by_hour_kst"], fetched_at=d.get("fetched_at"),
               to_block=d.get("to_block"), limitations=[
                   "토큰 순증가는 다른 자산 지출·네이티브 자금 이동·가스비를 차감한 수익이 아님",
                   "잔고 차이 매도는 블록 단위 추정이며 내부 ETH 이동을 거래별로 검증하지 않음",
                   "교대 패턴은 동일 자산·다른 시장·가격차 수익을 검증하지 않음",
                   "상대 주소 집중은 호출 기능이나 EntryPoint 여부를 검증하지 않음"])
    candidates = [r["h"] for r in rows if is_sell_candidate(r)]
    eb = d.get("eth_back", {})
    res["eth_back_coverage"] = dict(candidates=len(candidates),
        estimated=sum(h in eb and eb[h] is not None for h in candidates),
        ambiguous=sum(h in eb and eb[h] is None for h in candidates),
        unobserved=sum(h not in eb for h in candidates))
    sources = d.get('eth_back_evidence', {})
    res['eth_back_coverage'].update(
        source_recorded=sum(sources.get(h, {}).get('status') == 'estimated' for h in candidates),
        source_missing=sum(h in eb and eb[h] is not None and h not in sources for h in candidates),
        unavailable=sum(sources.get(h, {}).get('status') == 'unavailable' for h in candidates))
    from screen_checks import inspect
    res['inspection'] = inspect(res)
    from screen_scoring import apply
    apply(res)
    rs = reasons(res)
    res["reason_codes"], res["reasons"] = [c for c, _ in rs], [t for _, t in rs]
    return res


def pick_representatives(results, k=5):
    """판정 나옴 / 판정 없음에서 이유와 활동량이 겹치지 않게 k개씩 고른다."""
    pat = [r for r in results if r["group"] in ("automation_suspect", "arbitrage_strong", "arbitrage_episode")]
    none = [r for r in results if r["group"] == "insufficient" and r["records"]]
    chosen, used = [], set()
    for r in sorted(pat, key=lambda r: (-len(r["reason_codes"]), -r["outgoing"])):
        key = r["reason_codes"][0] if r["reason_codes"] else r["group"]
        if key not in used:
            chosen.append(r); used.add(key)
        if len(chosen) >= k:
            break
    for r in sorted(pat, key=lambda r: -r["outgoing"]):
        if len(chosen) >= k:
            break
        if r not in chosen:
            chosen.append(r)
    none = sorted(none, key=lambda r: -r["outgoing"])
    if none:  # 활동량이 많은 것부터 적은 것까지 고르게
        step = max(len(none) / k, 1)
        chosen += [none[min(int(i * step), len(none) - 1)] for i in range(min(k, len(none)))]
    return chosen


def summary_md(results, reps, errors=0, mask=False):
    show = (lambda a: a[:6] + "…" + a[-4:]) if mask else (lambda a: a)  # 레포용은 담당자가 준 주소를 가린다
    c = collections.Counter(r["group"] for r in results)
    why = collections.Counter(c for r in results for c in r.get("reason_codes", []))
    lines = ["# 무작위 활동 EOA 선별 결과", "",
             f"대상 {len(results) + errors}개 · 단계별 집계 {dict(c)} · 오류 {errors}개", "",
             "판정 없음은 '아님'이 아니라 '이 기준으로 걸린 것이 없음'이다. 정답 라벨이 아니다.", "",
             "## 판정 이유별 개수", "", "| 이유 | 주소 수 |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in why.most_common()]
    lines += ["", "## 담당자 검토용 대표 사례", "", "| 구분 | 주소 | 송신 nonce | 기록(송신) | 기간(일) | 우리 판정·근거 |", "| --- | --- | --- | --- | --- | --- |"]
    for r in reps:
        g = r.get("assessment", r["group"])
        basis = "; ".join(r["reasons"]) or f"규칙 결과: {r['rules']['verdict']}"
        lines.append(f"| {g} | `{show(r['address'])}` | {r['nonce']} | {r['records']}({r['outgoing']}) | {r['span_days']} | {basis} |")
    lines += ["", "데이터: Alchemy Base (external·erc20 이동, 주소당 송신·수신 최근 1,000건). 내부 거래와 호출 함수 이름이 없어 swap 은 토큰 이동으로 근사함.",
              "", "- 평가 불가: 사이클(입금→매수→브리지). Alchemy 에 함수·컨트랙트 이름이 없어 브리지를 식별할 수 없다.",
              "- 토큰→ETH 매도는 잔고 비교로 보충했다. 주소당 상한(최근 건수) 밖은 미관측이다."]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("addresses", nargs="?", type=pathlib.Path, default=DEFAULT_IN)
    ap.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--public-summary", type=pathlib.Path, default=PUBLIC_SUMMARY, help="주소를 가린 요약본 경로 (레포에 올리는 용도)")
    ap.add_argument("--eth-back-limit", type=int, default=200, help="주소당 잔고 비교로 확인할 최근 매도 후보 수")
    ap.add_argument("--offline", action="store_true", help="기존 raw 캐시만 재계산 (API 키 불필요)")
    ap.add_argument("--workers", type=int, default=1, help="수집 동시 작업 수. 전체 RPC 시작 간격은 0.4초 유지")
    a = ap.parse_args()
    addrs = [x.strip().lower() for x in a.addresses.read_text().split() if x.strip().startswith("0x")][: a.limit]
    if any(not re.fullmatch(r"0x[0-9a-f]{40}", x) for x in addrs):
        ap.error("주소는 0x와 40자리 16진수여야 합니다")
    addrs = list(dict.fromkeys(addrs))
    if a.workers < 1 or a.eth_back_limit < 0:
        ap.error("workers는 1 이상, eth-back-limit은 0 이상이어야 합니다")
    raw = a.out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    al = None if a.offline else Alchemy(env_key("ALCHEMY_API_KEY"))
    manifest_path = a.out / "collection_manifest.json"
    if al:
        if manifest_path.exists():
            al.to_block = json.loads(manifest_path.read_text())["to_block"]
        else:
            al.to_block = al.call("eth_blockNumber", [])
            manifest_path.write_text(json.dumps(dict(to_block=al.to_block, chain_id=8453,
                started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())), indent=2))
    def one(addr):
        try:
            raw_path = raw / f"{addr}.json"
            d = json.loads(raw_path.read_text()) if a.offline else fetch(al, addr, raw, a.eth_back_limit)
            result = screen(addr, d)
            result["source_sha256"] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
            return result
        except Exception as e:  # 한 주소 실패로 전체를 멈추지 않는다
            return {"address": addr, "group": "error", "error": str(e)[:300], "reasons": [], "records": 0}
    results = []
    with ThreadPoolExecutor(max_workers=a.workers) as executor:
        futures = [executor.submit(one, addr) for addr in addrs]
        for future in as_completed(futures):
            results.append(future.result())
            (a.out / "progress.json").write_text(json.dumps(dict(completed=len(results), total=len(addrs),
                errors=sum(r["group"] == "error" for r in results))))
            if len(results) % 5 == 0:
                print(f"{len(results)}/{len(addrs)}", flush=True)
    order = {addr: i for i, addr in enumerate(addrs)}
    results.sort(key=lambda r: order[r["address"]])
    ok = [r for r in results if r["group"] != "error"]
    reps = pick_representatives(ok)
    (a.out / "results.json").write_text(json.dumps({"criteria_version": VERSION,
                                                    "eth_back_limit": a.eth_back_limit,
                                                    "offline": a.offline,
                                                    "results": results, "representatives": [r["address"] for r in reps]},
                                                    ensure_ascii=False, indent=1))
    (a.out / "summary.md").write_text(summary_md(ok, reps, len(results) - len(ok)))
    a.public_summary.parent.mkdir(parents=True, exist_ok=True)
    a.public_summary.write_text(summary_md(ok, reps, len(results) - len(ok), mask=True))
    c = collections.Counter(r["group"] for r in results)
    print(dict(c), "->", a.out / "summary.md")


if __name__ == "__main__":
    main()
