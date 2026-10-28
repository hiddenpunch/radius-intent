"""주소 목록을 한 번에 훑어 '판정 나옴 / 판정 없음'으로 나눈다.

담당자가 준 무작위 활동 EOA 300개를 PoC 규칙과 단순 자동화 지표로 선별하고,
담당자 검토용 대표 사례를 뽑는다. 정답 라벨은 만들지 않는다.
주소마다 근거 분류와 점수로 단계(아비트라지 봇 (정황 강함) / 자동화 의심 / 근거 부족)도 매긴다 (level).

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
import argparse, collections, json, math, pathlib, statistics, sys, time, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "llm-baseline"))
import build_packs as bp  # noqa: E402  (규칙 엔진 실행·특징 계산 재사용)

DEFAULT_IN = ROOT / "radius-data" / "random300" / "addresses.txt"
DEFAULT_OUT = ROOT / "radius-data" / "random300"
PUBLIC_SUMMARY = ROOT / "data-pipeline" / "reports" / "random300_summary.md"  # 주소를 가린 요약본만 레포에 둔다
PATTERN_VERDICTS = {"아비트라지 후보 (대응 시장 미검증)", "왕복 스왑 봇", "거래소 중계 지갑", "주소 위장 공격"}
UNEVALUABLE = ["cycle (브리지 식별 불가)"]  # Alchemy 에 함수·컨트랙트 이름이 없어 rules.js 의 isBridge 가 참이 될 수 없다
# 매수·매도 기준 자산 (Base 컨트랙트). ETH 는 wei 로 따로 본다
BASE_ASSETS = {"0x4200000000000000000000000000000000000006",  # WETH
               "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",  # USDC
               "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca"}  # USDbC
# rules.js 는 고치지 않고 m 값으로 방향을 알린다. 매수 값은 isBuy 의 /ETHForTokens/ 에 맞는다.
# 매도 값은 isSell 의 /TokensForETH/ 에 맞고, isBuy 의 /swap/ 에 걸리지 않게 "swap" 을 넣지 않는다
BUY_M, SELL_M = "swapExactETHForTokens", "sellTokensForETH"
DIRECTION = {"out": "fromAddress", "in": "toAddress"}
BUSY_DAY_OUT = 100  # 고빈도 송신: 하루(UTC) 송신이 이 건수 이상인 날
# 단계 판정 (담당자 피드백): 직접 근거 / 자동화 보조 점수 / 다른 유형 태그. 아래 기준값은 탐색값, 확인된 사례로 보정 전
DIRECT_GAIN_MIN = 1  # 직접 근거: 한 거래 안 같은 토큰 순증가 건수
BUSY_DAYS_MIN = 2  # 활동 강도: 송신 100건 이상인 날이 이 일수 이상
AUTOMATION_MIN = 2  # 직접 근거 없이 보조 점수가 이 이상이면 자동화 의심
ENTRYPOINTS = {"0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789",  # ERC-4337 EntryPoint v0.6
               "0x0000000071727de22e5e9d8baf0edac6f37da032"}  # v0.7
LEVELS = ("아비트라지 봇 (정황 강함)", "자동화 의심", "근거 부족")


def env_key(name):
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith(name + "="):
            return line.split("=", 1)[1].strip()
    sys.exit(f".env 에 {name} 가 없습니다")


class Alchemy:
    def __init__(self, key):
        self.url = "https://base-mainnet.g.alchemy.com/v2/" + key

    def call(self, method, params):
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        for i in range(6):
            try:
                req = urllib.request.Request(self.url, body, {"content-type": "application/json", "user-agent": "curl/8"})
                res = json.load(urllib.request.urlopen(req, timeout=60))
                if "error" in res:
                    if res["error"].get("code") == 429:
                        raise urllib.error.HTTPError(self.url, 429, "rate", None, None)
                    raise RuntimeError(f"{method}: {res['error']}")
                time.sleep(0.4)  # 무료 등급 처리량 안에서 천천히
                return res["result"]
            except urllib.error.HTTPError as e:
                if e.code == 403:
                    body = e.read().decode(errors="replace")
                    if any(w in body.lower() for w in ("not enabled", "not allowed", "permission")):  # 권한 문제는 재시도해도 안 된다
                        sys.exit(f"Alchemy 권한 오류로 멈춥니다 ({method}): {body[:300]}")
                if e.code in (403, 429, 500, 502, 503) and i < 5:  # 무료 등급은 처리량을 넘으면 403·429 를 돌려준다
                    time.sleep(3 * (i + 1))
                    continue
                raise

    def transfers(self, addr, direction, page_key=None):
        p = {direction: addr, "category": ["external", "erc20"], "withMetadata": True,
             "excludeZeroValue": False, "maxCount": "0x3e8", "order": "desc"}
        if page_key:
            p["pageKey"] = page_key
        r = self.call("alchemy_getAssetTransfers", [p])
        return r["transfers"], r.get("pageKey")


def stamp(t):
    return t["metadata"]["blockTimestamp"].replace("Z", "").split(".")[0]


def oldest(ts):
    return min(stamp(t) for t in ts)


def fetch(al, addr, raw_dir, eth_back_limit=200):
    f = raw_dir / f"{addr}.json"
    d = json.loads(f.read_text()) if f.exists() else {}
    if "pages" not in d:  # 예전 캐시는 다음 페이지 키가 없어 처음부터 다시 받는다
        d = {"address": addr, "nonce": int(al.call("eth_getTransactionCount", [addr, "latest"]), 16),
             "code": al.call("eth_getCode", [addr, "latest"])}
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
    if fill_eth_back(al, d, eth_back_limit):
        f.write_text(json.dumps(d))
    return d


def is_sell_candidate(r):
    """토큰만 나가고 들어온 토큰·보낸 ETH 가 없는 내 거래. 컨트랙트가 ETH 를 돌려줬다면 토큰→ETH 매도다.
    기준 자산만 나간 거래(USDC→ETH 등)는 매도로 보지 않는다."""
    raw = r.get("tok_raw") or []
    return (r["out"] and raw and all(s == "-" for s, _, _, _ in raw) and r["wei"] == "0"
            and any(c not in BASE_ASSETS for _, c, _, _ in raw))


def fill_eth_back(al, d, limit):
    """매도 후보가 받은 ETH = (블록 잔고 - 직전 블록 잔고) + 가스비. 최근 limit 건만, 새로 구한 것이 있으면 True."""
    block = {t["hash"]: int(t["blockNum"], 16) for t in d["out"] + d["in"]}
    busy = collections.Counter(block.values())
    eb = d.setdefault("eth_back", {})
    new = False
    for r in [r for r in reversed(to_rows(d)) if is_sell_candidate(r)][:limit]:
        h, b = r["h"], block[r["h"]]
        if h in eb:
            continue
        if busy[b] > 1:  # 같은 블록의 다른 이동과 섞여 판단 불가
            eb[h] = None
        else:
            rc = al.call("eth_getTransactionReceipt", [h])
            fee = int(rc["gasUsed"], 16) * int(rc["effectiveGasPrice"], 16) + int(rc.get("l1Fee") or "0x0", 16)
            bal = [int(al.call("eth_getBalance", [d["address"], hex(n)]), 16) for n in (b - 1, b)]
            eb[h] = str(bal[1] - bal[0] + fee)
        new = True
    return new


def common_start(d):
    """잘린 쪽들의 가장 오래된 시각 중 가장 늦은 값. 이보다 앞선 행은 반대쪽 기록이 없을 수 있다."""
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
            dec = int((t.get("rawContract") or {}).get("decimal") or "0x0", 16)
            amt = raw_value(t) / 10 ** dec if dec else float(t.get("value") or 0)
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


def token_net(r):
    """한 거래의 컨트랙트별 raw 순증감과 오간 방향. 같은 심볼이라도 컨트랙트가 다르면 다른 토큰, raw 정수로 더해 오차를 없앤다."""
    net = collections.defaultdict(int)
    seen = collections.defaultdict(set)
    for s, con, v, _ in r["tok_raw"]:
        net[con] += int(v) if s == "+" else -int(v)
        seen[con].add(s)
    return net, seen


def same_token_gains(out):
    """내가 보낸 한 거래 안에서 같은 토큰이 나갔다가 더 많이 돌아온 행 (EOA 가 이익을 직접 받는 Atomic 흔적)."""
    gains = []
    for r in out:
        net, seen = token_net(r)
        if any(seen[con] == {"+", "-"} and net[con] > 0 for con in net):
            gains.append(r)
    return gains


def extra_flags(rows, d):
    out = [r for r in rows if r["out"]]
    flags = {}
    if out:
        days = max((bp.ts(out[-1]["t"]) - bp.ts(out[0]["t"])).total_seconds() / 86400, 1 / 24)
        per_day = len(out) / days
        top_peer, top_n = collections.Counter(r["peer"].lower() for r in out).most_common(1)[0]
        flags["out_per_day"] = round(per_day, 1)
        # 평균은 기간이 길면 몰아서 보낸 날이 묻히므로, 가장 많이 보낸 날(UTC)의 건수로 판정한다
        per = collections.Counter(r["t"][:10] for r in out)
        day, day_n = per.most_common(1)[0]
        flags["max_day"], flags["max_day_out"] = day, day_n
        flags["busy_days"] = sum(1 for n in per.values() if n >= BUSY_DAY_OUT)  # 표시용: 몰아 보낸 날이 반복되는지
        flags["top_peer"] = top_peer
        flags["top_peer_share"] = round(top_n / len(out), 2)
        if len(out) >= 50 and day_n >= BUSY_DAY_OUT:
            flags["high_frequency"] = True
        if len(out) >= 20 and top_n / len(out) >= 0.8:
            flags["one_contract_repeat"] = True
    gains = [r["h"] for r in same_token_gains(out)]
    if gains:
        flags["same_token_gain_txs"] = len(gains)
        flags["same_token_gain_example"] = gains[0]
    if d["code"] and d["code"] != "0x":
        flags["code"] = "eip7702_delegated" if d["code"].startswith("0xef0100") else "contract_code"
    return flags


def reasons(res):
    """(분류, 설명) 목록. 분류는 집계용, 설명은 사람이 읽는 근거."""
    rs = []
    v = res["rules"]["verdict"]
    if v in PATTERN_VERDICTS:
        rs.append((f"규칙: {v}", f"규칙: {v}"))
    f = res["flags"]
    if f.get("high_frequency"):
        rs.append(("고빈도 송신", f"고빈도 송신 (하루 최대 {f.get('max_day_out')}건 {f.get('max_day')}, "
                                f"100건 이상인 날 {f.get('busy_days')}일, 평균 {f['out_per_day']}건)"))
    if f.get("one_contract_repeat"):
        rs.append(("한 주소 반복 호출", f"한 주소에 반복 호출 ({int(f['top_peer_share'] * 100)}%)"))
    if f.get("same_token_gain_txs"):
        rs.append(("한 거래 안 같은 토큰 순증가", f"한 거래 안 같은 토큰 순증가 {f['same_token_gain_txs']}건"))
    if res["rules"].get("lookalike", {}).get("hit"):
        rs.append(("위장 주소 접촉", f"위장 주소 접촉 {res['rules']['lookalike']['n']}건"))
    if res["rules"].get("allday", {}).get("hit"):
        rs.append(("24시간 고른 활동", f"24시간 고른 활동 (시간대 균등도 {res['rules']['allday']['even']})"))
    return rs


def is_bundler(peer):
    return peer in ENTRYPOINTS or peer.startswith("0x4337")


def level(res):
    """(단계, 점수 내역). 아비트라지 단계는 직접 근거로만 나오고, 보조 점수는 묶음마다 0 또는 1이라 연관 지표를 중복 가산하지 않는다."""
    f, rules = res.get("flags") or {}, res.get("rules") or {}
    hit = lambda k: (rules.get(k) or {}).get("hit", False)
    direct = ["한 거래 안 같은 토큰 순증가"] if f.get("same_token_gain_txs", 0) >= DIRECT_GAIN_MIN else []
    tags = []
    activity = int(bool(f.get("high_frequency") or f.get("busy_days", 0) >= BUSY_DAYS_MIN or hit("allday")))
    concentration = 0
    if f.get("one_contract_repeat"):
        if is_bundler(f["top_peer"]):  # 번들러는 EntryPoint 만 부르는 것이 정상이라 점수에 넣지 않는다
            tags.append("ERC-4337 번들러")
        else:
            concentration = 1
    pattern = int(hit("roundtrip"))
    if hit("relay"):
        tags.append("거래소 중계 지갑")
    if rules.get("verdict") == "주소 위장 공격":
        tags.append("주소 위장 공격")
    if hit("lookalike"):
        tags.append("위장 주소 접촉(피해 쪽)")
    total = activity + concentration + pattern
    score = {"direct": direct, "unevaluable_direct": ["cycle"],
             "automation": {"activity": activity, "concentration": concentration, "pattern": pattern, "total": total},
             "tags": tags}
    name = LEVELS[0] if direct else LEVELS[1] if total >= AUTOMATION_MIN else LEVELS[2]
    return name, score


def screen(addr, d):
    every = to_rows(d)
    if not every:
        res = {"address": addr, "nonce": d["nonce"], "records": 0, "group": "no_signal", "reasons": [], "note": "이력 없음"}
        res["level"], res["score"] = level(res)
        return res
    start = common_start(d)
    rows = [r for r in every if start is None or r["t"] >= start]  # 송신·수신을 함께 보는 규칙은 공통 구간만
    rules = bp.rule_results(rows, "screen_" + addr[2:10])
    if len(rows) < len(every):  # 위장 주소 수신은 송신 기간과 상관없으니 전체 행으로 본다
        rules["lookalike"] = bp.rule_results(every, "screen_" + addr[2:10])["lookalike"]
    feat = bp.features(rows)
    outs = [r for r in rows if r["out"]]
    out_days = (bp.ts(outs[-1]["t"]) - bp.ts(outs[0]["t"])).total_seconds() / 86400 if len(outs) > 1 else 0
    if out_days < 7 and rules["verdict"] == "사람 행동에 가까움":  # 사이트와 같게: 송신 기록이 7일 미만이면 사람 판정을 내리지 않는다
        rules["raw_verdict"], rules["verdict"] = rules["verdict"], f"판정 보류 (송신 기록 {out_days:.1f}일치)"
    res = {"address": addr, "nonce": d["nonce"], "records": len(rows), "outgoing": feat["outgoing"],
           "span_days": feat["span_days"], "window": [rows[0]["t"], rows[-1]["t"]], "truncated": d["truncated"],
           "pages": d.get("pages"), "common_start": start, "cut_rows": len(every) - len(rows), "unevaluable": UNEVALUABLE,
           "hour_evenness": feat["hour_evenness_0to1"], "gap_median_s": feat["outgoing_gap_seconds"]["median"],
           "distinct_peers_out": feat["distinct_counterparties_out"], "rules": rules, "flags": extra_flags(rows, d)}
    rs = reasons(res)
    res["reason_codes"], res["reasons"] = [c for c, _ in rs], [t for _, t in rs]
    res["group"] = "pattern" if rs else "no_signal"
    res["level"], res["score"] = level(res)
    return res


def pick_representatives(results, k=5):
    """판정 나옴 / 판정 없음에서 이유와 활동량이 겹치지 않게 k개씩 고른다."""
    pat = [r for r in results if r["group"] == "pattern"]
    none = [r for r in results if r["group"] == "no_signal" and r["records"]]
    chosen, used = [], set()
    for r in sorted(pat, key=lambda r: (-len(r["reason_codes"]), -r["outgoing"])):
        key = r["reason_codes"][0]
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
    lv = collections.Counter(r["level"] for r in results)
    lines = ["# 무작위 활동 EOA 선별 결과", "",
             f"대상 {len(results) + errors}개 · 판정 나옴 {c['pattern']}개 · 판정 없음 {c['no_signal']}개 · 오류 {errors}개", "",
             "판정 없음은 '아님'이 아니라 '이 기준으로 걸린 것이 없음'이다. 정답 라벨이 아니다.", "",
             "## 단계별 개수", "", "| 단계 | 주소 수 |", "| --- | --- |"]
    lines += [f"| {k} | {lv[k]} |" for k in LEVELS]
    lines += ["", "근거를 나눠 점수를 매긴다. 기준값은 탐색값이며 확인된 사례로 보정하기 전이다.", "",
              f"- 직접 근거(아비트라지): 한 거래 안 같은 토큰 순증가 {DIRECT_GAIN_MIN}건 이상. 있으면 \"{LEVELS[0]}\". "
              "사이클(입금→매수→브리지)은 평가 불가라 넣지 않았다.",
              f"- 자동화 보조 점수(묶음마다 0 또는 1, 합계 0~3): 활동 강도(고빈도 송신·100건 이상인 날 {BUSY_DAYS_MIN}일 이상·24시간 고른 활동 중 하나라도) / "
              "호출 집중(한 주소 반복 호출, 최다 상대가 ERC-4337 EntryPoint면 0점) / 거래 패턴(왕복 스왑 봇). "
              f"직접 근거 없이 {AUTOMATION_MIN}점 이상이면 \"{LEVELS[1]}\", 그 밖은 \"{LEVELS[2]}\". 보조 점수만으로는 아비트라지 단계가 나오지 않는다.",
              "- 다른 유형 태그(점수 없음): 거래소 중계 지갑, 주소 위장 공격, 위장 주소 접촉(피해 쪽), ERC-4337 번들러.", "",
              "## 판정 이유별 개수", "", "| 이유 | 주소 수 |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in why.most_common()]
    lines += ["", "## 담당자 검토용 대표 사례", "", "| 구분 | 단계 | 주소 | 송신 nonce | 기록(송신) | 기간(일) | 우리 판정·근거 |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in reps:
        g = "판정 나옴" if r["group"] == "pattern" else "판정 없음"
        basis = "; ".join(r["reasons"]) or f"규칙 결과: {r['rules']['verdict']}"
        lines.append(f"| {g} | {r['level']} | `{show(r['address'])}` | {r['nonce']} | {r['records']}({r['outgoing']}) | {r['span_days']} | {basis} |")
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
    a = ap.parse_args()
    addrs = [x.strip().lower() for x in a.addresses.read_text().split() if x.strip().startswith("0x")][: a.limit]
    raw = a.out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    al = Alchemy(env_key("ALCHEMY_API_KEY"))
    results = []
    for i, addr in enumerate(addrs, 1):
        try:
            results.append(screen(addr, fetch(al, addr, raw, a.eth_back_limit)))
        except Exception as e:  # 한 주소 실패로 전체를 멈추지 않는다
            results.append({"address": addr, "group": "error", "error": str(e)[:300], "reasons": [], "records": 0})
        if i == 3 and all(r["group"] == "error" for r in results):  # 처음부터 연달아 실패하면 설정 문제로 보고 멈춘다
            sys.exit(f"처음 3개 주소가 모두 실패해 멈춥니다: {results[-1]['error']}")
        if i % 25 == 0:
            print(f"{i}/{len(addrs)}", flush=True)
    ok = [r for r in results if r["group"] != "error"]
    reps = pick_representatives(ok)
    (a.out / "results.json").write_text(json.dumps({"results": results, "representatives": [r["address"] for r in reps]},
                                                    ensure_ascii=False, indent=1))
    (a.out / "summary.md").write_text(summary_md(ok, reps, len(results) - len(ok)))
    a.public_summary.parent.mkdir(parents=True, exist_ok=True)
    a.public_summary.write_text(summary_md(ok, reps, len(results) - len(ok), mask=True))
    c = collections.Counter(r["group"] for r in results)
    print(dict(c), "->", a.out / "summary.md")


if __name__ == "__main__":
    main()
