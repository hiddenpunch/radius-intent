"""300개 주소 검사 결과(review_report.json)에서 #/screen 화면에 쓰는 필드만 뽑는다.

사용: python3 export_screen_review.py <review_report.json> [출력 경로]
기본 출력은 이 폴더의 screen_review.json. 원본 전체는 레포에 넣지 않는다.
판정·점수는 원본 값을 그대로 옮기고, 화면에서 다시 계산하지 않는다.
"""
import hashlib, json, pathlib, sys
from collections import Counter
from datetime import datetime, timezone, timedelta

HERE = pathlib.Path(__file__).resolve().parent
GROUPS = ("automation_suspect", "insufficient", "pending_data")


def evidence(r):
    """규칙·신호별 근거 거래 예시. 원본에 있는 해시만, 종류별로 몇 건씩."""
    rules, out = r["rules"], []
    def add(kind, rows):
        for x in rows:
            out.append(dict(kind=kind, h=x["h"], t=x.get("t")))
    out += [dict(kind="gain", h=e["tx_hash"], t=None) for e in r["flags"].get("same_token_gain_evidence", [])[:3]]
    ex = rules["roundtrip"].get("examples", {})
    add("buy", ex.get("buys", [])[:2])
    add("sell", ex.get("sells", [])[:2])
    for a, b in rules["relay"].get("example_pairs", [])[:1]:
        add("relay_in", [a]); add("relay_out", [b])
    add("fixed", rules["fixed"].get("members", [])[:2])
    add("lookalike", rules["lookalike"].get("members", [])[:2])
    return out


def address_row(r):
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
        fetched_at=r.get("fetched_at"), to_block=r.get("to_block"),
        activity=dict(peak_daily_outgoing=f.get("peak_daily_outgoing"), peak_day=f.get("peak_day"),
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
        evidence=evidence(r))


def export(report, source_bytes, source_name):
    pop = report["population"]
    first = pop[0]
    # 화면은 아래 값을 한 번만 싣는다. 주소마다 다르면 화면 설명이 틀리므로 멈춘다.
    for key, get in [("limitations", lambda r: r["limitations"]), ("unevaluable", lambda r: r["unevaluable"]),
                     ("thresholds", lambda r: r["inspection"]["thresholds"]),
                     ("weights", lambda r: (r["scoring"]["weights"], r["scoring"]["threshold"])),
                     ("gate_ids", lambda r: [g["id"] for g in r["inspection"]["arbitrage_gates"]])]:
        if any(get(r) != get(first) for r in pop):
            raise ValueError(f"{key} differs between addresses")
    rows = [address_row(r) for r in pop]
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
                  collection=report["collection"], scope=report["scope"]),
        counts={g: counts.get(g, 0) for g in sorted(counts, key=lambda g: (GROUPS.index(g) if g in GROUPS else len(GROUPS), g))},
        thresholds=first["inspection"]["thresholds"],
        weights=first["scoring"]["weights"], score_threshold=first["scoring"]["threshold"],
        gates=[dict(id=g["id"], required_evidence=g["required_evidence"]) for g in first["inspection"]["arbitrage_gates"]],
        limitations=first["limitations"], unevaluable=first["unevaluable"],
        representatives=reps, addresses=rows)


def main():
    src = pathlib.Path(sys.argv[1])
    dst = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "screen_review.json"
    raw = src.read_bytes()
    name = "/".join(src.resolve().parts[-4:])  # radius-data/random300/deliverables-v6/review_report.json
    data = export(json.loads(raw), raw, name)
    dst.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", dst, len(data["addresses"]), "addresses", data["counts"])


if __name__ == "__main__":
    main()
