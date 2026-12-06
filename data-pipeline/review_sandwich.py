"""검토 화면의 샌드위치 묶음(#/review/sandwich): 판정기 sandwich-v4 의 제안을 라벨링 후보와 함께 화면 자료로 옮긴다.

입력 (레포 밖, 읽기만):
  <data>/sandwich/review_candidates_v3.json   후보 91건 (sandwich.py --review-candidates 출력, 전체 주소 포함).
                                              후보 집합·순서만 읽는다. v4 도 같은 후보를 찾아 같은 표본이 나온다
  <data>/sandwich/v4/<실행>.json              같은 실행의 v4 결과 (후보마다 제안·근거, 토큰 기호·자릿수, 앞·뒤 사이 거래 수)
  mockup-data/review_items.json               Base 토큰 기호·자릿수가 실행 결과에 없을 때만 (공개 자료)
새로 요청하지 않는다 (네트워크 없음). 토큰 정보가 어디에도 없으면 null 로 두고 화면은 원시 단위로 보인다.

출력 mockup-data/review_sandwich.json (시각을 싣지 않아 같은 입력이면 바이트가 같다):
  번호 S01~ 와 id SW001~ 은 체인(이더리움 먼저)·블록·앞 거래 순번·뒤 거래 순번·후보 id 순으로 매긴다.
  거래마다 순서(앞 → 피해자 → 뒤), 방향과 원시 수량, 같은 풀, 사이 거래 수, Base 추정 Flashblock 조각,
  판정기 제안(v4 실행 결과의 상태·근거 8개·사유)과 손익(참고용, 시작 토큰 원시 단위. 시작 토큰을 ETH 로 환산했으면
  eth 에 wei 단위 값과 환산 근거). 상태 목록은 실행 결과의 summary.verifier.statuses 에서 읽는다.
공개 범위: 비공개 주소(review_items.private_addresses, 무작위 300개 주소는 빼고)는 0x1234…abcd 로 가린다.
  거래 해시는 전체를 싣는다(탐색기 링크).

사용:
  python3 data-pipeline/review_sandwich.py [--data radius-data] [--out mockup-data/review_sandwich.json]
"""
import argparse
import json
from pathlib import Path

import evaluate_answer_set as ev
import review_items as ri
import review_labels as rl

VERSION = "review-sandwich-v1"
CANDIDATES = "sandwich/review_candidates_v3.json"
RESULTS = "sandwich/v4"
CHAIN_ORDER = ("eth", "base")
CHAIN_NAME = {"eth": "이더리움", "base": "Base"}


def key_of(run, c):
    """sandwich.review_entry 의 후보 id 와 같은 형식: 실행:블록:앞 로그 번호:뒤 로그 번호."""
    return f"{run}:{c['block']}:{c['front']['log_index']}:{c['back']['log_index']}"


def order_key(c):
    return (CHAIN_ORDER.index(c["chain"]), c["block"], c["front"]["tx_index"], c["back"]["tx_index"], c["id"])


def leg(role, x, m):
    return dict(role=role, tx=x["tx"], tx_index=x["tx_index"], eoa=m(x["eoa"]), contract=m(x["contract"]) or None,
                token_in=m(x["token_in"]), raw_in=str(x["amount_in"]), token_out=m(x["token_out"]), raw_out=str(x["amount_out"]))


def entry(c, v, m):
    """후보(review_candidates) 하나와 그 실행 결과(v) -> 화면 항목 (n·id 없음). m: 주소 가리기.
    제안(상태·사유·근거)은 실행 결과에서 읽는다(후보 파일의 제안은 v3 것)."""
    market, _, pool = c["market"].partition(":")
    money, eth = v["money"], v.get("gain_eth")
    legs = [leg("front", c["front"], m), *(leg("victim", x, m) for x in c["victims"]), leg("back", c["back"], m)]
    # 조각 번호는 거래 순번으로 정해진다. segments.victims 는 실행 결과의 피해자 스왑 순서라 거래 순번으로 옮긴다
    seg = c["segments"]
    seg_of = {c["front"]["tx_index"]: seg["front"], c["back"]["tx_index"]: seg["back"],
              **{x["tx_index"]: s for x, s in zip(v["victims"], seg["victims"])}}
    return dict(
        case=c["id"], chain=c["chain"], block=c["block"], market=m(market), pool=pool or None, kind=c["kind"],
        detected_by=c["detected_by"], closure=c["closure"], legs=legs,
        between=dict(transactions=v["between"]["transactions"], victims=v["between"]["victim_transactions"],
                     others=v["between"]["other_transactions"]),
        # Base 만: 블록 안 수수료 구간으로 추정한 Flashblock 조각 번호 (victims 는 legs 의 피해자 순서). 이더리움은 조각이 없다
        flashblocks=dict(front=seg["front"], victims=[seg_of[x["tx_index"]] for x in legs[1:-1]], back=seg["back"],
                         block=c["block_segments"]) if c["chain"] == "base" else None,
        suggestion=dict(status=v["status"], reasons=list(v["reasons"]),
                        gates=[dict(id=g, status=v["gates"][g]["status"], detail=v["gates"][g]["detail"])
                               for g in v["gates"]]),
        # 참고용 손익: 시작 토큰(앞에서 내고 뒤에서 받은 토큰) 원시 단위. 실제 토큰을 못 읽었으면 token 이 null.
        # eth: 풀에 ETH 가 없어 시작 토큰을 ETH 로 환산한 경우(규칙 token_gain_eth)만. 가스(와 잰 지급)를 뺀 wei 와 환산 근거
        profit=dict(token=m(money["base_token"]) if money else None, gain_raw=str(c["profit"]["gain_raw"]),
                    gas_wei=money["gas_wei"] if money else None,
                    net_raw=ri.raw_int(money["net_raw"]) if money else None,
                    payout_wei=money["payout_wei"] if money else None,
                    net_after_payout_raw=ri.raw_int(money["net_after_payout_raw"]) if money else None,
                    eth=dict(basis=eth["basis"], net_wei=ri.raw_int(eth["net_wei"]),
                             net_after_payout_wei=ri.raw_int(eth.get("net_after_payout_wei")))
                    if eth and "net_wei" in eth else None),
    )


def token_table(cands, runs, fallback, m):
    """{체인: {토큰: {symbol, decimals}}}. 실행 결과의 base/other 토큰 정보, 없으면 fallback(Base, review_items.json)."""
    out = {ch: {} for ch in CHAIN_ORDER}
    for c in cands:
        money = runs[c["id"]]["money"]
        if not money:
            continue
        for k in ("base", "other"):
            t, meta = money[k + "_token"], money.get(k + "_token_meta") or {}
            if meta.get("symbol") is None or meta.get("decimals") is None:
                meta = (fallback.get(t) if c["chain"] == "base" else None) or meta
            out[c["chain"]][m(t)] = dict(symbol=meta.get("symbol"), decimals=meta.get("decimals"))
    return {ch: dict(sorted(v.items())) for ch, v in out.items()}


def build(data, items_path=ev.ROOT / "mockup-data" / "review_items.json"):
    """-> 화면 자료 dict."""
    d = Path(data)
    cand_path = d / CANDIDATES
    doc = json.loads(cand_path.read_text(encoding="utf-8"))
    cands = sorted(doc["candidates"], key=order_key)
    results, runs, versions, statuses = {}, {}, set(), set()
    for name in sorted({c["run"] for c in cands}):
        p = d / RESULTS / f"{name}.json"
        results[name] = ev.sha256_file(p)
        r = json.loads(p.read_text(encoding="utf-8"))
        versions.add(r["version"])
        statuses.add(tuple(r["summary"]["verifier"]["statuses"]))
        for v in r["candidates"]:
            runs[key_of(name, v)] = v
    if len(versions) != 1:
        raise RuntimeError(f"실행 결과의 판정기 판이 섞였다: {sorted(versions)}")
    if len(statuses) != 1:
        raise RuntimeError(f"실행 결과의 상태 목록이 다르다: {sorted(statuses)}")
    verifier = versions.pop()
    missing = [c["id"] for c in cands if c["id"] not in runs]
    if missing:
        raise RuntimeError(f"실행 결과에 없는 후보 {len(missing)}건: {missing[:3]}")
    public = {l.strip().lower() for l in (d / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
    private = ri.private_addresses(d) - public
    m = ri.masker(private)
    seen = {a.lower() for c in cands for x in [c["front"], c["back"], *c["victims"]]
            for a in (x["eoa"], x["contract"], x["token_in"], x["token_out"]) if a} | {c["market"].split(":")[0] for c in cands}
    fallback = json.loads(Path(items_path).read_text(encoding="utf-8"))["tokens"] if Path(items_path).exists() else {}
    items = []
    for i, c in enumerate(cands, start=1):
        items.append(dict(n=f"S{i:02d}", id=f"SW{i:03d}", **entry(c, runs[c["id"]], m)))
    by_chain = {ch: sum(c["chain"] == ch for c in cands) for ch in CHAIN_ORDER}
    return dict(
        version=VERSION, verifier=verifier, n=len(items), guide_version=rl.SANDWICH_GUIDE_VERSION,
        labels=list(rl.SANDWICH_LABELS), gates=list(doc["gates"]), statuses=list(statuses.pop()),
        sampling=dict(by_chain=by_chain,
                      rule=f"판정기 {verifier} 가 찾은 후보에서 실행마다 되판 비율이 엄격·근처인 후보는 모두, 느슨한 후보는 "
                           f"정해 둔 수만큼 무작위로 골랐습니다 (시드 {doc['seed']}). 이더리움 {by_chain['eth']}건, Base {by_chain['base']}건"),
        tokens=token_table(cands, runs, fallback, m), items=items,
        source=dict(candidates=ev.sha256_file(cand_path), results=results, masked_private=len(seen & private)),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="radius-data 폴더 (기본: 저장소 위쪽 폴더에서 찾음)")
    ap.add_argument("--out", default=str(ev.ROOT / "mockup-data" / "review_sandwich.json"))
    args = ap.parse_args()
    data = Path(args.data) if args.data else next(
        (d / "radius-data" for d in ev.ROOT.parents if (d / "radius-data" / CANDIDATES).is_file()), ev.ROOT.parent / "radius-data")
    out = build(data)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"items {out['n']} {out['sampling']['by_chain']} · masked private {out['source']['masked_private']} -> {args.out}")


if __name__ == "__main__":
    main()
