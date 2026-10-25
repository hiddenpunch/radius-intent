"""Analyze every pilot case; explicitly separate findings from unavailable evidence."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
from fractions import Fraction
import json
from pathlib import Path
import statistics
import urllib.parse

from pipeline import ROOT, RPC, Store, V2, V3, TRANSFER, decode_swap, detail, digest, encoded, integer, now, write_json
from verify_atomic import decimal, words

VERSION = "all-cases-v1"
APPROVAL = "0x8c5be1e5ebec7d5bd14f71427d1e84f3dd0314c0f7b2291e5b200ac8c7c3b925"
BASE_EXPLORER = "https://base.blockscout.com/api/v2"
ETH_EXPLORER = "https://eth.blockscout.com/api/v2"
# keccak256 of canonical ABI signatures, derived locally; indexed does not change topic0.
LIQUIDATION_EVENTS = {
    "0xe413a321e8681d831f4dbccbca790d2952b56f977908e45be37335533e005286":
        "Aave LiquidationCall(address,address,address,uint256,uint256,address,bool)",
    "0x1547a878dc89ad3c367b6338b4be6a65a5dd74fb77ae044da1e8747ef1f4f62f":
        "Compound Comet AbsorbDebt(address,address,uint256,uint256)",
    "0x9850ab1af75177e4a9201c65a2cf7976d5d28e40ef63494b44366f86b2f9412e":
        "Compound Comet AbsorbCollateral(address,address,address,uint256,uint256)",
    "0xf891b2a411b0e66a5f0a6ff1368670fefa287a13f541eb633a386a1a9cc7046b":
        "Compound Comet BuyCollateral(address,address,uint256,uint256)",
    "0xa4946ede45d0c6f06a0f5ce92c9ad3b4751452d2fe0e25010783bcab57a67e41":
        "Morpho Blue Liquidate(bytes32,address,address,uint256,uint256,uint256,uint256,uint256)",
}


class TraceRPC(RPC):
    METHODS = RPC.METHODS | {"debug_traceTransaction"}


class Acquisition:
    def __init__(self, store, offline=False, retry=False):
        self.store, self.offline, self.retry = store, offline, retry

    def get(self, endpoint, method=None, params=None):
        request = None if method is None else dict(jsonrpc="2.0", id=1, method=method, params=params)
        key = digest((endpoint + encoded(request)).encode())
        failed = self.store.db.execute("SELECT * FROM unavailable_requests WHERE request_key=?", (key,)).fetchone()
        if failed and (self.offline or not self.retry):
            return None, dict(status="unavailable", request_key=key, error=failed["error"],
                              attempted_at=failed["attempted_at"], endpoint=endpoint)
        try:
            rpc = TraceRPC(self.store, endpoint, self.offline)
            result, source = rpc.fetch() if method is None else rpc.call(method, params)
            return result, dict(status="available", source_id=source, endpoint=endpoint)
        except (RuntimeError, ValueError) as error:
            # An offline cache miss is a replay error, not evidence that a provider failed.
            if self.offline:
                raise
            self.store.db.execute("INSERT OR REPLACE INTO unavailable_requests VALUES (?,?,?,?,?)",
                (key, endpoint, encoded(request), now(), str(error)))
            self.store.db.commit()
            return None, dict(status="unavailable", request_key=key, error=str(error), endpoint=endpoint)

    def pages(self, endpoint, max_pages=2):
        items, sources, cursor, seen = [], [], None, set()
        for _ in range(max_pages):
            url = endpoint + ("&" if "?" in endpoint else "?") + urllib.parse.urlencode(cursor) if cursor else endpoint
            page, source = self.get(url)
            sources.append(source)
            if page is None:
                return dict(items=items, complete=False, sources=sources, next_page_params=cursor,
                            error=source["error"])
            if not isinstance(page, dict) or not isinstance(page.get("items"), list):
                raise ValueError("Unexpected explorer page schema")
            items.extend(page["items"])
            cursor = page.get("next_page_params")
            if not cursor:
                return dict(items=items, complete=True, sources=sources, next_page_params=None)
            if encoded(cursor) in seen:
                raise ValueError("Repeated explorer cursor")
            seen.add(encoded(cursor))
        return dict(items=items, complete=False, sources=sources, next_page_params=cursor)


def topology(swaps):
    """Order-independent token graph: nested callbacks can reverse event order."""
    if not swaps:
        return dict(pattern="no_supported_swaps_decoded", cycles=[], decoded_swaps=0)
    edges = defaultdict(list)
    for i, swap in enumerate(swaps):
        edges[swap["token_in"]].append((i, swap))
    cycles = []
    def visit(start, token, path, used):
        for index, swap in edges[token]:
            if index in used:
                continue
            route = path+[swap]
            if swap["token_out"] == start and len(route) > 1:
                cycles.append(dict(log_indices=sorted(s["log_index"] for s in route),
                                   pools=sorted({s["pool"] for s in route})))
            elif len(route) < len(swaps):
                visit(start, swap["token_out"], route, used | {index})
    for token in list(edges):
        visit(token, token, [], set())
    cycles = list({encoded(c): c for c in cycles}.values())
    if any(len(c["pools"]) > 1 for c in cycles):
        kind = "multi_pool_cycle"
    elif cycles:
        kind = "same_pool_roundtrip"
    elif len({(s["token_in"], s["token_out"]) for s in swaps}) == 1:
        kind = "split_swap_same_direction"
    else:
        kind = "multi_hop_or_split_route"
    return dict(pattern=kind, cycles=cycles, decoded_swaps=len(swaps),
                token_contracts=sorted({s[k] for s in swaps for k in ("token_in","token_out")}),
                scope="decoded V2/V3-compatible swap graph only; not an address identity or a negative label")


def event_screen(logs, decoded=None):
    hits = []
    if decoded:
        for item in decoded:
            name = ((item.get("decoded") or {}).get("method_call") or "").split("(")[0]
            if any(term in name.lower() for term in ("liquidat", "absorb", "buycollateral")):
                hits.append(dict(name=name, log_index=item.get("index"), emitter=item.get("address")))
    unknown = []
    recognized = {TRANSFER, V2, V3, APPROVAL}
    for entry in logs:
        topics = json.loads(entry["topics_json"])
        if topics and topics[0].lower() in LIQUIDATION_EVENTS:
            hits.append(dict(name=LIQUIDATION_EVENTS[topics[0].lower()],log_index=entry["log_index"],
                             emitter=entry["emitter"],basis="raw_event_signature"))
        if not topics or topics[0].lower() not in recognized:
            unknown.append(dict(log_index=entry["log_index"], emitter=entry["emitter"],
                                topic0=topics[0] if topics else None))
    return dict(liquidation_related_decoded_events=hits,
                checked_event_signatures=list(LIQUIDATION_EVENTS.values()),
                known_liquidation_signature_matches=len(hits),
                receipt_only_transfer_swap_approval=not unknown,
                additional_event_topics=unknown,
                unidentified_event_names=[item for item in unknown
                    if (item["topic0"] or "").lower() not in LIQUIDATION_EVENTS],
                cash_flow_explanation_status="not_assessed_by_event_screen",
                conclusion="liquidation_indicator_found" if hits else
                    "no_liquidation_event_in_basic_event_receipt" if not unknown else
                    "additional_events_require_identification",
                limitation="No event match does not exclude uninstrumented liquidation or another protocol.")


def same_block_brackets(swaps, target_hash, target_sender):
    """Find same-sender opposite swaps with a distinct sender between; not proof of intent."""
    matches = []
    by_pool = defaultdict(list)
    for swap in swaps:
        by_pool[swap["pool"]].append(swap)
    for pool, rows in by_pool.items():
        rows.sort(key=lambda s: (s["tx_index"], s["log_index"]))
        for i, front in enumerate(rows):
            for back in rows[i+1:]:
                if front["tx_hash"] == back["tx_hash"] or front["sender"] != back["sender"]:
                    continue
                if (front["token_in"], front["token_out"]) != (back["token_out"], back["token_in"]):
                    continue
                middle = [s for s in rows if front["tx_index"] < s["tx_index"] < back["tx_index"]
                          and s["sender"] != front["sender"]
                          and (s["token_in"], s["token_out"]) == (front["token_in"], front["token_out"])]
                if middle and target_hash in {front["tx_hash"],back["tx_hash"],*(s["tx_hash"] for s in middle)}:
                    matches.append(dict(pool=pool, front_tx=front["tx_hash"], back_tx=back["tx_hash"],
                                        middle_txs=sorted({s["tx_hash"] for s in middle}),
                                        bracket_sender=front["sender"],
                                        target_is_bracket_sender=front["sender"] == target_sender))
    return matches


def atomic_context(store, acquisition, case, manifest):
    previous = store.db.execute("SELECT report_json FROM case_assessments WHERE case_id=? AND version=?",
                               (case["id"], "atomic-evidence-v1")).fetchone()
    if not previous:
        raise ValueError("Run verify_atomic.py first")
    report = json.loads(previous["report_json"])
    evidence = json.loads(case["evidence_json"])
    number = evidence["block_number"]
    block, source = acquisition.get(manifest["rpc"], "eth_getBlockByNumber", [hex(number), True])
    surrounding, errors = [], []
    if block:
        expected = store.db.execute("SELECT hash FROM blocks WHERE chain_id=8453 AND number=?", (number,)).fetchone()
        if not expected or block["hash"] != expected["hash"]:
            raise ValueError("Context block hash mismatch")
        transactions = {t["hash"]: t for t in block["transactions"]}
        for pool, metadata in report["pools"].items():
            for row in store.db.execute("SELECT * FROM logs WHERE chain_id=8453 AND block_number=? AND emitter=?",
                                        (number, pool)):
                topics = json.loads(row["topics_json"])
                if not topics or topics[0] not in (V2,V3):
                    continue
                try:
                    swap = decode_swap(dict(topics=topics, data=row["data"], logIndex=hex(row["log_index"]),
                                            address=pool), metadata["token0"], metadata["token1"])
                    tx = transactions[row["tx_hash"]]
                    surrounding.append(dict(swap, tx_hash=tx["hash"], sender=tx["from"].lower(),
                                            tx_index=integer(tx["transactionIndex"])))
                except (KeyError, ValueError) as error:
                    errors.append(str(error))
    report["sandwich_screen"] = dict(
        status="checked_within_scope" if block and not errors else "incomplete",
        matches=same_block_brackets(surrounding, case["anchor_tx"], case["address"]),
        swaps_checked=len(surrounding), block_number=number, source=source, errors=errors,
        scope="same block, same sender, opposite direction on candidate pools with another sender in between",
        limitations=["different-wallet operators not linked", "cross-block strategies not tested",
                     "pattern alone does not prove malicious intent"])
    report["remaining"] = ["different_wallet_or_cross_block_sandwich_attribution",
                           "independent_review_for_evaluation_labels"]
    return report


def control_features(address, transactions):
    sent = {t["hash"]: t for t in transactions if (t.get("from") or {}).get("hash","").lower()==address}
    rows = sorted(sent.values(), key=lambda t:t["timestamp"])
    times = [datetime.fromisoformat(t["timestamp"].replace("Z","+00:00")) for t in rows]
    gaps = [(b-a).total_seconds() for a,b in zip(times,times[1:])]
    methods = Counter(t.get("method") or "unknown" for t in rows)
    return dict(outgoing_transactions=len(rows), first_observed=rows[0]["timestamp"] if rows else None,
                last_observed=rows[-1]["timestamp"] if rows else None,
                observed_span_days=(times[-1]-times[0]).total_seconds()/86400 if len(times)>1 else 0,
                median_gap_seconds=statistics.median(gaps) if gaps else None,
                unique_targets=len({(t.get("to") or {}).get("hash") for t in rows}),
                methods=dict(methods), failed_transactions=sum(t.get("status")=="error" for t in rows),
                conclusion="activity_sample_analyzed" if rows else "no_outgoing_history_retrieved",
                human_or_bot="not_established", non_arbitrage_label="not_established")


def collect_control_frame(store, acquisition, manifest, addresses):
    """Direct RPC fallback: complete original 150-block frame, not a claimed long history."""
    scanned, matched = 0, 0
    errors=[]
    for number in range(manifest["start_block"],manifest["end_block"]+1):
        block, source = acquisition.get(manifest["rpc"],"eth_getBlockByNumber",[hex(number),True])
        if block is None:
            errors.append(dict(block=number,source=source))
            continue
        if integer(block["number"]) != number:
            raise ValueError("Wrong block in address frame")
        store.block(8453,block,source["source_id"])
        for tx in block["transactions"]:
            if tx["from"].lower() in addresses:
                store.transaction(8453,tx,source["source_id"])
                matched+=1
        scanned+=1
        if scanned%30==0:
            print("Address frame:",scanned,"blocks;",matched,"outgoing transactions",flush=True)
    return dict(start_block=manifest["start_block"],end_block=manifest["end_block"],
                blocks_scanned=scanned,matched_transactions=matched,errors=errors,
                complete=scanned==manifest["blocks"],
                scope="all transactions in original 150-block pilot window; not long-term history")


def stored_address_rows(store, address, manifest):
    result=[]
    for row in store.db.execute("""SELECT t.*,b.timestamp FROM transactions t JOIN blocks b
        ON b.chain_id=t.chain_id AND b.number=t.block_number WHERE t.chain_id=8453 AND t.sender=?
        AND t.block_number BETWEEN ? AND ? ORDER BY t.block_number,t.tx_index""",
        (address,manifest["start_block"],manifest["end_block"])):
        source=store.db.execute("SELECT body_path FROM sources WHERE id=?",(row["source_id"],)).fetchone()
        data=json.loads((store.out/source["body_path"]).read_text())["result"]
        raw=next((t for t in data["transactions"] if t["hash"]==row["hash"]),{}) if "transactions" in data else data
        method=raw.get("input","0x")
        result.append(dict(hash=row["hash"],timestamp=datetime.fromtimestamp(row["timestamp"],timezone.utc).isoformat(),
                           **{"from":dict(hash=address),"to":dict(hash=row["recipient"])},
                           method="native_transfer" if method=="0x" else method[:10],
                           status="ok" if row["status"]==1 else "error" if row["status"]==0 else "unfetched"))
    return result


def control_case(store, acquisition, case, manifest, frame):
    history = acquisition.pages(BASE_EXPLORER+f"/addresses/{case['address']}/transactions?filter=from")
    stored=stored_address_rows(store,case["address"],manifest)
    features = control_features(case["address"], history["items"] or stored)
    return dict(case_id=case["id"], kind=case["kind"], features=features,
                observation_basis="explorer_recent_history" if history["items"] else "direct_rpc_pilot_window",
                observed_transaction_hashes=[t["hash"] for t in (history["items"] or stored)],
                direct_rpc_frame=frame,
                history=dict(count=len(history["items"]), complete=history["complete"],
                             next_page_params=history["next_page_params"], sources=history["sources"]),
                status="additional_data_needed",
                conclusion="bounded_address_activity_analyzed",
                remaining=["address-wide non-arbitrage cannot be established from a finite recent sample"],
                acquisition_error=history.get("error"))


def cross_chain(store, acquisition, case, manifest):
    e = json.loads(case["evidence_json"])
    buy, sell = sorted(e["transactions"], key=lambda t:t["timestamp"])
    wallet = case["address"]
    tokens = {1:"0x67f4c72a50f8df6487720261e188f2abe83f57d7",
              8453:"0x764a726d9ced0433a8d7643335919deb03a9a935"}
    quantities, decimals, metadata_sources, native = {}, {}, [], {}
    for t in (buy,sell):
        chain = t["chain_id"]
        endpoint = manifest["detail_rpc"] if chain==8453 else "https://ethereum-rpc.publicnode.com"
        tx = store.db.execute("SELECT * FROM transactions WHERE chain_id=? AND hash=?", (chain,t["tx_hash"])).fetchone()
        rows = store.db.execute("SELECT * FROM token_transfers WHERE chain_id=? AND tx_hash=? AND token=?",
                               (chain,t["tx_hash"],tokens[chain])).fetchall()
        quantities[chain] = sum((int(x["amount_raw"]) if x["recipient"]==wallet else 0) -
                               (int(x["amount_raw"]) if x["sender"]==wallet else 0) for x in rows)
        answer, source = acquisition.get(endpoint, "eth_call",
                                         [dict(to=tokens[chain],data="0x313ce567"),hex(tx["block_number"])])
        metadata_sources.append(source)
        if answer is not None:
            decimals[chain] = words(answer)[0]
        explorer = BASE_EXPLORER if chain==8453 else ETH_EXPLORER
        if chain not in decimals:
            transaction, token_source = acquisition.get(explorer+f"/transactions/{t['tx_hash']}")
            metadata_sources.append(token_source)
            if transaction:
                token = next((x["token"] for x in transaction.get("token_transfers",[])
                              if x["token"].get("address_hash","").lower()==tokens[chain]),None)
                if token and token.get("decimals") is not None:
                    decimals[chain]=int(token["decimals"])
        internal = acquisition.pages(explorer+f"/transactions/{t['tx_hash']}/internal-transactions",20)
        received = sum(int(x.get("value") or 0) for x in internal["items"]
                       if (x.get("to") or {}).get("hash","").lower()==wallet and x.get("success") is True
                       and not x.get("error") and x.get("type")=="call")
        native[chain] = dict(top_level_value_raw=tx["value_raw"], incoming_internal_wei=str(received),
                             internal_calls_complete=internal["complete"],
                             sources=internal["sources"], error=internal.get("error"))
        if chain==8453 and not internal["complete"]:
            trace=trace_evidence(acquisition,t["tx_hash"])
            native[chain]["trace_fallback"]=trace
            if trace["status"]=="analyzed":
                roots=[c for c in trace["summary"]["calls"] if not c["path"]]
                if len(roots)!=1 or roots[0]["sender"]!=tx["sender"] or roots[0]["recipient"]!=tx["recipient"]:
                    raise ValueError("Cross-chain trace root mismatch")
                received=sum(int(c["value_raw"]) for c in trace["summary"]["native_transfers"]
                             if c["recipient"]==wallet and c["path"])
                native[chain]["incoming_internal_wei"]=str(received)
                native[chain]["internal_calls_complete"]=True
                native[chain]["basis"]="successful_callTracer_transfers"
    report = dict(case_id=case["id"], kind=case["kind"], status="additional_data_needed",
                  transactions=e["transactions"], token_contracts=tokens, token_decimals=decimals,
                  wallet_token_deltas_raw={k:str(v) for k,v in quantities.items()},
                  metadata_sources=metadata_sources, native_transfers=native,
                  same_sender=buy["sender"]==sell["sender"], time_delta_seconds=sell["timestamp"]-buy["timestamp"],
                  remaining=["canonical relationship of WPOKT and Base POKT requires bridge/conversion proof",
                             "16-second-separated execution prices do not prove simultaneous pre-trade prices",
                             "same-operator strategy attribution"], conclusion="cross_chain_pair_analyzed")
    if set(decimals)=={1,8453} and quantities[1]>0 and quantities[8453]<0:
        bought = Fraction(quantities[1],10**decimals[1])
        sold = Fraction(-quantities[8453],10**decimals[8453])
        report["bought_token_units"] = decimal(bought)
        report["sold_token_units"] = decimal(sold)
        report["quantity_difference_units"] = decimal(bought-sold)
        # Execution prices, explicitly conditional on economic asset equivalence.
        paid = int(native[1]["top_level_value_raw"])
        got = int(native[8453]["incoming_internal_wei"])
        if paid and got and native[8453]["internal_calls_complete"]:
            report["execution_price_gap_bps"] = decimal((Fraction(got,paid)*bought/sold-1)*10000)
            report["price_basis"] = "actual ETH cash flows / observed quantities, conditional on token equivalence"
        weth_out=store.db.execute("""SELECT amount_raw,sender,recipient FROM token_transfers
            WHERE chain_id=8453 AND tx_hash=? AND token=?
            ORDER BY log_index""",(sell["tx_hash"],"0x4200000000000000000000000000000000000006")).fetchall()
        if len(weth_out)==1 and paid:
            amount=int(weth_out[0]["amount_raw"])
            report["pool_level_wrapped_eth_output"]=dict(weth_out[0])
            report["pool_level_execution_price_gap_bps"]=decimal((Fraction(amount,paid)*bought/sold-1)*10000)
            report["pool_price_limitation"]="Pool/router WETH receipt, not verified ETH received by wallet; conditional on token equivalence."
    return report


def summarize_trace(trace):
    """Only successful CALL/CREATE value transfers; failed ancestor subtrees are excluded."""
    calls=[]
    if isinstance(trace,dict) and trace.get("type"):
        def walk(node,path=(),parent_failed=False):
            failed=parent_failed or bool(node.get("error"))
            calls.append(dict(path=list(path),type=node["type"].upper(),sender=node.get("from","").lower(),
                              recipient=node.get("to","").lower(),value_raw=str(integer(node.get("value","0x0"))),
                              selector=node.get("input","0x")[:10],failed=failed))
            for i,child in enumerate(node.get("calls",[])):
                walk(child,path+(i,),failed)
        walk(trace)
    elif isinstance(trace,list) and trace and all("action" in x for x in trace):
        failed_paths=[x.get("traceAddress",[]) for x in trace if x.get("error")]
        for node in trace:
            action=node["action"];path=node.get("traceAddress",[])
            failed=any(path[:len(p)]==p for p in failed_paths)
            calls.append(dict(path=path,type=(action.get("callType") or node.get("type","")).upper(),
                              sender=action.get("from","").lower(),recipient=action.get("to","").lower(),
                              value_raw=str(integer(action.get("value","0x0"))),
                              selector=action.get("input","0x")[:10],failed=failed))
    else:
        raise ValueError("Empty or unsupported execution trace")
    return dict(calls=calls,call_count=len(calls),failed_calls=sum(x["failed"] for x in calls),
                native_transfers=[x for x in calls if not x["failed"] and int(x["value_raw"])>0
                                  and x["type"] in ("CALL","CREATE","CREATE2")],
                limitation="Provider trace; excludes reverted subtrees and DELEGATECALL value duplication")


def trace_evidence(acquisition, tx_hash):
    attempts = []
    trace, source = acquisition.get(BASE_EXPLORER+f"/transactions/{tx_hash}/raw-trace")
    attempts.append(source)
    if trace is not None:
        try:
            return dict(status="analyzed",format="blockscout_raw",summary=summarize_trace(trace),attempts=attempts)
        except ValueError as error:
            attempts.append(dict(status="unusable",error=str(error)))
    for endpoint in ("https://base-rpc.publicnode.com","https://base.drpc.org"):
        trace, source = acquisition.get(endpoint, "debug_traceTransaction",
                                       [tx_hash,dict(tracer="callTracer",timeout="15s")])
        attempts.append(source)
        if trace is None and "408" in source.get("error",""):
            trace, source=acquisition.get(endpoint,"debug_traceTransaction",
                                          [tx_hash,dict(tracer="callTracer",timeout="30s")])
            attempts.append(source)
        if trace is not None:
            try:
                return dict(status="analyzed",format="callTracer",summary=summarize_trace(trace),attempts=attempts)
            except ValueError as error:
                attempts.append(dict(status="unusable",error=str(error)))
    return dict(status="provider_unavailable", attempts=attempts)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out",type=Path,default=ROOT/"output/base-pilot")
    ap.add_argument("--offline",action="store_true")
    ap.add_argument("--retry-unavailable",action="store_true")
    args=ap.parse_args()
    store=Store(args.out)
    acquisition=Acquisition(store,args.offline,args.retry_unavailable)
    manifest=json.loads((args.out/"manifest.json").read_text())
    reports=[]
    try:
        addresses={r[0] for r in store.db.execute("SELECT address FROM cases WHERE kind='unlabeled_control'")}
        frame=collect_control_frame(store,acquisition,manifest,addresses)
        for case in store.db.execute("SELECT * FROM cases ORDER BY kind,id").fetchall():
            print("Analyzing",case["kind"],case["anchor_tx"][:14],flush=True)
            if case["kind"]=="unlabeled_control":
                report=control_case(store,acquisition,case,manifest,frame)
            elif case["kind"]=="cross_chain_seed":
                report=cross_chain(store,acquisition,case,manifest)
            else:
                if case["kind"]=="atomic_candidate":
                    report=atomic_context(store,acquisition,case,manifest)
                    report["execution_trace"]=trace_evidence(acquisition,case["anchor_tx"])
                    if report["execution_trace"]["status"]=="analyzed":
                        calls=report["execution_trace"]["summary"]["calls"]
                        tx=store.db.execute("SELECT * FROM transactions WHERE chain_id=8453 AND hash=?",
                                            (case["anchor_tx"],)).fetchone()
                        roots=[c for c in calls if not c["path"]]
                        if len(roots)!=1 or roots[0]["sender"]!=tx["sender"] or roots[0]["recipient"]!=tx["recipient"] \
                                or roots[0]["value_raw"]!=tx["value_raw"] or roots[0]["failed"]:
                            raise ValueError("Trace root does not match successful stored transaction")
                        known={tx["sender"],tx["recipient"],*report["flow"]["settlement_participants"],
                               *report["pools"]}
                        for pool in report["pools"].values():
                            known.update([pool["token0"],pool["token1"],pool["factory"]])
                        report["execution_trace"]["root_identity_matches"]=True
                        delegates=[c for c in calls if c["type"]=="DELEGATECALL" and c["sender"] in known]
                        report["execution_trace"]["observed_proxy_implementations"]=sorted({
                            (c["sender"],c["recipient"]) for c in delegates})
                        report["execution_trace"]["unclassified_state_changing_targets"]=sorted({
                            c["recipient"] for c in calls if not c["failed"] and c["type"]!="STATICCALL"
                            and not (c["type"]=="DELEGATECALL" and c["sender"] in known)
                            and c["recipient"] not in known})
                        if report["execution_trace"]["unclassified_state_changing_targets"]:
                            report["remaining"].append("identify additional state-changing call targets")
                    if report["execution_trace"]["status"]!="analyzed":
                        report["remaining"].append("full trace unavailable from attempted public providers")
                else:
                    evidence=json.loads(case["evidence_json"])
                    report=dict(case_id=case["id"],kind=case["kind"],
                                topology=topology(evidence["swaps"]),swaps=evidence["swaps"],
                                status="evidence_supported",
                                remaining=["unrecognized swap protocols and operator intent not established"])
                logs=[dict(r) for r in store.db.execute(
                    "SELECT * FROM logs WHERE chain_id=8453 AND tx_hash=? ORDER BY log_index",(case["anchor_tx"],))]
                decoded=acquisition.pages(BASE_EXPLORER+f"/transactions/{case['anchor_tx']}/logs",20)
                report["event_screen"]=event_screen(logs,decoded["items"])
                report["decoded_log_sources"]=decoded["sources"]
                if report["event_screen"]["additional_event_topics"]:
                    report["remaining"].append("additional receipt events require protocol interpretation")
                report["conclusion"]=("atomic_structure_supported_with_strategy_screen"
                    if case["kind"]=="atomic_candidate" else report["topology"]["pattern"])
            report["analysis_version"]=VERSION
            report["kind"]=case["kind"]
            store.db.execute("""INSERT INTO case_assessments VALUES (?,?,?,?,?)
                ON CONFLICT(case_id,version) DO UPDATE SET assessed_at=excluded.assessed_at,
                status=excluded.status,report_json=excluded.report_json""",
                (case["id"],VERSION,now(),report["status"],encoded(report)))
            store.db.commit()
            reports.append(report)
            write_json(args.out/"case_analysis.json",reports)
        progress=[dict(r) for r in store.db.execute(
            "SELECT kind,analysis_status,COUNT(*) AS cases FROM case_progress GROUP BY kind,analysis_status")]
        summary=dict(analyzed_cases=len(reports),not_analyzed=sum(r["cases"] for r in progress
                     if r["analysis_status"]=="not_analyzed"),progress=progress,
                     conclusions=dict(Counter(r["conclusion"] for r in reports)),
                     ground_truth_labels=store.db.execute("SELECT COUNT(*) FROM evaluated_cases").fetchone()[0])
        write_json(args.out/"analysis_progress.json",summary)
        print(encoded(summary))
    finally:
        store.db.close()


if __name__=="__main__":
    main()
