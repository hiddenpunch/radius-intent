"""Check atomic candidates against pool identity, pre-transaction prices and ERC20 flows."""
import argparse
from collections import defaultdict
from decimal import Decimal, localcontext
from fractions import Fraction
import json
from pathlib import Path

from pipeline import ROOT, RPC, Store, V3, abi_address, encoded, integer, now, write_json

VERSION = "atomic-evidence-v1"
FACTORIES = {
    "0x33128a8fc17869897dce68ed026d694621f6fdfd": {
        "protocol": "Uniswap V3",
        "reference": "https://developers.uniswap.org/docs/protocols/v3/deployments/v3-base-deployments",
    },
}
for _address in ("0xf8f2eb4940cfe7d13603dddd87f123820fc061ef",
                 "0xade65c38cd4849adba595a4323a8c7ddfe89716a"):
    FACTORIES[_address] = dict(protocol="Aerodrome Slipstream",
                              reference="https://github.com/aerodrome-finance/slipstream#deployments")


def decimal(value):
    with localcontext() as ctx:
        ctx.prec = 40
        return str(Decimal(value.numerator) / Decimal(value.denominator))


def words(data):
    raw = data.removeprefix("0x")
    if not raw or len(raw) % 64:
        raise ValueError("Malformed ABI words")
    return [int(raw[i:i+64], 16) for i in range(0, len(raw), 64)]


def transfer_flow(swaps, transfers):
    """Exact pool boundary accounting, with all non-pool participants exposed."""
    pools = {s["pool"] for s in swaps}
    checks = []
    for swap in swaps:
        incoming = sum(int(t["amount_raw"]) for t in transfers
                       if t["token"] == swap["token_in"] and t["recipient"] == swap["pool"])
        outgoing = sum(int(t["amount_raw"]) for t in transfers
                       if t["token"] == swap["token_out"] and t["sender"] == swap["pool"])
        checks.append(dict(pool=swap["pool"], log_index=swap["log_index"],
                           input_matches=incoming == int(swap["amount_in_raw"]),
                           output_matches=outgoing == int(swap["amount_out_raw"])))
    balances = defaultdict(lambda: defaultdict(int))
    for transfer in transfers:
        balances[transfer["sender"]][transfer["token"]] -= int(transfer["amount_raw"])
        balances[transfer["recipient"]][transfer["token"]] += int(transfer["amount_raw"])
    outside = {a: {token: str(v) for token, v in changes.items() if v}
               for a, changes in balances.items() if a not in pools}
    participants = sorted(a for a in balances if a not in pools)
    return dict(pool_boundaries_match=all(c["input_matches"] and c["output_matches"] for c in checks),
                checks=checks, non_pool_token_deltas={a: v for a, v in outside.items() if v},
                settlement_participants=participants, single_settlement_account=len(participants) == 1,
                token_transfer_log_indices=[t["log_index"] for t in transfers],
                limitation="ERC20 Transfer observations only; not storage balances, native flows or net profit")


def rate(sqrt_price, token0, token_in):
    if sqrt_price <= 0:
        raise ValueError("Uninitialized/invalid pool price")
    r = Fraction(sqrt_price**2, 2**192)
    return r if token_in == token0 else 1 / r


def price_direction(swaps, pools):
    if len(swaps) != 2 or swaps[0]["token_in"] != swaps[1]["token_out"] \
            or swaps[0]["token_out"] != swaps[1]["token_in"]:
        raise ValueError("This verifier supports exactly two opposing swaps")
    result = Fraction(1)
    for swap in swaps:
        pool = pools[swap["pool"]]
        r = rate(pool["pre_transaction_sqrt_price_x96"], pool["token0"], swap["token_in"])
        result *= r
    return dict(buy_low_sell_high=result > 1,
                pre_trade_marginal_gap_bps=decimal((result-1)*10000),
                limitation="Marginal prices; excludes swap fees, trade size impact and gas. Token decimals cancel in the ratio.")


def pool_evidence(store, rpc, swap, block_number, first_log, tx_hash):
    pool = swap["pool"]
    metadata = store.db.execute("SELECT * FROM pool_metadata WHERE chain_id=8453 AND address=? AND at_block=?",
                               (pool, block_number)).fetchone()
    if not metadata:
        raise ValueError("Missing token metadata")
    def call(target, data, block=block_number):
        return rpc.call("eth_call", [dict(to=target, data=data), hex(block)])
    factory_word, factory_source = call(pool, "0xc45a0155")
    factory = abi_address(factory_word)
    fee_word, fee_source = call(pool, "0xddca3f43")
    fee = words(fee_word)[0]
    if not 0 <= fee < 1_000_000:
        raise ValueError("Unexpected V3 fee")
    result = dict(pool=pool, factory=factory, fee=fee, token0=metadata["token0"],
                  token1=metadata["token1"], official_factory=FACTORIES.get(factory),
                  sources=[factory_source, fee_source], identity_verified=False,
                  fee_observation="block_end_only_not_pre_transaction_dynamic_fee")
    if factory in FACTORIES:
        parameter, selector = fee, "0x1698ee82"
        if FACTORIES[factory]["protocol"] == "Aerodrome Slipstream":
            spacing, spacing_source = call(pool, "0xd0c93a7c")
            parameter = words(spacing)[0]
            if not 0 < parameter < 2**23:
                raise ValueError("Unexpected tick spacing")
            # keccak256("getPool(address,address,int24)")[:4], locally computed.
            selector = "0x28af8d0b"
            result["tick_spacing"] = parameter
            result["sources"].append(spacing_source)
        data = selector + metadata["token0"][2:].zfill(64) + metadata["token1"][2:].zfill(64) + f"{parameter:064x}"
        found, source = call(factory, data)
        result["sources"].append(source)
        result["factory_get_pool"] = abi_address(found)
        result["identity_verified"] = result["factory_get_pool"] == pool
    # The last earlier Swap is the pre-transaction price, even if other swaps share this block.
    prior = store.db.execute("""SELECT * FROM logs WHERE chain_id=8453 AND emitter=?
        AND block_number=? AND log_index<? AND tx_hash<>? ORDER BY log_index DESC""",
        (pool, block_number, first_log, tx_hash)).fetchall()
    prior_swaps = [l for l in prior if json.loads(l["topics_json"])
                  and json.loads(l["topics_json"])[0].lower() == V3]
    if prior_swaps:
        previous = prior_swaps[0]
        result.update(pre_transaction_sqrt_price_x96=words(previous["data"])[2],
                      price_basis="last_swap_before_target_transaction_in_same_block",
                      price_anchor=dict(tx_hash=previous["tx_hash"], log_index=previous["log_index"]))
        result["sources"].append(previous["source_id"])
    else:
        slot0, source = call(pool, "0x3850c7bd", block_number-1)
        sqrt = words(slot0)[0]
        if not sqrt:
            raise ValueError("Pool uninitialized at preceding block; need Initialize event")
        result.update(pre_transaction_sqrt_price_x96=sqrt,
                      price_basis="previous_block_slot0_no_earlier_swap_in_collected_block",
                      price_anchor=dict(block_number=block_number-1))
        result["sources"].append(source)
    return result


def assess(store, rpc, case):
    evidence = json.loads(case["evidence_json"])
    swaps = evidence["swaps"]
    transfers = [dict(r) for r in store.db.execute(
        "SELECT * FROM token_transfers WHERE chain_id=8453 AND tx_hash=? ORDER BY log_index",
        (case["anchor_tx"],))]
    tx = store.db.execute("SELECT * FROM transactions WHERE chain_id=8453 AND hash=?",
                          (case["anchor_tx"],)).fetchone()
    report = dict(case_id=case["id"], tx_hash=case["anchor_tx"], sender=case["address"],
                  flow=transfer_flow(swaps, transfers), pools={}, errors=[],
                  checks=dict(successful_transaction=tx["status"] == 1),
                  remaining=["strategy_review_sandwich_or_liquidation",
                             "execution_trace_and_native_flows", "independent_reviewer"])
    first_log = min(s["log_index"] for s in swaps)
    for swap in swaps:
        try:
            report["pools"][swap["pool"]] = pool_evidence(store, rpc, swap, tx["block_number"],
                                                        first_log, case["anchor_tx"])
        except (ValueError, RuntimeError) as error:
            report["errors"].append(dict(pool=swap["pool"], error=str(error)))
    report["checks"]["erc20_pool_flows_match"] = report["flow"]["pool_boundaries_match"]
    report["checks"]["single_settlement_account"] = report["flow"]["single_settlement_account"]
    report["checks"]["official_pool_identity"] = (
        all(p["identity_verified"] for p in report["pools"].values())
        if len(report["pools"]) == len({s["pool"] for s in swaps}) else None)
    try:
        report["price"] = price_direction(swaps, report["pools"])
        report["checks"]["pre_trade_direction_matches"] = report["price"]["buy_low_sell_high"]
    except (ValueError, KeyError) as error:
        report["checks"]["pre_trade_direction_matches"] = None
        report["errors"].append(dict(stage="price", error=str(error)))
    # Neighbouring pool swaps are surfaced for review; absence cannot exclude attacks.
    pool_addresses = {s["pool"] for s in swaps}
    context = []
    for pool in sorted(pool_addresses):
        for row in store.db.execute("""SELECT tx_hash,log_index,source_id FROM logs
            WHERE chain_id=8453 AND block_number=? AND emitter=? AND tx_hash<>?
            ORDER BY log_index""", (tx["block_number"], pool, case["anchor_tx"])):
            context.append(dict(row, pool=pool))
    report["same_block_pool_context"] = context
    report["costs"] = dict(
        execution_fee_wei=str(int(tx["gas_used"])*int(tx["gas_price_raw"])),
        l1_fee_wei=tx["l1_fee_raw"], net_profit_usd=None,
        limitation="Gas paid by sender; token delta may belong to another contract. Costs are not classification criteria.")
    for check in ("official_pool_identity", "pre_trade_direction_matches"):
        if report["checks"][check] is not True:
            report["remaining"].append(check)
    if not report["checks"]["erc20_pool_flows_match"]:
        report["remaining"].append("erc20_flow_mismatch")
    # Missing strategy context is explicit. This tool never inserts human review labels.
    report["structural_checks_supported"] = all(v is True for v in report["checks"].values())
    report["status"] = "evidence_supported" if report["structural_checks_supported"] else "additional_data_needed"
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT/"output/base-pilot")
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    store = Store(args.out)
    try:
        manifest = json.loads((args.out/"manifest.json").read_text())
        summary = json.loads((args.out/"summary.json").read_text())
        if not summary.get("log_collection_complete"):
            raise ValueError("Complete block log collection required for pre-transaction prices")
        rpc = RPC(store, manifest["detail_rpc"], args.offline)
        reports = []
        for case in store.db.execute("SELECT * FROM cases WHERE kind='atomic_candidate' ORDER BY id").fetchall():
            block = json.loads(case["evidence_json"])["block_number"]
            if not manifest["start_block"] <= block <= manifest["end_block"]:
                raise ValueError("Candidate outside the complete log collection window")
            report = assess(store, rpc, case)
            store.db.execute("""INSERT INTO case_assessments VALUES (?,?,?,?,?)
                ON CONFLICT(case_id,version) DO UPDATE SET assessed_at=excluded.assessed_at,
                status=excluded.status,report_json=excluded.report_json""",
                (case["id"], VERSION, now(), report["status"], encoded(report)))
            store.db.commit()
            reports.append(report)
            print(case["anchor_tx"][:16], report["checks"], flush=True)
        write_json(args.out/"atomic_assessments.json", reports)
        progress = [dict(row) for row in store.db.execute(
            "SELECT kind,analysis_status,COUNT(*) AS cases FROM case_progress GROUP BY kind,analysis_status")]
        write_json(args.out/"analysis_progress.json", progress)
        print(encoded(progress))
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
