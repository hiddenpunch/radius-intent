"""청산 판정 결과(radius-data/liquidation/*/results.json)에서 #/liquidation 화면과 주소 상세 '청산 근거'에 쓰는 필드만 뽑는다.

사용: python3 export_liquidation.py [--root <radius-data 경로>] [출력 경로]
기본 출력은 이 폴더의 liquidation.json. 재생성 순서는 docs/USER_MANUAL.md 3.7절.
- 실행 4개(알려진 5개 known_arb5 · 대조군 controls · 무작위 300개 random300 · 정답셋 answer_set): 검사 거래 수, 상태별 개수,
  근거별 상태 분포, 보너스·순수익·가스 합계(ETH), 청산 거래 상세(프로토콜, 상환·압류 자산과 수량, 보너스·가스·순수익, 7개 근거).
  알려진 5개와 대조군은 비공개로 받은 주소라 주소를 0x1234…abcd 로 가린다. 블록·시각·거래 해시가 함께 있으면 공개 체인에서
  전체 주소를 바로 되찾을 수 있으므로, 이 두 실행의 거래 행에는 블록·시각·해시를 싣지 않고 순번 ID(청산 01…)만 둔다.
  같은 까닭으로 거래 하나를 특정할 수 있는 금액(수량, 보너스·가스·순수익, 근거 문장 안의 숫자, 거래가 하나뿐인 EOA 의 합계)은
  유효숫자 3자리로 줄이고 원시 수량은 싣지 않는다. 근거 설명 문장 안의 주소는 가리고 해시는 지운다.
- 무작위 300개 주소(공개 표본): 청산 거래가 있는 주소별 상세(가리지 않음). 주소 상세 화면의 '청산 근거'가 읽는다.
- 알려진 5개 EOA 의 주소 단계: 그 주소의 수집 원문(radius-data/known_arb5/raw)을 screen_addresses.screen 으로 다시 점수 매기고
  screen_scoring.apply(direct=검증기 v3, liquidation=청산 판정) 로 단계를 붙인다 (주소는 가리고 관측 구간 시각은 싣지 않음).
- 예비 라벨과의 대조: 라벨의 liquidation 열(또는 라벨 'liquidation')과 영수증의 청산 이벤트 유무.
판정·수치는 results.json 값을 그대로 옮기고, wei 를 ETH 로, 원시 수량을 소수 자릿수로만 환산한다.
"""
import argparse, csv, hashlib, json, pathlib, re, sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from decimal import Decimal, localcontext

HERE = pathlib.Path(__file__).resolve().parent
PIPELINE = HERE.parent / "data-pipeline"
# 청산 판정 실행(검증기 v2 결과를 입력으로 만든 것)과, 청산 이벤트 유무·주소 단계를 읽는 검증기 결과(화면과 같은 v3)
RUNS = {"known_arb5": ("liquidation/known_arb5", "direct_evidence/known_arb5_v3/results.json"),
        "controls": ("liquidation/controls", "direct_evidence/controls_v3/results.json"),
        "random300": ("liquidation/random300", "direct_evidence/random300_v3/results.json"),
        "answer_set": ("liquidation/answer_set", "answer_set/predictions_v2.json")}
MASKED = ("known_arb5", "controls")  # 비공개로 받은 주소
STATUSES = ("liquidation_validated", "liquidation_unprofitable", "liquidation_not_subject", "hold")
GATE_STATES = ("met", "not_met", "pending", "alternative_observed")
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
HASH = re.compile(r"0x[0-9a-fA-F]{64}(?![0-9a-fA-F])")
NUMBER = re.compile(r"(?<![0-9A-Za-z.…])\d+(?:\.\d+)?(?![0-9A-Za-z])")  # 16진 단어·가린 주소(…76c3) 안의 숫자는 제외
SIGNIFICANT = 3  # 가린 실행의 금액 유효숫자


def mask(address):
    """direct_evidence.mask 와 같은 규칙: 앞 6자·끝 4자."""
    return address[:6] + "…" + address[-4:] if address and address.startswith("0x") and len(address) == 42 else address


def mask_text(text):
    """문장 안의 거래 해시는 지우고 주소는 가린다 (해시 먼저: 주소 패턴이 해시 앞부분에 걸리지 않게).
    숫자는 유효숫자 3자리로 줄인다 (로그 번호처럼 3자리 이하는 그대로)."""
    text = ADDRESS.sub(lambda m: mask(m.group(0).lower()), HASH.sub("(거래 해시 가림)", text or ""))
    return NUMBER.sub(lambda m: coarse(m.group(0)), text)


def coarse(value):
    """소수 문자열 → 유효숫자 3자리 문자열 (None·'0' 은 그대로). 가린 실행의 금액이 거래 하나를 특정하지 않게 한다."""
    if value is None:
        return None
    d = Decimal(str(value))
    if not d or len(d.normalize().as_tuple().digits) <= SIGNIFICANT:
        return str(value)
    return format(d, f".{SIGNIFICANT}g")


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def find_root(explicit=None):
    if explicit:
        return pathlib.Path(explicit)
    for base in (HERE.parent, *HERE.parents):  # 워크트리(.claude/worktrees/…)에서도 원래 체크아웃의 radius-data 를 찾는다
        if (base / "radius-data" / RUNS["known_arb5"][0] / "results.json").exists():
            return base / "radius-data"
    raise FileNotFoundError("radius-data/liquidation/known_arb5/results.json 없음")


def eth(wei):
    """wei(정수 또는 분수 소수 문자열) → ETH 소수 문자열 (12자리, 끝 0 제거)."""
    if wei is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        s = format((Decimal(str(wei)) / Decimal(10) ** 18).quantize(Decimal(1).scaleb(-12)), "f")
    s = (s.rstrip("0").rstrip(".") if "." in s else s) or "0"
    return "0" if s in ("-0", "") else s


def units(raw, decimals):
    if raw is None or decimals is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 60
        s = format((Decimal(str(raw)) / Decimal(10) ** decimals).quantize(Decimal(1).scaleb(-min(decimals, 12))), "f")
    return (s.rstrip("0").rstrip(".") if "." in s else s) or "0"


def side(token, amount, value_wei, tokens, hide):
    t = tokens.get(token) or {}
    c = coarse if hide else (lambda x: x)
    return dict(token=(mask(token) if hide else token), symbol=t.get("symbol"), amount=c(units(amount, t.get("decimals"))),
                raw=None if amount is None or hide else str(amount), value_eth=c(eth(value_wei)))


def episode_row(r, hide, number=None):
    """청산 거래 한 건. hide=True 면 주소를 가리고, 블록·시각·해시 대신 순번 ID(number)만 두며, 금액을 유효숫자 3자리로 줄인다."""
    a = mask if hide else (lambda x: x)
    text = mask_text if hide else (lambda x: x)
    e = (lambda wei: coarse(eth(wei))) if hide else eth
    tokens, money = r.get("tokens", {}), r["money"]
    share = money.get("bonus_share") and str(round(float(money["bonus_share"]), 4))
    where = dict(id=f"청산 {number:02d}", tx=None, block=None, time=None) if hide else dict(
        id=None, tx=r["tx_hash"], block=r["block_number"], time=r["timestamp"])
    return dict(
        **where, eoa=a(r["eoa"]), contract=a(r["contract"]), status=r["status"],
        liquidations=[dict(log_index=l["log_index"], protocol=l["protocol"], emitter=a(l["emitter"]),
                           borrower=a(l["borrower"]),
                           debt=side(l["debt_token"], l["debt_amount"], l.get("debt_value_wei"), tokens, hide),
                           collateral=side(l["collateral_token"], l["collateral_amount"], l.get("collateral_value_wei"), tokens, hide),
                           bonus_eth=e(l.get("bonus_wei")), repay_log=l["repay_log"], seize_log=l["seize_log"])
                      for l in r["liquidations"]],
        unsupported=[l["name"] for l in r["unsupported_liquidations"]],
        money=dict(bonus_eth=e(money["bonus_wei"]), gross_eth=e(money["gross_wei"]), gas_eth=e(r["gas"]["fee_wei"]),
                   l2_eth=e(r["gas"]["l2_execution_wei"]), l1_eth=e(r["gas"]["l1_data_wei"]),
                   net_eth=e(money["net_wei"]), bonus_share=coarse(share) if hide else share,
                   verified=money["verified"], left_unlinked_eth=e(r.get("value_left_unlinked_wei")) if int(r.get("value_left_unlinked_wei") or 0) else None),
        # swaps: 해석된 스왑만 (공개 시장 다리는 generic_markets 로 따로 센다)
        flash_loan=bool(r.get("flash")), flash_repaid=bool(r.get("flash_loan_funding")), swaps=len(r.get("swaps", [])),
        generic_markets=sum(1 for g in r.get("generic_markets", []) if g["public"]),
        gates=[dict(id=g, status=r["gates"][g]["status"], detail=text(r["gates"][g]["detail"]),
                    log_indices=sorted({i for x in r["gates"][g]["evidence"] for i in x.get("log_indices", [])}),
                    rpc_sources=sum(1 for x in r["gates"][g]["evidence"] if x.get("method")))
               for g in r["gates"]],
        reasons=r["reasons"], rules=r["rules_applied"])


def counts_of(rows):
    c = Counter(r["status"] for r in rows)
    return {s: c.get(s, 0) for s in STATUSES}


def address_entry(records):
    """주소 한 개의 청산 판정 (liquidation.json addresses 의 값, 실시간 판정도 같은 모양). 공개 표본이라 가리지 않는다."""
    return dict(transactions=len(records), counts=counts_of(records),
                episodes=[episode_row(r, False) for r in sorted(records, key=lambda r: (r["block_number"], r["tx_hash"]))])


def run_block(doc, hide):
    t = doc["summary"]["total"]
    eps = sorted(doc["episodes"], key=lambda r: (r["block_number"], r["tx_hash"]))
    c = coarse if hide else (lambda x: x)  # 거래가 하나뿐인 EOA 의 합계는 곧 그 거래의 금액
    by_eoa = [dict(eoa=mask(e) if hide else e, transactions=b["transactions"], counts={s: b[s] for s in STATUSES},
                   bonus_eth=c(eth(b["bonus_wei_sum"])), validated_net_eth=c(eth(b["validated_net_wei_sum"])))
              for e, b in doc["summary"]["by_eoa"].items()]
    return dict(scanned=doc["summary"]["scanned_transactions"], transactions=t["transactions"],
                counts={s: t[s] for s in STATUSES}, gate_status=t["gate_status"], protocols=t["protocols"],
                liquidation_events=t["liquidation_events"], reasons=t["reasons"],
                bonus_eth=eth(t["bonus_wei_sum"]), bonus_valued=t["bonus_valued"],
                validated_net_eth=eth(t["validated_net_wei_sum"]), gas_eth=eth(t["gas_wei_sum"]),
                source=dict(input=doc["source"]["name"], input_sha256=doc["source"]["sha256"], verifier=doc["source"]["verifier"]),
                by_eoa=by_eoa, episodes=[episode_row(r, hide, i + 1) for i, r in enumerate(eps)])


def known_stages(root, direct, liquidation):
    """알려진 5개 EOA 의 주소 단계: 수집 원문으로 다시 점수를 매기고 검증기·청산 판정을 넣어 단계를 정한다.
    관측 구간(window)의 초 단위 시각은 가린 주소를 되찾는 단서라 싣지 않는다."""
    sys.path.insert(0, str(PIPELINE))
    import screen_addresses as sa
    import screen_scoring
    out = []
    for a in (root / "known_arb5" / "addresses.txt").read_text().split():
        a = a.strip().lower()
        raw = json.loads((root / "known_arb5" / "raw" / f"{a}.json").read_text(encoding="utf-8"))
        r = sa.screen(a, raw)
        screen_scoring.apply(r, None, direct=direct, liquidation=liquidation)
        s = r["scoring"]
        out.append(dict(eoa=mask(a), group=r["group"], label=r["assessment"], score=s["score"],
                        arbitrage_episodes=s["independent_reviewed_episodes"],
                        liquidation_episodes=s["independent_liquidation_episodes"],
                        trade_check=r["inspection"]["trade_check"]["status"], records=r.get("records")))
    return sorted(out, key=lambda x: x["eoa"])


def read_csv(path):
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def agreement(root, flagged):
    """예비 라벨의 청산 표시와 영수증 청산 이벤트 유무의 일치. flagged: 청산 이벤트가 있는 거래 해시 집합(검증기 결과 전체)."""
    sys.path.insert(0, str(PIPELINE))
    from evaluate_answer_set import LABELS_SOURCE, ratio
    a = root / "answer_set"
    blocks, sources = {}, {}
    for name, key_path, label_path, adjudicated in (
            ("blind", a / "blind" / "_key_DO_NOT_GIVE_LABELER.json", a / "blind" / "labeler" / "labels.csv",
             a / "adjudication" / "adjudicated.csv"),
            ("blind_v2", a / "blind_v2" / "_key_DO_NOT_GIVE_LABELER.json", a / "blind_v2" / "labeler" / "labels.csv", None)):
        if not (key_path.exists() and label_path.exists()):
            continue
        key = json.loads(key_path.read_text(encoding="utf-8"))
        labels = {r["id"]: r for r in read_csv(label_path)}
        final = {r["id"]: r["true_label"] for r in read_csv(adjudicated)} if adjudicated else {}
        sources[name] = dict(key=sha_file(key_path), labels=sha_file(label_path),
                             **({"adjudicated": sha_file(adjudicated)} if adjudicated else {}))
        for k in key:
            row = labels.get(k["id"])
            if row is None:
                continue
            group = k.get("source", name) if name == "blind" else name
            lab = row.get("liquidation") == "1" or final.get(k["id"], row["label"]) == "liquidation"
            ours = k["tx_hash"].lower() in flagged
            b = blocks.setdefault(group, Counter())
            b[("label" if lab else "") + ("_ours" if ours else "")] += 1
            b["n"] += 1
    out = {}
    for g, b in blocks.items():
        agree = b[""] + b["label_ours"]
        out[g] = dict(n=b["n"], both=b["label_ours"], neither=b[""], label_only=b["label"], ours_only=b["_ours"],
                      agreement=ratio(agree, b["n"]))
    return dict(labels_source=LABELS_SOURCE, sets=out, sources=sources,
                note="라벨은 사람이 확인한 라벨이 아니다(독립 판정 에이전트 + 재판정). 두 쪽 모두 청산이 0건이면 일치율은 "
                     "청산을 찾는 능력이 아니라 '없음'이 맞았다는 것만 뜻한다.")


def export(root, exported_at=None):
    runs, docs, sources, flagged = {}, {}, {}, set()
    for name, (out_dir, verifier_path) in RUNS.items():
        path = root / out_dir / "results.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        docs[name] = doc
        sources[name] = dict(file=f"radius-data/{out_dir}/results.json", sha256=sha_file(path))
        runs[name] = run_block(doc, name in MASKED)
        verifier = json.loads((root / verifier_path).read_text(encoding="utf-8"))
        flagged |= {e["tx_hash"].lower() for e in verifier["episodes"] if e.get("events", {}).get("liquidation")}
    per = {}
    for r in docs["random300"]["episodes"]:
        per.setdefault(r["frame_address"], []).append(r)
    direct = json.loads((root / RUNS["known_arb5"][1]).read_text(encoding="utf-8"))
    ref = docs["known_arb5"]
    return dict(
        meta=dict(version=ref["version"], generated_at=ref["generated_at"], gates=ref["gates"], rules=ref["rules"],
                  min_bonus_share=ref["min_bonus_share"], sources=sources,
                  exported_at=exported_at or datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                  generator=dict(file="mockup-data/export_liquidation.py", sha256=sha_file(pathlib.Path(__file__))),
                  scope=ref["scope"]),
        runs=runs, addresses={a: address_entry(rows) for a, rows in sorted(per.items())},
        stages=dict(known_arb5=known_stages(root, direct, ref)), agreement=agreement(root, flagged))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", help="radius-data 경로 (기본: 상위 폴더에서 찾음)")
    ap.add_argument("out", nargs="?", default=str(HERE / "liquidation.json"))
    args = ap.parse_args()
    data = export(find_root(args.root))
    pathlib.Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", args.out, {k: v["counts"] for k, v in data["runs"].items()},
          {k: (v["agreement"]["k"], v["agreement"]["n"]) for k, v in data["agreement"]["sets"].items()})


if __name__ == "__main__":
    main()
