"""Public, read-only evidence collection. Candidate discovery never writes ground truth."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
BASE_RPC = "https://base-rpc.publicnode.com"
ETH_RPC = "https://ethereum-rpc.publicnode.com"
V2 = "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822"
V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
VERSION = "atomic-discovery-v1"
CRITERIA_V1, CRITERIA_V2 = "arbitrage-criteria-v1", "arbitrage-criteria-v2"
EPISODE_TYPES = ("atomic_arb", "cross_chain_arb", "non_arb", "other_suspect", "unknown")
# Which binary evaluation label each reviewed episode type may carry.
TYPE_LABELS = dict(atomic_arb={"positive"}, cross_chain_arb={"positive"}, non_arb={"negative"},
                   other_suspect={"negative", "unknown"}, unknown={"unknown"})
V2_CHECKS = ("linkage_criteria_met", "contemporaneous_price_gap", "profit_from_price_gap",
             "alternative_explanations_reviewed")
PROFIT_FIELDS = ("price_gap_pnl", "time_pnl", "execution_pnl", "gas_cost",
                 "holding_seconds", "net_position_change_ratio")
LINK_ROLES = ("buy", "sell", "bridge")
# v1 rows stay as they are; v2 fields are NULL for them.
REVIEW_V2_COLUMNS = (
    "episode_type TEXT CHECK(episode_type IN ('atomic_arb','cross_chain_arb','non_arb','other_suspect','unknown'))",
    "price_gap_pnl REAL", "time_pnl REAL", "execution_pnl REAL", "gas_cost REAL", "pnl_unit TEXT",
    "holding_seconds REAL", "net_position_change_ratio REAL",
    "link_tx_json TEXT", "link_order TEXT CHECK(link_order IN ('buy_first','sell_first','same_tx'))",
    "split_fills INTEGER", "quantity_match_ratio REAL")
PAIR = [
    (1, ETH_RPC, "0xddaace7d11713563d0b3ec40897a8715484b69a34ef546a0400fbb6f65b92dd9"),
    (8453, BASE_RPC, "0xf97bdad11ec2e641d928a7ff4223b96fba5f579674ec2be748ba0c3764c948fe"),
]


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(value).hexdigest()


def write_json(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def now():
    return datetime.now(timezone.utc).isoformat()


def integer(value):
    return int(value, 16) if isinstance(value, str) and value.startswith("0x") else int(value)


def abi_address(word):
    raw = word.removeprefix("0x")
    if len(raw) != 64 or int(raw[:24], 16) != 0 or int(raw[24:], 16) == 0:
        raise ValueError("Invalid nonzero ABI address")
    return "0x" + raw[24:].lower()


class Store:
    def __init__(self, out):
        self.out = out
        out.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(out / "evidence.sqlite")
        self.db.row_factory = sqlite3.Row
        self.db.executescript((ROOT / "schema.sql").read_text())
        self.migrate()

    def migrate(self):
        columns = {row["name"] for row in self.db.execute("PRAGMA table_info(reviews)")}
        with self.db:
            for column in REVIEW_V2_COLUMNS:
                if column.split()[0] not in columns:
                    self.db.execute("ALTER TABLE reviews ADD COLUMN " + column)
            self.db.execute("INSERT OR IGNORE INTO schema_version VALUES (2)")

    def source(self, meta):
        self.db.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?,?)",
                        (meta["id"], meta["endpoint"], encoded(meta["request"]),
                         meta["retrieved_at"], meta["sha256"], meta["body_path"]))
        self.db.commit()

    def legacy(self):
        directory = ROOT.parent / "mockup-data"
        path = directory / "events.json"
        raw = path.read_bytes()
        for address, events in json.loads(raw).items():
            for event in events:
                self.db.execute("INSERT OR IGNORE INTO legacy_events "
                                "(address,tx_hash,event_json,source_file,source_sha256) VALUES (?,?,?,?,?)",
                                (address.lower(), event["h"].lower(), encoded(event),
                                 "mockup-data/events.json", digest(raw)))
        for filename in ("known_addresses.json",):
            raw = (directory / filename).read_bytes()
            for row in json.loads(raw):
                self.db.execute("INSERT OR IGNORE INTO legacy_claims "
                                "(address,source_file,claim_json,source_sha256) VALUES (?,?,?,?)",
                                (row["addr"].lower(), "mockup-data/" + filename, encoded(row), digest(raw)))
        self.db.commit()

    def block(self, chain, block, source):
        number = integer(block["number"])
        previous = self.db.execute("SELECT hash FROM blocks WHERE chain_id=? AND number=?",
                                   (chain, number)).fetchone()
        if previous and previous["hash"] != block["hash"]:
            raise ValueError("Block hash conflict; refusing to merge fork evidence")
        self.db.execute("INSERT OR IGNORE INTO blocks VALUES (?,?,?,?,?)",
                        (chain, number, block["hash"], integer(block["timestamp"]), source))
        self.db.commit()

    def transaction(self, chain, tx, source, receipt=None, receipt_source=None):
        if receipt and (receipt["transactionHash"] != tx["hash"]
                        or receipt["blockHash"] != tx["blockHash"]):
            raise ValueError("Receipt does not match transaction")
        old = self.db.execute("SELECT block_hash FROM transactions WHERE chain_id=? AND hash=?",
                              (chain, tx["hash"])).fetchone()
        if old and old["block_hash"] != tx["blockHash"]:
            raise ValueError("Transaction block hash conflict")
        self.db.execute("""INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(chain_id,hash) DO UPDATE SET
            status=COALESCE(excluded.status,transactions.status),
            gas_used=COALESCE(excluded.gas_used,transactions.gas_used),
            gas_price_raw=COALESCE(excluded.gas_price_raw,transactions.gas_price_raw),
            l1_fee_raw=COALESCE(excluded.l1_fee_raw,transactions.l1_fee_raw),
            receipt_source_id=COALESCE(excluded.receipt_source_id,transactions.receipt_source_id)""",
            (chain, tx["hash"], integer(tx["blockNumber"]), tx["blockHash"],
             integer(tx["transactionIndex"]), tx["from"].lower(),
             tx["to"].lower() if tx.get("to") else None, str(integer(tx["value"])),
             integer(receipt["status"]) if receipt else None,
             str(integer(receipt["gasUsed"])) if receipt else None,
             str(integer(receipt["effectiveGasPrice"])) if receipt else None,
             str(integer(receipt["l1Fee"])) if receipt and receipt.get("l1Fee") is not None else None,
             source, receipt_source))
        self.db.commit()

    def logs(self, chain, logs, source):
        for log in logs:
            if log.get("removed"):
                raise ValueError("Removed log in finalized collection")
            key = (chain, log["transactionHash"], integer(log["logIndex"]))
            old = self.db.execute("SELECT * FROM logs WHERE chain_id=? AND tx_hash=? AND log_index=?",
                                  key).fetchone()
            if old and (old["block_hash"] != log["blockHash"] or old["data"] != log["data"]
                        or old["topics_json"] != encoded(log["topics"])
                        or old["emitter"] != log["address"].lower()):
                raise ValueError("Log content conflict between sources")
            self.db.execute("INSERT OR IGNORE INTO logs VALUES (?,?,?,?,?,?,?,?,?)",
                            (*key, integer(log["blockNumber"]), log["blockHash"],
                             log["address"].lower(), encoded(log["topics"]), log["data"], source))
            if (len(log["topics"]) == 3 and log["topics"][0].lower() == TRANSFER
                    and len(log["data"]) == 66):
                # ERC-20-compatible signature; ERC-721's indexed token ID has 4 topics.
                self.db.execute("INSERT OR IGNORE INTO token_transfers VALUES (?,?,?,?,?,?,?)",
                                (*key, log["address"].lower(),
                                 "0x" + log["topics"][1][-40:].lower(),
                                 "0x" + log["topics"][2][-40:].lower(),
                                 str(integer(log["data"]))))
        self.db.commit()

    def case(self, run_id, case):
        old = self.db.execute("SELECT evidence_json,missing_evidence_json FROM cases WHERE id=?",
                              (case["id"],)).fetchone()
        reviewed = self.db.execute("SELECT 1 FROM reviews WHERE case_id=? LIMIT 1", (case["id"],)).fetchone()
        if old and reviewed and (old["evidence_json"] != encoded(case["evidence"])
                                 or old["missing_evidence_json"] != encoded(case["missing"])):
            raise ValueError("Reviewed evidence changed; create a versioned case and review it again")
        self.db.execute("""INSERT INTO cases VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET evidence_json=excluded.evidence_json,
            missing_evidence_json=excluded.missing_evidence_json""",
            (case["id"], case["kind"], case["chain_id"], case["address"], case["anchor_tx"],
             case["grouping_proxy"], encoded(case["evidence"]), encoded(case["missing"]), VERSION))
        self.db.execute("INSERT OR IGNORE INTO run_cases VALUES (?,?)", (run_id, case["id"]))
        self.db.commit()


class RPC:
    METHODS = {"eth_getBlockByNumber", "eth_getLogs", "eth_getTransactionByHash",
               "eth_getTransactionReceipt", "eth_call", "eth_chainId"}

    def __init__(self, store, endpoint, offline=False):
        self.store, self.endpoint, self.offline = store, endpoint, offline
        (store.out / "responses").mkdir(exist_ok=True)

    def call(self, method, params):
        if method not in self.METHODS:
            raise ValueError("Only allowlisted read-only RPC methods are supported")
        request = dict(jsonrpc="2.0", id=1, method=method, params=params)
        return self.fetch(request)

    def fetch(self, request=None):
        """A null request means a public explorer HTTP GET, retained without transformation."""
        key = digest((self.endpoint + encoded(request)).encode())
        body_path = self.store.out / "responses" / (key + ".json")
        meta_path = body_path.with_suffix(".meta.json")
        # Moving block tags must never be silently reused in a new run.
        moving = (request is not None and request["method"] == "eth_getBlockByNumber"
                  and request["params"][0] in ("latest", "safe", "finalized"))
        if body_path.exists() and meta_path.exists() and (not moving or self.offline):
            body = body_path.read_bytes()
            meta = json.loads(meta_path.read_text())
            if digest(body) != meta["sha256"]:
                raise ValueError("Cached response checksum mismatch")
        else:
            if self.offline:
                raise RuntimeError(f"Offline cache miss: {self.endpoint} {request}")
            for attempt in range(4):
                try:
                    req = urllib.request.Request(self.endpoint, None if request is None else encoded(request).encode(),
                        {"Content-Type": "application/json", "User-Agent": "radius-intent-research/1.0"})
                    with urllib.request.urlopen(req, timeout=30) as response:
                        body = response.read()
                    answer = json.loads(body)
                    if request is not None and ("error" in answer or answer.get("result") is None):
                        raise RuntimeError(encoded(answer.get("error", "null RPC result")))
                    break
                except (urllib.error.URLError, TimeoutError) as error:
                    permanent = isinstance(error, urllib.error.HTTPError) and error.code not in (429, 500, 502, 503, 504)
                    if attempt == 3 or permanent:
                        raise RuntimeError(f"{self.endpoint}: {error}") from error
                    time.sleep(1 + attempt * 2)
            meta = dict(id=key + ":" + digest(body), endpoint=self.endpoint, request=request,
                        retrieved_at=now(), sha256=digest(body),
                        body_path=str(body_path.relative_to(self.store.out)))
            # Immutable requests are the evidence cache. Moving heads only choose a manifest.
            if moving:
                body_path = body_path.with_name(key + "-" + digest(body) + ".json")
                meta_path = body_path.with_suffix(".meta.json")
                meta["body_path"] = str(body_path.relative_to(self.store.out))
            body_path.write_bytes(body)
            write_json(meta_path, meta)
            time.sleep(0.12)
        self.store.source(meta)
        answer = json.loads(body)
        return (answer["result"] if request is not None else answer), meta["id"]


def decode_swap(log, token0, token1):
    topic = log["topics"][0].lower()
    raw = log["data"].removeprefix("0x")
    if len(log["topics"]) != 3:
        raise ValueError("Unexpected Swap topics")
    words = [int(raw[i:i+64], 16) for i in range(0, len(raw), 64)]
    if topic == V2 and len(raw) == 4 * 64:
        a0in, a1in, a0out, a1out = words
        if a0in > 0 and a1out > 0 and a1in == a0out == 0:
            incoming, outgoing, x, y = token0, token1, a0in, a1out
        elif a1in > 0 and a0out > 0 and a0in == a1out == 0:
            incoming, outgoing, x, y = token1, token0, a1in, a0out
        else:
            raise ValueError("Complex V2 swap/flash event requires manual decoding")
        family = "v2_compatible"
    elif topic == V3 and len(raw) == 5 * 64:
        a0, a1 = [v - 2**256 if v >= 2**255 else v for v in words[:2]]
        if a0 > 0 and a1 < 0:
            incoming, outgoing, x, y = token0, token1, a0, -a1
        elif a1 > 0 and a0 < 0:
            incoming, outgoing, x, y = token1, token0, a1, -a0
        else:
            raise ValueError("Swap does not exchange two nonzero assets")
        family = "v3_compatible"
    else:
        raise ValueError("Unsupported Swap ABI")
    return dict(log_index=integer(log["logIndex"]), pool=log["address"].lower(),
                event_family=family, token_in=incoming, token_out=outgoing,
                amount_in_raw=str(x), amount_out_raw=str(y))


def find_cycles(swaps):
    """Ordered paths returning to the input token. Structural candidates only."""
    cycles = []
    ordered = sorted(swaps, key=lambda s: s["log_index"])
    for i, first in enumerate(ordered):
        def walk(path, start):
            last = path[-1]
            if len(path) >= 2 and last["token_out"] == first["token_in"]:
                pools = {s["pool"] for s in path}
                cycles.append(dict(log_indices=[s["log_index"] for s in path],
                    distinct_pools=len(pools), start_token=first["token_in"],
                    input_raw=first["amount_in_raw"], output_raw=last["amount_out_raw"],
                    pool_path_delta_raw=str(int(last["amount_out_raw"]) - int(first["amount_in_raw"])),
                    quantities_link_exactly=all(a["amount_out_raw"] == b["amount_in_raw"]
                                               for a, b in zip(path, path[1:])),
                    interpretation="pool_path_only_not_wallet_profit"))
                return
            if len(path) >= 4 or len(cycles) >= 100:
                return
            for j in range(start, len(ordered)):
                if ordered[j]["token_in"] == last["token_out"]:
                    walk(path + [ordered[j]], j + 1)
        walk([first], i + 1)
    return cycles[:100]


def pool_tokens(store, rpc, chain, pool, block):
    existing = store.db.execute("SELECT * FROM pool_metadata WHERE chain_id=? AND address=? AND at_block=?",
                                (chain, pool, block)).fetchone()
    if existing:
        return existing["token0"], existing["token1"]
    values, sources = [], []
    for selector in ("0x0dfe1681", "0xd21220a7"):
        value, source = rpc.call("eth_call", [dict(to=pool, data=selector), hex(block)])
        values.append(abi_address(value))
        sources.append(source)
    if values[0] == values[1]:
        raise ValueError("Pool tokens are identical")
    store.db.execute("INSERT INTO pool_metadata "
                     "(chain_id,address,at_block,token0,token1,source_ids_json) VALUES (?,?,?,?,?,?)",
                     (chain, pool, block, *values, encoded(sources)))
    store.db.commit()
    return values


def detail(store, rpc, chain, tx_hash):
    tx, ts = rpc.call("eth_getTransactionByHash", [tx_hash])
    try:
        receipt, rs = rpc.call("eth_getTransactionReceipt", [tx_hash])
    except RuntimeError:
        if chain != 1:
            raise
        receipt, rs = explorer_receipt(store, rpc, tx)
    block, bs = rpc.call("eth_getBlockByNumber", [tx["blockNumber"], False])
    if block["hash"] != tx["blockHash"]:
        raise ValueError("Transaction not in returned canonical block")
    store.block(chain, block, bs)
    store.transaction(chain, tx, ts, receipt, rs)
    if any(l["transactionHash"] != tx_hash or l["blockHash"] != block["hash"]
           for l in receipt["logs"]):
        raise ValueError("Receipt log identity mismatch")
    store.logs(chain, receipt["logs"], rs)
    return tx, receipt, block


def explorer_receipt(store, rpc, tx):
    """Normalize explorer fields when Ethereum RPC has no receipt; provenance stays explicit."""
    base = "https://eth.blockscout.com/api/v2/transactions/" + tx["hash"]
    observed, source = RPC(store, base, rpc.offline).fetch()
    if (observed["hash"] != tx["hash"] or observed["block_number"] != integer(tx["blockNumber"])
            or observed["from"]["hash"].lower() != tx["from"].lower()
            or observed["to"]["hash"].lower() != tx["to"].lower()
            or int(observed["value"]) != integer(tx["value"])):
        raise ValueError("Ethereum explorer/RPC transaction mismatch")
    logs, cursor, seen = [], None, set()
    for _ in range(20):
        url = base + "/logs" + ("?" + urllib.parse.urlencode(cursor) if cursor else "")
        page, log_source = RPC(store, url, rpc.offline).fetch()
        for item in page["items"]:
            if item.get("transaction_hash", tx["hash"]) != tx["hash"]:
                raise ValueError("Explorer returned another transaction's log")
            entry = dict(address=item["address"]["hash"].lower(),
                         topics=[t for t in item["topics"] if t is not None], data=item["data"],
                         transactionHash=tx["hash"], blockHash=tx["blockHash"],
                         blockNumber=tx["blockNumber"], logIndex=hex(item["index"]), removed=False)
            logs.append(entry)
            store.logs(1, [entry], log_source)
        cursor = page.get("next_page_params")
        if not cursor:
            break
        if encoded(cursor) in seen:
            raise ValueError("Repeated explorer logs cursor")
        seen.add(encoded(cursor))
    else:
        raise ValueError("Explorer logs pagination incomplete")
    if observed["status"] not in ("ok", "error"):
        raise ValueError("Explorer transaction status unresolved")
    print("Ethereum receipt fields recovered from Blockscout; source recorded", flush=True)
    return dict(transactionHash=tx["hash"], blockHash=tx["blockHash"],
                status="0x1" if observed["status"] == "ok" else "0x0",
                gasUsed=hex(int(observed["gas_used"])),
                effectiveGasPrice=hex(int(observed["gas_price"])), logs=logs), source


def analyze_receipt(store, rpc, chain, receipt):
    swaps, errors = [], []
    for log in receipt["logs"]:
        if not log["topics"] or log["topics"][0].lower() not in (V2, V3):
            continue
        try:
            tokens = pool_tokens(store, rpc, chain, log["address"].lower(), integer(log["blockNumber"]))
            swap = decode_swap(log, *tokens)
            store.db.execute("INSERT OR IGNORE INTO swaps VALUES (?,?,?,?,?,?,?,?,?)",
                (chain, log["transactionHash"], swap["log_index"], swap["pool"], swap["event_family"],
                 swap["token_in"], swap["token_out"], swap["amount_in_raw"], swap["amount_out_raw"]))
            swaps.append(swap)
        except (ValueError, RuntimeError) as error:
            errors.append(dict(log_index=integer(log["logIndex"]), error=str(error)))
    store.db.commit()
    return swaps, errors


def collect(store, args):
    rpc = RPC(store, args.rpc, args.offline)
    detail_rpc = RPC(store, args.detail_rpc, args.offline)
    manifest_path = store.out / "manifest.json"
    if manifest_path.exists():
        config = json.loads(manifest_path.read_text())
        if "detail_rpc" not in config:
            config["detail_rpc"] = args.detail_rpc
            write_json(manifest_path, config)
        expected = dict(blocks=args.blocks, max_cases=args.max_cases, controls=args.controls,
                        seed=args.seed, rpc=args.rpc, detail_rpc=args.detail_rpc, include_pair=args.include_pair)
        if any(config[k] != value for k, value in expected.items()):
            raise ValueError("Existing manifest has different settings; choose a new --out directory")
        if args.end_block is not None and args.end_block != config["end_block"]:
            raise ValueError("Existing manifest has a different end block")
    else:
        if args.offline:
            raise ValueError("Offline replay requires an existing manifest")
        chain, _ = rpc.call("eth_chainId", [])
        if integer(chain) != 8453:
            raise ValueError("Expected Base chain ID 8453")
        finalized, _ = rpc.call("eth_getBlockByNumber", ["finalized", False])
        end = args.end_block if args.end_block is not None else integer(finalized["number"])
        if end > integer(finalized["number"]):
            raise ValueError("Collection end must be finalized")
        config = dict(blocks=args.blocks, end_block=end, start_block=end-args.blocks+1,
                      max_cases=args.max_cases, controls=args.controls, seed=args.seed,
                      rpc=args.rpc, detail_rpc=args.detail_rpc, include_pair=args.include_pair, created_at=now(),
                      finalized_head=integer(finalized["number"]), detector_version=VERSION)
        write_json(manifest_path, config)
    run_id = digest(encoded(config).encode())[:20]
    store.db.execute("INSERT OR IGNORE INTO runs VALUES (?,?,?,NULL)", (run_id, encoded(config), "running"))
    store.db.execute("UPDATE runs SET status='running' WHERE id=?", (run_id,))
    store.db.commit()
    errors = []
    try:
        logs = []
        for start in range(config["start_block"], config["end_block"]+1):
            # Public RPC providers commonly allow unscoped logs for one block only.
            end = start
            rows, source = rpc.call("eth_getLogs", [dict(fromBlock=hex(start), toBlock=hex(end),
                                                        topics=[[V2, V3]])])
            if any(not start <= integer(row["blockNumber"]) <= end for row in rows):
                raise ValueError("RPC returned logs outside requested range")
            store.logs(8453, rows, source)
            logs.extend(rows)
            if (start-config["start_block"]) % 10 == 0 or start == config["end_block"]:
                print(f"Swap logs: through block {end}, {len(logs)} events", flush=True)
        by_tx = defaultdict(list)
        for log in logs:
            by_tx[log["transactionHash"]].append(log)
        # Deterministic shuffle avoids picking only the first/busiest block.
        candidates = sorted(h for h, rows in by_tx.items() if len(rows) >= 2)
        random.Random(args.seed).shuffle(candidates)
        sender_counts, target_counts = Counter(), Counter()
        inspected = selected = 0
        for tx_hash in candidates:
            if selected >= args.max_cases or inspected >= args.max_cases * 5:
                break
            inspected += 1
            try:
                tx, ts = rpc.call("eth_getTransactionByHash", [tx_hash])
                target = tx.get("to") or tx["from"]
                if sender_counts[tx["from"]] >= 3 or target_counts[target] >= 3:
                    continue
                tx, receipt, block = detail(store, detail_rpc, 8453, tx_hash)
                if integer(receipt["status"]) != 1:
                    continue
                swaps, decode_errors = analyze_receipt(store, detail_rpc, 8453, receipt)
                cycles = find_cycles(swaps)
                multi_pool = any(c["distinct_pools"] >= 2 for c in cycles)
                kind = ("unresolved_multi_swap" if decode_errors else
                        "atomic_candidate" if multi_pool else "multi_swap_comparison")
                store.case(run_id, dict(id=f"8453:transaction:{tx_hash}", kind=kind, chain_id=8453,
                    address=tx["from"].lower(), anchor_tx=tx_hash, grouping_proxy=target.lower(),
                    evidence=dict(swaps=swaps, cycles=cycles, decode_errors=decode_errors,
                                  block_number=integer(block["number"]), timestamp=integer(block["timestamp"])),
                    missing=["human_review", "pool_factory_identity", "pre_trade_price_gap",
                             "execution_trace_and_flow_attribution", "sandwich_and_liquidation_review",
                             "complete_costs_and_wallet_profit"]))
                sender_counts[tx["from"]] += 1
                target_counts[target] += 1
                selected += 1
                print(f"Review case {selected}/{args.max_cases}: {kind} {tx_hash[:16]}", flush=True)
            except (ValueError, RuntimeError) as error:
                errors.append(dict(stage="transaction", hash=tx_hash, error=str(error)))
                print(f"Detail unavailable {tx_hash[:16]}: {error}", flush=True)

        # Five evenly spaced blocks form an explicit, reproducible sampling frame.
        frame_blocks = sorted({config["start_block"] + (args.blocks-1)*i//4 for i in range(5)})
        sender_transactions = defaultdict(list)
        for number in frame_blocks:
            block, source = rpc.call("eth_getBlockByNumber", [hex(number), True])
            store.block(8453, block, source)
            for tx in block["transactions"]:
                store.transaction(8453, tx, source)
                # OP system/deposit transactions are not ordinary signed user transactions.
                if integer(tx.get("type", "0x0")) == 126:
                    continue
                sender_transactions[tx["from"].lower()].append(tx["hash"])
        population = sorted(sender_transactions)
        sample = random.Random(args.seed).sample(population, min(args.controls, len(population)))
        for address in sample:
            hashes = sender_transactions[address]
            for tx_hash in hashes[:3]:
                detail(store, detail_rpc, 8453, tx_hash)
            store.case(run_id, dict(id=f"8453:sample:{run_id}:{address}", kind="unlabeled_control",
                chain_id=8453, address=address, anchor_tx=hashes[0], grouping_proxy=address,
                evidence=dict(frame_blocks=frame_blocks, frame_unique_senders=len(population),
                              observed_tx_hashes=hashes, detailed_tx_hashes=hashes[:3],
                              sampling="uniform_without_replacement_over_unique_senders", seed=args.seed),
                missing=["human_review", "longitudinal_address_history", "non_arbitrage_evidence",
                         "operator_independence"]))
        if args.include_pair:
            evidence = []
            for chain, endpoint, tx_hash in PAIR:
                client = detail_rpc if chain == 8453 else RPC(store, endpoint, args.offline)
                tx, receipt, block = detail(store, client, chain, tx_hash)
                evidence.append(dict(chain_id=chain, tx_hash=tx_hash, sender=tx["from"].lower(),
                    timestamp=integer(block["timestamp"]), status=integer(receipt["status"])))
            store.case(run_id, dict(id="cross_chain:" + PAIR[0][2] + ":" + PAIR[1][2],
                kind="cross_chain_seed", chain_id=8453, address=evidence[1]["sender"],
                anchor_tx=PAIR[1][2], grouping_proxy=evidence[1]["sender"],
                evidence=dict(transactions=evidence, seed_source="user_supplied_document",
                              same_sender=evidence[0]["sender"] == evidence[1]["sender"],
                              time_delta_seconds=evidence[1]["timestamp"]-evidence[0]["timestamp"]),
                missing=["human_review", "verified_market_pair", "economic_asset_equivalence",
                         "contemporaneous_price_gap", "trade_pair_attribution", "complete_costs"]))
        bounds = []
        for number in (config["start_block"], config["end_block"]):
            row = store.db.execute("SELECT timestamp FROM blocks WHERE chain_id=8453 AND number=?",
                                   (number,)).fetchone()
            bounds.append(datetime.fromtimestamp(row["timestamp"], timezone.utc).isoformat())
        summary = dict(run_id=run_id, config=config, observed_start_utc=bounds[0], observed_end_utc=bounds[1],
                       swap_logs=len(logs), swap_transactions=len(by_tx),
                       multi_swap_transactions=len(candidates), inspected_transactions=inspected,
                       selected_transactions=selected, frame_blocks=frame_blocks,
                       frame_unique_senders=len(population), control_addresses=len(sample), errors=errors,
                       log_collection_complete=True,
                       coverage="V2/V3-compatible Swap signatures only; not all Base arbitrage",
                       independence="sender/target caps are diversity proxies, not verified operators")
        store.db.execute("UPDATE runs SET status=?,summary_json=? WHERE id=?",
                         ("complete_with_errors" if errors else "complete", encoded(summary), run_id))
        store.db.commit()
        export(store, summary)
        return summary
    except BaseException as error:
        store.db.execute("UPDATE runs SET status='failed',summary_json=? WHERE id=?",
                         (encoded(dict(error=str(error))), run_id))
        store.db.commit()
        export(store, dict(run_id=run_id, config=config, status="failed", error=str(error),
                           log_collection_complete=False))
        raise


def export(store, summary=None):
    queue = []
    for row in store.db.execute("SELECT * FROM review_queue ORDER BY kind,id"):
        entry = dict(row)
        entry["evidence"] = json.loads(entry.pop("evidence_json"))
        entry["missing_evidence"] = json.loads(entry.pop("missing_evidence_json"))
        queue.append(entry)
    write_json(store.out / "review_queue.json", queue)
    counts = {table: store.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
              for table in ("sources", "blocks", "transactions", "logs", "swaps", "token_transfers",
                            "pool_metadata", "legacy_events", "legacy_claims", "cases", "reviews", "evaluated_cases")}
    if summary is None:
        previous = store.out / "summary.json"
        summary = json.loads(previous.read_text()) if previous.exists() else {}
    summary.update(database_counts=counts, case_types=dict(Counter(c["kind"] for c in queue)))
    summary["decoded_swap_errors"] = sum(len(c["evidence"].get("decode_errors", [])) for c in queue)
    summary["confirmed_ground_truth"] = counts["evaluated_cases"]
    write_json(store.out / "summary.json", summary)
    write_json(store.out / "review_template.json", [
        dict(case_id=c["id"], label="unknown", episode_type="unknown", reviewer="", reviewed_at="",
             reason="", evidence_tx_hashes=[], criteria_version=CRITERIA_V2,
             checks={k: None for k in V2_CHECKS},
             profit=dict({k: None for k in PROFIT_FIELDS}, pnl_unit=None),
             linkage=dict(transactions=[], order=None, split_fills=None, quantity_match_ratio=None))
        for c in queue if c["review_status"] == "unreviewed"])


def number(value, name, minimum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value \
            or value in (float("inf"), float("-inf")):
        raise ValueError(f"{name} must be a finite number")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def review_v2(row, allowed):
    """Validate v2 fields and return them as reviews columns. Thresholds are not enforced:
    the reviewer's judgement is the reference the rule baseline is scored against."""
    kind = row.get("episode_type")
    if kind not in EPISODE_TYPES:
        raise ValueError("v2 review requires a valid episode_type")
    if row["label"] not in TYPE_LABELS[kind]:
        raise ValueError(f"Label {row['label']} contradicts episode_type {kind}")
    profit, linkage = row.get("profit") or {}, row.get("linkage") or {}
    positive = row["label"] == "positive"
    if positive and not all(row.get("checks", {}).get(k) is True for k in V2_CHECKS):
        raise ValueError("Positive v2 labels require all four explicit review checks")
    values = {}
    for field in PROFIT_FIELDS:
        if profit.get(field) is None:
            if positive:
                raise ValueError(f"Positive v2 labels require profit.{field}")
            values[field] = None
            continue
        minimum = 0 if field in ("gas_cost", "holding_seconds") else None
        values[field] = number(profit[field], field, minimum)
    values["pnl_unit"] = profit.get("pnl_unit")
    if positive and not (isinstance(values["pnl_unit"], str) and values["pnl_unit"].strip()):
        raise ValueError("Positive v2 labels require profit.pnl_unit")
    legs = linkage.get("transactions") or []
    if positive and not legs:
        raise ValueError("Positive v2 labels require linked transactions")
    for leg in legs:
        if leg.get("role") not in LINK_ROLES or leg.get("tx_hash") not in allowed:
            raise ValueError("Linked transactions need a role and must belong to the case")
    if positive and not {"buy", "sell"} <= {leg["role"] for leg in legs}:
        raise ValueError("Positive v2 labels must link both a buy and a sell")
    order = linkage.get("order")
    if order not in (None, "buy_first", "sell_first", "same_tx") or (positive and order is None):
        raise ValueError("linkage.order must be buy_first, sell_first or same_tx")
    fills, ratio = linkage.get("split_fills"), linkage.get("quantity_match_ratio")
    if fills is not None and (isinstance(fills, bool) or not isinstance(fills, int) or fills < 1):
        raise ValueError("split_fills must be a positive integer")
    if ratio is not None:
        number(ratio, "quantity_match_ratio", 0)
    if kind == "atomic_arb" and (order != "same_tx" or values["time_pnl"] not in (0, None)
                                 or values["holding_seconds"] not in (0, None)):
        raise ValueError("Atomic episodes settle in one transaction: same_tx, zero time_pnl and holding")
    return dict(values, episode_type=kind, link_tx_json=encoded(legs) if legs else None,
                link_order=order, split_fills=fills, quantity_match_ratio=ratio)


def import_reviews(store, path):
    rows = json.loads(path.read_text())
    with store.db:
        for row in rows:
            if row["label"] not in ("positive", "negative", "unknown"):
                raise ValueError("Invalid label")
            case = store.db.execute("SELECT * FROM cases WHERE id=?", (row["case_id"],)).fetchone()
            if not case:
                raise ValueError("Review references an unknown case")
            for field in ("reviewer", "reason", "criteria_version", "reviewed_at"):
                if not isinstance(row.get(field), str) or not row[field].strip():
                    raise ValueError(f"Review requires {field}")
            stamp = datetime.fromisoformat(row["reviewed_at"].replace("Z", "+00:00"))
            if stamp.tzinfo is None:
                raise ValueError("Review time requires an explicit timezone")
            hashes = row.get("evidence_tx_hashes", [])
            if not hashes or case["anchor_tx"] not in hashes:
                raise ValueError("Review evidence must include the case anchor")
            allowed = {case["anchor_tx"]}
            ev = json.loads(case["evidence_json"])
            allowed.update(ev.get("observed_tx_hashes", []))
            allowed.update(t["tx_hash"] for t in ev.get("transactions", []))
            if not set(hashes) <= allowed:
                raise ValueError("Review evidence must belong to the case")
            checks = row.get("checks", {})
            if row["criteria_version"] == CRITERIA_V2:
                extra = review_v2(row, allowed)
            else:
                # v1 records are kept importable so earlier reviews remain reproducible.
                if row["label"] == "positive" and not all(checks.get(k) is True for k in
                        ("paired_trades", "contemporaneous_price_gap", "buy_low_sell_high",
                         "alternative_explanations_reviewed")):
                    raise ValueError("Positive arbitrage labels require all four explicit review checks")
                extra = {}
            values = dict(case_id=row["case_id"], label=row["label"], reviewer=row["reviewer"],
                          reviewed_at=row["reviewed_at"], reason=row["reason"],
                          evidence_json=encoded(dict(tx_hashes=hashes, checks=checks)),
                          criteria_version=row["criteria_version"], **extra)
            existing = store.db.execute("SELECT 1 FROM reviews WHERE " +
                " AND ".join(f"{k} IS ?" for k in values), tuple(values.values())).fetchone()
            if existing:
                continue
            store.db.execute(f"INSERT INTO reviews ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                             tuple(values.values()))
    export(store)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["init", "collect", "export", "review"])
    parser.add_argument("--out", type=Path, default=ROOT / "output" / "base-pilot")
    parser.add_argument("--rpc", default=BASE_RPC)
    parser.add_argument("--detail-rpc", default="https://mainnet.base.org")
    parser.add_argument("--blocks", type=int, default=150)
    parser.add_argument("--end-block", type=int)
    parser.add_argument("--max-cases", type=int, default=24)
    parser.add_argument("--controls", type=int, default=10)
    parser.add_argument("--seed", type=int, default=20261020)
    parser.add_argument("--include-pair", action="store_true")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--reviews", type=Path)
    args = parser.parse_args()
    if args.blocks < 1 or args.max_cases < 1 or args.controls < 0:
        parser.error("blocks/max-cases must be positive; controls must be nonnegative")
    if args.command == "review" and args.reviews is None:
        parser.error("review requires --reviews")
    store = Store(args.out)
    try:
        store.legacy()
        if args.command == "collect":
            result = collect(store, args)
            print(json.dumps(result, ensure_ascii=False, indent=2))
        elif args.command == "review":
            import_reviews(store, args.reviews)
        else:
            export(store)
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
