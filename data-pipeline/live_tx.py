"""거래 한 건을 지금 판정한다 (실시간 거래 분석, #/tx/<해시> 에서 저장된 자료에 없는 거래).

주소 실시간 판정(live_screen.py)과 같은 Alchemy 전송 계층·원문 캐시로:
  영수증 확인(캐시 없이: 없는 거래·확정 전 블록은 캐시에 넣지 않는다)
  -> 직접 근거 검증기(direct_evidence.run_tx_list: 보낸 EOA·호출한 컨트랙트 틀, 같은 블록의 보낸 사람 거래까지 읽는다)
  -> 화면 값(export_direct_evidence.episode_row: 7개 근거·순환·순이익)
  -> 흐름 그래프 자료(export_direct_flows.rows_of, 토큰 기호·자릿수는 token_table 의 고정 블록 eth_call).
판정 코드는 고치지 않고 불러 쓴다. 청산 판정기(liquidation.py)는 돌리지 않는다 (상태 liquidation 은 청산 이벤트가 있다는 뜻).
종료 블록은 거래가 든 블록 (같은 거래는 언제 다시 계산해도 같은 요청·같은 결과).
캐시: <cache>/rpc/responses/ (live_screen 과 같은 곳, 요청 내용으로 주소를 정해 공유).

사용: python3 data-pipeline/live_tx.py 0x<64자리 해시> [--cache DIR] [--json 출력]
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import direct_evidence as de  # noqa: E402
import live_screen as ls  # noqa: E402
from pipeline import integer  # noqa: E402

TX_HASH = re.compile(r"0x[0-9a-f]{64}")
CODE_FILES = ["data-pipeline/direct_evidence.py", "data-pipeline/live_tx.py", "data-pipeline/review_items.py",
              "mockup-data/export_direct_evidence.py", "mockup-data/export_direct_flows.py"]
NOT_FOUND = "이 해시의 거래를 Base 에서 찾지 못했습니다 (아직 처리 전이거나 다른 체인의 거래일 수 있습니다)"
NOT_FINAL = "아직 확정 전(safe 블록 이후)인 거래입니다. 몇 분 뒤 다시 시도해 주세요"


def utc(ts):
    return datetime.fromtimestamp(integer(ts), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def analyze_tx(tx_hash, *, progress=None, cache_dir=None, transport=None, offline=False):
    """거래 한 건의 실시간 판정. 반환 status:
    - 검증기 상태 (arbitrage_validated | liquidation | lp_redemption | hold | not_arbitrage): found=True, final=True
    - not_found (영수증 없음) · not_final (safe 블록 이후): found·final 이 False, message 에 이유. 판정 없음
    found 일 때: tx (기본 값), episode (episode_row 모양 + 사유), flows ({tokens, rows: [줄 1개], hidden}), tokens, meta.
    offline=True 면 네트워크 없이 캐시만 쓴다 (safe 블록 확인 없음)."""
    tx_hash = str(tx_hash).strip().lower()
    if not TX_HASH.fullmatch(tx_hash):
        raise ls.LiveError("0x로 시작하는 64자리 16진수 거래 해시를 넣어 주세요", "input")
    say = progress or (lambda s: None)
    started, clock = datetime.now(ls.KST), time.monotonic()
    cache = Path(cache_dir or ls.DEFAULT_CACHE)
    if transport is None and not offline:
        transport = ls.Transport(ls.api_key())
    src = ls.LiveSource(cache / "rpc", transport, offline)

    def requests():
        return dict(total=sum(transport.counts.values()) if transport else 0,
                    http=transport.http_requests if transport else 0,
                    retried=transport.retried if transport else 0,
                    by_method=dict(transport.counts.most_common()) if transport else {},
                    verifier_cache_misses=src.requests)

    def meta(**extra):
        return dict(kind="live_tx", hash=tx_hash, computed_at=started.isoformat(timespec="seconds"), offline=offline,
                    versions=dict(verifier=de.version(ls.LIVE_VERIFIER_RULES)),
                    seconds=dict(total=round(time.monotonic() - clock, 1)), requests=requests(), **extra)

    # 1. 거래가 있는지·확정됐는지 (캐시 없이 묻는다: 없는 거래·확정 전 영수증은 바뀔 수 있어 캐시에 넣지 않는다)
    safe = None
    if not offline:
        say("거래 확인")
        receipt = transport.call("eth_getTransactionReceipt", [tx_hash])
        if not receipt:
            return dict(found=False, final=False, status="not_found", message=NOT_FOUND, meta=meta())
        safe, _ = ls.safe_block(transport)
        if integer(receipt["blockNumber"]) > safe:
            return dict(found=False, final=False, status="not_final", message=NOT_FINAL,
                        meta=meta(block=integer(receipt["blockNumber"]), safe_block=safe))
    receipt = src.call("eth_getTransactionReceipt", [tx_hash])
    block = integer(receipt["blockNumber"])

    # 2. 직접 근거 검증기 (거래 목록 틀: 보낸 사람의 같은 블록 거래는 블록 원문에서)
    say("검증기 실행")
    t = time.monotonic()
    e = de.run_tx_list(src, [tx_hash], block, progress=None, rules=ls.LIVE_VERIFIER_RULES, miss_as_pending=False)[0]
    blk = src.call("eth_getBlockByNumber", [hex(block), True])  # run_tx_list 가 방금 읽은 블록 (캐시)
    e["timestamp"] = utc(blk["timestamp"])
    tx = next((x for x in blk["transactions"] if x["hash"].lower() == tx_hash), {})
    verify_s = round(time.monotonic() - t, 1)

    # 3. 흐름 그래프 (주소 실시간 판정의 거래 줄과 같은 함수) + 토큰 기호·자릿수
    say("결과 정리")
    rows, flow_tokens, _ = ls.edf.rows_of([e], de.Verifier(src, block))
    start, legs = ls.ede.cycle_of(e)
    tokens = flow_tokens | {start} | {leg[k] for leg in legs for k in ("token_in", "token_out")}
    token_info = ls.edf.token_table(tokens - {None}, src)
    episode = dict(ls.ede.episode_row(e, token_info), reasons=e["reasons"])
    fee_wei = e["gas"]["fee_wei"]
    classified = de.classify_logs(receipt["logs"])
    basics = dict(hash=tx_hash, block=block, tx_index=e["tx_index"], time=e["timestamp"], **{"from": e["eoa"]}, to=e["contract"],
                  success=integer(receipt["status"]) == 1, value_eth=ls.ede.units(integer(tx.get("value") or "0x0"), 18),
                  gas_fee_wei=fee_wei, gas_fee_eth=ls.ede.units(fee_wei, 18),
                  token_transfers=len(classified["transfers"]), swaps=len(e["swaps"]) + len(e["vault_swaps"]),
                  logs=len(receipt["logs"]))
    out = dict(found=True, final=True, status=e["status"], tx=basics, episode=episode,
               flows=dict(tokens=token_info, rows=rows, hidden=0), tokens=token_info,
               meta=meta(block=block, safe_block=safe, verifier_seconds=verify_s,
                         code_sha256={f: ls.file_sha(ls.ROOT / f) for f in CODE_FILES if (ls.ROOT / f).exists()}))
    return json.loads(json.dumps(out, ensure_ascii=False))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("hash")
    ap.add_argument("--cache", type=Path, default=ls.DEFAULT_CACHE)
    ap.add_argument("--json", type=Path, help="결과 전체를 이 파일에 쓴다")
    args = ap.parse_args()
    try:
        res = analyze_tx(args.hash, cache_dir=args.cache, progress=lambda s: print("  ·", s, file=sys.stderr, flush=True))
    except ls.LiveError as error:
        sys.exit(f"실패: {error}")
    m = res["meta"]
    if not res["found"]:
        print(f"{res['status']}: {res['message']}")
    else:
        tx, ep = res["tx"], res["episode"]
        print(f"{tx['hash']}  {res['status']} · 블록 {tx['block']} ({tx['time']}) · 가스 {tx['gas_fee_eth']} ETH")
        print("근거 " + " · ".join(f"{g['id']} {g['status']}" for g in ep["gates"]) + f" · 사유 {ep['reasons']}")
        print(f"순이익 {ep['money']['net']} {ep['money']['unit']}")
    print(f"{m['seconds']['total']}초 · 요청 {m['requests']['total']}건 {m['requests']['by_method']}")
    if args.json:
        args.json.write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
