"""LLM 기준선 결과를 채점한다.

정답 라벨이 없으므로 정확도 대신 네 가지를 본다.
1) 참조 판정 일치: 우리가 확인한 사실로 정한 참조 라벨 (C1, C2는 제보 미검증이라 채점 제외)
2) 규칙 판정 일치: PoC 규칙 엔진의 판정과 같은가
3) 안정성: 같은 입력 3회 중 같은 라벨이 몇 번 나왔나
4) 근거 실재: 인용한 거래 해시가 근거 묶음에 실제로 있는가
"""
import json, pathlib, collections, sys
from run_llm import LABELS

ROOT = pathlib.Path(__file__).resolve().parent
MODEL = sys.argv[1] if len(sys.argv) > 1 else "sonnet"

REF = {  # 참조 라벨 (허용 라벨 목록). None = 채점 제외
    "A1": None,  # 입금/매수/브리지는 대응 시장 차익거래의 정답 라벨이 아님
    "A2": ["human_user"],
    "A3": ["round_trip_volume_bot"],
    "A4": ["exchange_deposit_relay"],
    "A5": ["address_poisoning_attacker"],
    "B1": None,  # 제공 자료에 strategyIntentVerified=false; 재고 증가만 확인
    "C1": None,
    "C2": None,
}
RULE2LABEL = {"아비트라지 후보 (대응 시장 미검증)": "insufficient_evidence", "체인 간 아비트라지 봇": "cross_chain_arbitrage_bot", "왕복 스왑 봇": "round_trip_volume_bot",
              "거래소 중계 지갑": "exchange_deposit_relay", "주소 위장 공격": "address_poisoning_attacker",
              "사람 행동에 가까움": "human_user", "판정 보류": "insufficient_evidence"}

ref = json.load(open(ROOT / "reference.json"))
rows, tot = [], collections.Counter()
for pid in sorted(ref):
    pack = json.load(open(ROOT / "packs" / f"{pid}.json"))
    hashes = {t["tx_hash"].lower() for t in pack["transactions_sample"]}
    runs = [json.load(open(f))["output"] for f in sorted((ROOT / "results" / MODEL).glob(f"{pid}_run*.json"))]
    if not runs:
        continue
    labels = [r["label"] for r in runs]
    major, cnt = collections.Counter(labels).most_common(1)[0]
    cited = [h.lower() for r in runs for e in r["evidence"] for h in e["tx_hashes"]]
    grounded = sum(h in hashes for h in cited)
    rule_label = RULE2LABEL.get(ref[pid]["rules"]["verdict"], "?")
    ok_ref = None if REF[pid] is None else (major in REF[pid])
    rows.append(dict(id=pid, known=ref[pid]["known"], rule=rule_label, llm=major, stable=f"{cnt}/{len(runs)}",
                     conf=round(sum(r["confidence"] for r in runs) / len(runs), 2), ok_ref=ok_ref,
                     ok_rule=major == rule_label, rule_ok_ref=None if REF[pid] is None else rule_label in REF[pid],
                     cited=len(cited), grounded=grounded, summary=runs[0]["summary_ko"]))
    tot["cited"] += len(cited); tot["grounded"] += grounded

json.dump(rows, open(ROOT / f"eval_{MODEL}.json", "w"), ensure_ascii=False, indent=1)
scored = [r for r in rows if r["ok_ref"] is not None]
print(f"{'id':3} {'참조':>4} {'규칙':>4}  {'LLM 판정':34} {'안정':5} {'확신':5} {'근거실재':8}")
for r in rows:
    mark = lambda v: '-' if v is None else ('O' if v else 'X')
    print(f"{r['id']:3} {mark(r['ok_ref']):>4} {mark(r['rule_ok_ref']):>4}  {r['llm']:34} {r['stable']:5} {r['conf']:<5} {r['grounded']}/{r['cited']}")
print(f"\n참조 일치  LLM {sum(r['ok_ref'] for r in scored)}/{len(scored)} · 규칙 {sum(r['rule_ok_ref'] for r in scored)}/{len(scored)}")
print(f"LLM-규칙 일치 {sum(r['ok_rule'] for r in rows)}/{len(rows)}")
print(f"3회 모두 같은 라벨 {sum(r['stable'].startswith('3') for r in rows)}/{len(rows)}")
print(f"인용 해시 실재 {tot['grounded']}/{tot['cited']}")
