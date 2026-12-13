"""검토 루프(G): 사람 검토자에게 줄 거래 118건을 고르고, 화면 #/review 가 쓸 거래 해석 자료를 만든다.

모집단: 무작위 300개 주소의 거래 13,251건 (직접 근거 검증기 v2 결과 random300_v2/results.json. 고르기는 이 v2 결과로 고정).
고르기 (`choose`): 네 층에서 뽑는다. 건수는 말하려는 주장에서 거꾸로 구했다 (아래 근거).
  validated     59  v2 `arbitrage_validated` 에서 단순 무작위 (송신 주소 제한 없음)
  not_arbitrage 29  v2 `not_arbitrage` 중 스왑 이벤트 2개 이상인 거래에서 단순 무작위 (송금 같은 뻔한 거래를 피한다. 송신 주소 제한 없음).
                    모자라면 있는 만큼 뽑고 나머지는 스왑 1개에서 (run 기록에 남긴다)
  hold_top      15  보류 거래 우선순위 모델(radius-data/model/hold_ranking_v2.json)의 순위 위에서부터
  hold_random   15  v2 `hold` 에서 무작위 (hold_top 과 겹치지 않게)
  보류 두 층은 송신 주소 하나에서 한 층에 최대 PER_SENDER 건까지만 (한 봇의 거래로 채우지 않는다).
  검증 통과·해당 없음 층은 아래 통계 주장이 단순 무작위를 전제로 하므로 주소 제한을 두지 않는다.
건수의 근거 (직접 계산, 한쪽 95%):
  59건 (validated): 단순 무작위 59건이 모두 사람 라벨과 맞으면 0.95^59 = 0.0485 < 0.05 이므로 "통과 중 맞는 비율이 95% 이상"이라고
    말할 수 있다. 틀린 건이 나오면 그 수로 구간을 다시 계산해 그대로 보고한다 (2건 틀리면 Clopper-Pearson 한쪽 95% 하한 약 89.7%).
    이 주장은 무작위 300개 주소의 v2 통과 521건에만 해당한다.
  29건 (not_arbitrage): 사람이 arbitrage 라고 한 것이 0건이면 0.9^29 = 0.047 < 0.05 이므로 "스왑 2개 이상인 해당 없음 거래 중 놓친
    아비트라지가 10% 이하"라고 말할 수 있다 (한쪽 상한 9.8%). 모집단은 스왑 2개 이상인 not_arbitrage 로 한정된다.
  15건 + 15건 (hold): 두 층의 아비트라지 비율 차이를 Fisher 정확 검정(유의수준 5%)으로 볼 때, 15건씩이면 80% 검정력으로 잡는 차이는
    무작위 쪽 비율이 0~5% 일 때 약 41~49%p, 10~20% 일 때 약 54~56%p 이상이다. 차이가 더 작으면 건수를 늘려야 한다.
    HOLD_RANKER.md 의 v1→v2 시험(상위 100건 81% 대 무작위 8.6%)에서 큰 차이를 기대했다. 다만 그 시험은 v2 검증기 기준이고 사람 기준이 아니다.
  시드는 SEED(층마다 SEED+층 번호), 화면 순서는 SEED+100 으로 섞어 층이 드러나지 않게 한다.
해석 (`item`): 거래 영수증·블록 원문에서 토큰 이동(로그 순서), 스왑 순서, 가스비(L2 실행비 + L1 데이터비),
  이벤트 이름, 그 밖의 로그 설명(`notes`: kind·한 줄 설명·개수)과 Transfer 로그 밖의 잔고 이동(`offledger`)을 뽑는다. 순환·근거·상태 같은 판정은 하지 않는다 (라벨 작성자가 직접 판단한다).
원문: 기존 캐시(answer_set/raw, direct_evidence/cache)는 읽기만 한다. 거기 없는 응답(토큰 symbol·decimals 의
  고정 블록 eth_call 등)은 <out>/cache 에 바이트 그대로 저장하고, --offline 은 캐시만 읽어 같은 결과를 낸다.
공개 범위: 비공개 주소(known_arb5 5개와 그 컨트랙트, 대조군)는 화면 자료에서 0x1234…abcd 로 가린다.
  review_items.json 에는 층·검증기 상태·모델 점수·순위를 넣지 않는다 (review_key.json 에만 둔다).
제안 (`suggestion`): 화면이 "프로그램의 제안"으로 보여 줄 검증기 결과를 review_suggestions.json 에 따로 싣는다 (거래 해시 키).
  고르기는 random300_v2 결과 그대로 두고(118건과 RV 번호가 바뀌지 않는다), 추가 층은 NEW_LAYER_RUN(random300_known_events,
  새 스왑 형식·부수 이벤트를 반영한 v2 재판정)에서 고른 그대로 둔다. 제안은 같은 300개 주소를 지금 검증기(v3)로 다시 판정한
  SUGGEST_RUN(random300_v3/results.json)에서 읽는다. 제안이 바뀌면 제외 표시(excluded)도 따라 바뀔 수 있다.
  상태, 근거 7개의 상태, 사유, 통과면 순환 다리와 순이익·가스. 층·모델 점수·순위·송신 주소는 넣지 않는다.
  검토자는 이 제안을 보고 원문으로 확인해 라벨을 붙인다 (label-guide-v2, 독립 판정이 아니다).

출력:
  <out>/review_list.csv          검토자에게 줄 목록 (번호, 거래 해시, 블록, Basescan 링크, 빈 라벨 칸). 레포 밖
  <out>/review_key.json          고른 거래의 층·검증기 상태·모델 점수와 순위·송신 주소 (검토자에게 주지 않는다)
  <out>/run.json                 층별 모집단·뽑은 수·송신 주소 수, 새 요청 수, 캐시 응답 수(메서드별) (--offline 이면 run_offline.json)
  mockup-data/review_items.json  화면 자료 (--items)
  mockup-data/review_suggestions.json  프로그램의 제안 (--suggestions)
채점은 review_eval.py.

사용:
  RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/review_items.py --out radius-data/review
  python3 data-pipeline/review_items.py --out radius-data/review --offline
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_EVEN
import json
import random
from pathlib import Path

import direct_evidence as de
import evaluate_answer_set as ev
import model_compare
import review_labels as rl
from pipeline import digest, integer, now, write_json

VERSION = "review-items-v2"
SUGGESTIONS_VERSION = "review-suggestions-v1"
GATES = ("successful_execution", "distinct_markets", "same_asset_quantity", "complete_cash_flow",
         "net_profit", "price_gap_source", "alternatives")  # 검증기 근거 7개 (export_direct_evidence.GATES 와 같은 순서)
SEED = 20261120
LAYERS = (("validated", 59), ("not_arbitrage", 29), ("hold_top", 15), ("hold_random", 15))
N = sum(q for _, q in LAYERS)
NEW_LAYER, NEW_QUOTA, NEW_POOL, NEW_SEED = "new_validated", 4, 33, 200  # 추가 층: 새 결과에서 새로 통과한 33건 중 4건 (시드 SEED+200, 기존 층은 0~4·100)
NEW_LAYER_RUN = "random300_known_events"  # 추가 층을 고른 결과 (고르기 고정: 바꾸지 않는다)
SUGGEST_RUN = "random300_v3"  # 제안을 읽는 검증기 결과 (radius-data/direct_evidence/<이름>/results.json)
PER_SENDER = 3  # 보류 두 층에서 송신 주소 하나가 한 층에 낼 수 있는 최대 (검증 통과·해당 없음 층은 제한 없음)
TO_BLOCK = de.DEFAULT_TO_BLOCK  # 토큰 symbol·decimals 를 읽는 고정 블록 (정답셋 구간의 끝 블록)
SYMBOL, DECIMALS = "0x95d89b41", "0x313ce567"
NATIVE = {"symbol": "ETH", "decimals": 18}
MIN_INTERVAL = 0.25  # 초당 4요청 이하 (다른 갈래와 같은 키를 나눠 쓴다)


def swap_count(receipt):
    """영수증 로그에 나온 스왑 이벤트 수 (해석 성공 여부와 무관, Balancer V3 Vault 포함)."""
    c = de.classify_logs(receipt["logs"])
    return len(c["swap_logs"]) + len(c["vault_swap_logs"])


def take(candidates, quota, seen=frozenset(), prior=(), limit=PER_SENDER):
    """순서대로 내려가며 quota 건을 담는다. 송신 주소가 이미 limit 건(prior 로 받은 건 포함)이거나
    거래가 seen 에 있으면 건너뛴다. limit=None 이면 주소 제한이 없다."""
    out, per = [], Counter(c["sender"] for c in prior)
    for c in candidates:
        if len(out) >= quota:
            break
        if c["tx_hash"] in seen or limit is not None and per[c["sender"]] >= limit:
            continue
        per[c["sender"]] += 1
        out.append(c)
    return out


def choose(episodes, ranking, swaps, seed=SEED):
    """episodes: v2 결과 episode 목록, ranking: hold_ranking_v2.json 의 rows, swaps: {거래 해시: 스왑 이벤트 수}
    (not_arbitrage 거래만 있으면 된다).
    -> (화면 순서로 섞은 [{tx_hash, layer, sender, verifier, rank, score}], 층별 요약)."""
    rank = {r["tx_hash"].lower(): r for r in ranking}
    base = {}
    for e in sorted(episodes, key=lambda e: e["tx_hash"]):
        h = e["tx_hash"].lower()
        r = rank.get(h) if e["status"] == "hold" else None
        base[h] = dict(tx_hash=h, sender=e["eoa"].lower(), verifier=e["status"],
                       rank=r["rank"] if r else None, score=r["score"] if r else None)
    by = lambda status: [c for c in base.values() if c["verifier"] == status]
    shuffled = lambda cands, i: random.Random(seed + i).sample(cands, len(cands))
    picks, summary = {}, {}
    pool = by("arbitrage_validated")
    picks["validated"] = take(shuffled(pool, 0), dict(LAYERS)["validated"], limit=None)
    summary["validated"] = dict(pool=len(pool))
    na = by("not_arbitrage")
    two = [c for c in na if swaps[c["tx_hash"]] >= 2]
    one = [c for c in na if swaps[c["tx_hash"]] == 1]
    quota = dict(LAYERS)["not_arbitrage"]
    got = take(shuffled(two, 1), quota, limit=None)
    fill = take(shuffled(one, 2), quota - len(got), prior=got, limit=None) if len(got) < quota else []
    # 스왑 1개 쪽은 모자랄 때만 쓴다
    picks["not_arbitrage"] = got + fill
    summary["not_arbitrage"] = dict(pool=len(na), pool_swaps_2plus=len(two), pool_swaps_1=len(one), picked_swaps_2plus=len(got),
                                    picked_swaps_1=len(fill))
    hold = by("hold")
    ranked = sorted((c for c in hold if c["rank"] is not None), key=lambda c: c["rank"])
    picks["hold_top"] = take(ranked, dict(LAYERS)["hold_top"])
    # hold_top 에 든 거래는 빼지만 hold_random 의 송신 주소 제한은 따로 센다 (층마다 최대 PER_SENDER 건)
    picks["hold_random"] = take(shuffled(hold, 4), dict(LAYERS)["hold_random"], {c["tx_hash"] for c in picks["hold_top"]})
    summary["hold_top"] = dict(pool=len(ranked), deepest_rank=max((c["rank"] for c in picks["hold_top"]), default=None))
    summary["hold_random"] = dict(pool=len(hold))
    out = []
    for layer, quota in LAYERS:
        out += [dict(c, layer=layer) for c in picks[layer]]
        summary[layer].update(picked=len(picks[layer]), quota=quota, senders=len({c["sender"] for c in picks[layer]}))
    random.Random(seed + 100).shuffle(out)
    return out, summary


def choose_new(old_episodes, new_episodes, picked, seed=SEED):
    """추가 층 `new_validated`: 새 결과(NEW_LAYER_RUN)에서 arbitrage_validated 이고 v2 에서는 아니었던 거래(모집단 NEW_POOL 건)에서
    NEW_QUOTA 건을 기존 선택이 끝난 뒤 따로 만든 Random(seed+NEW_SEED)으로 뽑는다(기존 선택·난수 흐름은 그대로).
    이미 picked(기존 118건)에 있는 거래는 새 항목으로 더하지 않고 그 항목을 그대로 쓴다.
    -> (새로 더할 [{tx_hash, layer, sender, verifier, rank, score}], 요약). 모집단이 NEW_POOL 이 아니면 멈춘다."""
    was = {e["tx_hash"].lower() for e in old_episodes if e["status"] == "arbitrage_validated"}
    pool = sorted((e for e in new_episodes if e["status"] == "arbitrage_validated" and e["tx_hash"].lower() not in was),
                  key=lambda e: e["tx_hash"].lower())
    if len(pool) != NEW_POOL:
        raise RuntimeError(f"새로 통과한 거래가 {len(pool)}건입니다 (기대 {NEW_POOL}건). 고르기를 멈춥니다")
    got = random.Random(seed + NEW_SEED).sample(pool, NEW_QUOTA)
    have = {c["tx_hash"] for c in picked}
    add = [dict(tx_hash=e["tx_hash"].lower(), layer=NEW_LAYER, sender=e["eoa"].lower(), verifier=e["status"], rank=None, score=None)
           for e in got if e["tx_hash"].lower() not in have]
    return add, dict(pool=len(pool), picked=len(got), already_in_main=len(got) - len(add), added=len(add), quota=NEW_QUOTA,
                     senders=len({e["eoa"].lower() for e in got}))


def abi_string(result):
    """symbol() 응답: ABI string 또는 bytes32. 읽을 수 없거나 인쇄 가능한 24자 이하가 아니면 None."""
    raw = bytes.fromhex((result or "0x").removeprefix("0x"))
    text = None
    if len(raw) >= 96 and int.from_bytes(raw[:32], "big") == 32:
        size = int.from_bytes(raw[32:64], "big")
        if size <= len(raw) - 64:
            text = raw[64:64 + size].decode("utf-8", "replace")
    elif len(raw) == 32:
        text = raw.rstrip(b"\0").decode("utf-8", "replace")
    if text is None:
        return None
    text = text.strip()
    return text if text and len(text) <= 24 and text.isprintable() and "�" not in text else None


def token_meta(src, token):
    """고정 블록 eth_call 로 symbol·decimals. 실패하면 None 값 (수량은 원시 단위로 보인다)."""
    if token == de.ZERO:
        return dict(NATIVE)
    out = {}
    for key, data in (("symbol", SYMBOL), ("decimals", DECIMALS)):
        try:
            res = src.call("eth_call", [dict(to=token, data=data), hex(TO_BLOCK)])
        except de.RPCError:
            res = None
        if key == "symbol":
            out[key] = abi_string(res)
        else:
            raw = (res or "0x").removeprefix("0x")
            out[key] = int(raw, 16) if len(raw) == 64 and int(raw, 16) <= 36 else None
    return out


class ReviewSource:
    """기존 원문 캐시(읽기 전용)를 먼저 보고, 없으면 이 갈래 캐시(<out>/cache)에서 찾거나 요청해 저장한다."""

    def __init__(self, read_only, cache, transport=None, offline=False):
        self.old = [de.Source(d, offline=True) for d in read_only if (Path(d) / "responses").is_dir()]
        self.own = de.Source(cache, offline=offline, transport=transport)

    @property
    def requests(self):
        return self.own.requests

    def call(self, method, params):
        for s in self.old:
            try:
                return s.call(method, params)
            except de.RPCError:
                raise
            except RuntimeError as e:
                if not str(e).startswith("Offline cache miss"):
                    raise
        return self.own.call(method, params)


def masker(private):
    return lambda a: (a[:6] + "…" + a[-4:]) if a and a.lower() in private else a


T = de.topic
SHORT = lambda a: a[:6] + "…" + a[-4:] if a else a  # 설명 문장 안의 주소는 늘 줄여 쓴다
ERC6909, ERC1155_ONE = T("Transfer(address,address,address,uint256,uint256)"), T("TransferSingle(address,address,address,uint256,uint256)")
RECEIVE_ETH = T("ReceiveEth(address,uint256)")
NATIVE_MARKERS = (de.ZERO, "0xeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee")
# 토큰 이동·스왑이 아닌 로그의 한 줄 설명 (notes). kind: memo(다른 로그에 있는 값을 되풀이하는 컨트랙트 자체 기록),
# frame(금액이 없는 실행·지갑·가격 조회 틀), offledger(Transfer 로그 밖의 잔고 이동), liquidity·lending·flash·liquidation
# (검증기 분류 또는 검증된 소스의 정의), unknown(무엇인지 확인 못 함; 이름 없는 로그라도 남긴 주소가 거래의 to 이면 memo). 값까지 대조한 것만 구체적으로 쓰고, 이름만 아는
# 것은 "이름은 X, 값의 뜻은 확인 못 함" 으로 쓴다. 이름은 컨트랙트가 붙인 것이라 판정이 아니다.
FRAME_TEXT = {T(s): (k, s.split("(")[0], text) for k, s, text in (
    ("frame", "BeforeExecution()", "BeforeExecution — 묶음 실행 시작 표시"),
    ("frame", "ExecutionFromModuleSuccess(address)", "ExecutionFromModuleSuccess — 지갑 호출 성공 표시"),
    ("frame", "SafeModuleTransaction(address,address,uint256,bytes,uint8)", "SafeModuleTransaction — 지갑 호출 기록 (함께 보낸 ETH 0)"),
    ("frame", "UserOperationSponsored(bytes32,uint128,address)", "UserOperationSponsored — 수수료 대납 기록 (사용자 부담 0)"),
    ("frame", "UserOperationSponsored(bytes32,address,uint8,address,uint256,uint256)", "UserOperationSponsored — 수수료 대납 기록 (사용자 부담 0)"),
    ("frame", "MetadataUpdate(uint256)", "MetadataUpdate — NFT 정보 갱신 알림"),
    ("frame", "Settled()", "Settled — 정산 완료 표시"),
    ("frame", "PriceRead(address,bytes32)", "PriceRead — 가격 조회 표시"),
    ("frame", "ObservationRecorded(address,uint16,uint48)", "ObservationRecorded — 풀 가격 기록"),
    ("frame", "AccountDeployed(bytes32,address,address,address)", "AccountDeployed — 새 지갑 생성 기록"),
    ("frame", "AccountCreated(address,bytes[],uint256)", "AccountCreated — 새 지갑 생성 기록"),
    ("frame", "AddOwner(uint256,bytes)", "AddOwner — 지갑 주인 추가 기록"),
    ("frame", "ExecutedFromEntryPoint(address)", "ExecutedFromEntryPoint — 묶음 실행에서 호출됨"),
    ("frame", "ALTBCCurveState((uint256,uint256,uint256,uint256,uint256,uint256,uint256),uint256)",
     "ALTBCCurveState — 풀 상태 기록 (토큰 이동 없음)"),
    ("memo", "FeesGenerated(uint256,uint256)", "FeesGenerated — 풀 수수료 기록 (토큰 이동 없음)"),
    ("memo", "BinSwapped(int256,uint256,uint256)", "BinSwapped — 같은 풀 스왑의 구간별 기록 (토큰 이동 없음)"),
    ("frame", "MessageReceived(uint256,uint256,uint8)", "MessageReceived — 다른 체인 메시지 받음 표시"),
    ("frame", "MessageDispatched(uint256,uint256,uint8)", "MessageDispatched — 다른 체인 메시지 보냄 표시"),
    ("lending", "BorrowRateUpdate(bytes32,uint256,uint256)", "BorrowRateUpdate — 이자율 갱신 기록"),
    ("frame", "HookExecuted(address,address,address,bool,bytes)", "HookExecuted — 전략 훅 실행 표시"),
    ("frame", "HooksExecuted(address[])", "HooksExecuted — 전략 훅 묶음 실행 표시"),
    ("frame", "GaugeSettled(uint256,uint256)", "GaugeSettled — 게이지 보상 지수 갱신 (토큰 이동 없음)"),
    ("frame", "TokenReturned(address,uint256)", "TokenReturned — NFT 를 풀 대기 목록에 되돌림 (NFT 이동 없음)"),
    ("memo", "StrategyDebited(address,uint256)", "StrategyDebited — 대납 예산에서 가스비 차감 (토큰 이동 없음)"))}
# 검증된 소스(Sourcify)나 이름으로 정의만 아는 형식: 이름을 보여 주되 값의 뜻은 확인하지 않았다. kind 는 소스로 분류가 분명할 때만.
NAMED = {T(s): (k, s.split("(")[0]) for k, s in (
    ("lending", "Allocate(bytes32,uint256,uint256)"), ("lending", "Allocate(address,address,uint256,bytes32[],int256)"),
    ("lending", "Deallocate(bytes32,uint256,uint256)"), ("lending", "Deallocate(address,address,uint256,bytes32[],int256)"),
    ("lending", "GaugeCapSettled(address,uint128,uint128,uint128,uint256)"),
    ("unknown", "Minted(address,uint256,uint256)"),
    ("unknown", "RedeemProcessed(uint256,address,uint256,uint256)"), ("unknown", "Redeemed(address,address,uint256)"),
    ("unknown", "EmissionsMinted(address,address[],uint128[])"), ("unknown", "EmissionsClaimed(address,uint256,address,uint256)"),
    ("unknown", "Withdraw(address,address,uint256,uint128)"),
    ("unknown", "SwapExecuted(address,address,uint256,address,uint256)"), ("unknown", "AffiliateFeePaid(address,uint256,address,uint32)"),
    ("unknown", "CollectedFee(address,uint256)"), ("unknown", "SameChainSwapExecuted(address,address,address,uint256,address,uint256,uint256,uint256,uint32)"),
    ("unknown", "Claimed(address,uint256,uint256,uint8)"), ("unknown", "Stake(address,uint256,uint256,uint256,uint256)"),
    ("unknown", "Arbitrage(address,uint256,uint256)"), ("unknown", "FeeAccrued(address,address,uint256,uint256,uint256,uint256)"),
    ("unknown", "SharesMinted(uint256,uint256,uint256,uint256,uint256[])"),
    ("unknown", "IndexMint(address,bytes32,address,address,uint256,uint256,uint256,uint256,uint256)"),
    ("unknown", "IndexFeesTaken(address,bytes32,bool,uint256,uint256)"), ("unknown", "HookFee(bytes32,address,uint128,uint128)"),
    ("unknown", "ClaimRewards(uint256,uint256)"), ("unknown", "BuyItem(uint256,address,uint256)"),
    ("unknown", "Swap(address,address,uint256,uint256,uint256)"), ("unknown", "Swapped(address,address,address,uint256,uint256,address)"),
    ("unknown", "Swap(address,address,int256,int256,uint160,uint128,int24,uint24,uint24)"),
    ("unknown", "PoolSwap(address,address,(uint256,bool,bool,int32),uint256,uint256)"),
    ("unknown", "LegFilled(address,address,bytes32,bool,uint256,uint256,uint256,uint8)"),
    ("unknown", "FeesGenerated(uint256,uint256)"), ("unknown", "BinSwapped(int256,uint256,uint256)"),
    ("unknown", "ALTBCCurveState((uint256,uint256,uint256,uint256,uint256,uint256,uint256),uint256)"),
    ("unknown", "BridgedWithdrawal(address,address,uint256,string)"), ("unknown", "MagicSpendWithdrawal(address,address,uint256,uint256)"),
    ("unknown", "WinRecycled(uint256,address,uint256,address,uint256)"), ("unknown", "ReceiveEth(address,uint256)"),
    ("unknown", "Swap(address,(address,address,uint24,int24,address),bytes32,(bool,int256,uint160),int128,int128,bytes)"),
    ("unknown", "Collect(uint256,address,uint256,uint256)"), ("unknown", "Deposit(address,address,uint256,uint256)"),
    ("unknown", "Withdraw(address,address,address,uint256,uint256)"),
    ("unknown", "UserOperationEvent(bytes32,address,address,uint256,bool,uint256,uint256)"),
    ("unknown", "HookSwap(bytes32,address,int128,int128,uint128,uint128)"))}
USER_OPERATION_EVENT = T("UserOperationEvent(bytes32,address,address,uint256,bool,uint256,uint256)")
HOOK_SWAP = T("HookSwap(bytes32,address,int128,int128,uint128,uint128)")
COLLECT = T("Collect(uint256,address,uint256,uint256)")
DEPOSIT_4626, WITHDRAW_4626 = T("Deposit(address,address,uint256,uint256)"), T("Withdraw(address,address,address,uint256,uint256)")
SKIP = de.NEUTRAL | set(de.SWAP_KINDS) | set(de.VAULT_SWAP_KINDS)
# FRAME_TEXT 중 검증기가 조건을 확인했을 때만(known_side) 맞는 설명: 값 0 조건, 같은 풀 스왑과 함께 나올 때
CONDITIONAL = set(de.KNOWN_SIDE_ZERO_WORD) | set(de.ALTBC_FRAMES) | {de.BIN_SWAPPED}
# 검증기가 같은 거래의 다른 로그를 되풀이한다고 확인한 것(de.RESTATING_LOGS)의 설명
RESTATING_TEXT = {de.NPM_COLLECT: ("Collect", "Collect — 같은 거래의 풀 Collect 와 같은 금액"),
                  de.GAUGE_WITHDRAW: ("Withdraw", "Withdraw — 게이지가 포지션 NFT 를 돌려준 기록 (NFT 이동과 같음)"),
                  de.FEE_ACCRUED: ("FeeAccrued", "FeeAccrued — 수수료 배분 기록 (맡겨 둔 잔고가 새로 생긴 금액과 같음)"),
                  de.HOOK_FEE: ("HookFee", "HookFee — 훅 수수료 기록 (맡겨 둔 잔고가 새로 생긴 금액과 같음)")}


def short_units(raw, decimals):
    """화면의 rvShort 와 같은 규칙: 정수부 + 소수부(정수부가 있으면 합쳐 6자리, 없으면 앞 0 뒤 4자리, 뒤 0 제거, 자르기)."""
    s = str(int(raw)).lstrip("-")
    p = s.rjust(decimals + 1, "0")
    ip, fp = p[:len(p) - decimals], (p[len(p) - decimals:].rstrip("0") if decimals else "")
    lead = len(ip.lstrip("0"))
    f = fp[:max(0, 6 - lead) if lead else len(fp) - len(fp.lstrip("0")) + 4].rstrip("0")
    return ("-" if str(raw).startswith("-") else "") + f"{int(ip):,}" + ("." + f if f else "")


def amount_text(raw, token, meta):
    """원시 수량 -> 'USDC 9.913'. 토큰 정보가 없으면 '0x1234…abcd 원시 123'."""
    info = (meta(token) if token is not None else None) or {}
    if info.get("decimals") is None:
        return f"{SHORT(token)} 원시 {raw}" if token else f"원시 {raw}"
    return f"{info.get('symbol') or SHORT(token)} {short_units(raw, info['decimals'])}"


def list_text(items, limit=3):
    """'A, B, C 외 N개'"""
    items = list(dict.fromkeys(items))
    return ", ".join(items[:limit]) + (f" 외 {len(items) - limit}개" if len(items) > limit else "")


KIND_TEXT = {"flash": "플래시론 기록", "liquidation": "청산 기록", "lending": "대출·보상 기록", "liquidity": "유동성 기록"}


def liquidity_text(name):
    n = (name or "").lower()
    return ("수수료 회수 기록" if "collect" in n else "유동성 회수 기록" if "burn" in n or "decrease" in n else
            "유동성 추가 기록" if "mint" in n or "increase" in n else "유동성 기록")


def notes(receipt, c, decoded, meta, m, value_wei=0):
    """토큰 이동(ERC-20 Transfer, WETH 감싸기)·풀 동기화·승인·해석한 스왑 로그가 아닌 로그마다 (kind, 이름, 한 줄 설명).
    kind 는 memo·frame·offledger·liquidity·lending·flash·liquidation·matched(뜻은 모르지만 값이 이 거래의 토큰 이동 금액과
    같다)·unknown (남긴 주소가 거래의 to 인 unknown 은 memo). 같은 kind 와 같은 이름(형식)은 한 줄로 묶고 개수(count)를 센다; offledger 는 이동마다 한 줄. 문장은
    짧게 '이름 — 확인한 사실'. 형식 번호(topic0)는 forms 에만 둔다. Transfer 로그 밖의 잔고 이동(ERC-6909·ERC-1155·ERC-721, ETH)은
    그래프에 쓸 값(from, to, 토큰 또는 id, 원시 수량, 자릿수)을 offledger 에 한 줄씩 싣는다.
    -> (묶음 목록, offledger 목록)."""
    transfers = c["transfers"]
    side = {k["log_index"]: k["name"] for k in c["known_side"]}
    bucket = {x["log_index"]: (b, x.get("name")) for b in ("liquidity", "lending", "flash", "liquidation") for x in c[b]}
    nonerc = {x["log_index"] for x in c["non_erc20_transfer"]}
    swap_logs = {x["log_index"] for x in c["swap_logs"] + c["vault_swap_logs"] + c["altbc_swap_logs"] + c["pool_swap_logs"]}
    done = {s["log_index"] for s in decoded}
    sent = lambda **want: [t for t in transfers if all(t[k] == v for k, v in want.items())]
    addr = lambda w: "0x%040x" % w
    groups, off = {}, []
    for log in receipt["logs"]:
        topics = [t.lower() for t in log["topics"]]
        head, i, emitter = (topics[0] if topics else None), de.integer(log["logIndex"]), log["address"].lower()
        if i in done or i in swap_logs or (head in SKIP and i not in nonerc and i not in bucket):
            continue  # 해석 못 한 스왑 로그는 undecoded_swaps 에 따로 있다
        try:
            w = de.words(log["data"])
        except ValueError:
            w = []
        kind, name, text = "unknown", None, None
        self_log = False
        if head in FRAME_TEXT and (i in side or head not in CONDITIONAL):
            kind, name, text = FRAME_TEXT[head]
        elif i in side and head == de.V4_HOOK_SWAP:
            kind, name, text = "memo", "Swap (V4 훅)", "Swap (V4 훅) — 같은 거래의 스왑과 같은 금액"
        elif i in side and head == de.LEG_FILLED:
            kind, name, text = "memo", "LegFilled", "LegFilled — 같은 거래의 스왑과 같은 금액"
        elif i in side and head in RESTATING_TEXT:
            kind, (name, text) = "memo", RESTATING_TEXT[head]
        elif i in side and head == de.BRIDGED_WITHDRAWAL:
            kind, name = "memo", "BridgedWithdrawal"
            text = f"지급 기록 — {amount_text(w[2], addr(w[1]), meta)} 을 {SHORT(addr(w[0]))} 에 보냄 (토큰 이동과 같은 금액)"
        elif i in side and head == de.MAGIC_SPEND_WITHDRAWAL:
            kind, name = "memo", "MagicSpendWithdrawal"
            text = (f"인출 기록 — {amount_text(w[0], de.address_topic(topics[2]), meta)} 을 {SHORT(de.address_topic(topics[1]))} 에 "
                    "내줌 (토큰 이동과 같은 금액)")
        elif i in side and head == de.WIN_RECYCLED:
            token = sent(recipient=de.address_topic(topics[2]), amount=w[0])[0]["token"]
            kind, name = "memo", "WinRecycled"
            text = (f"지급 기록 — {amount_text(w[0], token, meta)} 을 {SHORT(de.address_topic(topics[2]))} 에, "
                    f"{amount_text(w[2], token, meta)} 을 {SHORT(addr(w[1]))} 에 보냄 (토큰 이동과 같은 금액)")
        elif head == de.MAGIC_SPEND_WITHDRAWAL and len(topics) == 3 and len(w) == 2 and de.address_topic(topics[2]) in NATIVE_MARKERS:
            dst = de.address_topic(topics[1])
            kind, name = "offledger", "MagicSpendWithdrawal"
            text = f"{amount_text(w[0], de.ZERO, meta)} 이동으로 보임 (확인 못 함)"
            off.append(dict(i=i, standard="ETH", emitter=m(emitter), sender=m(emitter), recipient=m(dst), token=de.ZERO, id=None,
                            raw=str(w[0]), decimals=18))
        elif head == ERC6909 and len(topics) == 4 and len(w) == 2:
            token = de.address_topic(topics[3]) if int(topics[3], 16) >> 160 == 0 else None
            src, dst = de.address_topic(topics[1]), de.address_topic(topics[2])
            kind, name = "offledger", "Transfer (ERC-6909)"
            amt = amount_text(w[1], token, meta) if token else f"알 수 없는 토큰 {w[1]}"
            text = ((f"{amt} 가 {SHORT(dst)} 몫의 맡겨 둔 잔고로 새로 생김" if src == de.ZERO else
                     f"{amt} 가 {SHORT(src)} 몫의 맡겨 둔 잔고에서 사라짐" if dst == de.ZERO else
                     f"{amt} 맡겨 둔 잔고가 {SHORT(src)} → {SHORT(dst)} 로 옮겨짐") + " (토큰 이동 기록에는 없음)")
            off.append(dict(i=i, standard="ERC-6909", emitter=m(emitter), sender=m(src), recipient=m(dst), token=m(token) if token else None,
                            id=str(int(topics[3], 16)), raw=str(w[1]), decimals=((meta(token) or {}).get("decimals") if token else None)))
        elif head == ERC1155_ONE and len(topics) == 4 and len(w) == 2:
            src, dst = de.address_topic(topics[2]), de.address_topic(topics[3])
            kind, name = "offledger", "TransferSingle (ERC-1155)"
            what = f"토큰 번호 {str(w[0])[:8]}{'…' if len(str(w[0])) > 8 else ''} {w[1]}개"
            text = ((f"{what} 가 {SHORT(dst)} 에게 새로 생김" if src == de.ZERO else f"{what} 가 {SHORT(src)} 에게서 사라짐" if dst == de.ZERO
                     else f"{what} 를 {SHORT(src)} → {SHORT(dst)}") + " (토큰 이동 기록에는 없음)")
            off.append(dict(i=i, standard="ERC-1155", emitter=m(emitter), sender=m(src), recipient=m(dst), token=None, id=str(w[0]),
                            raw=str(w[1]), decimals=None))
        elif i in nonerc and head == de.TRANSFER and len(topics) == 4:
            src, dst = de.address_topic(topics[1]), de.address_topic(topics[2])
            kind, name = "offledger", "Transfer (ERC-721)"
            nft = f"NFT #{int(topics[3], 16)}"
            text = (f"{nft} 이 {SHORT(dst)} 에게 새로 생김" if src == de.ZERO else f"{nft} 이 {SHORT(src)} 에게서 사라짐" if dst == de.ZERO
                    else f"{nft} 를 {SHORT(src)} → {SHORT(dst)}")
            off.append(dict(i=i, standard="ERC-721", emitter=m(emitter), sender=m(src), recipient=m(dst), token=m(emitter),
                            id=str(int(topics[3], 16)), raw="1", decimals=0))
        elif i in bucket:
            kind, name = bucket[i][0], (bucket[i][1] or "").split("(")[0] or None
            text = liquidity_text(bucket[i][1]) if kind == "liquidity" else KIND_TEXT[kind]
        elif head == USER_OPERATION_EVENT and len(w) == 4:
            kind, name = "memo", "UserOperationEvent"
            text = f"UserOperationEvent — 가스비 {amount_text(w[2], de.ZERO, meta)} 정산 (예치금에서 나감)"
        elif head == HOOK_SWAP and len(w) == 4:
            kind, name = "memo", "HookSwap"
            text = "HookSwap — 훅이 처리한 풀 스왑 기록 (토큰 확인 못 함)"
        elif head == COLLECT and len(topics) == 2 and len(w) == 3 and any(w[1:]) and all(
                not a or sent(recipient=addr(w[0]), amount=a) for a in w[1:]):
            kind, name, text = "liquidity", "Collect", "수수료 회수 기록"
        elif head in (DEPOSIT_4626, WITHDRAW_4626) and len(w) == 2 and sent(amount=w[0]):
            kind, name = "lending", "Deposit" if head == DEPOSIT_4626 else "Withdraw"
            text = f"금고 {'예치' if head == DEPOSIT_4626 else '인출'} 기록"
        elif head == RECEIVE_ETH and len(topics) == 2 and len(w) == 1:
            kind, name = "offledger", "ReceiveEth"
            text = f"{amount_text(w[0], de.ZERO, meta)} 이동으로 보임 (확인 못 함)"
            off.append(dict(i=i, standard="ETH", emitter=m(emitter), sender=m(de.address_topic(topics[1])), recipient=m(emitter),
                            token=de.ZERO, id=None, raw=str(w[0]), decimals=18))
        if text is None:  # 이름만 알거나 이름도 없는 형식: 값이 이 거래의 Transfer 금액과 같으면 matched, 아니면 unknown
            kind, name = NAMED.get(head, ("unknown", None))
            values = [int(t, 16) for t in topics[1:]] + w
            same = [amount_text(v, t["token"], meta) for v in dict.fromkeys(values) if v >= 10**4 for t in sent(amount=v)[:1]]
            label = name or "이름 없는 기록"
            if kind == "lending":
                text = f"{label} — 대출·보상 기록"
            elif same:
                kind, text = "matched", f"{label} — 토큰 이동과 같은 금액 ({list_text(same)})"
            elif emitter == (receipt.get("to") or "").lower() != "":
                kind, text, self_log = "memo", f"{label} — 이 거래가 호출한 컨트랙트가 남긴 자체 기록 (돈 이동 없음)", True
            else:
                text = f"{label} — 무엇인지 확인 못 함"
        key = (kind, text) if kind in ("offledger", "liquidity", "lending", "flash", "liquidation") else (kind, name or head)
        g = groups.setdefault(key, dict(kind=kind, name=name, count=0, i=[], texts=[], forms=[]))
        if self_log:
            g["self_log"] = True  # 자체 기록으로 바꾼 묶음에만 둔다 (build 의 제외 판단이 읽는다)
        g["count"] += 1
        g["i"].append(i)
        if not g["texts"]:
            g["texts"].append(text)
        if head and head not in g["forms"]:
            g["forms"].append(head)
    return sorted(groups.values(), key=lambda g: g["i"][0]), off


def flow(verifier, receipt, private=frozenset(), meta=lambda token: None):
    """영수증 하나만으로 만드는 거래 해석 자료 (판정 없음, 블록 원문 없이). 화면의 흐름 그래프(#/review·#/evidence·#/screen)가
    쓰는 값: 성공 여부, 보낸 쪽, 가스비, 토큰 이동, 스왑, 해석 못 한 스왑 로그, 이벤트, 보낸 쪽 순증감, 그 밖의 기록.
    -> (자료, 쓰인 토큰 집합, 나온 주소 집합)."""
    m = masker(private)
    l2 = integer(receipt["gasUsed"]) * integer(receipt["effectiveGasPrice"])
    l1 = integer(receipt.get("l1Fee") or 0)
    success = integer(receipt["status"]) == 1
    c = de.classify_logs(receipt["logs"])
    swaps, errors = verifier.decode_swaps(c) if success else ([], [])
    if success:  # 검증기와 같은 순서: 풀 키를 못 읽은 V4 스왑은 Transfer 로, 그다음 ALTBC·그 밖의 풀 스왑
        swaps, errors = verifier.v4_swaps_from_transfers(c, swaps, errors)
    altbc, aerrors = verifier.decode_altbc_swaps(c) if success else ([], [])
    pool, perrors = verifier.decode_pool_swaps(c) if success else ([], [])
    vault, verrors = verifier.decode_vault_swaps(c) if success else ([], [])
    swaps, verrors = sorted(swaps + altbc + pool + vault, key=lambda s: s["log_index"]), aerrors + perrors + verrors
    groups, offledger = notes(receipt, c, swaps, meta, m)
    tokens = {t["token"] for t in c["transfers"]} | {s[k] for s in swaps for k in ("token_in", "token_out")}
    sender, called = receipt["from"].lower(), (receipt.get("to") or "").lower()
    net = Counter()
    seen = tokens | {sender, called} | {t[k] for t in c["transfers"] for k in ("sender", "recipient")} | {
        s["market"].split(":")[0] for s in swaps}
    for t in c["transfers"]:  # 보낸 EOA + 호출한 컨트랙트 (Transfer 로그만, 네이티브 ETH 제외)
        side = {sender, called}
        net[t["token"]] += (t["recipient"] in side) * t["amount"] - (t["sender"] in side) * t["amount"]
    return dict(
        status=int(success), sender=m(sender), to=m(called) or None,
        gas=dict(l2_wei=str(l2), l1_wei=str(l1), total_wei=str(l2 + l1)),
        transfers=[dict(i=t["log_index"], token=m(t["token"]), sender=m(t["sender"]), recipient=m(t["recipient"]),
                        raw=str(t["amount"])) for t in sorted(c["transfers"], key=lambda t: t["log_index"])],
        swaps=[dict(i=s["log_index"], kind=s["kind"], market=m(s["market"].split(":")[0]),
                    token_in=m(s["token_in"]), raw_in=str(s["amount_in"]), token_out=m(s["token_out"]),
                    raw_out=str(s["amount_out"])) for s in swaps],
        undecoded_swaps=[dict(i=e["log_index"], kind=e["kind"]) for e in errors + verrors],
        events=dict(liquidation=[x["name"] for x in c["liquidation"]], flash=[x["name"] for x in c["flash"]],
                    liquidity=[x["name"] for x in c["liquidity"]], lending=[x["name"] for x in c["lending"]],
                    unidentified=len(c["unidentified"]),
                    non_erc20_transfer=len(c["non_erc20_transfer"]),
                    logs=len(receipt["logs"])),
        sender_net=[dict(token=m(t), raw=str(v)) for t, v in sorted(net.items()) if v],
        notes=groups, offledger=offledger,
    ), tokens, seen


def item(verifier, tx_hash, private=frozenset(), meta=lambda token: None):
    """거래 하나의 해석 자료 (판정 없음). -> (자료, 쓰인 토큰 집합, 나온 주소 집합). 토큰 정보는 build 가 모은다
    (meta: 설명 문장에 쓸 토큰 정보, 없으면 원시 단위로 쓴다). 영수증 부분은 flow, 시각·보낸 값·메서드는 블록 원문에서."""
    src = verifier.src
    receipt = src.call("eth_getTransactionReceipt", [tx_hash])
    block = integer(receipt["blockNumber"])
    blk = src.call("eth_getBlockByNumber", [hex(block), True])
    tx = next(t for t in blk["transactions"] if t["hash"].lower() == tx_hash)
    f, tokens, seen = flow(verifier, receipt, private, meta)
    return dict(
        tx=tx_hash, block=block, tx_index=integer(receipt["transactionIndex"]),
        time=datetime.fromtimestamp(integer(blk["timestamp"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        status=f["status"], sender=f["sender"], to=f["to"], value_wei=str(integer(tx["value"])),
        method=(tx.get("input") or "0x")[:10],
        **{k: f[k] for k in ("gas", "transfers", "swaps", "undecoded_swaps", "events", "sender_net", "notes", "offledger")},
    ), tokens, seen


def raw_int(value):
    """검증기의 원시 단위 수(정수 또는 소수 문자열) -> 반올림한 정수 문자열. 없으면 None."""
    return None if value is None else str(Decimal(str(value)).to_integral_value(ROUND_HALF_EVEN))


def suggestion(e, private=frozenset()):
    """검증기 에피소드 하나 -> 화면의 '프로그램의 제안' 자료. 송신 주소·층·모델 점수는 싣지 않는다.
    순환과 돈은 통과(arbitrage_validated)일 때만 싣는다. 다리는 review_items 의 swaps 와 같은 키에 pool 을 더한다
    (V4 는 market 이 'PoolManager:풀 id' 라 market 에 주소, pool 에 풀 id. 그 밖은 None).
    전송으로 확인한 generic_market 다리는 review_items 의 swaps 에 없다. 돈은 시작 토큰 원시 단위(정수로 반올림)와 가스 wei."""
    m = masker(private)
    out = dict(status=e["status"], gates=[dict(id=g, status=e["gates"][g]["status"]) for g in GATES],
               reasons=list(e["reasons"]), cycle=None, money=None)
    pc = e.get("primary_cycle")
    if e["status"] == "arbitrage_validated" and pc:
        start = pc["start_token"]
        out["cycle"] = dict(start_token=m(start), legs=[
            dict(i=l["log_index"], kind=l["kind"], market=m(l["market"].split(":")[0]), pool=(l["market"].split(":") + [None])[1],
                 token_in=m(l["token_in"]), raw_in=str(l["amount_in"]), token_out=m(l["token_out"]), raw_out=str(l["amount_out"]))
            for l in pc["legs"]])
        out["money"] = dict(gain_raw=raw_int((e.get("net_asset_deltas") or e["net_token_deltas"]).get(start)),
                            gas_raw=raw_int(e["gas"].get("in_start_token")), net_raw=raw_int(e.get("net_profit_start_token")),
                            gas_wei=str(e["gas"]["fee_wei"]))
    return out


def private_addresses(data):
    """레포에 전체 주소로 넣지 않는 주소: known_arb5 5개, 그 대상 틀·검증 결과에 나온 EOA·호출 컨트랙트, 대조군.
    호출 컨트랙트 중 프로토콜 공식 상수(공개 라우터, WETH, USDC)는 빼고 나머지는 모두 가린다 (봇 컨트랙트보다 넓게)."""
    d = Path(data)
    out = set()
    for f in [d / "known_arb5" / "addresses.txt", *sorted((d / "direct_evidence").glob("controls_*.txt"))]:
        if f.exists():
            out |= {l.strip().lower() for l in f.read_text().splitlines() if l.strip().startswith("0x")}
    for f in sorted((d / "direct_evidence").glob("targets_*.json")):
        if "known_arb5" in f.name or "controls" in f.name:
            for t in json.loads(f.read_text()):
                out |= {t["address"].lower(), *(e["eoa"].lower() for e in t.get("eoas", []))}
    for run in ("known_arb5", "known_arb5_v2"):
        f = d / "direct_evidence" / run / "results.json"
        if f.exists():
            for e in json.loads(f.read_text())["episodes"]:
                out |= {x.lower() for x in (e.get("eoa"), e.get("contract")) if x}
    return out - set(de.PUBLIC_ROUTERS) - {de.WETH, de.USDC}


def build(data, src, seed=SEED, progress=print):
    """-> (화면 자료, 검토 키, 검토 목록 행, 실행 요약, 프로그램의 제안)."""
    d = Path(data)
    results_path = d / "direct_evidence" / "random300_v2" / "results.json"
    ranking_path = d / "model" / "hold_ranking_v2.json"
    results = json.loads(results_path.read_text(encoding="utf-8"))
    episodes = results["episodes"]
    ranking = json.loads(ranking_path.read_text(encoding="utf-8"))
    na = [e["tx_hash"].lower() for e in episodes if e["status"] == "not_arbitrage"]  # 영수증은 기존 캐시에서 읽는다 (오프라인)
    swaps = {h: swap_count(r) for h, r in model_compare.receipts(data, na).items()}
    picked, layers = choose(episodes, ranking["rows"], swaps, seed)
    new_layer = json.loads((d / "direct_evidence" / NEW_LAYER_RUN / "results.json").read_text(encoding="utf-8"))
    extra, layers[NEW_LAYER] = choose_new(episodes, new_layer["episodes"], picked, seed)
    suggest_path = d / "direct_evidence" / SUGGEST_RUN / "results.json"
    current = json.loads(suggest_path.read_text(encoding="utf-8"))
    main_ids = len(picked)
    picked = picked + extra  # 기존 118건의 순서·번호는 그대로, 새 항목은 뒤에 이어 붙인다
    # 무작위 300개 주소는 공개 대상이다. 대조군과 겹치는 주소를 가리면 가린 표시가 오히려 대조군임을 드러낸다
    public = {l.strip().lower() for l in (d / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
    private = private_addresses(data) - public
    verifier = de.Verifier(src, TO_BLOCK)
    metas = {}

    def meta_of(token):  # 설명 문장의 토큰 정보. 캐시에 없으면(오프라인) 원시 단위로 쓴다
        if token not in metas:
            try:
                metas[token] = token_meta(src, token)
            except RuntimeError as e:
                if not str(e).startswith("Offline cache miss"):
                    raise
                metas[token] = None
        return metas[token]
    ids = {h: f"RV{i:03d}" for i, h in enumerate(sorted(c["tx_hash"] for c in picked[:main_ids]), start=1)}  # 화면 순서와 무관한 번호
    ids.update({h: f"RV{i:03d}" for i, h in enumerate(sorted(c["tx_hash"] for c in extra), start=main_ids + 1)})   # 추가 층은 RV119 부터
    items, key, tokens, seen = [], [], set(), set()
    for i, c in enumerate(picked, start=1):
        it, toks, addrs = item(verifier, c["tx_hash"], private, meta_of)
        tokens |= toks
        seen |= addrs
        num = f"R{i:02d}"
        items.append(dict(n=num, id=ids[c["tx_hash"]], **it))
        key.append(dict(n=num, id=ids[c["tx_hash"]], tx_hash=c["tx_hash"], layer=c["layer"], verifier=c["verifier"],
                        sender=c["sender"], model_rank=c["rank"], model_score=c["score"]))
        progress(f"{num} {c['tx_hash'][:10]}… (새 요청 {src.requests})")
    meta = {}
    for t in sorted(tokens):
        info = token_meta(src, t)
        meta[masker(private)(t)] = info
    masked = len(seen & private)  # 고른 거래에 나온 비공개 주소 수 (모두 가려 적었다)
    review = dict(
        version=VERSION, seed=seed, n=len(items), guide_version=rl.GUIDE_VERSION,
        columns=list(rl.COLUMNS), labels=list(rl.LABELS),
        sampling=dict(population=f"무작위 300개 주소의 거래 {len(episodes):,}건 (검증기 v2 결과, 추가 층은 새 결과)",
                      rule=f"여러 조건으로 나눈 묶음에서 무작위·순위 순으로 골랐습니다. 일부 묶음은 송신 주소 하나에서 최대 {PER_SENDER}건까지만 골랐습니다. "
                           f"여기에 새 결과에서 새로 통과한 거래 {layers[NEW_LAYER]['pool']}건 중 {layers[NEW_LAYER]['picked']}건을 무작위로 골랐고, 그중 {layers[NEW_LAYER]['already_in_main']}건은 이미 목록에 있던 거래입니다. "
                           "어느 거래가 어느 묶음인지는 검토가 끝날 때까지 적지 않습니다. 검증기의 판단은 거래 화면에 '프로그램의 제안'으로 보여 줍니다"),
        tokens=meta, items=items,
        source=dict(inputs=dict(results=ev.sha256_file(results_path), ranking=ev.sha256_file(ranking_path)), to_block=TO_BLOCK,
                    masked_private=masked),
    )
    sheet = [dict(n=k["n"], id=k["id"], tx_hash=k["tx_hash"], block=x["block"], basescan_url=f"https://basescan.org/tx/{k['tx_hash']}",
                  label="", liquidation="", flash_loan="", note="", labeler="") for k, x in zip(key, items)]
    episode = {e["tx_hash"].lower(): e for e in current["episodes"]}
    suggestions = dict(version=SUGGESTIONS_VERSION, verifier=current["verifier"], guide_version=rl.GUIDE_VERSION, gates=list(GATES),
                       items={h: suggestion(episode[h], private) for h in sorted(c["tx_hash"] for c in picked)},
                       source=dict(results=ev.sha256_file(suggest_path), to_block=current["to_block"]))
    for it in items:  # 못 푼 기록이 남은 판단 불가(보류)는 검토 목록에서 뺀다. 항목은 지우지 않고 표시만 한다
        # 자체 기록으로 바꾼 것도 라벨링 중 목록 고정을 위해 제외 판단에서는 풀지 못한 것으로 센다
        if suggestions["items"][it["tx"]]["status"] == "hold" and any(g["kind"] == "unknown" or g.get("self_log") for g in it["notes"]):
            it["excluded"] = True
    return review, key, sheet, dict(layers=layers, population=len(episodes), senders={
        g: len({k["sender"] for k in key if k["layer"] == g}) for g in [l for l, _ in LAYERS] + [NEW_LAYER]}, masked_private=masked,
        ranking_version=ranking["version"]), suggestions


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="radius-data 폴더 (기본: 저장소 위쪽 폴더에서 찾음. 워크트리에서도 원래 체크아웃의 것을 찾는다)")
    ap.add_argument("--out", required=True, help="출력 폴더 (예: radius-data/review). 새 원문은 <out>/cache")
    ap.add_argument("--items", default=str(ev.ROOT / "mockup-data" / "review_items.json"), help="화면 자료 경로")
    ap.add_argument("--suggestions", default=str(ev.ROOT / "mockup-data" / "review_suggestions.json"),
                    help="프로그램의 제안(검증기 상태·근거·순환) 경로")
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--offline", action="store_true", help="캐시만 읽는다 (네트워크·키 없이)")
    args = ap.parse_args()
    data = Path(args.data) if args.data else next(
        (d / "radius-data" for d in ev.ROOT.parents if (d / "radius-data" / "answer_set").is_dir()), ev.ROOT.parent / "radius-data")
    out = Path(args.out)
    transport = None
    if not args.offline:
        import live_screen  # 키는 ALCHEMY_API_KEY 또는 RADIUS_ENV_FILE. 출력하지 않는다
        transport = live_screen.Transport(live_screen.api_key(), min_interval=MIN_INTERVAL).post
    src = ReviewSource([data / "answer_set" / "raw", data / "direct_evidence" / "cache"], out / "cache",
                       transport=transport, offline=args.offline)
    review, key, sheet, summary, suggestions = build(data, src, args.seed, progress=lambda s: print(s, flush=True))
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "review_key.json", key)
    with open(out / "review_list.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(sheet[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(sheet)
    cached = Counter(json.loads(p.read_text())["request"]["method"] for p in (out / "cache" / "responses").glob("*.meta.json"))
    run = dict(version=VERSION, generated_at=now(), offline=args.offline, new_requests=src.requests, cache_requests_by_method=dict(cached),
               items_sha256=digest((json.dumps(review["items"], ensure_ascii=False, sort_keys=True)).encode()), **summary)
    write_json(out / ("run_offline.json" if args.offline else "run.json"), run)
    Path(args.items).write_text(json.dumps(review, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    Path(args.suggestions).write_text(json.dumps(suggestions, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"items {len(review['items'])} · layers {summary['layers']} · new requests {src.requests} · "
          f"cached responses {sum(cached.values())} -> {args.items}, {args.suggestions}")


if __name__ == "__main__":
    main()
