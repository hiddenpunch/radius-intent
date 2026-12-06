"""검토 화면의 샌드위치 묶음(#/review/sandwich): 판정기 sandwich-v4 의 제안을 라벨링 후보와 함께 화면 자료로 옮긴다.

사람이 탐색기 원문으로 판단할 수 있는 것만 싣는다 (CHAINS = 이더리움만). Base 후보는 뺀다: 공격자가 피해자를 볼 수
있었는지가 수수료로 추정한 Flashblock 조각에 달려 있고, 그 조각은 Basescan 에 보이지 않는다.
  - 이더리움 후보 53건 (모두 판정기가 샌드위치라고 본 것)
  - 같은 실행의 뒤 거래만 있는 거래(backruns: 피해자 바로 다음에 다른 쪽이 반대 방향으로 거래, 앞 거래 없음) 15건.
    판정기가 아니라고 본 것 가운데 가장 샌드위치에 가까운 것으로, 사람도 아니라고 보는지 확인한다.
    고르는 법: 실행 후보 전체(표본에 안 든 후보 포함)의 거래와 겹치는 것을 빼고 (블록, 피해자 순번, 뒤 순번, 로그 번호)
    순으로 정렬해 random.Random(BACKRUN_SEED).sample 로 BACKRUN_TAKE 건.

입력 (레포 밖, 읽기만):
  <data>/sandwich/review_candidates_v3.json   후보 91건 (sandwich.py --review-candidates 출력, 전체 주소 포함).
                                              후보 집합·순서만 읽는다. v4 도 같은 후보를 찾아 같은 표본이 나온다
  <data>/sandwich/v4/<실행>.json              같은 실행의 v4 결과 (후보마다 제안·근거, 토큰 기호·자릿수, 앞·뒤 사이 거래 수, backruns)
  <data>/sandwich/cache/<체인>                sandwich.py 의 오프라인 캐시: backruns 의 자리 표시 토큰(token0/token1)을 실제 토큰으로
                                              (실행 때 읽어 둔 뒤 거래의 스왑), 토큰 기호·자릿수, 앞 거래가 없다는 확인(블록 영수증)
  mockup-data/review_items.json               Base 토큰 기호·자릿수가 실행 결과에 없을 때만 (공개 자료)
새로 요청하지 않는다 (네트워크 없음, 캐시에 없으면 멈춘다). 토큰 정보가 어디에도 없으면 null 로 두고 화면은 원시 단위로 보인다.

출력 mockup-data/review_sandwich.json (시각을 싣지 않아 같은 입력이면 바이트가 같다):
  번호 S01~ 와 id SW001~ 은 체인(이더리움 먼저)·블록·첫 거래 순번·마지막 거래 순번·case 순으로 매긴다 (뒤 거래만 있는 건이
  후보 사이에 섞인다). 뒤 거래만 있는 건은 앞 거래·되판 비율·사이 거래 수·손익이 없고(null) 제안은 not_sandwich
  (근거 closed_round_trip 미충족 하나: 앞 거래 없음).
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
import random
from pathlib import Path

import evaluate_answer_set as ev
import review_items as ri
import review_labels as rl
import sandwich as sw

VERSION = "review-sandwich-v1"
CANDIDATES = "sandwich/review_candidates_v3.json"
RESULTS = "sandwich/v4"
CACHE = "sandwich/cache"
CHAIN_ORDER = ("eth", "base")
CHAIN_NAME = {"eth": "이더리움", "base": "Base"}
CHAINS = ("eth",)        # 싣는 체인: 사람이 원문으로 순서를 확인할 수 있는 것만 (Base 는 조각 추정에 달려 있어 뺀다)
BACKRUN_RUN, BACKRUN_SEED, BACKRUN_TAKE = "eth_1h", 20261207, 15
NO_FRONT = ("no front leg: no earlier swap in the victim's direction on this market by the back's sender "
            "(same EOA or same non-router contract) in this block; a back-run right after the victim, not a sandwich candidate")


def key_of(run, c):
    """sandwich.review_entry 의 후보 id 와 같은 형식: 실행:블록:앞 로그 번호:뒤 로그 번호."""
    return f"{run}:{c['block']}:{c['front']['log_index']}:{c['back']['log_index']}"


def backrun_key(run, b):
    """뒤 거래만 있는 건의 case: 실행:블록:backrun:피해자 로그 번호:뒤 로그 번호 (같은 거래 쌍이 두 풀에 걸쳐도 다르다)."""
    return f"{run}:{b['block']}:backrun:{b['target']['log_index']}:{b['backrun']['log_index']}"


def backrun_order(b):
    return b["block"], b["target"]["tx_index"], b["backrun"]["tx_index"], b["target"]["log_index"], b["backrun"]["log_index"]


def item_order(it):
    """화면 순서: 체인·블록·첫 거래 순번·마지막 거래 순번·case (후보와 뒤 거래만 있는 건을 가리지 않는다)."""
    return CHAIN_ORDER.index(it["chain"]), it["block"], it["legs"][0]["tx_index"], it["legs"][-1]["tx_index"], it["case"]


def sample_backruns(r, run=BACKRUN_RUN, seed=BACKRUN_SEED, take=BACKRUN_TAKE):
    """-> (고른 backruns, 기록). 실행 후보 전체(표본에 안 든 후보 포함)의 거래와 겹치는 것은 뺀다: 판정기가 샌드위치의 일부로 본
    거래라 '아니라고 본 것'이 아니다."""
    used = {x["tx"] for c in r["candidates"] for x in (c["front"], c["back"], *c["victims"])}
    rows = sorted(r["backruns"], key=backrun_order)
    eligible = [b for b in rows if not {b["target"]["tx"], b["backrun"]["tx"]} & used]
    picked = sorted(random.Random(seed).sample(eligible, take), key=backrun_order)
    return picked, dict(run=run, seed=seed, available=len(rows), overlapping=len(rows) - len(eligible),
                        eligible=len(eligible), taken=len(picked))


def backrun_tokens(src, verifier, b):
    """뒤 거래만 있는 건 하나: 자리 표시 토큰 -> 실제 토큰 ({token0: 0x…, token1: 0x…}, 이미 주소면 그대로). 오프라인 캐시의
    블록 영수증에서 뒤 거래의 스왑을 실제 토큰으로 풀고(sandwich.real_swaps, 실행 때 읽어 둔 것), 그 블록·풀에서 뒤 거래를 보낸
    쪽이 피해자보다 먼저 피해자와 같은 방향으로 거래한 적이 없음(앞 거래 없음)을 확인한다. 어긋나면 멈춘다."""
    block, t, x = b["block"], dict(b["target"], block=b["block"]), dict(b["backrun"], block=b["block"])
    receipts = src.call("eth_getBlockReceipts", [hex(block)])
    real = sw.real_swaps(verifier, next(r for r in receipts if r["transactionHash"].lower() == x["tx"]))[x["log_index"]]
    if (str(real["amount_in"]), str(real["amount_out"])) != (x["amount_in"], x["amount_out"]):
        raise RuntimeError(f"뒤 거래 스왑이 실행 결과와 다르다: {backrun_key(BACKRUN_RUN, b)}")
    swaps, _ = sw.block_swaps(block, receipts)
    front = [s for s in sw.by_market(swaps)[(block, b["market"])] if sw.order(s) < sw.order(t) and sw.same_party(s, x)
             and (s["token_in"], s["token_out"]) == (t["token_in"], t["token_out"])]
    if front:
        raise RuntimeError(f"앞 거래가 있다: {backrun_key(BACKRUN_RUN, b)}")
    return {x["token_in"]: real["token_in"], x["token_out"]: real["token_out"]}


def backrun_entry(case, chain, b, tok, m):
    """뒤 거래만 있는 건 하나 -> 화면 항목 (n·id 없음). tok: 자리 표시 토큰 -> 실제 토큰. 앞 거래·되판 비율·사이 거래 수·
    손익은 없다(null). 제안은 not_sandwich, 근거는 되팖 미충족 하나(앞에서 산 것이 없다)."""
    market, _, pool = b["market"].partition(":")
    real = lambda x: dict(x, token_in=tok[x["token_in"]], token_out=tok[x["token_out"]])
    return dict(
        case=case, chain=chain, block=b["block"], market=m(market), pool=pool or None, kind=b["kind"], detected_by=None,
        closure=None, legs=[leg("victim", real(b["target"]), m), leg("back", real(b["backrun"]), m)], between=None,
        flashblocks=None,
        suggestion=dict(status="not_sandwich", reasons=["closed_round_trip:not_met"],
                        gates=[dict(id="closed_round_trip", status="not_met", detail=NO_FRONT)]),
        profit=None,
    )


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
    cands = [c for c in doc["candidates"] if c["chain"] in CHAINS]
    results, runs, versions, statuses = {}, {}, set(), set()
    for name in sorted({c["run"] for c in cands} | {BACKRUN_RUN}):
        p = d / RESULTS / f"{name}.json"
        results[name] = ev.sha256_file(p)
        r = json.loads(p.read_text(encoding="utf-8"))
        if name == BACKRUN_RUN:
            br = r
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
    backruns, picked = sample_backruns(br)
    chain = br["chain"]
    src = sw.ChainSource(d / CACHE / chain, chain, None, offline=True)
    verifier_rpc = sw.ChainVerifier(src, br["to_block"], sw.CHAINS[chain]["position_manager"])
    toks = [backrun_tokens(src, verifier_rpc, b) for b in backruns]
    legs = [x for c in cands for x in (c["front"], c["back"], *c["victims"])]
    legs += [dict(x, token_in=t[x["token_in"]], token_out=t[x["token_out"]]) for b, t in zip(backruns, toks)
             for x in (b["target"], b["backrun"])]
    seen = ({a.lower() for x in legs for a in (x["eoa"], x["contract"], x["token_in"], x["token_out"]) if a}
            | {c["market"].split(":")[0] for c in cands} | {b["market"].split(":")[0] for b in backruns})
    fallback = json.loads(Path(items_path).read_text(encoding="utf-8"))["tokens"] if Path(items_path).exists() else {}
    rows = [entry(c, runs[c["id"]], m) for c in cands]
    rows += [backrun_entry(backrun_key(BACKRUN_RUN, b), chain, b, t, m) for b, t in zip(backruns, toks)]
    items = [dict(n=f"S{i:02d}", id=f"SW{i:03d}", **it) for i, it in enumerate(sorted(rows, key=item_order), start=1)]
    tokens = token_table(cands, runs, fallback, m)
    for t in sorted({t for x in toks for t in x.values()}):   # 뒤 거래만 있는 건의 토큰: 캐시에 있는 기호·자릿수 (없으면 null)
        if m(t) not in tokens[chain]:
            meta = sw.token_meta(src, t, br["to_block"], sw.CHAINS[chain]["weth"])
            tokens[chain][m(t)] = dict(symbol=meta["symbol"], decimals=meta["decimals"])
    tokens = {ch: dict(sorted(v.items())) for ch, v in tokens.items()}
    by_chain = {ch: sum(it["chain"] == ch for it in items) for ch in CHAIN_ORDER}
    picked["rule"] = (f"{BACKRUN_RUN} 의 backruns {picked['available']}건에서 실행 후보 전체의 거래와 겹치는 {picked['overlapping']}건을 빼고 "
                      f"(블록, 피해자 순번, 뒤 순번, 로그 번호) 순으로 정렬한 {picked['eligible']}건에서 "
                      f"random.Random({BACKRUN_SEED}).sample 로 {picked['taken']}건")
    return dict(
        version=VERSION, verifier=verifier, n=len(items), guide_version=rl.SANDWICH_GUIDE_VERSION,
        labels=list(rl.SANDWICH_LABELS), gates=list(doc["gates"]), statuses=list(statuses.pop()),
        sampling=dict(by_chain=by_chain, candidates=len(cands), backruns=picked,
                      rule=f"이더리움 1시간에서 판정기 {verifier} 가 찾은 후보 가운데 되판 비율이 엄격·근처인 후보는 모두, 느슨한 후보는 "
                           f"정해 둔 수만큼 무작위로 골랐습니다 (시드 {doc['seed']}, {len(cands)}건). 여기에 같은 시간의 '뒤 거래만 있는 거래'"
                           f"(피해자 바로 다음에 다른 쪽이 반대 방향으로 거래했지만 앞 거래가 없음) {picked['taken']}건을 무작위로 더해 "
                           f"블록 순으로 섞었습니다 (시드 {BACKRUN_SEED}). Base 후보는 사람이 원문으로 순서를 확인할 수 없어 뺐습니다"),
        tokens=tokens, items=items,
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
    print(f"items {out['n']} {out['sampling']['by_chain']} (backruns {out['sampling']['backruns']['taken']}) · masked private {out['source']['masked_private']} -> {args.out}")


if __name__ == "__main__":
    main()
