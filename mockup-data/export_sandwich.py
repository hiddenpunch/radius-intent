"""샌드위치 탐지 결과(radius-data/sandwich/*.json, data-pipeline/sandwich.py 출력)에서 #/sandwich 화면에 쓰는 필드만 뽑는다.

사용: python3 export_sandwich.py [--root <radius-data 경로>] [출력 경로]
기본 출력은 이 폴더의 sandwich.json. 재생성 순서는 docs/parts/sandwich.md.
- 실행 4개(정답셋 구간·Base 1시간·이더리움 1시간·300개 주소의 검증 거래 블록)의 요약 수치는 그대로 옮긴다.
- 이더리움 샌드위치: 거래 해시는 전체(Etherscan 링크), 주소는 앞 6자·끝 4자. 토큰 수량은 소수 자릿수로 환산한다.
- Base: 거래 해시·주소를 싣지 않는다. 개수·비율과, 규칙에 걸린 건의 모양(순서 간격·추정 Flashblock 조각)만 싣는다.
- 300개 주소의 검증된 아비트라지 거래: 샌드위치·백런 안에서 맡은 역할별 개수만 싣는다.
"""
import argparse, hashlib, json, pathlib
from datetime import datetime, timezone
from decimal import Decimal, localcontext

HERE = pathlib.Path(__file__).resolve().parent
RUN_NAMES = ("answer_set", "base_1h", "eth_1h", "random300_validated")
SUMMARY_KEYS = ("blocks", "transactions", "swap_transactions", "decoded_swaps", "decode_errors", "markets",
                "opportunities", "sandwiches", "closed_round_trips_without_gain", "sandwich_attackers",
                "sandwich_victims", "sandwich_adjacent", "sandwich_front_victim_same_segment", "segments_per_block",
                "sandwich_split_eoa", "sandwich_by_key", "sandwich_kinds",
                "transfer_matches_swaps", "profit_priced", "profitable_after_gas", "loose_round_trips",
                "backruns_adjacent", "backrun_arbitrage", "backrun_per_block", "per_block", "per_opportunity",
                "null_model", "per_day_upper")


def mask(address):
    """direct_evidence.mask 와 같은 규칙: 앞 6자·끝 4자."""
    return address[:6] + "…" + address[-4:] if address and address.startswith("0x") and len(address) == 42 else address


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
                got=amount(s["amount_out"], dec.get(s["token_out"])), got_symbol=sym.get(s["token_out"]))


def case(t):
    """이더리움 샌드위치 1건 (사례 표·흐름용). 토큰을 모르면(money 없음) 수량은 원시 단위."""
    m = t["money"] or {}
    base, other = m.get("base_token"), m.get("other_token")
    meta = {base: m.get("base_token_meta"), other: m.get("other_token_meta")} if m else {}
    dec = (m.get("base_token_meta") or {}).get("decimals") if m else None
    num = lambda v: amount(v, dec)  # gain_raw 정수, gas_in_base·net_raw 소수 문자열 (원시 단위)
    return dict(block=t["block"], kind=t["kind"], market=mask(t["market"].split(":")[0]),
                pair=f"{(m.get('base_token_meta') or {}).get('symbol') or '?'}/{(m.get('other_token_meta') or {}).get('symbol') or '?'}" if m else None,
                base_symbol=(m.get("base_token_meta") or {}).get("symbol") if m else None,
                attacker=mask(t["attacker"]), detected_by=t["detected_by"], closure=t["closure"][:12],
                index_gap=t["index_gap"],
                gain=num(m.get("gain_raw")), gas=num(m.get("gas_in_base")), net=num(m.get("net_raw")),
                gas_eth=amount(m.get("gas_wei"), 18) if m else None, gas_basis=m.get("gas_basis"),
                profitable=m.get("profitable"), transfer_matches=t["transfer_matches_swaps"],
                steps=[leg(t["front"], meta, "front"), *[leg(v, meta, "victim") for v in t["victims"]],
                       leg(t["back"], meta, "back")])


def base_hit(t):
    """Base 에서 규칙에 걸린 건: 거래 해시·주소 없이 모양만 (순서 간격, 추정 Flashblock 조각, EOA 분리, 순증가)."""
    m = t["money"] or {}
    meta = m.get("base_token_meta") or {}
    return dict(block=t["block"], kind=t["kind"], detected_by=t["detected_by"], index_gap=t["index_gap"],
                segments=t["segments"], front_victim_same_segment=t["front_victim_same_segment"],
                split_eoa=t["front"]["eoa"] != t["back"]["eoa"], closure=t["closure"][:12],
                gain=amount(m.get("gain_raw"), meta.get("decimals")), base_symbol=meta.get("symbol"),
                other_symbol=(m.get("other_token_meta") or {}).get("symbol"), profitable=m.get("profitable"),
                transfer_matches=t["transfer_matches_swaps"])


def pick_case(cases):
    """화면 흐름에 쓸 1건: 가스 뺀 손익을 계산할 수 있고, 전송 로그가 스왑 이익과 맞고, 시작 토큰이 WETH 인 것 중
    가스 뺀 순이익이 가장 큰 것. 없으면 첫 건."""
    good = [c for c in cases if c["profitable"] and c["transfer_matches"] and c["base_symbol"] == "WETH"]
    return max(good, key=lambda c: Decimal(c["net"])) if good else (cases[0] if cases else None)


def export(root):
    runs, inputs = {}, {}
    for name in RUN_NAMES:
        path = root / "sandwich" / f"{name}.json"
        if not path.exists():
            continue
        raw = path.read_bytes()
        r = json.loads(raw)
        inputs[name] = dict(file=f"radius-data/sandwich/{name}.json", sha256=hashlib.sha256(raw).hexdigest(),
                            code_sha256=r["code_sha256"], generated_at=r["generated_at"])
        times = sorted(r["block_times"].values())
        runs[name] = dict(label=r["label"], chain=r["chain"], first_block=r["first_block"], last_block=r["last_block"],
                          start_utc=utc(times[0]), end_utc=utc(times[-1]), minutes=round((times[-1] - times[0]) / 60, 1),
                          **{k: r["summary"][k] for k in SUMMARY_KEYS})
        if r["chain"] == "eth":
            cases = [case(t) for t in r["sandwiches"] if t["is_sandwich"]]
            runs[name]["cases"] = cases
            runs[name]["case"] = pick_case(cases)
            nets = sorted(Decimal(c["net"]) for c in cases if c["net"] is not None and c["base_symbol"] == "WETH")
            runs[name]["weth_net"] = dict(n=len(nets), median=str(nets[len(nets) // 2]) if nets else None,
                                          total=str(sum(nets)) if nets else None)
        else:
            runs[name]["hits"] = [base_hit(t) for t in r["sandwiches"] if t["is_sandwich"]]
        if "validated_check" in r:
            v = r["validated_check"]
            runs[name]["validated_check"] = dict(transactions=v["transactions"], with_role=v["with_role"], roles=v["roles"])
    first = next(iter(inputs.values()), {})
    summary = root / "sandwich" / "summary.json"
    cache = json.loads(summary.read_text()).get("cache_responses") if summary.exists() else None
    return dict(meta=dict(version="sandwich-v1", exported_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          code_sha256=first.get("code_sha256"), inputs=inputs, closure_tolerance="1/10000",
                          loose_tolerance="1/10", cache_responses=cache),
                runs=runs)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=pathlib.Path, default=HERE.parent / "radius-data")
    ap.add_argument("out", nargs="?", type=pathlib.Path, default=HERE / "sandwich.json")
    args = ap.parse_args()
    data = export(args.root)
    args.out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", args.out, {k: (v["sandwiches"], v["backruns_adjacent"]) for k, v in data["runs"].items()})


if __name__ == "__main__":
    main()
