"""Public-block answer-set candidates for the direct evidence verifier, chosen without the verifier.

Fixed Base block windows (WINDOWS) are read with eth_getBlockByNumber (full transactions) and
eth_getLogs (10-block chunks, the swap signatures direct_evidence decodes). The pool is every
transaction with at least two decoded swap events; failed transactions emit no logs, so they cannot
enter it. Swaps are decoded with direct_evidence's decoder (pool tokens / V4 keys), but its cycle
finder, gates and statuses are never called here.

Strata (a deliberately simple rule, `stratum`):
  S1 = the swaps touch >= 2 distinct pools (V4: pool id) and some token is the input of one swap and
       the output of another;
  S2 = the rest of the pool.
Sample: all of S1 (random SAMPLE_S1_CAP with SEED if larger) + random SAMPLE_S2 of S2 with SEED.
Stratum sizes are recorded so results can be weighted back to the pool.

Outputs (full hashes and addresses, so they stay outside the repository):
  <out>/candidates.json   windows, rule, stratum sizes, request counts, sampled transactions
  <out>/tx_hashes.txt     sampled hashes for `direct_evidence.py --tx-list`
  <out>/label_sheet.csv   blind sheet: no stratum, no verifier output, rows in a seeded random order
  <out>/raw/responses/    every RPC response with request, time and SHA-256 (no URL)

Usage:
  RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/collect_answer_set.py --out radius-data/answer_set
  python3 data-pipeline/collect_answer_set.py --out radius-data/answer_set --offline
"""
import argparse
from collections import Counter, defaultdict
import csv
import json
import random
from pathlib import Path

import direct_evidence as de
from pipeline import digest, integer, now, write_json

VERSION = "answer-set-v1"
# Three windows on different days and hours, all at or before the verifier's fixed end block
# 53,182,362 (2026-10-28 02:21 UTC). Base makes a block every 2 s (43,200 per day).
# Sized from a first look at W1 (20 blocks: 107 pool transactions, about 29 with a closed
# multi-pool swap cycle), so three 20-block windows give roughly 60-150 cycle transactions.
WINDOWS = (
    dict(name="W1", start=53_182_343, end=53_182_362),  # 2026-10-28 02:20 UTC
    dict(name="W2", start=53_031_143, end=53_031_162),  # 3.5 days earlier, 2026-10-24 14:20 UTC
    dict(name="W3", start=52_890_743, end=52_890_762),  # 6.75 days earlier, 2026-10-21 08:20 UTC
)
SEED = 20261112
SAMPLE_S1_CAP, SAMPLE_S2 = 150, 100
LOG_CHUNK = 10  # free plan: eth_getLogs up to a 10-block range
SWAP_TOPICS = sorted(de.SWAP_KINDS)
SHEET_COLUMNS = ("id", "tx_hash", "block", "basescan_url", "label", "liquidation", "flash_loan", "note", "labeler")


def stratum(swaps):
    """S1 if the decoded swaps touch >= 2 distinct pools and a token is both an input and an output."""
    pools = {s["market"] for s in swaps}
    ins, outs = {s["token_in"] for s in swaps}, {s["token_out"] for s in swaps}
    return "S1" if len(pools) >= 2 and ins & outs else "S2"


def window_swaps(src, window):
    """Swap logs of the window grouped by transaction hash, from 10-block eth_getLogs chunks."""
    by_tx = defaultdict(list)
    for start in range(window["start"], window["end"] + 1, LOG_CHUNK):
        end = min(start + LOG_CHUNK - 1, window["end"])
        logs = src.call("eth_getLogs", [dict(fromBlock=hex(start), toBlock=hex(end), topics=[SWAP_TOPICS])])
        for log in logs:
            if not start <= integer(log["blockNumber"]) <= end:
                raise ValueError("RPC returned logs outside the requested range")
            by_tx[log["transactionHash"].lower()].append(log)
    return by_tx


def collect(src, to_block=de.DEFAULT_TO_BLOCK):
    decoder = de.Verifier(src, to_block)  # decode_swaps only: pool tokens and V4 keys at the fixed block
    pool, blocks, windows = [], {}, []
    for window in WINDOWS:
        if window["end"] > to_block:
            raise ValueError("Windows must end at or before the fixed block")
        txs, failed_decode = 0, 0
        for number in range(window["start"], window["end"] + 1):
            block = src.call("eth_getBlockByNumber", [hex(number), True])
            blocks[number] = block
            txs += len(block["transactions"])
        by_tx = window_swaps(src, window)
        for tx_hash, logs in sorted(by_tx.items(), key=lambda kv: (integer(kv[1][0]["blockNumber"]),
                                                                   integer(kv[1][0]["transactionIndex"]))):
            if len(logs) < 2:
                continue
            swaps, _errors = decoder.decode_swaps(de.classify_logs(logs))
            if len(swaps) < 2:
                failed_decode += 1
                continue
            block = integer(logs[0]["blockNumber"])
            tx = next(t for t in blocks[block]["transactions"] if t["hash"].lower() == tx_hash)
            pool.append(dict(tx_hash=tx_hash, block=block, tx_index=integer(logs[0]["transactionIndex"]),
                             window=window["name"], stratum=stratum(swaps), swaps=len(swaps),
                             sender=tx["from"].lower(), to=(tx.get("to") or "").lower() or None))
        first, last = blocks[window["start"]], blocks[window["end"]]
        windows.append(dict(window, blocks=window["end"] - window["start"] + 1, transactions=txs,
                            start_time=integer(first["timestamp"]), end_time=integer(last["timestamp"]),
                            swap_transactions=len(by_tx),
                            multi_swap_log_transactions=sum(len(v) >= 2 for v in by_tx.values()),
                            excluded_fewer_than_two_decoded=failed_decode))
    return pool, blocks, windows


def sample(pool, seed=SEED):
    rng = random.Random(seed)
    s1 = [p for p in pool if p["stratum"] == "S1"]
    s2 = [p for p in pool if p["stratum"] == "S2"]
    picked = (s1 if len(s1) <= SAMPLE_S1_CAP else rng.sample(s1, SAMPLE_S1_CAP)) + \
        (s2 if len(s2) <= SAMPLE_S2 else rng.sample(s2, SAMPLE_S2))
    return sorted(picked, key=lambda p: (p["block"], p["tx_index"]))


def label_sheet(rows, seed=SEED):
    """Blind sheet: only identifiers and empty label columns, in a seeded order independent of strata."""
    order = sorted(rows, key=lambda r: r["tx_hash"])
    random.Random(seed + 1).shuffle(order)
    return [dict(id=r["id"], tx_hash=r["tx_hash"], block=r["block"],
                 basescan_url="https://basescan.org/tx/" + r["tx_hash"],
                 label="", liquidation="", flash_loan="", note="", labeler="") for r in order]


def write_sheet(path, sheet):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=SHEET_COLUMNS)
        writer.writeheader()
        writer.writerows(sheet)


def requests_by_method(cache):
    counts = Counter()
    for meta in Path(cache, "responses").glob("*.meta.json"):
        counts[json.loads(meta.read_text())["request"]["method"]] += 1
    return dict(sorted(counts.items()))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--offline", action="store_true")
    args = ap.parse_args()
    cache = args.out / "raw"
    src = de.Source(cache, None if args.offline else de.env_key("ALCHEMY_API_KEY"), args.offline)
    pool, _blocks, windows = collect(src)
    picked = sample(pool)
    for i, p in enumerate(picked, 1):
        p["id"] = f"AS{i:03d}"
    sizes = {s: Counter(p["stratum"] for p in pool)[s] for s in ("S1", "S2")}
    taken = {s: Counter(p["stratum"] for p in picked)[s] for s in ("S1", "S2")}
    result = dict(
        version=VERSION, generated_at=now(), code_sha256=digest(Path(__file__).read_bytes()),
        to_block=de.DEFAULT_TO_BLOCK, seed=SEED, windows=windows, swap_topics=SWAP_TOPICS,
        rule=dict(pool="transactions with >= 2 decoded swap events (direct_evidence decoder; no cycle finder or gates)",
                  S1="decoded swaps touch >= 2 distinct pools (V4: pool id) and a token is both an input and an output",
                  S2="rest of the pool",
                  sample=f"all S1 (cap {SAMPLE_S1_CAP}, seeded random) + seeded random {SAMPLE_S2} of S2"),
        strata=dict(pool=sizes, sampled=taken,
                    weight={s: (sizes[s] / taken[s] if taken[s] else None) for s in sizes},
                    by_window={w["name"]: dict(Counter(p["stratum"] for p in pool if p["window"] == w["name"]))
                               for w in windows}),
        new_requests=src.requests, cache_requests_by_method=requests_by_method(cache),
        candidates=[{k: p[k] for k in ("id", "tx_hash", "block", "tx_index", "window", "stratum", "swaps",
                                       "sender", "to")} for p in picked],
        scope="Selection is independent of direct_evidence.py statuses; labels do not exist yet.")
    write_json(args.out / "candidates.json", result)
    (args.out / "tx_hashes.txt").write_text("".join(p["tx_hash"] + "\n" for p in picked))
    write_sheet(args.out / "label_sheet.csv", label_sheet(picked))
    print(json.dumps(dict(pool=sizes, sampled=taken, new_requests=src.requests)))


if __name__ == "__main__":
    main()
