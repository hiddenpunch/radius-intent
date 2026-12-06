"""300개 주소 검사 결과(review_report.json)에서 #/screen 화면에 쓰는 필드만 뽑는다.

사용: python3 export_screen_review.py [review_report.json] [출력 경로]
보고서를 안 주면 DEFAULT_REPORT(직접 근거 검증기 v3 와 청산 판정기를 켠 deliverables-v10-direct-v3)를 쓴다.
검증기 도입 전(deliverables-v6)·검증기 v1(deliverables-v7-direct) 결과를 다시 만들려면 그 review_report.json 경로를 준다.
기본 출력은 이 폴더의 screen_review.json. 원본 전체는 레포에 넣지 않는다.
판정·점수는 원본 값을 그대로 옮기고, 화면에서 다시 계산하지 않는다.
근거 거래의 블록·시각·토큰 수량·원문 위치는 보고서 옆 */raw/<주소>.json(Alchemy 전송 원문)에서 찾는다.
원문 파일은 보고서에 적힌 source_sha256 과 같은 것만 쓴다. 재생성 순서는 VERIFY.md.
"""
import hashlib, json, pathlib, sys
from collections import Counter
from datetime import datetime, timezone, timedelta

HERE = pathlib.Path(__file__).resolve().parent
GROUPS = ("automation_suspect", "insufficient", "pending_data")
DEFAULT_REPORT = "radius-data/liquidation/deliverables-v10-direct-v3/review_report.json"  # 레포 밖 (검증기 v2: liquidation/deliverables-v9-liquidation, v8: random300/deliverables-v8-direct, v6: deliverables-v6, 검증기 v1: deliverables-v7-direct)
RAW_ROOT = "radius-data/random300"  # 보고서 옆(../*/raw)에 원문이 없을 때 (청산 갈래 보고서는 radius-data/liquidation 아래)


def raw_moves(raw, h):
    """원문에서 이 거래의 전송 이벤트: 방향(+받음/-보냄), 자산, 원시 수량, 소수 자릿수, 원문 위치(uniqueId 뒷부분), JSON 포인터."""
    a, seen, moves, blocks, times = raw["address"].lower(), set(), [], set(), set()
    for side in ("out", "in"):
        for i, t in enumerate(raw[side]):
            if t["hash"] != h or t["uniqueId"] in seen:
                continue
            seen.add(t["uniqueId"])
            rc = t.get("rawContract") or {}
            v = rc.get("value")
            frm, to = t["from"].lower(), (t["to"] or "").lower()
            blocks.add(int(t["blockNum"], 16))
            times.add(t["metadata"]["blockTimestamp"])
            moves.append(dict(d="-" if frm == a else "+" if to == a else "", sym=t.get("asset"), token=rc.get("address"),
                              raw=str(int(v, 16)) if v and v != "0x" else None,
                              dec=int(rc["decimal"], 16) if rc.get("decimal") else None,
                              cat=t["category"], pos=t["uniqueId"].partition(":")[2], ptr=f"/{side}/{i}"))
    if len(blocks) > 1 or len(times) > 1:
        raise ValueError("one transaction in several blocks: " + h)
    return dict(block=blocks.pop() if blocks else None, time=times.pop() if times else None, moves=moves)


def evidence(r, raw):
    """규칙·신호별 근거 거래 예시. 원본에 있는 해시만, 종류별로 몇 건씩. 블록·시각·수량은 전송 원문에서."""
    rules, out = r["rules"], []
    def add(kind, rows):
        for x in rows:
            out.append(dict(kind=kind, h=x["h"], t=x.get("t"), peer=x.get("peer")))
    out += [dict(kind="gain", h=e["tx_hash"], t=None, peer=None) for e in r["flags"].get("same_token_gain_evidence", [])[:3]]
    ex = rules["roundtrip"].get("examples", {})
    add("buy", ex.get("buys", [])[:2])
    add("sell", ex.get("sells", [])[:2])
    for a, b in rules["relay"].get("example_pairs", [])[:1]:
        add("relay_in", [a]); add("relay_out", [b])
    add("fixed", rules["fixed"].get("members", [])[:2])
    add("lookalike", rules["lookalike"].get("members", [])[:2])
    return [e | raw_moves(raw, e["h"]) for e in out]


def address_row(r, raw, raw_src):
    f, rules, s = r["flags"], r["rules"], r["scoring"]
    rt, tc = rules["roundtrip"], r["inspection"]["trade_check"]
    return dict(
        address=r["address"], group=r["group"], label=r["assessment"],
        score=r["automation_score"], components=s["components"],
        entrypoint_match=s["entrypoint_address_match"], entrypoint_note=s["entrypoint_note"],
        independent_episodes=s["independent_reviewed_episodes"],
        reasons=r["reasons"], evidence_note=r.get("evidence_note"),
        analysis_level=r.get("analysis_level") or r["inspection"].get("analysis_level"),
        outgoing=r.get("outgoing"), records=r.get("records"), span_days=r.get("span_days"),
        window=r.get("window"), truncated=r.get("truncated"), pages=r.get("pages"),
        cut_rows=r.get("cut_rows"), common_start=r.get("common_start"),
        fetched_at=r.get("fetched_at"), to_block=r.get("to_block"), raw_source=raw_src,
        direct_evidence=r.get("direct_evidence") and dict(verifier=r["direct_evidence"]["verifier"],
                                                          sha256=r["direct_evidence"]["sha256"],
                                                          validated=len(r["direct_evidence"]["validated_tx_hashes"])),
        # 청산 판정기(liquidation.py)를 켠 보고서에만 있는 키. 없으면 예전 화면 행과 같다.
        **({"liquidation": dict(version=r["liquidation"]["version"], sha256=r["liquidation"]["sha256"],
                                validated=len(r["liquidation"]["validated_tx_hashes"])),
            "independent_liquidation_episodes": s["independent_liquidation_episodes"]} if r.get("liquidation") else {}),
        activity=dict(peak_daily_outgoing=f.get("peak_daily_outgoing"), peak_day=f.get("peak_day"),
                      active_days=len(f["daily_outgoing"]) if f.get("daily_outgoing") is not None else None,
                      days_at_least_100=f.get("days_at_least_100"), high_frequency=bool(f.get("high_frequency")),
                      allday_hit=rules["allday"]["hit"], evenness=rules["allday"].get("even"),
                      out_span_days=rules["allday"].get("spanD")),
        concentration=dict(hit=bool(f.get("one_contract_repeat")), top_peer=f.get("top_peer"),
                           top_peer_share=f.get("top_peer_share")),
        trades=dict(hit=rt["hit"], buys=rt.get("buys"), sells=rt.get("sells"), balance=rt.get("balance"),
                    switch_rate=rt.get("switchRate"), status=tc["status"],
                    failed_conditions=tc["failed_conditions"], near_switch_boundary=tc["near_switch_boundary"]),
        same_token_gain_txs=f.get("same_token_gain_txs"),
        eth_back_coverage=r.get("eth_back_coverage"),
        gates={g["id"]: g["status"] for g in r["inspection"]["arbitrage_gates"] if g["status"] != "pending"},
        evidence=evidence(r, raw))


def find_raw(root, r):
    """보고서 옆 */raw/<주소>.json 중 보고서의 source_sha256 과 같은 파일 (없거나 다르면 멈춘다)."""
    for path in sorted(root.glob(f"*/raw/{r['address']}.json")):
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == r["source_sha256"]:
            return json.loads(data), dict(file="/".join(path.parts[-5:]), sha256=r["source_sha256"])
    raise ValueError("raw source with recorded sha256 not found: " + r["address"])


def sha_file(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def raw_root_of(src, address):
    """보고서의 두 단계 위 폴더에 이 보고서 주소의 원문(*/raw/<주소>.json)이 있으면 그곳, 없으면 같은 radius-data 의
    random300 원문 폴더. 다른 원문 폴더(*/raw)가 생겨도 보고서 주소의 파일이 없으면 고르지 않는다."""
    root = src.resolve().parent.parent
    if any(root.glob(f"*/raw/{address}.json")):
        return root
    return root.parent / RAW_ROOT.split("/", 1)[1]


def export(report, source_bytes, source_name, raw_root):
    pop = report["population"]
    first = pop[0]
    # 화면은 아래 값을 한 번만 싣는다. 주소마다 다르면 화면 설명이 틀리므로 멈춘다.
    for key, get in [("limitations", lambda r: r["limitations"]), ("unevaluable", lambda r: r["unevaluable"]),
                     ("thresholds", lambda r: r["inspection"]["thresholds"]),
                     ("weights", lambda r: (r["scoring"]["weights"], r["scoring"]["threshold"])),
                     ("gate_ids", lambda r: [g["id"] for g in r["inspection"]["arbitrage_gates"]])]:
        if any(get(r) != get(first) for r in pop):
            raise ValueError(f"{key} differs between addresses")
    rows = [address_row(r, *find_raw(raw_root, r)) for r in pop]
    by_addr = {r["address"]: r for r in rows}
    reps = []
    for case in report["selected"]:
        old, cur = case["previous"], case["current"]
        if by_addr[cur["address"]]["group"] != cur["group"]:
            raise ValueError("selected current.group differs from population: " + cur["address"])
        flow = cur.get("fund_flow") or {}
        reps.append(dict(
            address=cur["address"], previous_stage=old["claimed_stage"], current_group=cur["group"],
            previous=dict(outgoing=old["outgoing"], peak_daily_outgoing=old["peak_daily_outgoing"],
                          same_token_gain_txs=old["same_token_gain_txs"]),
            previous_source_hashes=old["source_hashes"],
            gain_audit=[dict(tx_hash=a["tx_hash"], receipt_success=a["assessment"].get("receipt_success"),
                             alternative_explanation=a["assessment"].get("alternative_explanation"))
                        for a in cur.get("gain_audit") or []],
            fund_flow=dict(edges=len(flow.get("edges", [])), top_counterparties=flow.get("top_counterparties", []))))
    counts = Counter(r["group"] for r in rows)
    return dict(
        meta=dict(source_file=source_name, source_sha256=hashlib.sha256(source_bytes).hexdigest(),
                  criteria_version=report["criteria_version"], checks_version=report["checks_version"],
                  scoring_version=first["scoring"]["version"], source_generated_at=report["generated_at"],
                  exported_at=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                  collection=report["collection"], scope=report["scope"],
                  # 시스템 결과를 만든 코드(보고서에 적힌 파일별 SHA-256)와 이 변환 스크립트의 SHA-256.
                  # test_screen_data.py 가 현재 파일과 비교해, 다르면 재생성하라고 실패한다.
                  system_code_sha256=report["code_sha256"],
                  generator=dict(file="mockup-data/export_screen_review.py", sha256=sha_file(pathlib.Path(__file__))),
                  raw_sources=dict(files=len(rows), sha256=hashlib.sha256("".join(
                      f"{a['raw_source']['file']} {a['raw_source']['sha256']}\n" for a in rows).encode()).hexdigest(),
                      digest_basis="주소별 '경로 SHA-256' 줄을 이어 붙인 텍스트의 SHA-256 · 파일별 해시는 주소의 raw_source")),
        counts={g: counts.get(g, 0) for g in sorted(counts, key=lambda g: (GROUPS.index(g) if g in GROUPS else len(GROUPS), g))},
        thresholds=first["inspection"]["thresholds"],
        weights=first["scoring"]["weights"], score_threshold=first["scoring"]["threshold"],
        gates=[dict(id=g["id"], required_evidence=g["required_evidence"]) for g in first["inspection"]["arbitrage_gates"]],
        limitations=first["limitations"], unevaluable=first["unevaluable"],
        representatives=reps, addresses=rows)


def main():
    src = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else next(
        (b / DEFAULT_REPORT for b in (HERE.parent, *HERE.parents) if (b / DEFAULT_REPORT).exists()), None)  # 워크트리에서도 원래 체크아웃의 것
    if src is None:
        sys.exit("review_report.json 없음: 경로를 인자로 주세요")
    dst = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "screen_review.json"
    raw = src.read_bytes()
    name = "/".join(src.resolve().parts[-4:])  # radius-data/random300/deliverables-v8-direct/review_report.json
    report = json.loads(raw)
    data = export(report, raw, name, raw_root_of(src, report["population"][0]["address"]))
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", dst, len(data["addresses"]), "addresses", data["counts"])


if __name__ == "__main__":
    main()
