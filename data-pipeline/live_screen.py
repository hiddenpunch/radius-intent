"""주소 한 개를 300개 일괄 처리와 같은 단계로 지금 판정한다 (실시간 판정).

수집(screen_addresses.fetch) -> 점수(screen_addresses.screen, screen_scoring.apply)
-> 직접 근거 검증기(direct_evidence.plan_targets --eoa-only 틀, direct_evidence.run)
-> 청산 이벤트가 있는 거래는 청산 판정기(liquidation.judge_result, 같은 원문 캐시)
-> 같은 검증기·청산 판정 결과로 단계 다시 매김(screen_scoring.apply(direct=..., liquidation=...))
-> 화면 행(export_screen_review.address_row, export_direct_evidence.address_entry, export_liquidation.address_entry)
-> 거래별 흐름 그래프 자료(export_direct_flows.rows_of: 검증기가 방금 읽은 영수증만, 토큰 기호·자릿수는 수집 원문에서).
판정 코드는 고치지 않고 불러 쓴다. 300개와 다른 점은 종료 블록(호출 시점의 safe 블록)뿐이다.

일괄 처리와 같게 맞춘 값:
  - 주소당 송신·수신 최근 1,000건(+짧은 쪽 최대 5페이지), 잔고 비교 매도 보충 0건(review-v3 의 --eth-back-limit 0)
  - 검증기: 주소 자신의 거래 틀(eoa), 최근 거래 최대 n=50건
데이터: Alchemy Base 무료 등급만 (trace·debug 없음, eth_getLogs 10블록). Blockscout 은 쓰지 않는다.
키: 환경변수 ALCHEMY_API_KEY, 없으면 RADIUS_ENV_FILE 이 가리키는 파일, 없으면 <레포>/.env. 키와 URL 은 출력·기록하지 않는다.
캐시(기본 site-server/state/live/):
  screen/<종료 블록>/<주소>.json   수집 원문 (같은 종료 블록이면 다시 받지 않음)
  rpc/responses/                     검증기 원문 응답 (요청 내용으로 주소를 정해 주소 사이에도 공유, 바뀌지 않는 값만)
  direct/<종료 블록>/<주소>.json   검증기 결과 전체 (감사용)

사용: python3 data-pipeline/live_screen.py 0x... [--n 50] [--to-block N] [--cache DIR] [--json 출력]
"""
import argparse
import hashlib
import importlib.util
import json
import os
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import direct_evidence as de  # noqa: E402
import liquidation as lq  # noqa: E402
import screen_addresses as sa  # noqa: E402
import screen_checks  # noqa: E402
import screen_scoring  # noqa: E402

DEFAULT_CACHE = ROOT / "site-server" / "state" / "live"
URL = "https://base-mainnet.g.alchemy.com/v2/"
KST = timezone(timedelta(hours=9))
# 실시간 판정의 검증기 v3 규칙. 300개 화면 자료(screen_review.json, random300_v3 로 만든 v10 보고서)와 같은 판정을 내도록
# 모두 켠다(결과 라벨 direct-evidence-v3).
LIVE_VERIFIER_RULES = de.ALL_V3_RULES
# 결과를 만든 코드. 300개 보고서(system_code_sha256)와 비교해 같은 코드인지 화면에 보인다.
CODE_FILES = ["data-pipeline/screen_addresses.py", "data-pipeline/screen_checks.py", "data-pipeline/screen_scoring.py",
              "llm-baseline/build_packs.py", "llm-baseline/run_rules.js", "mockup-data/rules.js",
              "data-pipeline/direct_evidence.py", "data-pipeline/live_screen.py",
              "mockup-data/export_screen_review.py", "mockup-data/export_direct_evidence.py",
              "data-pipeline/liquidation.py", "mockup-data/export_liquidation.py", "mockup-data/export_direct_flows.py"]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


esr = _load("export_screen_review", ROOT / "mockup-data" / "export_screen_review.py")
ede = _load("export_direct_evidence", ROOT / "mockup-data" / "export_direct_evidence.py")
elq = _load("export_liquidation", ROOT / "mockup-data" / "export_liquidation.py")
edf = _load("export_direct_flows", ROOT / "mockup-data" / "export_direct_flows.py")


class LiveError(RuntimeError):
    """사용자에게 그대로 보여 줄 수 있는 오류 (키·URL 없음). kind: 화면·서버가 구분할 때 쓴다."""
    def __init__(self, message, kind="error"):
        super().__init__(message)
        self.kind = kind


def api_key():
    key = os.environ.get("ALCHEMY_API_KEY", "").strip()
    if key:
        return key
    path = Path(os.environ.get("RADIUS_ENV_FILE") or ROOT / ".env")
    if path.exists():
        for line in path.read_text().splitlines():
            if line.startswith("ALCHEMY_API_KEY="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    raise LiveError("서버에 Alchemy 키가 없습니다 (ALCHEMY_API_KEY 또는 RADIUS_ENV_FILE 설정 필요)", "config")


class Transport:
    """Alchemy JSON-RPC: 요청 간격 제한, 429·5xx·시간 초과 재시도(지수 대기), 메서드별 요청 수.
    재시도해도 안 되면 LiveError. 요청 한도·네트워크 오류 응답은 캐시에 넣지 않는다(호출자가 저장하기 전에 예외)."""
    RETRY = (429, 500, 502, 503, 504)

    def __init__(self, key, min_interval=0.12, timeout=30, retries=5, backoff=1.5, opener=None, sleep=time.sleep):
        self._url = URL + key
        self.min_interval, self.timeout, self.retries, self.backoff = min_interval, timeout, retries, backoff
        self.opener, self.sleep = opener or urllib.request.urlopen, sleep
        self.counts = Counter()
        self.http_requests = 0
        self.retried = 0
        self._lock = threading.Lock()
        self._last = 0.0

    def __repr__(self):  # 키가 든 URL 을 보이지 않는다
        return "Transport(alchemy:base-mainnet)"

    def post(self, payload):
        """payload: JSON-RPC 요청 하나 또는 목록. 응답 본문(bytes)."""
        items = payload if isinstance(payload, list) else [payload]
        data = json.dumps(payload).encode()
        for attempt in range(self.retries + 1):
            with self._lock:
                self.sleep(max(0.0, self.min_interval - (time.monotonic() - self._last)))
                self._last = time.monotonic()
            self.http_requests += 1
            self.counts.update(i["method"] for i in items)
            code = None
            try:
                request = urllib.request.Request(self._url, data, {"content-type": "application/json",
                                                                   "user-agent": "radius-intent-live/1.0"})
                with self.opener(request, timeout=self.timeout) as response:
                    body = response.read()
                answer = json.loads(body)
                errors = [a.get("error") for a in (answer if isinstance(answer, list) else [answer]) if isinstance(a, dict)]
                if any(e and e.get("code") == 429 for e in errors):
                    code = 429
                else:
                    return body
            except urllib.error.HTTPError as error:
                code = error.code
                if code not in self.RETRY:
                    text = error.read().decode(errors="replace") if error.fp else ""
                    if code in (401, 403) and not any(w in text.lower() for w in ("free tier", "not available")):
                        raise LiveError(f"Alchemy 가 요청을 거부했습니다 (HTTP {code}: 키 또는 Base 네트워크 설정 확인)",
                                        "config") from None
                    # 요금제 거절·잘못된 요청은 검증기(direct_evidence.Source.fetch)처럼 오류 본문으로 돌려준다
                    return json.dumps(dict(jsonrpc="2.0", id=items[0].get("id", 1),
                                           error=dict(code=f"http_{code}", message=text[:300]))).encode()
            except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError):
                code = "timeout"
            except ValueError:
                code = "invalid"
            if attempt < self.retries:
                self.retried += 1
                self.sleep(self.backoff * 2 ** attempt)
        if code == 429:
            raise LiveError("Alchemy 요청 한도를 넘었습니다. 잠시 뒤 다시 시도해 주세요", "rate_limit")
        if code == "timeout":
            raise LiveError("Alchemy 응답이 없습니다 (시간 초과·네트워크 오류). 잠시 뒤 다시 시도해 주세요", "network")
        raise LiveError(f"Alchemy 응답 오류 ({code}). 잠시 뒤 다시 시도해 주세요", "network")

    def call(self, method, params):
        answer = json.loads(self.post(dict(jsonrpc="2.0", id=1, method=method, params=params)))
        if "error" in answer:
            raise LiveError(f"{method} 오류: {str(answer['error'].get('message', ''))[:120]}", "rpc")
        return answer["result"]


class ScreenClient(sa.Alchemy):
    """screen_addresses.fetch 가 쓰는 Alchemy 인터페이스. 전송 목록 요청 형식(transfers)은 그대로 물려받는다."""

    def __init__(self, transport, to_block, progress=None):
        self.transport, self.to_block, self.progress = transport, to_block, progress
        self.pages = Counter()
        self.memo = {}

    def call(self, method, params):
        key = json.dumps([method, params], sort_keys=True)
        if key not in self.memo:  # 같은 실행 안의 같은 요청(주소 확인용 eth_getCode)은 한 번만 보낸다
            self.memo[key] = self.transport.call(method, params)
        return self.memo[key]

    def transfers(self, addr, direction, page_key=None):
        self.pages["out" if direction == "fromAddress" else "in"] += 1
        if self.progress:
            self.progress(f"거래 목록 수집 중 (송신 {self.pages['out']}쪽 · 수신 {self.pages['in']}쪽, 1쪽 최대 1,000건)")
        return super().transfers(addr, direction, page_key)

    def batch(self, requests):
        body = self.transport.post([dict(jsonrpc="2.0", id=i, method=m, params=p) for i, (m, p) in enumerate(requests)])
        by_id = {r.get("id"): r for r in json.loads(body)}
        if any(i not in by_id or "result" not in by_id[i] for i in range(len(requests))):
            raise RuntimeError("RPC batch incomplete")
        return [by_id[i]["result"] for i in range(len(requests))]


class LiveSource(de.Source):
    """검증기 원문 캐시(direct_evidence.Source) + 진행 표시. 네트워크는 Transport 로만 나간다."""

    def __init__(self, out, transport=None, offline=False, on_call=None):
        super().__init__(out, None, offline, transport=(transport.post if transport else None))
        self.on_call = on_call

    def call(self, method, params):
        if self.on_call:
            self.on_call(method, params)
        return super().call(method, params)


def safe_block(transport):
    """호출 시점의 safe 블록 (번호, UTC 시각). 이 블록까지의 기록으로 판정한다."""
    block = transport.call("eth_getBlockByNumber", ["safe", False])
    return int(block["number"], 16), datetime.fromtimestamp(int(block["timestamp"], 16), timezone.utc)


def code_kind(code):
    """eth_getCode 결과 -> 'eoa' | 'eip7702' (위임한 EOA, 판정 대상) | 'contract'."""
    if not code or code == "0x":
        return "eoa"
    return "eip7702" if code.lower().startswith("0xef0100") else "contract"


def account_kind(address, transport, block="latest"):
    return code_kind(transport.call("eth_getCode", [address, block]))


CONTRACT_MESSAGE = "컨트랙트 주소입니다. 실시간 판정은 EOA(개인 지갑·봇 지갑 주소)만 지원합니다"


def file_sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def code_sha256():
    return {f: file_sha(ROOT / f) for f in CODE_FILES if (ROOT / f).exists()}


def shown_path(path):
    path = Path(path).resolve()
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def screen_address(address, *, n=50, to_block=None, progress=None, cache_dir=None, transport=None,
                   rpc_cache=None, verifier_to_block=None, eth_back_limit=0, offline=False):
    """주소 한 개의 실시간 판정. 반환: {screen_row, direct, tokens, liquidation, meta}.

    screen_row: mockup-data/screen_review.json addresses 한 줄과 같은 모양
    direct:     mockup-data/direct_evidence.json addresses 값 하나와 같은 모양
    tokens:     direct 의 토큰 기호·소수 자릿수 (direct_evidence.json tokens 와 같은 모양)
    liquidation: mockup-data/liquidation.json addresses 값 하나와 같은 모양 (청산 거래가 없으면 transactions 0)
    flows:      {tokens, rows, hidden}: 검증한 거래마다 흐름 그래프 자료 (site/flows/a/<주소>.json 과 같은 모양)
    to_block 기본값은 호출 시점의 safe 블록. verifier_to_block 은 일괄 결과 재현용(300개는 수집 블록과 검증기 블록이 달랐다).
    offline=True 면 네트워크 없이 캐시만 쓴다 (테스트).
    """
    address = address.strip().lower()
    if len(address) != 42 or not address.startswith("0x") or any(c not in "0123456789abcdef" for c in address[2:]):
        raise LiveError("0x로 시작하는 40자리 16진수 주소를 넣어 주세요", "input")
    if not 0 < n <= 200:
        raise LiveError("n 은 1~200", "input")
    say = progress or (lambda s: None)
    started, clock = datetime.now(KST), time.monotonic()
    seconds = {}
    cache = Path(cache_dir or DEFAULT_CACHE)
    if transport is None and not offline:
        transport = Transport(api_key())
    if to_block is None:
        if offline:
            raise LiveError("offline 에는 to_block 이 필요합니다", "input")
        say("기준 블록 확인")
        to_block, to_time = safe_block(transport)
    else:
        to_time = None
    to_hex = hex(to_block)
    v_block = verifier_to_block or to_block

    # 1. 수집 (screen_addresses.fetch 그대로: 캐시 파일이 있으면 다시 받지 않음)
    raw_dir = cache / "screen" / to_hex
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_path = raw_dir / f"{address}.json"
    cached_raw = raw_path.exists()
    if offline:
        if not cached_raw:
            raise LiveError("offline 인데 수집 원문 캐시가 없습니다", "input")
        d = json.loads(raw_path.read_text())
    else:
        client = ScreenClient(transport, to_hex, say)
        say("주소 확인 (EOA 여부)")
        if not cached_raw and code_kind(client.call("eth_getCode", [address, to_hex])) == "contract":
            raise LiveError(CONTRACT_MESSAGE, "contract")
        d = sa.fetch(client, address, raw_dir, eth_back_limit)
    if code_kind(d.get("code")) == "contract":
        raise LiveError(CONTRACT_MESSAGE, "contract")
    seconds["collect"] = round(time.monotonic() - clock, 1)

    # 2. 점수 (screen_addresses.screen -> screen_scoring.apply, 검증기 없이)
    say("점수 계산")
    t = time.monotonic()
    result = sa.screen(address, d)
    if not result["records"]:
        raise LiveError("기준 블록까지 이 주소의 전송 기록이 없어 판정할 수 없습니다"
                        if not (d["out"] or d["in"]) else "송신·수신 공통 구간의 기록이 없어 판정할 수 없습니다", "no_history")
    result["source_sha256"] = file_sha(raw_path)
    seconds["score"] = round(time.monotonic() - t, 1)

    # 3. 직접 근거 검증기 (300개와 같은 --eoa-only 틀, 최근 거래 n건)
    t = time.monotonic()
    say("검증기 거래 목록 수집")
    rpc = Path(rpc_cache or cache / "rpc")
    seen, sample = set(), set()

    def on_call(method, params):
        if method == "eth_getTransactionReceipt" and params[0] in sample and params[0] not in seen:
            seen.add(params[0])
            say(f"검증기 실행 ({len(seen)}/{len(sample)})")

    src = LiveSource(rpc, transport, offline, on_call)
    targets = de.plan_targets(src, [address], raw_dir, "live", v_block, eoa_only=True)
    calls, _ = de.transfer_list(src, "fromAddress", address, v_block, n)  # run() 이 같은 요청을 캐시에서 다시 읽는다
    sample.update(c["hash"] for c in [c for c in calls if c["sender"] == address][:n])
    episodes, frames = de.run(src, targets, n, v_block, progress=None, rules=LIVE_VERIFIER_RULES,
                              miss_as_pending=False)  # offline(테스트)에서 캐시가 빠지면 지금처럼 멈춘다
    direct_doc = dict(verifier=de.version(LIVE_VERIFIER_RULES), generated_at=datetime.now(timezone.utc).isoformat(), to_block=v_block,
                      n_per_target=n, frames=frames, summary=de.summarize(episodes, frames), episodes=episodes,
                      scope="Live screen of one address; atomic one-transaction episodes from receipts; not ground truth.")
    # 3b. 청산 판정기: 청산 이벤트가 있는 거래만 (일괄 처리 liquidation.py 와 같은 함수, 같은 원문 캐시)
    if lq.liquidation_episodes(direct_doc):
        say("청산 판정")
    liq_records = lq.judge_result(src, dict(direct_doc, shared_helpers=de.excluded_shared(episodes)))
    liq_doc = dict(version=lq.VERSION, episodes=liq_records)
    seconds["verify"] = round(time.monotonic() - t, 1)

    # 4. 검증기·청산 판정 결과로 단계 다시 매김 (build_screen_report.assemble 과 같은 호출) 후 화면 행
    say("결과 정리")
    screen_scoring.apply(result, None, direct=direct_doc, liquidation=liq_doc)
    result = json.loads(json.dumps(result))  # 일괄 처리는 results.json 을 거쳐 읽는다
    screen_row = esr.address_row(result, d, dict(file=shown_path(raw_path), sha256=result["source_sha256"]))
    rows = [e for e in episodes if e["frame_address"] == address]
    detail = [e for e in rows if e["status"] in ede.DETAIL_STATUSES]
    tokens = set()
    for e in detail:
        start, legs = ede.cycle_of(e)
        tokens |= {start} | {leg[k] for leg in legs for k in ("token_in", "token_out")}
    token_info = ede.token_meta(None, tokens - {None}, paths=[raw_path])
    direct = ede.address_entry(rows, token_info)
    liquidation = json.loads(json.dumps(elq.address_entry([r for r in liq_records if r["frame_address"] == address])))
    # 거래별 흐름 그래프 (#/screen/<주소> 에서 거래를 펼치면 보이는 그래프). 검증기가 방금 읽은 영수증(캐시)으로
    flow_rows, flow_tokens, _ = edf.rows_of(rows, de.Verifier(src, v_block))
    flows = dict(tokens=edf.token_table(flow_tokens, paths=[raw_path]), rows=flow_rows, hidden=0)
    if not offline:
        out = cache / "direct" / to_hex
        out.mkdir(parents=True, exist_ok=True)
        (out / f"{address}.json").write_text(json.dumps(dict(direct_doc, liquidation=liq_doc), ensure_ascii=False))
    seconds["total"] = round(time.monotonic() - clock, 1)
    meta = dict(
        kind="live_screen", address=address, to_block=to_block, to_block_hex=to_hex,
        to_block_time=to_time.isoformat().replace("+00:00", "Z") if to_time else None,
        verifier_to_block=v_block, computed_at=started.isoformat(timespec="seconds"),
        n_per_target=n, eth_back_limit=eth_back_limit, offline=offline,
        versions=dict(criteria=sa.VERSION, checks=screen_checks.VERSION, scoring=screen_scoring.VERSION, verifier=de.version(LIVE_VERIFIER_RULES),
                      liquidation=lq.VERSION),
        code_sha256=code_sha256(), seconds=seconds,
        requests=dict(total=sum(transport.counts.values()) if transport else 0,
                      http=transport.http_requests if transport else 0,
                      retried=transport.retried if transport else 0,
                      by_method=dict(transport.counts.most_common()) if transport else {},
                      verifier_cache_misses=src.requests),
        cache=dict(screen_raw="hit" if cached_raw else "fetched"),
        sample=len(rows))
    return json.loads(json.dumps(dict(screen_row=screen_row, direct=direct, tokens=token_info, liquidation=liquidation, flows=flows,
                                      meta=meta),
                                 ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("address")
    ap.add_argument("--n", type=int, default=50, help="검증기가 볼 최근 거래 수 (300개와 같은 50)")
    ap.add_argument("--to-block", type=lambda v: int(v, 0), help="종료 블록 (기본: 지금의 safe 블록)")
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--json", type=Path, help="결과 전체를 이 파일에 쓴다")
    args = ap.parse_args()
    try:
        res = screen_address(args.address, n=args.n, to_block=args.to_block, cache_dir=args.cache,
                             progress=lambda s: print("  ·", s, file=sys.stderr, flush=True))
    except LiveError as error:
        sys.exit(f"실패: {error}")
    row, direct, meta = res["screen_row"], res["direct"], res["meta"]
    print(f"{row['address']}  단계 {row['group']} ({row['label']}) · 점수 {row['score']} · 송신 {row['outgoing']}건")
    print("검증기 " + " · ".join(f"{k} {v}" for k, v in direct["counts"].items()) + f" (거래 {direct['transactions']}건)")
    print("청산 판정 " + " · ".join(f"{k} {v}" for k, v in res["liquidation"]["counts"].items())
          + f" (청산 거래 {res['liquidation']['transactions']}건)")
    print(f"기준 블록 {meta['to_block']} ({meta['to_block_time']}) · {meta['seconds']['total']}초 · "
          f"요청 {meta['requests']['total']}건 {meta['requests']['by_method']}")
    if args.json:
        args.json.write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
