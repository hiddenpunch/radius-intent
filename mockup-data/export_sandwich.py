"""샌드위치 판정기 결과(radius-data/sandwich/v4/*.json, data-pipeline/sandwich.py sandwich-v4 출력)에서 #/sandwich 화면에 쓰는
필드만 뽑는다.

사용: python3 export_sandwich.py [--root <radius-data 경로>] [--reviews <검토 기록 폴더>] [출력 경로]
기본 출력은 이 폴더의 sandwich.json. 재생성 순서는 docs/USER_MANUAL.md 3.7절.
- 실행 4개(정답셋 구간·Base 1시간·이더리움 1시간·300개 주소의 검증 거래 블록)의 요약 수치와 판정기 상태 개수를 옮긴다.
- 이더리움 후보 전부(상태·되판 구간 포함): 거래 해시는 전체(Etherscan 링크), 주소와 V4 풀 ID 는 앞 6자·끝 4자.
  토큰 수량은 소수 자릿수로 환산한다(순서 그래프용 legs 는 원시 수량, 토큰은 가린 주소와 실행별 tokens). 손익(참고)은 가스 뺀 값, 공격자 묶음 밖으로 나간 ETH(블록 전후 잔액으로 잰 값)까지
  뺀 값, 풀에 ETH 가 없어 당시 가격으로 ETH 로 바꾼 값(규칙 T)을 함께 싣는다.
- Base: 거래 해시·주소를 싣지 않는다. 개수·비율과, 후보의 상태와 모양(순서 간격·추정 Flashblock 조각)만 싣는다.
- 300개 주소의 검증된 아비트라지 거래: 샌드위치·백런 안에서 맡은 역할별 개수만 싣는다.
- --reviews: site-server 의 검토 기록(state/reviews/*.jsonl) 중 샌드위치 묶음(SW 번호)을 review_sandwich.json 의 제안과
  맞대어 개수만 싣는다 (제안별 사람 라벨 표, 판단 불가 수, 같은 판단 수). 검토자 이름·거래 해시·메모는 싣지 않는다.
"""
import argparse, hashlib, json, pathlib, re
from datetime import datetime, timezone
from decimal import Decimal, localcontext

HERE = pathlib.Path(__file__).resolve().parent
RUN_NAMES = ("answer_set", "base_1h", "eth_1h", "random300_validated")
RUN_DIR = ("sandwich", "v4")      # <root>/sandwich/v4/<실행>.json
STATUS_ORDER = ("sandwich_validated", "sandwich_unprofitable", "sandwich_profit_unknown", "hold", "not_sandwich")
SANDWICH_STATUSES = STATUS_ORDER[:3]   # 모양과 순서가 맞는 상태 (손익은 참고)
HUMAN_LABELS = ("sandwich", "not_sandwich", "unclear")
SANDWICH_ID = re.compile(r"SW\d{3}")   # review_labels.SANDWICH_ID 와 같음
SUMMARY_KEYS = ("blocks", "transactions", "swap_transactions", "decoded_swaps", "decode_errors", "markets",
                "opportunities", "sandwiches", "closed_round_trips_without_gain", "sandwich_attackers",
                "sandwich_victims", "sandwich_adjacent", "sandwich_front_victim_same_segment", "segments_per_block",
                "sandwich_split_eoa", "sandwich_by_key", "sandwich_kinds",
                "transfer_matches_swaps", "profit_priced", "profitable_after_gas", "unwrapped", "payout_measured",
                "payout_positive", "profit_priced_after_payout", "profitable_after_payout",
                "front_cheaper_than_victims", "loose_round_trips", "loose_near",
                "backruns_adjacent", "backrun_arbitrage", "backrun_per_block", "per_block", "per_opportunity",
                "null_model", "per_day_upper")


def mask(address):
    """direct_evidence.mask 와 같은 규칙: 앞 6자·끝 4자. 32바이트 값(V4 풀 ID)도 같은 방식으로 가린다."""
    return (address[:6] + "…" + address[-4:] if address and address.startswith("0x") and len(address) in (42, 66)
            else address)


def market_label(market):
    """V4 시장 키는 'PoolManager:풀 ID' 라 PoolManager 가 모든 V4 풀에 같으므로 풀 ID 를 보여 준다."""
    return mask(market.split(":")[1]) if ":" in market else mask(market)


def gwei(wei):
    """수수료 단가 wei -> gwei 문자열 (유효 숫자 3자리)."""
    if wei is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 3
        v = +(Decimal(str(wei)) / Decimal(10) ** 9)
    return format(v.normalize(), "f")


def amount(raw, decimals):
    """원시 수량 -> 소수 문자열 (유효 숫자 6자리). 소수 자릿수를 모르면 원시 값 그대로."""
    if raw is None:
        return None
    value = Decimal(str(raw))
    if decimals is None:
        return format(value, "f")
    with localcontext() as ctx:
        ctx.prec = 6
        v = +(value / (Decimal(10) ** decimals))
    return format(v.normalize(), "f") if v else "0"


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def leg(s, meta, role):
    """거래 한 건의 스왑: 낸 토큰·받은 토큰 (기호·환산 수량)."""
    sym = {t: (m or {}).get("symbol") for t, m in meta.items()}
    dec = {t: (m or {}).get("decimals") for t, m in meta.items()}
    return dict(role=role, tx=s["tx"], index=s["tx_index"], sender=mask(s["eoa"]), contract=mask(s["contract"]),
                paid=amount(s["amount_in"], dec.get(s["token_in"])), paid_symbol=sym.get(s["token_in"]),
                got=amount(s["amount_out"], dec.get(s["token_out"])), got_symbol=sym.get(s["token_out"]),
                gas_gwei=gwei(s.get("gas_price_wei")))


def eth_profit(t):
    """규칙 T: 풀에 ETH 가 없어 시작 토큰 순증가를 당시 가격으로 ETH 로 바꾼 손익(ETH)과 환산 근거. 환산하지 않았으면 None."""
    p = t.get("gain_eth")
    if not p or "net_wei" not in p:
        return None
    return dict(net=amount(p["net_wei"], 18), net_after_payout=amount(p.get("net_after_payout_wei"), 18), basis=p["basis"])


def case(t):
    """이더리움 후보 1건 (사례 표·흐름용). 토큰을 모르면(money 없음) 수량은 원시 단위."""
    m = t["money"] or {}
    base, other = m.get("base_token"), m.get("other_token")
    meta = {base: m.get("base_token_meta"), other: m.get("other_token_meta")} if m else {}
    dec = (m.get("base_token_meta") or {}).get("decimals") if m else None
    num = lambda v: amount(v, dec)  # gain_raw 정수, gas_in_base·net_raw 소수 문자열 (원시 단위)
    wraps = t.get("wraps") or {}
    return dict(block=t["block"], status=t["status"], band=t["band"], kind=t["kind"], market=market_label(t["market"]),
                pair=f"{(m.get('base_token_meta') or {}).get('symbol') or '?'}/{(m.get('other_token_meta') or {}).get('symbol') or '?'}" if m else None,
                base_symbol=(m.get("base_token_meta") or {}).get("symbol") if m else None,
                attacker=mask(t["attacker"]), detected_by=t["detected_by"], closure=t["closure"][:12],
                index_gap=t["index_gap"],
                gain=num(m.get("gain_raw", t["gain"])), gas=num(m.get("gas_in_base")), net=num(m.get("net_raw")),
                gas_eth=amount(m.get("gas_wei"), 18) if m else None, gas_basis=m.get("gas_basis"),
                profitable=m.get("profitable"), transfer_matches=t["transfer_matches_swaps"],
                # 공격자 묶음이 앞·뒤 거래에서 WETH 를 ETH 로 푼 양(ETH), 블록 전후 잔액으로 잰 밖으로 나간 ETH(가스 제외)
                unwrapped_eth=amount(wraps.get("unwrapped_wei"), 18) if wraps else None,
                # 시작 토큰이 ETH/WETH 일 때만: 푼 양 ÷ 같은 토큰 순증가
                unwrapped_share=(str(round(Decimal(wraps["unwrapped_wei"]) / Decimal(m["gain_raw"]), 3))
                                 if wraps and (m.get("base_token_meta") or {}).get("symbol") in ("WETH", "ETH")
                                 and int(wraps["unwrapped_wei"]) > 0 and int(m["gain_raw"]) > 0 else None),
                payout_eth=amount(m.get("payout_wei"), 18) if m else None,
                net_after_payout=num(m.get("net_after_payout_raw")),
                profitable_after_payout=m.get("profitable_after_payout"), gain_eth=eth_profit(t),
                steps=[leg(t["front"], meta, "front"), *[leg(v, meta, "victim") for v in t["victims"]],
                       leg(t["back"], meta, "back")],
                # 순서 그래프(77-review-sandwich.js rsSeqHtml)용: 토큰은 가린 주소로, 수량은 원시 단위 (자릿수는 실행의 tokens)
                legs=[seq_leg(t["front"], "front"), *[seq_leg(v, "victim") for v in t["victims"]], seq_leg(t["back"], "back")])


def seq_leg(s, role):
    return dict(role=role, tx=s["tx"], tx_index=s["tx_index"], token_in=mask(s["token_in"]), raw_in=str(s["amount_in"]),
                token_out=mask(s["token_out"]), raw_out=str(s["amount_out"]))


def case_tokens(candidates):
    """후보들의 시작·상대 토큰 기호·자릿수 (가린 주소 키). 토큰을 모르는 후보(money 없음)는 넣지 않는다."""
    out = {}
    for t in candidates:
        m = t["money"] or {}
        for k in ("base", "other"):
            if m.get(k + "_token") and m.get(k + "_token_meta"):
                out[mask(m[k + "_token"])] = dict(symbol=m[k + "_token_meta"].get("symbol"), decimals=m[k + "_token_meta"].get("decimals"))
    return dict(sorted(out.items()))


def base_hit(t):
    """Base 후보 1건: 거래 해시·주소 없이 상태와 모양만 (순서 간격, 추정 Flashblock 조각, EOA 분리, 순증가)."""
    m = t["money"] or {}
    meta = m.get("base_token_meta") or {}
    return dict(block=t["block"], status=t["status"], band=t["band"], reasons=list(t["reasons"]), kind=t["kind"],
                detected_by=t["detected_by"], index_gap=t["index_gap"], segments=t["segments"],
                block_segments=t["block_segments"], front_victim_same_segment=t["front_victim_same_segment"],
                split_eoa=t["front"]["eoa"] != t["back"]["eoa"], closure=t["closure"][:12],
                gain=amount(m.get("gain_raw"), meta.get("decimals")), base_symbol=meta.get("symbol"),
                other_symbol=(m.get("other_token_meta") or {}).get("symbol"), profitable=m.get("profitable"),
                transfer_matches=t["transfer_matches_swaps"])


def pick_case(cases):
    """화면 흐름에 쓸 1건: 밖으로 나간 ETH 까지 잴 수 있고(가스·지급 뺀 손익 있음), 그래도 이익이고, 전송 로그가
    스왑 이익과 맞고, 시작 토큰이 WETH 인 것 중 가스·지급 뺀 순이익이 가장 큰 것. 없으면 첫 건."""
    good = [c for c in cases if c["profitable_after_payout"] and c["transfer_matches"] and c["base_symbol"] == "WETH"]
    return max(good, key=lambda c: Decimal(c["net_after_payout"])) if good else (cases[0] if cases else None)


def review_counts(reviews, suggestions=HERE / "review_sandwich.json"):
    """사람 검토 결과를 개수로만. reviews: 검토 기록 폴더(*.jsonl), suggestions: 검토 화면 자료(review_sandwich.json).
    샌드위치 묶음 기록(id SW001…)만 읽고, 파일 이름·줄 순서(시간 순)로 같은 id 의 뒤 기록이 앞을 덮는다
    (site-server /api/review/saved 와 같은 규칙). 이름·거래 해시·메모 내용은 돌려주지 않는다."""
    latest = {}
    for f in sorted(reviews.glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line) if line.strip() else {}
            if SANDWICH_ID.fullmatch(str(r.get("id") or "")):
                latest[r["id"]] = r
    data = json.loads(suggestions.read_text(encoding="utf-8"))
    items = data["items"]
    cross = {}
    for it in items:
        row = cross.setdefault(it["suggestion"]["status"], dict.fromkeys((*HUMAN_LABELS, "unlabeled"), 0))
        row[latest[it["id"]]["label"] if it["id"] in latest else "unlabeled"] += 1
    known = {it["id"] for it in items}
    return dict(items=len(items), candidates=sum(any(l["role"] == "front" for l in it["legs"]) for it in items),
                backruns=sum(not any(l["role"] == "front" for l in it["legs"]) for it in items),
                chains={ch: sum(it["chain"] == ch for it in items) for ch in sorted({it["chain"] for it in items})},
                labeled=sum(it["id"] in latest for it in items),
                crosstab={s: cross[s] for s in (*STATUS_ORDER, *sorted(set(cross) - set(STATUS_ORDER))) if s in cross},
                unclear=sum(row["unclear"] for row in cross.values()),
                # 같은 판단: 샌드위치 상태 3개 -> 사람 '샌드위치', 아님 -> 사람 '샌드위치 아님'. 보류는 같은 판단이 없다
                agree=sum(cross.get(s, {}).get("sandwich", 0) for s in SANDWICH_STATUSES)
                + cross.get("not_sandwich", {}).get("not_sandwich", 0),
                with_note=sum(bool(str(latest[i].get("note") or "").strip()) for i in known & set(latest)),
                not_in_items=len(set(latest) - known), suggestions_version=data.get("verifier"),
                reviewed_until=max((latest[i]["reviewed_at"] for i in known & set(latest)), default=None))


def export(root, reviews=None):
    runs, inputs, version, tolerance = {}, {}, None, None
    for name in RUN_NAMES:
        path = root.joinpath(*RUN_DIR, f"{name}.json")
        if not path.exists():
            continue
        raw = path.read_bytes()
        r = json.loads(raw)
        version = r["version"]
        # 되판 비율: 엄격(1e-4)은 "정확히 되팖" 참고, 느슨(10%)이 v4 의 되팖 근거
        tolerance = dict(reference=r["closure_tolerance"], decision=r["loose_tolerance"])
        inputs[name] = dict(file="/".join(("radius-data", *RUN_DIR, f"{name}.json")), sha256=hashlib.sha256(raw).hexdigest(),
                            code_sha256=r["code_sha256"], generated_at=r["generated_at"])
        times = sorted(r["block_times"].values())
        runs[name] = dict(label=r["label"], chain=r["chain"], first_block=r["first_block"], last_block=r["last_block"],
                          start_utc=utc(times[0]), end_utc=utc(times[-1]), minutes=round((times[-1] - times[0]) / 60, 1),
                          **{k: r["summary"][k] for k in SUMMARY_KEYS})
        v = r["summary"]["verifier"]
        runs[name]["verifier"] = dict(candidates=v["candidates"], bands=v["bands"], statuses=v["statuses"])
        if r["chain"] == "eth":
            cases = [case(t) for t in r["candidates"]]
            runs[name]["cases"] = cases
            runs[name]["case"] = pick_case(cases)
            runs[name]["tokens"] = case_tokens(r["candidates"])
            weth = [c for c in cases if c["net"] is not None and c["base_symbol"] == "WETH"]
            nets = sorted(Decimal(c["net"]) for c in weth)
            paid = [c for c in weth if c["net_after_payout"] is not None]
            runs[name]["weth_net"] = dict(n=len(nets), median=str(nets[len(nets) // 2]) if nets else None,
                                          total=str(sum(nets)) if nets else None,
                                          # 밖으로 나간 ETH 까지 잰 건: 가스만 뺀 합계와 지급까지 뺀 합계 (같은 건끼리)
                                          paid_n=len(paid), paid_total_gas_only=str(sum(Decimal(c["net"]) for c in paid)),
                                          paid_total=str(sum(Decimal(c["net_after_payout"]) for c in paid)))
        else:
            runs[name]["hits"] = [base_hit(t) for t in r["candidates"]]
        if "validated_check" in r:
            v = r["validated_check"]
            runs[name]["validated_check"] = dict(transactions=v["transactions"], with_role=v["with_role"], roles=v["roles"])
    first = next(iter(inputs.values()), {})
    summary = root.joinpath(*RUN_DIR, "summary.json")
    cache = json.loads(summary.read_text()).get("cache_responses") if summary.exists() else None
    return dict(meta=dict(version=version, exported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          code_sha256=first.get("code_sha256"), inputs=inputs, closure_tolerance=tolerance,
                          cache_responses=cache),
                runs=runs, review=review_counts(reviews) if reviews else None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=pathlib.Path, default=HERE.parent / "radius-data")
    ap.add_argument("--reviews", type=pathlib.Path, help="검토 기록 폴더 (site-server state/reviews). 없으면 review 는 null")
    ap.add_argument("out", nargs="?", type=pathlib.Path, default=HERE / "sandwich.json")
    args = ap.parse_args()
    data = export(args.root, args.reviews)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", args.out, {k: v["verifier"]["statuses"] for k, v in data["runs"].items()},
          {k: data["review"][k] for k in ("items", "labeled", "agree", "unclear")} if data["review"] else None)


if __name__ == "__main__":
    main()
