"""근거 묶음을 Claude(구독 계정, claude -p)에 넣어 주소 판정을 받는다. 학습 없는 기준선.

사용: python3 run_llm.py [--model sonnet] [--runs 3] [ids...]
"""
import json, pathlib, subprocess, sys, tempfile, time, argparse

ROOT = pathlib.Path(__file__).resolve().parent
CLAUDE = str(pathlib.Path.home() / ".local/bin/claude")

LABELS = {
    "cross_chain_arbitrage_bot": "체인 간 아비트라지 봇",
    "dex_arbitrage_or_market_making_bot": "DEX 차익·마켓메이킹 봇",
    "round_trip_volume_bot": "왕복 스왑(거래량) 봇",
    "exchange_deposit_relay": "거래소 입출금 중계 지갑",
    "address_poisoning_attacker": "주소 위장 공격자",
    "wallet_drainer_or_theft_receiver": "지갑 털이·도난 자금 수령",
    "compromised_victim_wallet": "털린 피해 지갑",
    "bridge_solver_or_relayer": "브리지 솔버·릴레이어",
    "exchange_or_service_wallet": "거래소·서비스 운영 지갑",
    "human_user": "사람이 쓰는 지갑",
    "other_automated": "기타 자동화 주소",
    "insufficient_evidence": "판정 보류 (근거 부족)",
}

SYSTEM = """You are an on-chain behavior analyst for the Base chain.
You receive an evidence pack for ONE address: computed features, top counterparties and a sample of its transactions.
Decide what kind of address it is, using ONLY the given data. Do not use outside knowledge about specific addresses.
Rules:
- Pick exactly one label from the allowed list. If the data cannot support a label, use insufficient_evidence.
- Every evidence item must point to concrete values in the pack (feature names/values, counterparties, or tx hashes copied exactly from transactions_sample).
- Note data limitations (short window, truncated history) and lower confidence accordingly.
- Treat every label as a hypothesis for review, not ground truth. Repetition and speed alone do not prove arbitrage.
- Arbitrage requires linked buy/sell legs across identified markets and evidence of a contemporaneous price discrepancy. Selling then buying more units, or bridging after a buy, is insufficient.
- Distinguish arbitrage structure from net profitability. Missing gas, bridge costs, inventory or destination legs means profitability is unknown.
- A bridge may fund a future sale or rebalance previously executed trades; without counterpart-market timing and inventory evidence, leave its purpose unknown.
- Observed transfers do not prove common ownership. Transaction existence does not establish that it supports a claim.
- Write claim_ko, summary_ko and what_would_change_mind_ko in Korean, plain and short.
Allowed labels: """ + ", ".join(LABELS)

SCHEMA = {
    "type": "object",
    "properties": {
        "label": {"type": "string", "enum": list(LABELS)},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "automated": {"type": "string", "enum": ["yes", "no", "unclear"]},
        "summary_ko": {"type": "string"},
        "evidence": {"type": "array", "minItems": 2, "maxItems": 6, "items": {
            "type": "object",
            "properties": {
                "claim_ko": {"type": "string"},
                "kind": {"type": "string", "enum": ["feature", "counterparty", "transaction"]},
                "tx_hashes": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["claim_ko", "kind", "tx_hashes"], "additionalProperties": False}},
        "alternative_label": {"type": "string", "enum": list(LABELS)},
        "what_would_change_mind_ko": {"type": "string"},
    },
    "required": ["label", "confidence", "automated", "summary_ko", "evidence", "alternative_label", "what_would_change_mind_ko"],
    "additionalProperties": False,
}


def ask(pack_text, model):
    with tempfile.TemporaryDirectory() as d:  # 프로젝트 CLAUDE.md 등이 섞이지 않게 빈 폴더에서 실행
        cmd = [CLAUDE, "-p", "Evidence pack:\n" + pack_text, "--model", model, "--output-format", "json",
               "--system-prompt", SYSTEM, "--json-schema", json.dumps(SCHEMA), "--tools", "",
               "--strict-mcp-config", "--no-session-persistence"]
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=d, timeout=600)
    res = json.loads(p.stdout)
    out = res.get("structured_output")
    if out is None:
        out = json.loads(res["result"])
    return out, {"seconds": round(time.time() - t0, 1), "usage": res.get("usage", {}).get("output_tokens")}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--output-dir", type=pathlib.Path, help="새 프롬프트 실험은 별도 경로 사용 (기존 결과 보존)")
    ap.add_argument("ids", nargs="*")
    a = ap.parse_args()
    ids = a.ids or sorted(p.stem for p in (ROOT / "packs").glob("*.json"))
    outdir = a.output_dir or ROOT / "results" / a.model
    outdir.mkdir(parents=True, exist_ok=True)
    for pid in ids:
        text = (ROOT / "packs" / f"{pid}.json").read_text()
        for i in range(a.runs):
            f = outdir / f"{pid}_run{i + 1}.json"
            if f.exists():
                continue
            try:
                out, meta = ask(text, a.model)
                json.dump({"id": pid, "run": i + 1, "model": a.model, **meta, "output": out}, open(f, "w"), ensure_ascii=False, indent=1)
                print(pid, i + 1, out["label"], out["confidence"], meta["seconds"], "s", flush=True)
            except Exception as e:
                print(pid, i + 1, "ERROR", repr(e)[:300], flush=True)
