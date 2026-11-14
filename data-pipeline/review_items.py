"""검토 루프(G): 사람 검토자에게 줄 정답셋 거래 30건을 고르고, 화면 #/review 가 쓸 거래 해석 자료를 만든다.

고르기 (`choose`): 정답셋 184건(answer_set)을 예비 라벨(재판정 > 독립 판정기, evaluate_answer_set.build_rows)로
  아비트라지 / 아님(not_arbitrage) / 기타(lp_redemption·liquidation·unclear) 세 층으로 나누고, 층 크기에 비례해
  (최대 잉여 방식) n 건을 SEED 로 뽑는다. 검증기 상태는 고르는 데 쓰지 않는다. 화면 순서는 SEED+1 로 섞는다.
해석 (`item`): 거래 영수증·블록 원문에서 토큰 이동(로그 순서), 스왑 순서, 가스비(L2 실행비 + L1 데이터비),
  이벤트 이름을 뽑는다. 순환·근거·상태 같은 판정은 하지 않는다 (라벨 작성자가 직접 판단한다).
원문: 기존 캐시(answer_set/raw, direct_evidence/cache)는 읽기만 한다. 거기 없는 응답(토큰 symbol·decimals 의
  고정 블록 eth_call)은 <out>/cache 에 바이트 그대로 저장하고, --offline 은 캐시만 읽어 같은 결과를 낸다.
공개 범위: 비공개 주소(known_arb5 5개와 그 컨트랙트, 대조군)는 화면 자료에서 0x1234…abcd 로 가린다.

출력:
  <out>/review_list.csv          검토자에게 줄 목록 (번호, 거래 해시, 블록, Basescan 링크, 빈 라벨 칸). 레포 밖
  <out>/review_key.json          고른 거래의 예비 라벨·출처·검증기 상태·층·재판정 여부 (검토자에게 주지 않는다)
  <out>/run.json                 층별 수, 새 요청 수, 캐시 응답 수(메서드별) (--offline 이면 run_offline.json)
  mockup-data/review_items.json  화면 자료 (--items)

사용:
  RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/review_items.py --out radius-data/review
  python3 data-pipeline/review_items.py --out radius-data/review --offline
"""
import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import random
from pathlib import Path

import direct_evidence as de
import evaluate_answer_set as ev
import review_labels as rl
from pipeline import digest, integer, now, write_json

VERSION = "review-items-v1"
SEED = 20261114
N = 30
TO_BLOCK = de.DEFAULT_TO_BLOCK  # 토큰 symbol·decimals 를 읽는 고정 블록 (정답셋 구간의 끝 블록)
GROUPS = ("arbitrage", "not_arbitrage", "other")
SYMBOL, DECIMALS = "0x95d89b41", "0x313ce567"
NATIVE = {"symbol": "ETH", "decimals": 18}
MIN_INTERVAL = 0.25  # 초당 4요청 이하 (다른 갈래와 같은 키를 나눠 쓴다)


def group_of(label):
    return label if label in ("arbitrage", "not_arbitrage") else "other"


def quotas(sizes, n):
    """층 크기에 비례한 배분 (최대 잉여 방식, 잉여가 같으면 GROUPS 순서). sizes: {층: 크기}."""
    total = sum(sizes.values())
    exact = {g: sizes[g] * n / total for g in GROUPS}
    q = {g: int(exact[g]) for g in GROUPS}
    for g in sorted(GROUPS, key=lambda g: (-(exact[g] - q[g]), GROUPS.index(g)))[:n - sum(q.values())]:
        q[g] += 1
    return q


def choose(rows, n=N, seed=SEED):
    """rows: evaluate_answer_set.build_rows 의 answer_set 행. -> (화면 순서로 섞은 행 목록, 층별 {pool, picked})."""
    by = {g: sorted((r for r in rows if group_of(r["label"]) == g), key=lambda r: r["tx_hash"]) for g in GROUPS}
    q = quotas({g: len(by[g]) for g in GROUPS}, n)
    rng = random.Random(seed)
    picked = [r for g in GROUPS for r in rng.sample(by[g], q[g])]
    random.Random(seed + 1).shuffle(picked)
    return picked, {g: dict(pool=len(by[g]), picked=q[g]) for g in GROUPS}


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


def item(verifier, tx_hash, private=frozenset()):
    """거래 하나의 해석 자료 (판정 없음). -> (자료, 쓰인 토큰 집합, 나온 주소 집합). 토큰 정보는 build 가 모은다."""
    src, m = verifier.src, masker(private)
    receipt = src.call("eth_getTransactionReceipt", [tx_hash])
    block = integer(receipt["blockNumber"])
    blk = src.call("eth_getBlockByNumber", [hex(block), True])
    tx = next(t for t in blk["transactions"] if t["hash"].lower() == tx_hash)
    l2 = integer(receipt["gasUsed"]) * integer(receipt["effectiveGasPrice"])
    l1 = integer(receipt.get("l1Fee") or 0)
    success = integer(receipt["status"]) == 1
    c = de.classify_logs(receipt["logs"])
    swaps, errors = verifier.decode_swaps(c) if success else ([], [])
    vault, verrors = verifier.decode_vault_swaps(c) if success else ([], [])
    swaps = sorted(swaps + vault, key=lambda s: s["log_index"])
    tokens = {t["token"] for t in c["transfers"]} | {s[k] for s in swaps for k in ("token_in", "token_out")}
    sender, called = receipt["from"].lower(), (receipt.get("to") or "").lower()
    net = Counter()
    seen = tokens | {sender, called} | {t[k] for t in c["transfers"] for k in ("sender", "recipient")} | {
        s["market"].split(":")[0] for s in swaps}
    for t in c["transfers"]:  # 보낸 EOA + 호출한 컨트랙트 (Transfer 로그만, 네이티브 ETH 제외)
        side = {sender, called}
        net[t["token"]] += (t["recipient"] in side) * t["amount"] - (t["sender"] in side) * t["amount"]
    return dict(
        tx=tx_hash, block=block, tx_index=integer(receipt["transactionIndex"]),
        time=datetime.fromtimestamp(integer(blk["timestamp"]), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        status=int(success), sender=m(sender), to=m(called) or None, value_wei=str(integer(tx["value"])),
        method=(tx.get("input") or "0x")[:10],
        gas=dict(l2_wei=str(l2), l1_wei=str(l1), total_wei=str(l2 + l1)),
        transfers=[dict(i=t["log_index"], token=m(t["token"]), sender=m(t["sender"]), recipient=m(t["recipient"]),
                        raw=str(t["amount"])) for t in sorted(c["transfers"], key=lambda t: t["log_index"])],
        swaps=[dict(i=s["log_index"], kind=s["kind"], market=m(s["market"].split(":")[0]),
                    token_in=m(s["token_in"]), raw_in=str(s["amount_in"]), token_out=m(s["token_out"]),
                    raw_out=str(s["amount_out"])) for s in swaps],
        undecoded_swaps=[dict(i=e["log_index"], kind=e["kind"]) for e in errors + verrors],
        events=dict(liquidation=[x["name"] for x in c["liquidation"]], flash=[x["name"] for x in c["flash"]],
                    liquidity=[x["name"] for x in c["liquidity"]], lending=[x["name"] for x in c["lending"]],
                    unidentified=len(c["unidentified"]), non_erc20_transfer=len(c["non_erc20_transfer"]),
                    logs=len(receipt["logs"])),
        sender_net=[dict(token=m(t), raw=str(v)) for t, v in sorted(net.items()) if v],
    ), tokens, seen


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


def build(data, src, n=N, seed=SEED, progress=print):
    """-> (화면 자료, 검토 키, 검토 목록 행, 실행 요약)."""
    paths, inp = ev.load_inputs(data)
    rows = [r for r in ev.build_rows(inp) if r["source"] == "answer_set"]
    as_id = {c["tx_hash"].lower(): c["id"] for c in inp["candidates"]["candidates"]}
    picked, strata = choose(rows, n, seed)
    private = private_addresses(data)
    verifier = de.Verifier(src, TO_BLOCK)
    items, key, tokens, seen = [], [], set(), set()
    for i, r in enumerate(picked, start=1):
        it, toks, addrs = item(verifier, r["tx_hash"], private)
        tokens |= toks
        seen |= addrs
        num = f"R{i:02d}"
        prelim_source = "adjudicated" if r["adj"] else "labeller"
        items.append(dict(n=num, id=as_id[r["tx_hash"]], **it,
                          reveal=dict(verifier=r["status"], preliminary=r["label"], preliminary_source=prelim_source)))
        key.append(dict(n=num, id=as_id[r["tx_hash"]], blind_id=r["id"], tx_hash=r["tx_hash"], stratum=r["stratum"],
                        group=group_of(r["label"]), preliminary=r["label"], preliminary_source=prelim_source,
                        verifier=r["status"]))
        progress(f"{num} {r['tx_hash'][:10]}… (새 요청 {src.requests})")
    meta = {}
    for t in sorted(tokens):
        info = token_meta(src, t)
        meta[masker(private)(t)] = info
    masked = len(seen & private)  # 30건에 나온 비공개 주소 수 (모두 가려 적었다)
    review = dict(
        version=VERSION, seed=seed, n=len(items), guide_version=rl.GUIDE_VERSION,
        columns=list(rl.COLUMNS), labels=list(rl.LABELS),
        sampling=dict(rule="예비 라벨 기준 세 층(아비트라지 / not_arbitrage / 기타: lp_redemption·liquidation·unclear)에 "
                           "비례 배분(최대 잉여), 층 안에서 무작위. 검증기 상태는 쓰지 않음",
                      strata=strata, adjudicated=sum(1 for k in key if k["preliminary_source"] == "adjudicated"),
                      by_stratum=dict(Counter(k["stratum"] for k in key))),
        tokens=meta, items=items,
        source=dict(inputs={k: ev.sha256_file(p) for k, p in paths.items()}, to_block=TO_BLOCK,
                    masked_private=masked),
    )
    sheet = [dict(n=k["n"], id=k["id"], tx_hash=k["tx_hash"], block=x["block"], basescan_url=f"https://basescan.org/tx/{k['tx_hash']}",
                  label="", liquidation="", flash_loan="", note="", labeler="") for k, x in zip(key, items)]
    return review, key, sheet, dict(strata=strata, masked_private=masked)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="radius-data 폴더 (기본: 저장소 위쪽 폴더에서 찾음. 워크트리에서도 원래 체크아웃의 것을 찾는다)")
    ap.add_argument("--out", required=True, help="출력 폴더 (예: radius-data/review). 새 원문은 <out>/cache")
    ap.add_argument("--items", default=str(ev.ROOT / "mockup-data" / "review_items.json"), help="화면 자료 경로")
    ap.add_argument("--n", type=int, default=N)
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
    review, key, sheet, summary = build(data, src, args.n, args.seed, progress=lambda s: print(s, flush=True))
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
    print(f"items {len(review['items'])} · strata {summary['strata']} · new requests {src.requests} · "
          f"cached responses {sum(cached.values())} -> {args.items}")


if __name__ == "__main__":
    main()
