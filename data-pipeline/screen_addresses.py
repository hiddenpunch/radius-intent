"""주소 목록을 한 번에 훑어 '판정 나옴 / 판정 없음'으로 나눈다.

담당자가 준 무작위 활동 EOA 300개를 PoC 규칙과 단순 자동화 지표로 선별하고,
담당자 검토용 대표 사례를 뽑는다. 정답 라벨은 만들지 않는다.

데이터: Alchemy Base API (alchemy_getAssetTransfers, external·erc20, 주소당 송신·수신 최근 1,000건씩)
  - Blockscout 공개 API는 자동 요청을 막고(403), 공개 RPC 는 주소별 이력을 주지 않아 Alchemy 를 쓴다.
  - Base 에서는 내부 거래(internal) 범주를 주지 않으므로, 컨트랙트가 돌려준 ETH 는 보이지 않는다.
  - 호출 함수 이름도 없어서, 같은 거래에서 토큰이 오가면 swap 으로 본다 (근사).

사용:
  python3 data-pipeline/screen_addresses.py [주소파일] [--out 폴더] [--limit N]
  키는 레포 루트 .env 의 ALCHEMY_API_KEY 에서 읽는다 (출력하지 않음).
결과(레포에 넣지 않음): <out>/raw/<주소>.json, <out>/results.json, <out>/summary.md
"""
import argparse, collections, json, math, pathlib, statistics, sys, time, urllib.error, urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "llm-baseline"))
import build_packs as bp  # noqa: E402  (규칙 엔진 실행·특징 계산 재사용)

DEFAULT_IN = ROOT / "radius-data" / "random300" / "addresses.txt"
DEFAULT_OUT = ROOT / "radius-data" / "random300"
PATTERN_VERDICTS = {"아비트라지 후보 (대응 시장 미검증)", "체인 간 아비트라지 봇", "왕복 스왑 봇", "거래소 중계 지갑", "주소 위장 공격"}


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
                if e.code in (403, 429, 500, 502, 503) and i < 5:  # 무료 등급은 처리량을 넘으면 403·429 를 돌려준다
                    time.sleep(3 * (i + 1))
                    continue
                raise

    def transfers(self, addr, direction):
        p = {direction: addr, "category": ["external", "erc20"], "withMetadata": True,
             "excludeZeroValue": False, "maxCount": "0x3e8", "order": "desc"}
        r = self.call("alchemy_getAssetTransfers", [p])
        return r["transfers"], "pageKey" in r


def fetch(al, addr, raw_dir):
    f = raw_dir / f"{addr}.json"
    if f.exists():
        return json.loads(f.read_text())
    out_t, out_more = al.transfers(addr, "fromAddress")
    in_t, in_more = al.transfers(addr, "toAddress")
    d = {"address": addr, "nonce": int(al.call("eth_getTransactionCount", [addr, "latest"]), 16),
         "code": al.call("eth_getCode", [addr, "latest"]),
         "out": out_t, "in": in_t, "truncated": {"out": out_more, "in": in_more},
         "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    f.write_text(json.dumps(d))
    return d


def raw_value(t):
    rc = t.get("rawContract") or {}
    v = rc.get("value")
    return int(v, 16) if v else 0


def to_rows(d):
    """Alchemy 이력을 규칙 엔진 행 형식으로 바꾼다 (build_packs.rows_from_sample 과 같은 모양)."""
    a = d["address"].lower()
    own = {t["hash"] for t in d["out"] if t["category"] == "external" and t["from"].lower() == a}
    by_hash = {}
    for t in d["out"] + d["in"]:
        h = t["hash"]
        r = by_hash.get(h)
        if r is None:
            r = dict(t=t["metadata"]["blockTimestamp"].replace("Z", "").split(".")[0], out=h in own, m="",
                     wei="0", peer="", pn="", pc=False, tok=[], ok=True, h=h)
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
            if frm == a:
                r["tok"].append(["-", sym, amt])
            if to == a:
                r["tok"].append(["+", sym, amt])
                if not r["peer"]:
                    r["peer"] = t["from"]
    rows = list(by_hash.values())
    for r in rows:  # 함수 이름이 없어서, 내가 보낸 거래에서 토큰이 오가면 swap 으로 본다
        signs = {s for s, _, _ in r["tok"]}
        if r["out"] and "+" in signs and ("-" in signs or int(r["wei"]) > 0):
            r["m"] = "swap"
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
        if len(out) >= 50 and per_day >= 100:
            flags["high_frequency"] = True
        if len(out) >= 20 and top_n / len(out) >= 0.8:
            flags["one_contract_repeat"] = True
    gains = []  # 내가 보낸 한 거래 안에서 같은 토큰이 나갔다가 더 많이 돌아옴 (EOA 가 이익을 직접 받는 Atomic 흔적)
    for r in out:
        net = collections.defaultdict(float)
        seen = collections.defaultdict(set)
        for s, sym, v in r["tok"]:
            net[sym] += v if s == "+" else -v
            seen[sym].add(s)
        cyc = [sym for sym in net if seen[sym] == {"+", "-"} and net[sym] > 0]
        if cyc:
            gains.append(r["h"])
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
        rs.append(("고빈도 송신", f"고빈도 송신 (하루 약 {f['out_per_day']}건)"))
    if f.get("one_contract_repeat"):
        rs.append(("한 주소 반복 호출", f"한 주소에 반복 호출 ({int(f['top_peer_share'] * 100)}%)"))
    if f.get("same_token_gain_txs"):
        rs.append(("한 거래 안 같은 토큰 순증가", f"한 거래 안 같은 토큰 순증가 {f['same_token_gain_txs']}건"))
    if res["rules"].get("lookalike", {}).get("hit"):
        rs.append(("위장 주소 접촉", f"위장 주소 접촉 {res['rules']['lookalike']['n']}건"))
    return rs


def screen(addr, d):
    rows = to_rows(d)
    if not rows:
        return {"address": addr, "nonce": d["nonce"], "records": 0, "group": "no_signal", "reasons": [], "note": "이력 없음"}
    rules = bp.rule_results(rows, "screen_" + addr[2:10])
    feat = bp.features(rows)
    outs = [r for r in rows if r["out"]]
    out_days = (bp.ts(outs[-1]["t"]) - bp.ts(outs[0]["t"])).total_seconds() / 86400 if len(outs) > 1 else 0
    if out_days < 7 and rules["verdict"] == "사람 행동에 가까움":  # 사이트와 같게: 송신 기록이 7일 미만이면 사람 판정을 내리지 않는다
        rules["raw_verdict"], rules["verdict"] = rules["verdict"], f"판정 보류 (송신 기록 {out_days:.1f}일치)"
    res = {"address": addr, "nonce": d["nonce"], "records": len(rows), "outgoing": feat["outgoing"],
           "span_days": feat["span_days"], "window": [rows[0]["t"], rows[-1]["t"]], "truncated": d["truncated"],
           "hour_evenness": feat["hour_evenness_0to1"], "gap_median_s": feat["outgoing_gap_seconds"]["median"],
           "distinct_peers_out": feat["distinct_counterparties_out"], "rules": rules, "flags": extra_flags(rows, d)}
    rs = reasons(res)
    res["reason_codes"], res["reasons"] = [c for c, _ in rs], [t for _, t in rs]
    res["group"] = "pattern" if rs else "no_signal"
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


def summary_md(results, reps):
    c = collections.Counter(r["group"] for r in results)
    why = collections.Counter(c for r in results for c in r.get("reason_codes", []))
    lines = ["# 무작위 활동 EOA 선별 결과", "",
             f"대상 {len(results)}개 · 판정 나옴 {c['pattern']}개 · 판정 없음 {c['no_signal']}개", "",
             "판정 없음은 '아님'이 아니라 '이 기준으로 걸린 것이 없음'이다. 정답 라벨이 아니다.", "",
             "## 판정 이유별 개수", "", "| 이유 | 주소 수 |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in why.most_common()]
    lines += ["", "## 담당자 검토용 대표 사례", "", "| 구분 | 주소 | 송신 nonce | 기록(송신) | 기간(일) | 우리 판정·근거 |", "| --- | --- | --- | --- | --- | --- |"]
    for r in reps:
        g = "판정 나옴" if r["group"] == "pattern" else "판정 없음"
        basis = "; ".join(r["reasons"]) or f"규칙 결과: {r['rules']['verdict']}"
        lines.append(f"| {g} | `{r['address']}` | {r['nonce']} | {r['records']}({r['outgoing']}) | {r['span_days']} | {basis} |")
    lines += ["", "데이터: Alchemy Base (external·erc20 이동, 주소당 송신·수신 최근 1,000건). 내부 거래와 호출 함수 이름이 없어 swap 은 토큰 이동으로 근사함."]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("addresses", nargs="?", type=pathlib.Path, default=DEFAULT_IN)
    ap.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    addrs = [x.strip().lower() for x in a.addresses.read_text().split() if x.strip().startswith("0x")][: a.limit]
    raw = a.out / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    al = Alchemy(env_key("ALCHEMY_API_KEY"))
    results = []
    for i, addr in enumerate(addrs, 1):
        try:
            results.append(screen(addr, fetch(al, addr, raw)))
        except Exception as e:  # 한 주소 실패로 전체를 멈추지 않는다
            results.append({"address": addr, "group": "error", "error": str(e)[:300], "reasons": [], "records": 0})
        if i % 25 == 0:
            print(f"{i}/{len(addrs)}", flush=True)
    reps = pick_representatives([r for r in results if r["group"] != "error"])
    (a.out / "results.json").write_text(json.dumps({"results": results, "representatives": [r["address"] for r in reps]},
                                                    ensure_ascii=False, indent=1))
    (a.out / "summary.md").write_text(summary_md([r for r in results if r["group"] != "error"], reps))
    c = collections.Counter(r["group"] for r in results)
    print(dict(c), "->", a.out / "summary.md")


if __name__ == "__main__":
    main()
