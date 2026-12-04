"""#/verify 화면의 기대값을 원본에서 따로 계산한다 (시스템 코드와 독립).

사용: python3 mockup-data/verify_expected.py [출력 경로]
기본 출력은 이 폴더의 verify_expected.json.

독립성 규칙
- 파이프라인 모듈(criteria_v2, link_candidates, apply_criteria, screen_* , build_packs 등)과
  rules.js 를 import·호출·실행하지 않는다. 표준 라이브러리만 쓴다 (test_verify_expected.py 가 소스를 검사).
- 시스템 출력(criteria_case_results.json, screen_review.json)은 읽지 않는다. 화면(68-verify.js)이
  여기 적힌 경로로 시스템 출력을 찾아 대조한다.
- 기준값은 screen_checks.py·screen_scoring.py·rules.js·criteria_v2.py 에 문서화된 값을
  아래 상수로 옮겨 적었다. 코드는 같은 정의를 별도로 다시 쓴 것이다.

원본
- 레포: data-pipeline/criteria_case_inputs.json (증거 DB 내보내기), pokt_evidence.json (블록 헤더·잔고 RPC 원문),
  pokt_competing_buy.json (Blockscout 거래·로그 원문), pokt_link_evidence.json (동일 자산 조사 기록)
- 레포 밖: radius-data/random300/ (review-v3/raw, selected-v4/raw: 주소별 Alchemy 전송 원문, addresses.txt, selected10.txt)
  radius-data/direct_evidence/random300_v3/results.json (직접 근거 검증기 v3 결과: 단계의 아비트라지 승격 입력. 원문과 같은 입력으로만 읽고,
  승격 규칙은 여기서 따로 쓴다. 이 파일이 없으면 승격 없이 점수 단계만 계산한다)
  없으면 그 원본이 필요한 검사는 커밋된 verify_expected.json 값을 그대로 쓴다. 그때 검사마다
  recomputed=false 와 원래 계산 시각(computed_at)을 남기고, 화면은 '저장된 기대값 재사용'으로 표시한다.

재생성 순서(분석 코드가 바뀌었을 때)는 VERIFY.md. meta.generator_sha256 은 이 파일의 SHA-256 이며,
test_verify_expected.py 가 현재 파일과 다르면 다시 실행하라고 실패한다.

이 검증은 구현이 규칙대로 동작하는지 확인한다. 실제 차익거래 전략인지(정답)는 담당자 라벨 확보 후 따로 평가한다.
"""
import hashlib
import json
import math
import pathlib
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from fractions import Fraction as F

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parent
DP = REPO / "data-pipeline"
OUT = HERE / "verify_expected.json"
VERSION = "verify-expected-v1"

# ── 문서화된 규칙 (출처 파일의 상수를 옮겨 적음, 함수 호출 아님) ──
# criteria_v2.py THRESHOLDS · CRITERIA_v2.md 2·3절
LINK_WINDOW = 300
QTY_TOLERANCE = F(1, 10)
MAX_RESIDUAL = F(3, 100)
MIN_GAP_SHARE = F(7, 10)
MAX_INTERVAL = 300
EVIDENCE_KEYS = ("same_subject", "same_asset", "opposite_sides_distinct_markets",
                 "alternative_explanations_reviewed", "cash_flows_reconciled", "candidate_link")
# screen_checks.py THRESHOLDS · rules.js roundtrip/allday
SCREEN_RULES = dict(daily_peak=100, concentration_min_out=20, concentration_share=0.8,
                    allday_min_out=50, allday_days=7, allday_evenness=0.9,
                    trade_count=30, trade_balance=0.35, trade_switch_rate=0.5)
# screen_scoring.py DEFAULT · ENTRYPOINTS
WEIGHTS = dict(activity=1, concentration=1, alternating_trades=1)
SCORE_THRESHOLD = 2
ENTRYPOINTS = {"0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789", "0x0000000071727de22e5e9d8baf0edac6f37da032",
               "0x4337084d9e255ff0702461cf8895ce9e3b5ff108"}
# screen_addresses.py BASE_ASSETS (WETH·USDC·USDbC): 매수·매도 방향의 기준 자산
BASE_ASSETS = {"0x4200000000000000000000000000000000000006", "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",
               "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca"}

# ── POKT 사례 상수 (거래 해시·주소는 제보·원문에 적힌 값) ──
TRADER = "0xbcf1d8f8e1b11a85c99d780fc2ed2a42eda7a047"
BUY_A = "0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9"
SELL = "0xf97bdad11ec2e641d928a7ff4223b96fba5f579674ec2be748ba0c3764c948fe"
BUY_B = "0x88e0332df04150d8ded8bf31794c87c9d85f48d272fb3e202b93e7513323a0d9"
WPOKT = "0x67f4c72a50f8df6487720261e188f2abe83f57d7"   # Ethereum
POKT = "0x764a726d9ced0433a8d7643335919deb03a9a935"    # Base
WETH_ETH = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"
TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
# WPOKT·POKT 를 내보낸 풀 주소 → 가격 스냅샷의 시장 이름 (V2 페어 · V4 PoolManager · Base V3 풀)
POOL_MARKET = {"0xa7fd8ff8f4cada298286d3006ee8f9c11e2ff84e": "eth:wpokt-weth:univ2",
               "0x000000000004444c5dc75cb358380d2e3de08a90": "eth:wpokt-usdt:univ4",
               "0x32bb4ad5fed77f7abf97d1435f8d6aaae59aa64e": "base:weth-pokt:univ3"}
POKT_CASE = f"cross_chain:{BUY_A}:{SELL}"

RADIUS_REL = pathlib.Path("radius-data") / "random300"


def find_radius():
    # 워크트리(.claude/worktrees/…)에서도 원래 체크아웃의 radius-data 를 찾는다 (절대 경로).
    for base in (REPO, *REPO.parents):
        if (base / RADIUS_REL / "addresses.txt").exists():
            return base / RADIUS_REL
    return None


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def src(path):
    rel = path.relative_to(REPO) if REPO in path.parents else pathlib.Path(*path.parts[path.parts.index("radius-data"):])
    return dict(file=str(rel), sha256=sha(path))


def fs(v):
    """정확한 분수는 문자열로 (시스템 출력과 같은 'a/b' 표기)."""
    return None if v is None else str(F(v))


def spec(name, label, path, cmp="eq", fmt="raw", src_="criteria", key=False, tol=None, sum_paths=None):
    s = dict(name=name, label=label, src=src_, path=path, cmp=cmp, fmt=fmt)
    if key:
        s["key"] = True
    if tol is not None:
        s["tol"] = tol
    if sum_paths:
        s["sum_paths"] = sum_paths
    return s


def check(cid, group, feature, case, method, inputs, specs, items, link=None, refs=(), note=None, tolerance=None):
    c = dict(id=cid, group=group, feature=feature, case=case, method=method, inputs=inputs,
             field_specs=specs, items=items, link=link, refs=list(refs))
    if note:
        c["note"] = note
    if tolerance:
        c["tolerance"] = tolerance
    return c


def excluded(cid, group, feature, case, reason, refs=()):
    return dict(id=cid, group=group, feature=feature, case=case, excluded=True, reason=reason,
                method="원본 미보유로 제외", inputs=[], field_specs=[], items=[], link=None, refs=list(refs))


def one(expected, base=""):
    return [dict(key="", base=base, expected=expected)]


def case_path(case_id):
    return f"/cases/[case_id={case_id}]"


# ───────────────────────────── a·b·d·e: 판정 사례 ─────────────────────────────

def load_repo_sources():
    paths = dict(inputs=DP / "criteria_case_inputs.json", evidence=DP / "pokt_evidence.json",
                 competing=DP / "pokt_competing_buy.json", link=DP / "pokt_link_evidence.json")
    docs = {k: json.loads(p.read_text(encoding="utf-8")) for k, p in paths.items()}
    return docs, {k: src(p) for k, p in paths.items()}


def raw_chain_facts(ev):
    """pokt_evidence.json 의 RPC 원문: 블록 헤더(번호·해시·시각·거래 목록)와 잔고 조회."""
    blocks, balances, decimals = {}, {}, {}
    for c in ev["calls"]:
        if c.get("result") is None:
            continue
        if c["method"] == "eth_getBlockByNumber":
            r = c["result"]
            blocks[(c["chain_id"], int(r["number"], 16))] = dict(
                hash=r["hash"], timestamp=int(r["timestamp"], 16), txs=[h.lower() for h in r["transactions"]])
        elif c["method"] == "eth_call":
            call = c["params"][0]
            data, token = call["data"], call["to"].lower()
            if data == "0x70a08231" + "0" * 24 + TRADER[2:]:
                balances[(c["chain_id"], token, int(c["block_tag"], 16))] = int(c["result"], 16)
            elif data == "0x313ce567":
                decimals[(c["chain_id"], token)] = int(c["result"], 16)
    return blocks, balances, decimals


def locate(blocks, chain, tx):
    hits = [(n, b) for (ch, n), b in blocks.items() if ch == chain and tx in b["txs"]]
    if len(hits) != 1:
        raise ValueError(f"block header for {tx} not found exactly once")
    n, b = hits[0]
    return dict(block=n, block_hash=b["hash"], timestamp=b["timestamp"], index=b["txs"].index(tx))


def competing_buy_raw(doc):
    """Blockscout 거래·로그 원문에서 경쟁 매수의 시각·상태·송신자·트레이더 WPOKT 순수령량."""
    tx, logs = doc["transaction"], doc["logs"]["items"]
    received, used = 0, []
    for log in logs:
        topics = [t for t in log["topics"] if t]
        if log["address"]["hash"].lower() != WPOKT or not topics or topics[0] != TRANSFER_TOPIC or len(topics) != 3:
            continue
        frm, to, amount = "0x" + topics[1][-40:], "0x" + topics[2][-40:], int(log["data"], 16)
        delta = (to.lower() == TRADER) * amount - (frm.lower() == TRADER) * amount
        if delta:
            received += delta
            used.append(log["index"])
    when = int(datetime.fromisoformat(tx["timestamp"].replace("Z", "+00:00")).timestamp())
    return dict(hash=tx["hash"].lower(), block=tx["block_number"], timestamp=when, status=tx["status"],
                sender=tx["from"]["hash"].lower(), received_raw=received, log_indices=used,
                logs_complete=bool(doc["logs"].get("exhausted")))


def tx_gas(tx):
    """가스비 (ETH): gas_used × gas_price + L1 수수료. Base 인데 L1 수수료가 없으면 산출 불가."""
    if tx["gas_used"] is None or tx["gas_price_raw"] is None or (tx["chain_id"] == 8453 and tx["l1_fee_raw"] is None):
        return None
    return F(int(tx["gas_used"]) * int(tx["gas_price_raw"]) + int(tx["l1_fee_raw"] or 0), 10 ** 18)


def pokt_episode(docs):
    """POKT 에피소드의 다리·후보·손익을 원본에서 직접 계산한다."""
    inp = docs["inputs"]
    blocks, balances, decimals = raw_chain_facts(docs["evidence"])
    buy_at, sell_at = locate(blocks, 1, BUY_A), locate(blocks, 8453, SELL)
    dec_e, dec_b = decimals[(1, WPOKT)], decimals[(8453, POKT)]
    # 트레이더 잔고 변화 (블록 직전 → 블록) = 그 블록에서 받은·보낸 수량
    bought_raw = balances[(1, WPOKT, buy_at["block"])] - balances[(1, WPOKT, buy_at["block"] - 1)]
    sold_raw = balances[(8453, POKT, sell_at["block"] - 1)] - balances[(8453, POKT, sell_at["block"])]
    before = sorted(b for (ch, tok, b) in balances if ch == 8453 and tok == POKT and b < sell_at["block"])
    inventory_unchanged = len({balances[(8453, POKT, b)] for b in before}) == 1
    b_raw = competing_buy_raw(docs["competing"])

    # 다리: 증거 DB 내보내기의 Transfer 로 시장별 수량, ETH 대가는 거래 값·내부 ETH 수령으로
    tr = [t for t in inp["transfers"] if t["tx_hash"] in (BUY_A, SELL)]
    to_trader = [t for t in tr if t["tx_hash"] == BUY_A and t["token"] == WPOKT and t["recipient"] == TRADER]
    router = to_trader[0]["sender"]
    per_pool = Counter()
    for t in tr:
        if t["tx_hash"] == BUY_A and t["token"] == WPOKT and t["recipient"] == router and t["sender"] in POOL_MARKET:
            per_pool[t["sender"]] += int(t["amount_raw"])
    weth_amt = Counter()  # 풀로 직접 들어간 WETH
    for t in tr:
        if t["tx_hash"] == BUY_A and t["token"] == WETH_ETH:
            weth_amt[t["recipient"]] += int(t["amount_raw"])
    txs = {(t["chain_id"], t["hash"]): t for t in inp["transactions"]}
    paid = F(int(txs[(1, BUY_A)]["value_raw"]), 10 ** 18)
    report = next(r for r in inp["reports"] if r["case_id"] == POKT_CASE)
    native = report["native_transfers"]
    refund = int(native["1"]["incoming_internal_wei"])
    received = F(int(native["8453"]["incoming_internal_wei"]), 10 ** 18)
    sold_out = [t for t in tr if t["tx_hash"] == SELL and t["token"] == POKT and t["sender"] == TRADER]
    legs = []
    v2 = "0xa7fd8ff8f4cada298286d3006ee8f9c11e2ff84e"
    for pool, q in sorted(per_pool.items(), key=lambda x: POOL_MARKET[x[0]]):
        # V2 다리는 그 페어로 직접 들어간 WETH, V4 다리는 나머지(WETH→USDT 경유 경로 전체)
        value = F(weth_amt.get(pool, 0), 10 ** 18) if pool == v2 else paid - F(refund, 10 ** 18) - F(weth_amt.get(v2, 0), 10 ** 18)
        legs.append(dict(market=POOL_MARKET[pool], side="buy", q=F(q, 10 ** dec_e), value=value, time=buy_at["timestamp"]))
    legs.append(dict(market="base:weth-pokt:univ3", side="sell", q=F(sum(int(t["amount_raw"]) for t in sold_out), 10 ** dec_b),
                     value=received, time=sell_at["timestamp"]))

    bought, sold = sum(l["q"] for l in legs if l["side"] == "buy"), sum(l["q"] for l in legs if l["side"] == "sell")
    matched, t0 = min(bought, sold), min(l["time"] for l in legs)
    pts = {(p["market"], p["time"]): p for p in inp["prices"][0]["points"]}
    px = lambda m, t, side: F(pts[(m, t)]["ask_eth" if side == "buy" else "bid_eth"])
    gap = tim = exe = F(0)
    for l in legs:
        k = matched / (bought if l["side"] == "buy" else sold)
        s = 1 if l["side"] == "sell" else -1
        q, v = l["q"] * k, l["value"] * k
        gap += s * q * px(l["market"], t0, l["side"])
        tim += s * q * (px(l["market"], l["time"], l["side"]) - px(l["market"], t0, l["side"]))
        exe += s * (v - q * px(l["market"], l["time"], l["side"]))
    # 총손익은 가격 없이: 매칭 수량 기준 받은 ETH − 낸 ETH
    gross = sum(l["value"] for l in legs if l["side"] == "sell") * matched / sold - \
        sum(l["value"] for l in legs if l["side"] == "buy") * matched / bought
    if gap + tim + exe != gross:
        raise ValueError("independent decomposition does not sum to gross")
    gas = tx_gas(txs[(1, BUY_A)]) + tx_gas(txs[(8453, SELL)])
    swing = abs(gap) + abs(tim)
    interval = max(l["time"] for l in legs) - t0
    ratio = (bought - sold) / max(bought, sold)

    # 후보: 같은 매도를 두고 경쟁하는 매수 A(16초)·B(148초)
    cands = {}
    for name, h, qraw, when in [("A", BUY_A, bought_raw, buy_at["timestamp"]), ("B", BUY_B, b_raw["received_raw"], b_raw["timestamp"])]:
        bq, sq = F(qraw, 10 ** dec_e), F(sold_raw, 10 ** dec_b)
        iv = max(when, sell_at["timestamp"]) - min(when, sell_at["timestamp"])
        err = abs(bq - sq) / max(bq, sq)
        cands[name] = dict(tx=h, bought=bq, sold=sq, interval=iv, error=err,
                           eligible=iv <= LINK_WINDOW and err <= QTY_TOLERANCE, residual_ok=err <= MAX_RESIDUAL)
    dom = lambda a, b: a["interval"] <= b["interval"] and a["error"] <= b["error"] and (a["interval"], a["error"]) != (b["interval"], b["error"])
    for n, c in cands.items():
        rivals = [r for m, r in cands.items() if m != n and r["eligible"]]
        c["selected"] = c["eligible"] and all(dom(c, r) for r in rivals)
    for n, c in cands.items():
        rivals = [r for m, r in cands.items() if m != n and r["eligible"]]
        c["reason"] = (("only_candidate" if not rivals else "closer_in_time_and_quantity") if c["selected"] else
                       "alternative_selected" if any(r["selected"] for r in rivals) else "ambiguous")
    same_subject = all(txs[k]["sender"] == TRADER for k in [(1, BUY_A), (8453, SELL)])
    cash_ok = all(v["internal_calls_complete"] for v in native.values())
    return dict(buy_at=buy_at, sell_at=sell_at, dec=(dec_e, dec_b), bought_raw=bought_raw, sold_raw=sold_raw,
                inventory_unchanged=inventory_unchanged, b_raw=b_raw, legs=legs, matched=matched,
                bought=bought, sold=sold, gap=gap, time=tim, execution=exe, gross=gross, gas=gas,
                net=gross - gas, share=max(gap, F(0)) / swing if swing else None, interval=interval, ratio=ratio,
                paid=paid, received=received, cands=cands, same_subject=same_subject, cash_ok=cash_ok,
                same_asset=docs["link"]["findings"]["same_asset"], router=router)


def single_tx_case(inp, report):
    """Atomic·비교 사례: 증거 DB 내보내기의 스왑·Transfer·거래 행에서 직접 계산."""
    h = report["case_id"].split(":")[-1]
    tx = next(t for t in inp["transactions"] if t["chain_id"] == 8453 and t["hash"] == h)
    swaps = [s for s in inp["swaps"] if s["chain_id"] == 8453 and s["tx_hash"] == h]
    ins, outs = {s["token_in"] for s in swaps}, {s["token_out"] for s in swaps}
    both = ins & outs
    if report["kind"] == "atomic_candidate":
        # 한 스왑에서 내고 다른 스왑에서 받은 토큰 중 정산 토큰(정산 계정에 남은 토큰)이 아닌 쪽이 자산
        flow = report["flow"]
        settle_acct = flow["settlement_participants"][0]
        moved = [t for t in inp["transfers"] if t["tx_hash"] == h]
        net = Counter()
        for t in moved:
            if t["recipient"] == settle_acct:
                net[t["token"]] += int(t["amount_raw"])
            if t["sender"] == settle_acct:
                net[t["token"]] -= int(t["amount_raw"])
        settle_tokens = [k for k, v in net.items() if v]
        asset = next(iter(both - set(settle_tokens)))
        quote = settle_tokens[0]
    else:
        asset, quote, net, settle_acct = (next(iter(ins)) if len(ins) == 1 else None), None, None, None
    sell_q = sum(int(s["amount_in_raw"]) for s in swaps if s["token_in"] == asset)
    buy_q = sum(int(s["amount_out_raw"]) for s in swaps if s["token_out"] == asset)
    matched = min(buy_q, sell_q)
    sides = {"sell" if s["token_in"] == asset else "buy" for s in swaps}
    markets = {s["pool"] for s in swaps}
    res = dict(tx=h, asset=asset, quote=quote, bought=buy_q, sold=sell_q, matched=matched,
               ratio=F(buy_q - sell_q, max(buy_q, sell_q)), interval=0, gas=tx_gas(tx),
               sides=sides, distinct=len(markets) > 1, swaps=len(swaps))
    if report["kind"] == "atomic_candidate":
        got = sum(int(s["amount_out_raw"]) for s in swaps if s["token_in"] == asset)
        spent = sum(int(s["amount_in_raw"]) for s in swaps if s["token_out"] == asset)
        res["gross"] = F(got) * F(matched, sell_q) - F(spent) * F(matched, buy_q)
        res["settle_delta"] = net[quote]
        res["settle_acct"] = settle_acct
        if res["gross"] != net[quote]:
            raise ValueError("swap gross differs from settlement account delta: " + h)
    return res


def expected_checks(numeric, evidence):
    """criteria_v2 의 판정 순서를 문서(CRITERIA_v2.md)대로: 수치 None=대기, 근거 True 가 아니면 보류."""
    passed = dict(numeric)
    passed.update(evidence)
    pending = sorted(k for k, v in passed.items() if v is None)
    failed = sorted(k for k, v in passed.items() if v is False)
    nums = [v for k, v in numeric.items()]
    rule = "not_met" if False in nums else "pending" if None in nums else "met"
    complete = all(evidence[k] is True for k in evidence)
    status = "hold" if not complete or rule == "pending" else "arbitrage_candidate" if rule == "met" else "criteria_not_met"
    return dict(status=status, rule_status=rule, pending=pending, failed=failed)


def criteria_checks(docs, srcs):
    inp = docs["inputs"]
    p = pokt_episode(docs)
    cp = case_path(POKT_CASE)
    sel = cp + "/observations/candidate_selection"
    S_in, S_ev, S_cb, S_ln = srcs["inputs"], srcs["evidence"], srcs["competing"], srcs["link"]
    out = []
    A, B = p["cands"]["A"], p["cands"]["B"]
    cand_specs = [spec("interval", "매수·매도 간격(초)", "/interval_seconds", fmt="int", key=True),
                  spec("error", "수량 차이 비율 |매수−매도|/큰 쪽", "/quantity_error_ratio", "frac", "pct", key=True),
                  spec("bought", "매수 수량 (POKT)", "/bought_quantity", "frac", "frac"),
                  spec("sold", "매도 수량 (POKT)", "/sold_quantity", "frac", "frac"),
                  spec("residual_ok", "잔여 3% 이내", "/residual_within_limit", fmt="bool"),
                  spec("selected", "선택 여부", "/selected", fmt="bool", key=True),
                  spec("reason", "선택 사유 코드", "/selection_reason", fmt="text", key=True)]
    for n, c, raw_src in [("A", A, [S_ev]), ("B", B, [S_ev, S_cb])]:
        out.append(check(
            f"a.pokt.candidate_{n.lower()}", "a", "후보 선택", f"POKT 후보 {n} · Ethereum {c['tx'][:10]}… → Base {SELL[:10]}…",
            "원문 블록 시각 차이와 원문 잔고·로그 수량으로 간격·수량 차이를 계산하고, 같은 매도를 쓰는 후보끼리 두 지표 모두 작거나 같고 하나는 작은 쪽만 선택(지배 관계)",
            raw_src, cand_specs,
            one(dict(interval=c["interval"], error=fs(c["error"]), bought=fs(c["bought"]), sold=fs(c["sold"]),
                     residual_ok=c["residual_ok"], selected=c["selected"], reason=c["reason"]),
                base=f"{sel}/candidates/[transactions*={c['tx']}]"),
            link=POKT_CASE, refs=[POKT_CASE], tolerance="정확한 분수 비교 · 허용오차 0"))
    out.append(check(
        "a.pokt.no_double_link", "a", "후보 선택", f"POKT 매도 {SELL[:10]}… 중복 연결 없음",
        "같은 매도를 공유하는 후보 중 선택된 것이 정확히 1개인지 (A·B 지배 관계 결과 집계), 연결 근거 조건은 선택된 후보가 이 사례의 쌍이면 통과",
        [S_ev, S_cb],
        [spec("selected_count", "선택된 후보 수", sel + "/selected_count", fmt="int", key=True),
         spec("ambiguous_count", "보류(동률·상충) 후보 수", sel + "/ambiguous_count", fmt="int"),
         spec("candidates", "비교한 후보 수", sel + "/candidates", "len", "int"),
         spec("candidate_link", "연결 근거 조건 (candidate_link)", cp + "/evidence/candidate_link", fmt="bool", key=True)],
        one(dict(selected_count=sum(c["selected"] for c in p["cands"].values()),
                 ambiguous_count=sum(c["reason"] == "ambiguous" for c in p["cands"].values()),
                 candidates=sum(c["eligible"] for c in p["cands"].values()), candidate_link=A["selected"])),
        link=POKT_CASE, refs=[POKT_CASE]))

    # b. 손익
    legs = {l["market"]: l for l in p["legs"]}
    m = cp + "/metrics"
    out.append(check(
        "b.pokt.pnl", "b", "손익 계산", "POKT · Ethereum 매수 → Base 매도",
        "Transfer 수량(소수 6자리)·거래 ETH·내부 ETH 수령·가격 스냅샷(ask/bid)으로 매칭 수량 기준 가격차·시간·실행 성분을 분수로 계산, 총손익은 가격 없이 받은 ETH − 낸 ETH, 가스비는 gas_used×gas_price+L1 수수료",
        [S_in, S_ev],
        [spec("matched", "매칭 수량 (POKT)", m + "/matched_quantity", "frac", "frac"),
         spec("q_v2", "매수 수량 · V2", cp + "/legs/[market=eth:wpokt-weth:univ2]/quantity", "frac", "frac"),
         spec("q_v4", "매수 수량 · V4", cp + "/legs/[market=eth:wpokt-usdt:univ4]/quantity", "frac", "frac"),
         spec("q_sell", "매도 수량 · Base", cp + "/legs/[market=base:weth-pokt:univ3]/quantity", "frac", "frac"),
         spec("paid", "매수에 낸 ETH (다리 합)", None, "frac", "frac", sum_paths=[cp + "/legs/[market=eth:wpokt-weth:univ2]/value", cp + "/legs/[market=eth:wpokt-usdt:univ4]/value"]),
         spec("v_v2", "V2 다리 대가 ETH", cp + "/legs/[market=eth:wpokt-weth:univ2]/value", "frac", "frac"),
         spec("received", "매도로 받은 ETH", cp + "/legs/[market=base:weth-pokt:univ3]/value", "frac", "frac"),
         spec("gap", "가격차 성분 (ETH)", m + "/price_gap_pnl", "frac", "frac", key=True),
         spec("time", "시간 경과 성분 (ETH)", m + "/time_pnl", "frac", "frac"),
         spec("execution", "실행 성분 (ETH)", m + "/execution_pnl", "frac", "frac"),
         spec("gross", "총손익 (ETH)", m + "/gross_pnl", "frac", "frac", key=True),
         spec("sum", "성분 합 (시스템 세 성분의 합)", None, "frac", "frac", key=True, sum_paths=[m + "/price_gap_pnl", m + "/time_pnl", m + "/execution_pnl"]),
         spec("share", "가격차 성분 비중", m + "/price_gap_share", "frac", "pct"),
         spec("gas", "가스비 (ETH)", cp + "/observations/gas_cost_eth", "frac", "frac"),
         spec("net", "순손익 (가스비 후, ETH)", cp + "/decision/matched_net_pnl", "frac", "frac", key=True),
         spec("interval", "간격(초)", m + "/trade_interval_seconds", fmt="int"),
         spec("ratio", "순포지션 변화 비율", m + "/net_position_change_ratio", "frac", "pct")],
        one(dict(matched=fs(p["matched"]), q_v2=fs(legs["eth:wpokt-weth:univ2"]["q"]), q_v4=fs(legs["eth:wpokt-usdt:univ4"]["q"]),
                 q_sell=fs(legs["base:weth-pokt:univ3"]["q"]), paid=fs(p["paid"]), v_v2=fs(legs["eth:wpokt-weth:univ2"]["value"]),
                 received=fs(p["received"]), gap=fs(p["gap"]), time=fs(p["time"]), execution=fs(p["execution"]),
                 gross=fs(p["gross"]), sum=fs(p["gross"]), share=fs(p["share"]), gas=fs(p["gas"]), net=fs(p["net"]),
                 interval=p["interval"], ratio=fs(p["ratio"]))),
        link=POKT_CASE, refs=[POKT_CASE], tolerance="정확한 분수 비교 · 허용오차 0",
        note="성분 합 = 총손익은 기대값 쪽에서 분수로 확인(다르면 생성 중단). 시스템 쪽은 세 성분을 더해 총손익 기대값과 비교한다."))

    singles = []
    for report in inp["reports"]:
        if report["kind"] == "cross_chain_seed":
            continue
        r = single_tx_case(inp, report)
        singles.append((report, r))
        if report["kind"] != "atomic_candidate":
            continue
        cpa = case_path(report["case_id"])
        unit = r["quote"]
        out.append(check(
            f"b.atomic.{r['tx'][:10]}", "b", "손익 계산", f"Atomic · {r['tx'][:10]}…",
            "스왑 로그의 원시 수량으로 매칭 수량·총손익(매도로 받은 정산 토큰 − 매수에 낸 정산 토큰)을 정수로 계산하고, 정산 계정의 Transfer 순증가와 같은지 교차 확인",
            [S_in],
            [spec("matched", "매칭 수량 (자산 원시 단위)", cpa + "/metrics/matched_quantity", "frac", "int"),
             spec("gross", "총손익 (정산 토큰 원시 단위)", cpa + "/metrics/gross_pnl", "frac", "int", key=True),
             spec("settle", "정산 계정 토큰 순증가", f"{cpa}/observations/settlement_token_deltas_raw/{r['settle_acct']}/{unit}", "frac", "int", key=True),
             spec("time", "시간 경과 성분", cpa + "/metrics/time_pnl", "frac", "int"),
             spec("gas", "가스비 (ETH)", cpa + "/observations/gas_cost_eth", "frac", "frac"),
             spec("net", "순손익 (단위가 달라 산출 안 함)", cpa + "/decision/matched_net_pnl", "frac", "frac", key=True)],
            one(dict(matched=str(r["matched"]), gross=fs(r["gross"]), settle=str(r["settle_delta"]), time="0",
                     gas=fs(r["gas"]), net=None)),
            link=report["case_id"], refs=[report["case_id"]], tolerance="정수·분수 정확 비교 · 허용오차 0",
            note="가스비는 ETH, 손익은 정산 토큰(USDC) 원시 단위라 같은 단위 환산 없이는 순손익을 내지 않는 것이 기대값. 가격차 성분은 거래 직전 동적 수수료 미확보로 계산 대상 아님."))

    # d. 보류 처리 (판정 사례 7건)
    hold_specs = [spec("status", "최종 상태", "/decision/status", fmt="text", key=True),
                  spec("rule_status", "수치 조건 상태", "/decision/rule_status", fmt="text"),
                  spec("pending", "검증 대기 조건", "/decision/pending", "set", "list", key=True),
                  spec("failed", "미충족 조건", "/decision/failed", "set", "list", key=True)]
    hold_method = ("수치 조건은 위에서 다시 계산한 값으로, 근거 조건은 원본 기록(송신자·시장·내부 호출 완결·검토 기록 유무)으로 정하고, "
                   "근거가 모두 통과로 확인되지 않으면 확정하지 않고 hold · 통과 안 된 조건 목록이 보류 사유")
    ev = dict(same_subject=p["same_subject"], same_asset=p["same_asset"], opposite_sides_distinct_markets=True,
              alternative_explanations_reviewed=None, cash_flows_reconciled=True if p["cash_ok"] else None,
              candidate_link=A["selected"])
    num = dict(link_window=p["interval"] <= LINK_WINDOW, quantity_tolerance=abs(p["ratio"]) <= QTY_TOLERANCE,
               price_gap_share=None if p["share"] is None else p["share"] >= MIN_GAP_SHARE,
               trade_interval=p["interval"] <= MAX_INTERVAL, residual_position=abs(p["ratio"]) <= MAX_RESIDUAL,
               cost_coverage=p["gap"] > p["gas"] - p["execution"])
    rows = [(POKT_CASE, "POKT · Ethereum 매수 → Base 매도", expected_checks(num, ev), [S_in, S_ev, S_ln])]
    for report, r in singles:
        one_side = r["sides"] != {"buy", "sell"}
        num = dict(link_window=True, quantity_tolerance=abs(r["ratio"]) <= QTY_TOLERANCE, price_gap_share=None,
                   trade_interval=True, residual_position=abs(r["ratio"]) <= MAX_RESIDUAL, cost_coverage=None)
        ev = dict(same_subject=True, same_asset=True, opposite_sides_distinct_markets=not one_side and r["distinct"],
                  alternative_explanations_reviewed=None, cash_flows_reconciled=None)
        name = ("Atomic" if report["kind"] == "atomic_candidate" else "비교 (단방향 분할)") + f" · {r['tx'][:10]}…"
        rows.append((report["case_id"], name, expected_checks(num, ev), [S_in]))
    for case_id, name, exp, ins in rows:
        out.append(check(f"d.hold.{case_id.split(':')[-1][:10] if case_id != POKT_CASE else 'pokt'}", "d", "보류 처리", name,
                         hold_method, ins, hold_specs, one(exp, base=case_path(case_id)), link=case_id, refs=[case_id],
                         note="대안 설명 검토(샌드위치·청산 등)는 검토 기록이 원본에 없어 기대값이 '검증 대기'. 단방향 사례는 반대 매매가 없어 미충족이지만 일반 매매로 확정하지 않는다."))

    # e. 거래 추적 (원문 대조)
    ba, sa_ = p["buy_at"], p["sell_at"]
    ti = lambda h: f"/transactions/[hash={h}]"
    tf = lambda h, i: f"/transfers/[tx_hash={h},log_index={i}]"
    buy_log = next(t for t in inp["transfers"] if t["tx_hash"] == BUY_A and t["token"] == WPOKT and t["recipient"] == TRADER)
    sell_log = next(t for t in inp["transfers"] if t["tx_hash"] == SELL and t["token"] == POKT and t["sender"] == TRADER)
    trace_method = "pokt_evidence.json 의 RPC 원문(eth_getBlockByNumber 거래 목록·블록 해시·시각, 트레이더 balanceOf 블록 직전/직후)과 시스템 증거 DB 기록·사례 다리를 대조"
    out.append(check(
        "e.pokt.buy_a", "e", "거래 추적", f"POKT 매수 A · Ethereum {BUY_A[:10]}…", trace_method, [S_ev],
        [spec("block", "블록 번호", ti(BUY_A) + "/block_number", fmt="int", src_="criteriaInputs", key=True),
         spec("block_hash", "블록 해시", ti(BUY_A) + "/block_hash", fmt="hash", src_="criteriaInputs"),
         spec("index", "블록 내 순서", ti(BUY_A) + "/tx_index", fmt="int", src_="criteriaInputs"),
         spec("timestamp", "블록 시각 (unix)", ti(BUY_A) + "/timestamp", fmt="int", src_="criteriaInputs"),
         spec("leg_time", "사례 다리 시각", cp + "/legs/[market=eth:wpokt-weth:univ2]/time", fmt="int"),
         spec("token", "받은 토큰", tf(BUY_A, buy_log["log_index"]) + "/token", fmt="hash", src_="criteriaInputs"),
         spec("recipient", "받은 주소", tf(BUY_A, buy_log["log_index"]) + "/recipient", fmt="hash", src_="criteriaInputs"),
         spec("amount", "받은 수량 (원시)", tf(BUY_A, buy_log["log_index"]) + "/amount_raw", "frac", "int", src_="criteriaInputs", key=True),
         spec("legs_sum", "사례 매수 다리 수량 합 (POKT)", None, "frac", "frac", sum_paths=[cp + "/legs/[market=eth:wpokt-weth:univ2]/quantity", cp + "/legs/[market=eth:wpokt-usdt:univ4]/quantity"])],
        one(dict(block=ba["block"], block_hash=ba["block_hash"], index=ba["index"], timestamp=ba["timestamp"],
                 leg_time=ba["timestamp"], token=WPOKT, recipient=TRADER, amount=str(p["bought_raw"]),
                 legs_sum=fs(F(p["bought_raw"], 10 ** p["dec"][0])))),
        link=POKT_CASE, refs=[POKT_CASE], note=f"수량은 트레이더 WPOKT 잔고 변화(블록 {ba['block'] - 1} → {ba['block']}), 소수 자릿수는 원문 decimals() = {p['dec'][0]}."))
    out.append(check(
        "e.pokt.sell", "e", "거래 추적", f"POKT 매도 · Base {SELL[:10]}…", trace_method, [S_ev],
        [spec("block", "블록 번호", ti(SELL) + "/block_number", fmt="int", src_="criteriaInputs", key=True),
         spec("block_hash", "블록 해시", ti(SELL) + "/block_hash", fmt="hash", src_="criteriaInputs"),
         spec("index", "블록 내 순서", ti(SELL) + "/tx_index", fmt="int", src_="criteriaInputs"),
         spec("timestamp", "블록 시각 (unix)", ti(SELL) + "/timestamp", fmt="int", src_="criteriaInputs"),
         spec("leg_time", "사례 다리 시각", cp + "/legs/[market=base:weth-pokt:univ3]/time", fmt="int"),
         spec("token", "보낸 토큰", tf(SELL, sell_log["log_index"]) + "/token", fmt="hash", src_="criteriaInputs"),
         spec("sender", "보낸 주소", tf(SELL, sell_log["log_index"]) + "/sender", fmt="hash", src_="criteriaInputs"),
         spec("amount", "보낸 수량 (원시)", tf(SELL, sell_log["log_index"]) + "/amount_raw", "frac", "int", src_="criteriaInputs", key=True),
         spec("leg_q", "사례 매도 다리 수량 (POKT)", cp + "/legs/[market=base:weth-pokt:univ3]/quantity", "frac", "frac")],
        one(dict(block=sa_["block"], block_hash=sa_["block_hash"], index=sa_["index"], timestamp=sa_["timestamp"],
                 leg_time=sa_["timestamp"], token=POKT, sender=TRADER, amount=str(p["sold_raw"]),
                 leg_q=fs(F(p["sold_raw"], 10 ** p["dec"][1])))),
        link=POKT_CASE, refs=[POKT_CASE],
        note=f"수량은 트레이더 POKT 잔고 변화(블록 {sa_['block'] - 1} → {sa_['block']}). 매수 이후 매도 직전까지 조회한 블록에서 잔고 변화 {'없음' if p['inventory_unchanged'] else '있음'}."))
    b = p["b_raw"]
    out.append(check(
        "e.pokt.buy_b", "e", "거래 추적", f"POKT 경쟁 매수 B · Ethereum {BUY_B[:10]}…",
        "pokt_competing_buy.json 의 Blockscout 거래·로그 원문에서 시각·상태·송신자와 트레이더 WPOKT 순수령(Transfer 로그 합)을 계산해 시스템 후보 비교 기록과 대조",
        [S_cb, S_ev],
        [spec("quantity_raw", "트레이더 WPOKT 순수령 (원시)", sel + "/competing_buy/quantity_raw", "frac", "int", key=True),
         spec("logs", "근거 로그 번호", sel + "/competing_buy/source_log_indices", fmt="list"),
         spec("bought", "후보 B 매수 수량 (POKT)", sel + f"/candidates/[transactions*={BUY_B}]/bought_quantity", "frac", "frac"),
         spec("interval", "후보 B 간격(초) = 매도 블록 시각 − B 시각", sel + f"/candidates/[transactions*={BUY_B}]/interval_seconds", fmt="int", key=True)],
        one(dict(quantity_raw=str(b["received_raw"]), logs=b["log_indices"], bought=fs(F(b["received_raw"], 10 ** p["dec"][0])),
                 interval=sa_["timestamp"] - b["timestamp"])),
        link=POKT_CASE, refs=[POKT_CASE],
        note=f"원문: 블록 {b['block']}, 상태 {b['status']}, 송신자 {'트레이더' if b['sender'] == TRADER else b['sender']}, 로그 {'전체 수집' if b['logs_complete'] else '일부'}."))
    out.append(excluded("e.receipt_logs", "e", "거래 추적", "POKT 다리별 영수증 로그 (log 1086·1087·1090·1096·383·384·385)",
                        "영수증·로그 원문(output/base-pilot/responses, evidence.sqlite)이 레포와 이 PC에 없음. 블록 헤더·잔고 원문으로 블록·순서·토큰·수량만 대조했고, 로그 번호 단위 대조는 하지 않음.",
                        refs=[POKT_CASE]))
    out.append(excluded("e.atomic", "e", "거래 추적", "Atomic 4건·비교 2건의 거래 원문",
                        "이 사례들의 영수증·블록 원문이 레포에 없고 증거 DB 내보내기(criteria_case_inputs.json)만 있음. 손익·보류 검사는 그 내보내기 값으로 계산.",
                        refs=[r["case_id"] for r, _ in singles]))
    out.append(excluded("b.gas_raw", "b", "손익 계산", "가스비 원문 (gasUsed·effectiveGasPrice·l1Fee)",
                        "영수증 원문이 없어 가스 항목은 증거 DB 내보내기 값을 입력으로 씀. 가스 계산식만 따로 검증.",
                        refs=[POKT_CASE]))
    return out


# ───────────────────────────── c·d: 주소 점수 ─────────────────────────────

def when(t):
    return t["metadata"]["blockTimestamp"].rstrip("Z").partition(".")[0]


def secs(s):
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp())


def hexint(v):
    return int(v, 16) if v else 0


def eth_back_values(raw):
    """매도 후보의 ETH 수령: 잔고 원문(블록 직전·직후 잔고 + 영수증 가스비)이 있으면 직접 계산, 없으면 저장값."""
    stored, ev = raw.get("eth_back") or {}, raw.get("eth_back_evidence") or {}
    vals, recomputed_diff = {}, 0
    for h in set(stored) | set(ev):
        e = ev.get(h)
        if e and e.get("status") == "estimated":
            rc = e["receipt"]
            fee = hexint(rc["gasUsed"]) * hexint(rc["effectiveGasPrice"]) + hexint(rc["l1Fee"])
            v = hexint(e["balance_after_raw"]) - hexint(e["balance_before_raw"]) + fee
            vals[h] = v
            if h in stored and stored[h] is not None and int(stored[h]) != v:
                recomputed_diff += 1
        elif h in stored:
            vals[h] = None if stored[h] is None else int(stored[h])
    return vals, recomputed_diff


def address_expected(raw):
    """Alchemy 전송 원문 → 활동·집중·교대 점수, 합계, 단계."""
    a = raw["address"].lower()
    start = None
    for k in ("out", "in"):
        if raw["truncated"][k] and raw[k]:
            edge = min(when(t) for t in raw[k])
            start = edge if start is None or edge > start else start
    own = {t["hash"] for t in raw["out"] if t["category"] == "external" and t["from"].lower() == a}
    txs, order = {}, []
    for t in raw["out"] + raw["in"]:
        h = t["hash"]
        if h not in txs:
            txs[h] = dict(t=when(t), out=h in own, wei=0, peer="", moves=[])
            order.append(h)
        r, frm, to = txs[h], t["from"].lower(), (t["to"] or "").lower()
        if t["category"] == "external":
            if frm == a:
                r["peer"], r["wei"] = t["to"] or "", hexint((t.get("rawContract") or {}).get("value"))
            elif to == a and not r["out"]:
                r["peer"], r["wei"] = t["from"], hexint((t.get("rawContract") or {}).get("value"))
        else:
            rc = t.get("rawContract") or {}
            con, v = (rc.get("address") or "").lower(), hexint(rc.get("value"))
            if frm == a:
                r["moves"].append(("-", con, v, to))
            if to == a:
                r["moves"].append(("+", con, v, frm))
                if not r["peer"]:
                    r["peer"] = t["from"]
    eb, eb_diff = eth_back_values(raw)
    rows = sorted((txs[h] | dict(h=h) for h in order), key=lambda r: r["t"])  # 같은 초는 수집 순서 유지
    every = len(rows)
    rows = [r for r in rows if start is None or r["t"] > start]
    for r in rows:
        r["sell_cand"] = (r["out"] and r["moves"] and all(s == "-" for s, *_ in r["moves"]) and r["wei"] == 0
                          and any(c not in BASE_ASSETS for _, c, _, _ in r["moves"]))
        if not r["out"]:
            r["dir"] = None
            continue
        ins = {c for s, c, _, _ in r["moves"] if s == "+"}
        outs = {c for s, c, _, _ in r["moves"] if s == "-"}
        rcpt = {cp for s, _, _, cp in r["moves"] if s == "-"}
        paid = r["wei"] > 0
        if (paid or outs & BASE_ASSETS) and ins - BASE_ASSETS:
            r["dir"] = "B"   # 기준 자산(ETH·WETH·USDC)을 내고 다른 토큰을 받음
        elif outs - BASE_ASSETS and ins & BASE_ASSETS:
            r["dir"] = "S"   # 다른 토큰을 내고 기준 자산을 받음
        elif ins and (outs or paid):
            r["dir"] = "B"   # 그 밖의 교환은 rules.js isBuy(/swap/ + 받은 토큰 + 낸 것) 정의상 매수
        elif r["sell_cand"] and (eb.get(r["h"]) or 0) > 0:
            r["dir"] = "S"   # 토큰만 내고 잔고 비교로 ETH 를 돌려받음
        else:
            r["dir"] = None
            if len(rcpt) == 1:
                r["peer"] = rcpt.pop()  # 토큰 송금은 받는 사람이 상대
    outs = [r for r in rows if r["out"]]
    cands = [r["h"] for r in rows if r["sell_cand"]]
    ev = raw.get("eth_back_evidence") or {}
    stored = raw.get("eth_back") or {}
    known = set(stored) | {h for h, e in ev.items() if e.get("status") == "estimated"}
    cov = dict(candidates=len(cands),
               estimated=sum(h in known and eb.get(h) is not None for h in cands),
               ambiguous=sum(h in known and eb.get(h) is None for h in cands),
               unobserved=sum(h not in known for h in cands),
               source_missing=sum(h in stored and stored[h] is not None and h not in ev for h in cands),
               unavailable=sum(ev.get(h, {}).get("status") == "unavailable" for h in cands))
    incomplete = any(cov[k] for k in ("unobserved", "ambiguous", "unavailable", "source_missing"))
    if not rows:
        return dict(records=0, group="pending_data", cut_rows=every), eb_diff
    daily = Counter(r["t"][:10] for r in outs)
    peak = max(daily.values()) if daily else 0
    days100 = sum(n >= SCREEN_RULES["daily_peak"] for n in daily.values())
    first_seen, cnt = {}, Counter()
    for r in outs:
        p = r["peer"].lower()
        cnt[p] += 1
        first_seen.setdefault(p, len(first_seen))
    top = min(cnt, key=lambda p: (-cnt[p], first_seen[p])) if cnt else None
    share = cnt[top] / len(outs) if outs else None
    conc_hit = len(outs) >= SCREEN_RULES["concentration_min_out"] and share >= SCREEN_RULES["concentration_share"]
    dirs = [r["dir"] for r in outs if r["dir"]]
    nb = dirs.count("B")
    n = len(dirs)
    balance = min(nb, n - nb) / n if n else 0
    switch = sum(x != y for x, y in zip(dirs, dirs[1:])) / (n - 1) if n > 1 else 0
    rt_hit = n >= SCREEN_RULES["trade_count"] and balance >= SCREEN_RULES["trade_balance"] and switch >= SCREEN_RULES["trade_switch_rate"]
    hours = [0] * 24
    for r in outs:
        hours[(datetime.fromisoformat(r["t"]) + timedelta(hours=9)).hour] += 1
    tot = len(outs)
    acc = 0.0
    for c in hours:
        if c:
            acc += (c / tot) * math.log(c / tot)
    even = -acc / math.log(24) if tot else 0
    span = (secs(outs[-1]["t"]) - secs(outs[0]["t"])) / 86400 if tot else 0
    allday = even >= SCREEN_RULES["allday_evenness"] and span >= SCREEN_RULES["allday_days"] and tot >= SCREEN_RULES["allday_min_out"]
    entry = (top or "") in ENTRYPOINTS
    comp = dict(activity=1.0 if days100 >= 2 or allday else 0.5 if peak >= SCREEN_RULES["daily_peak"] else 0.0,
                concentration=1.0 if conc_hit and not entry else 0.0,
                alternating_trades=1.0 if rt_hit and not incomplete else 0.0)
    score = sum(comp[k] * WEIGHTS[k] for k in comp)
    group = "pending_data" if incomplete else "automation_suspect" if score >= SCORE_THRESHOLD else "insufficient"
    return dict(records=len(rows), outgoing=tot, cut_rows=every - len(rows), peak=peak, days100=days100,
                high_frequency=peak >= SCREEN_RULES["daily_peak"], evenness=even, span=span, allday=allday,
                top_share=round(share, 2) if share is not None else None, conc_hit=conc_hit, entrypoint=entry,
                buys=nb, sells=n - nb, balance=balance, switch_rate=switch, rt_hit=rt_hit,
                trade_status="insufficient_observation" if incomplete else "met" if rt_hit else "not_met",
                **{f"cov_{k}": v for k, v in cov.items()},
                activity=comp["activity"], concentration=comp["concentration"], alternating=comp["alternating_trades"],
                score=score, group=group), eb_diff


ADDR_SPECS = [
    spec("activity", "활동 점수", "/components/activity", "tol", "num", "screen", True, 1e-12),
    spec("concentration", "집중 점수", "/components/concentration", "tol", "num", "screen", True, 1e-12),
    spec("alternating", "교대 점수", "/components/alternating_trades", "tol", "num", "screen", True, 1e-12),
    spec("score", "합계", "/score", "tol", "num", "screen", True, 1e-12),
    spec("group", "단계", "/group", "eq", "group", "screen", True),
    spec("records", "관측 행 (공통 구간)", "/records", fmt="int", src_="screen"),
    spec("outgoing", "송신 건수", "/outgoing", fmt="int", src_="screen"),
    spec("cut_rows", "공통 구간 밖 제외 행", "/cut_rows", fmt="int", src_="screen"),
    spec("peak", "하루 최대 송신 (UTC)", "/activity/peak_daily_outgoing", fmt="int", src_="screen"),
    spec("days100", "100건 이상 일수", "/activity/days_at_least_100", fmt="int", src_="screen"),
    spec("high_frequency", "고빈도 (하루 100건 이상)", "/activity/high_frequency", fmt="bool", src_="screen"),
    spec("evenness", "24시간 균등도 (KST 시간대 엔트로피/ln24)", "/activity/evenness", "tol", "num", "screen", tol=1e-9),
    spec("span", "송신 기간(일)", "/activity/out_span_days", "tol", "num", "screen", tol=1e-9),
    spec("allday", "24시간 고른 활동", "/activity/allday_hit", fmt="bool", src_="screen"),
    spec("top_share", "최다 상대 비율 (소수 둘째 자리)", "/concentration/top_peer_share", "tol", "num", "screen", tol=1e-12),
    spec("conc_hit", "집중 조건 (20건+ · 80%+)", "/concentration/hit", fmt="bool", src_="screen"),
    spec("entrypoint", "최다 상대 EntryPoint", "/entrypoint_match", fmt="bool", src_="screen"),
    spec("buys", "매수 추정", "/trades/buys", fmt="int", src_="screen"),
    spec("sells", "매도 추정", "/trades/sells", fmt="int", src_="screen"),
    spec("balance", "적은 방향 비율", "/trades/balance", "tol", "pct", "screen", tol=1e-12),
    spec("switch_rate", "방향 전환 비율", "/trades/switch_rate", "tol", "pct", "screen", tol=1e-12),
    spec("rt_hit", "교대 조건 (30건+ · 35%+ · 50%+)", "/trades/hit", fmt="bool", src_="screen"),
    spec("trade_status", "매매 관측 상태", "/trades/status", fmt="text", src_="screen"),
    spec("cov_candidates", "매도 후보", "/eth_back_coverage/candidates", fmt="int", src_="screen"),
    spec("cov_unobserved", "ETH 수령 미관측", "/eth_back_coverage/unobserved", fmt="int", src_="screen"),
    spec("cov_ambiguous", "ETH 수령 판단 불가", "/eth_back_coverage/ambiguous", fmt="int", src_="screen"),
    spec("cov_unavailable", "조회 실패", "/eth_back_coverage/unavailable", fmt="int", src_="screen"),
    spec("cov_source_missing", "잔고 원문 없음", "/eth_back_coverage/source_missing", fmt="int", src_="screen"),
]
HOLD_SPECS = [s for s in ADDR_SPECS if s["name"] in ("group", "cov_candidates", "cov_unobserved", "cov_ambiguous",
                                                      "cov_unavailable", "cov_source_missing")]
ADDR_METHOD = ("Alchemy 전송 원문을 거래 해시별로 묶어 공통 관측 구간만 남기고, 하루 최대 송신·100건 이상 일수·KST 24시간 균등도·최다 상대 비율·"
               "EntryPoint 제외·매수/매도 교대를 직접 세어 활동·집중·교대 점수와 합계·단계를 계산 (기준값은 screen_checks.py·screen_scoring.py·rules.js 문서값)")
ADDR_NOTE = "부동소수 항목(균등도·기간)은 허용오차 1e-9, 비율은 1e-12. 같은 초의 거래는 원문 수집 순서를 유지한다."


def direct_validated(radius):
    """직접 근거 검증기가 아비트라지로 검증한 거래: 송신 주소 → 서로 다른 거래 해시 집합. 결과 파일이 없으면 None (단계에 반영하지 않음)."""
    path = radius.parent / "direct_evidence" / "random300_v3" / "results.json"
    if not path.exists():
        return None, None
    res = json.loads(path.read_text(encoding="utf-8"))
    by = {}
    for e in res["episodes"]:
        if e["status"] == "arbitrage_validated" and all(g["status"] == "met" for g in e["gates"].values()):
            by.setdefault(e["eoa"].lower(), set()).add(e["tx_hash"].lower())
    return by, src(path)


def stage_with_direct(exp, validated):
    """검증된 서로 다른 거래 수로 단계를 올린다: 2건 이상+점수 기준 이상+매도 관측 충분 → strong, 1건 이상 → episode."""
    n = len(validated or ())
    if not n or "score" not in exp:
        return exp
    strong = n >= 2 and exp["score"] >= SCORE_THRESHOLD and exp["trade_status"] != "insufficient_observation"
    return exp | dict(group="arbitrage_strong" if strong else "arbitrage_episode")


def address_checks(radius):
    validated, dsrc = direct_validated(radius)
    raw_dirs = [radius / "selected-v4" / "raw", radius / "review-v3" / "raw"]
    addrs = [x.strip().lower() for x in (radius / "addresses.txt").read_text().split() if x.strip().startswith("0x")]
    reps = [x.strip().lower() for x in (radius / "selected10.txt").read_text().split() if x.strip().startswith("0x")]
    items, srcs, diffs = {}, {}, 0
    for addr in addrs:
        path = next(d / f"{addr}.json" for d in raw_dirs if (d / f"{addr}.json").exists())
        raw = json.loads(path.read_text(encoding="utf-8"))
        exp, d = address_expected(raw)
        exp = stage_with_direct(exp, (validated or {}).get(addr))
        diffs += d
        srcs[addr] = src(path)
        items[addr] = dict(key=addr, base=f"/addresses/[address={addr}]", expected=exp, source_sha256=srcs[addr]["sha256"],
                           source_file=srcs[addr]["file"])
    if diffs:
        print("warning: stored eth_back differs from balance sources for", diffs, "transactions")
    out = []
    for n, addr in enumerate(reps, 1):
        out.append(check(f"c.rep.{n:02d}", "c", "주소 점수", f"대표 {n}번 · {addr[:6]}…{addr[-4:]}", ADDR_METHOD,
                         [srcs[addr]] + ([dsrc] if dsrc else []), ADDR_SPECS, [items[addr]], link=f"#/screen/{addr}", refs=[addr], note=ADDR_NOTE,
                         tolerance="정수·불리언 정확 비교, 부동소수 1e-9"))
    rest = [a for a in addrs if a not in reps]
    digest = hashlib.sha256("".join(f"{srcs[a]['file']} {srcs[a]['sha256']}\n" for a in rest).encode()).hexdigest()
    out.append(check("c.rest", "c", "주소 점수", f"대표 외 {len(rest)}개 주소 전체", ADDR_METHOD,
                     [dict(file=f"radius-data/random300/review-v3/raw/*.json ({len(rest)}개)", sha256=digest,
                           digest_basis="파일별 '경로 SHA-256' 줄을 이어 붙인 텍스트의 SHA-256 · 파일별 해시는 항목에")] + ([dsrc] if dsrc else []),
                     ADDR_SPECS, [items[a] for a in rest], link="#/screen", refs=rest, note=ADDR_NOTE,
                     tolerance="정수·불리언 정확 비교, 부동소수 1e-9"))
    pend = [a for a in addrs if items[a]["expected"]["group"] == "pending_data"]
    out.append(check("d.pending_addresses", "d", "보류 처리", f"판정 보류 주소 {len(pend)}개 (매도 후 ETH 수령 확인 부족)",
                     "원문에서 매도 후보(토큰만 내보낸 내 거래)마다 잔고 원문·저장값 유무를 세고, 미관측·판단 불가·조회 실패·원문 없음이 하나라도 있으면 점수와 무관하게 보류(pending_data)이며 그 건수가 보류 사유",
                     [dict(file="radius-data/random300/*/raw/*.json (해당 주소)", sha256=hashlib.sha256(
                         "".join(f"{srcs[a]['file']} {srcs[a]['sha256']}\n" for a in pend).encode()).hexdigest(),
                         digest_basis="파일별 '경로 SHA-256' 줄을 이어 붙인 텍스트의 SHA-256")],
                     HOLD_SPECS, [dict(key=a, base=items[a]["base"], expected={k: items[a]["expected"][k] for k in
                                       ("group", "cov_candidates", "cov_unobserved", "cov_ambiguous", "cov_unavailable", "cov_source_missing")})
                                  for a in pend],
                     link="#/screen/f/pending_data", refs=pend,
                     note="화면의 보류 사유 문구(매도 후 ETH 수령 미관측 / ETH 수령 판단 불가)는 이 건수에서 만든다. 미관측 건수가 0보다 크면 '미관측', 판단 불가 건수가 0보다 크면 '판단 불가'."))
    return out


def threshold_check(inputs):
    return check(
        "c.thresholds", "c", "주소 점수", "검사 기준값 (문서화된 규칙)",
        "screen_checks.py THRESHOLDS · screen_scoring.py DEFAULT · criteria_v2.py THRESHOLDS 에 적힌 값을 옮겨 적은 상수와 시스템 출력에 실린 기준값을 대조",
        inputs,
        [spec("screen_thresholds", "주소 검사 임계값", "/thresholds", fmt="json", src_="screen", key=True),
         spec("weights", "점수 가중치", "/weights", fmt="json", src_="screen"),
         spec("score_threshold", "자동화 의심 기준 점수", "/score_threshold", "tol", "num", "screen", tol=0),
         spec("link_window", "연결 시간창(초)", case_path(POKT_CASE) + "/decision/checks/link_window/threshold", fmt="int"),
         spec("quantity_tolerance", "연결 수량 차이", case_path(POKT_CASE) + "/decision/checks/quantity_tolerance/threshold", "frac", "pct"),
         spec("residual", "잔여 포지션", case_path(POKT_CASE) + "/decision/checks/residual_position/threshold", "frac", "pct"),
         spec("gap_share", "가격차 성분 비중", case_path(POKT_CASE) + "/decision/checks/price_gap_share/threshold", "frac", "pct")],
        one(dict(screen_thresholds=SCREEN_RULES, weights=WEIGHTS, score_threshold=SCORE_THRESHOLD, link_window=LINK_WINDOW,
                 quantity_tolerance=fs(QTY_TOLERANCE), residual=fs(MAX_RESIDUAL), gap_share=fs(MIN_GAP_SHARE))),
        link="#/screen", note="기준값은 초기 탐색값이며 보정되지 않았다. 여기서는 화면에 실린 값이 문서와 같은지만 본다.")


def build(prev):
    now = datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds")
    docs, srcs = load_repo_sources()
    radius = find_radius()
    checks = criteria_checks(docs, srcs)
    if radius:
        addr = address_checks(radius)
        status = "recomputed from " + str(radius)
    elif prev:
        # 재계산하지 않은 값: 원래 계산 시각을 그대로 두고 recomputed=false 로 표시 (새로 계산한 값처럼 보이지 않게).
        addr = [c | dict(recomputed=False, computed_at=c.get("computed_at") or prev["meta"]["generated_at"])
                for c in prev["checks"] if c["id"].startswith(("c.rep.", "c.rest", "d.pending_addresses"))]
        status = "radius-data 없음: 커밋된 주소 검사 기대값을 그대로 사용"
    else:
        addr = [excluded("c.addresses", "c", "주소 점수", "300개 주소", "radius-data/random300 원문이 없어 계산하지 않음")]
        status = "radius-data 없음"
    checks.append(threshold_check([dict(file="data-pipeline/screen_checks.py · screen_scoring.py · criteria_v2.py",
                                        sha256=None, digest_basis="문서화된 상수만 옮겨 적음 (import 없음)")]))
    checks = [c if "recomputed" in c else c | dict(recomputed=True, computed_at=now) for c in checks]
    addr = [c if "recomputed" in c else c | dict(recomputed=True, computed_at=now) for c in addr]
    order = {g: i for i, g in enumerate("abcde")}
    checks += addr
    checks.sort(key=lambda c: order[c["group"]])  # 같은 그룹 안에서는 만든 순서 유지
    data = dict(meta=dict(version=VERSION, generated_at=now,
                          generator="mockup-data/verify_expected.py",
                          generator_sha256=sha(pathlib.Path(__file__).resolve()),
                          address_checks=dict(recomputed=bool(radius), status="재계산" if radius else
                                              "저장된 기대값 재사용" if prev else "계산하지 않음 (원문 없음)"),
                          inputs=list(srcs.values()), inputs_note="주소 검사의 radius-data 원문 해시는 각 검사의 inputs",
                          independence="파이프라인 모듈·rules.js 를 import·호출하지 않고 원본에서 다시 계산 · 시스템 출력은 읽지 않음",
                          scope="구현이 규칙대로 동작하는지 확인 (구현 검증). 실제 차익거래 전략인지(정답)는 담당자 라벨 확보 후 따로 평가.",
                          system_sources=dict(criteria="data-pipeline/criteria_case_results.json",
                                              criteriaInputs="data-pipeline/criteria_case_inputs.json (증거 DB 내보내기: transactions·transfers)",
                                              screen="mockup-data/screen_review.json")),
                groups=dict(a="후보 선택", b="손익 계산", c="주소 점수", d="보류 처리", e="거래 추적"),
                checks=checks)
    return data, status


def main():
    dst = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    prev = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else None
    data, status = build(prev)
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    n = len(data["checks"])
    print("written", dst, n, "checks ·", sum(bool(c.get("excluded")) for c in data["checks"]), "excluded ·", status)


if __name__ == "__main__":
    main()
