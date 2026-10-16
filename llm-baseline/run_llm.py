"""근거 묶음을 Claude(구독 계정, claude -p)에 넣어 주소 판정을 받는다. 학습 없는 기준선.

사용: python3 run_llm.py [--model sonnet] [--runs 3] [ids...]
"""
import json, pathlib, subprocess, sys, tempfile, time, argparse, functools, hashlib
from evidence_gate import gate_output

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
- For checkable facts, add evidence.checks: time_order lists cited hashes in the claimed chronological order; feature_equals uses a dotted path inside features and expected as a JSON-encoded scalar string; tx_field_equals uses one cited hash, field status/method/direction/counterparty_address, and expected as the literal string. Set unused field/expected to empty strings. Checks must match the prose; omit checks for claims that cannot be represented. No check can certify wallet ownership, intent or strategy.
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
                "checks": {"type": "array", "items": {
                    "type": "object", "properties": {
                        "type": {"type": "string", "enum": ["time_order", "feature_equals", "tx_field_equals"]},
                        "tx_hashes": {"type": "array", "items": {"type": "string"}},
                        "field": {"type": "string"}, "expected": {"type": "string"}},
                    "required": ["type", "tx_hashes", "field", "expected"], "additionalProperties": False}},
            },
            "required": ["claim_ko", "kind", "tx_hashes"], "additionalProperties": False}},
        "alternative_label": {"type": "string", "enum": list(LABELS)},
        "what_would_change_mind_ko": {"type": "string"},
    },
    "required": ["label", "confidence", "automated", "summary_ko", "evidence", "alternative_label", "what_would_change_mind_ko"],
    "additionalProperties": False,
}


@functools.lru_cache(maxsize=1)
def cli_help():
    result = subprocess.run([CLAUDE, "--help"], capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise RuntimeError("Claude CLI help failed: " + result.stderr.strip()[-1500:])
    return result.stdout


def validate_output(out):
    def check(value, spec, path):
        kind = spec.get("type")
        if kind == "object":
            if not isinstance(value, dict):
                raise ValueError(f"{path}: expected object")
            if set(spec.get("required", [])) - value.keys():
                raise ValueError(f"{path}: missing required fields")
            if spec.get("additionalProperties") is False and value.keys() - spec["properties"].keys():
                raise ValueError(f"{path}: unexpected fields")
            for key, item in value.items():
                if key in spec["properties"]:
                    check(item, spec["properties"][key], f"{path}.{key}")
        elif kind == "array":
            if not isinstance(value, list) or not spec.get("minItems", 0) <= len(value) <= spec.get("maxItems", float("inf")):
                raise ValueError(f"{path}: invalid array")
            for item in value:
                check(item, spec["items"], path + "[]")
        elif kind == "string" and not isinstance(value, str):
            raise ValueError(f"{path}: expected string")
        elif kind == "number":
            if type(value) not in (int, float) or not spec.get("minimum", -float("inf")) <= value <= spec.get("maximum", float("inf")):
                raise ValueError(f"{path}: invalid number")
        if "enum" in spec and value not in spec["enum"]:
            raise ValueError(f"{path}: invalid enum")
    check(out, SCHEMA, "output")
    return out


def ask(pack_text, model, raw_path=None):
    help_text = cli_help()
    native_schema = "--json-schema" in help_text
    system = SYSTEM if native_schema else SYSTEM + "\nReturn ONLY a JSON object, without Markdown or commentary, conforming to this schema:\n" + json.dumps(SCHEMA)
    with tempfile.TemporaryDirectory() as d:  # 프로젝트 CLAUDE.md 등이 섞이지 않게 빈 폴더에서 실행
        cmd = [CLAUDE, "-p", "Evidence pack:\n" + pack_text, "--model", model, "--output-format", "json",
               "--system-prompt", system, "--strict-mcp-config"]
        if "--tools " in help_text:
            cmd += ["--tools", ""]
        else:
            cmd += ["--disallowedTools", "Task,Bash,Glob,Grep,LS,ExitPlanMode,Read,Edit,MultiEdit,Write,NotebookEdit,WebFetch,TodoWrite,WebSearch,BashOutput,KillShell,Skill,SlashCommand"]
        if "--no-session-persistence" in help_text:
            cmd += ["--no-session-persistence"]
        if native_schema:
            cmd += ["--json-schema", json.dumps(SCHEMA)]
        t0 = time.time()
        p = subprocess.run(cmd, capture_output=True, text=True, cwd=d, timeout=600)
    if p.returncode:
        raise RuntimeError(f"Claude CLI exited {p.returncode}: {p.stderr.strip()[-1500:]}")
    if not p.stdout.strip():
        raise RuntimeError("Claude CLI returned empty stdout: " + p.stderr.strip()[-1500:])
    if raw_path is not None:
        raw_path.parent.mkdir(parents=True, exist_ok=True)
        raw_path.write_text(p.stdout)
    res = json.loads(p.stdout)
    if res.get("is_error"):
        raise RuntimeError("Claude reported an error: " + str(res.get("result", "unknown"))[:1500])
    out = res.get("structured_output")
    if out is None:
        payload = res["result"].strip()
        if payload.startswith("```") and payload.endswith("```"):
            payload = "\n".join(payload.splitlines()[1:-1])
        out = json.loads(payload)
    return validate_output(out), {"seconds": round(time.time() - t0, 1), "usage": res.get("usage", {}).get("output_tokens"),
        "schema_mode": "native" if native_schema else "prompt_with_local_validation",
        "session_persistence_disabled": "--no-session-persistence" in help_text,
        "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
        "pack_sha256": hashlib.sha256(pack_text.encode()).hexdigest(),
        "reported_models": list(res.get("modelUsage", {}))}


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
                out, meta = ask(text, a.model, outdir / "raw" / f"{pid}_run{i + 1}_{time.time_ns()}.json")
                validation = gate_output(out, json.loads(text))
                json.dump({"id": pid, "run": i + 1, "model": a.model, **meta,
                           "output": out, "validation": validation}, open(f, "w"), ensure_ascii=False, indent=1)
                print(pid, i + 1, "raw:", out["label"], "gated:", validation["decision"]["display_ko"], meta["seconds"], "s", flush=True)
            except Exception as e:
                print(pid, i + 1, "ERROR", str(e), flush=True)
                sys.exit(1)  # 환경 오류를 숨긴 채 남은 호출을 반복하지 않는다.
