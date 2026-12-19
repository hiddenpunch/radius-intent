"""Extra training transactions for gnn_hold_ranker round 2, labelled by the historical verifier versions.

Targets: senders that the answer-set verifier runs (answer_set/predictions{,_v2}.json) validated at least once and that
are neither random300 senders (so no evaluation hold's sender is ever a training row) nor known_arb5 senders (already
offline). Each target's own last N transactions up to the random300 block (EOA frame) are judged by the exact verifier
code of the training labels: v1 = direct_evidence.py at b68e20d (code_sha256 bcc5a5ef…, the code of random300 v1),
v2 = 4c55b9a (5d147868…, random300_v2); v3 = 336c43d (f747f66f…, random300_v3) is only run --offline on the cache for the
production ranking (gnn_hold_ranker --rank v3 drops its judgements that hit a cache miss). The code is taken from git history (git archive) into a temporary folder and
its own `main()` runs (the project's fetch path: Source + Alchemy key read by env_key from RADIUS_ENV_FILE; this
script never reads the key). Every response is cached byte-for-byte with SHA-256 in <data>/gnn_fetch/responses, so a
rerun with --offline makes no request.

Guards: --cap stops after that many new requests; an authentication / expired-key answer stops at once (not cached,
not retried).

Usage: RADIUS_ENV_FILE=<.env path> python3 data-pipeline/gnn_collect.py --version v1 [--n 50] [--cap 15000]
       python3 data-pipeline/gnn_collect.py --version v2 --offline
Outputs: <data>/gnn_fetch/targets.json, <data>/gnn_fetch/runs/<version>/results.json (full addresses, outside the repo).
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

from operator_graph import find_data

ROOT = Path(__file__).resolve().parent.parent
CODE = {"v1": ("b68e20d", "bcc5a5ef"), "v2": ("4c55b9a", "5d147868"), "v3": ("336c43d", "f747f66f")}
TO_BLOCK = 53182362  # random300 runs' to_block
RUNNER = r"""
import json, sys
import direct_evidence as de
cap = int(sys.argv[1])
original = de.Source.fetch
AUTH = ("unauthorized", "must be authenticated", "invalid api key", "api key", "expired", "http_401", "http_403")

def guarded(self, request):
    if self.requests >= cap:
        raise SystemExit(f"call cap {cap} reached; stopped (cached so far stays)")
    body = original(self, request)
    text = body.decode(errors="replace").lower()
    if '"error"' in text and any(w in text for w in AUTH):
        raise SystemExit("authentication / key error from the RPC endpoint; stopped without caching or retrying")
    return body

de.Source.fetch = guarded
sys.argv = ["direct_evidence.py"] + sys.argv[2:]
de.main()
"""


def targets(data):
    """Validated answer-set senders outside random300 and known_arb5, sorted."""
    load = lambda p: json.loads((Path(data) / p).read_text(encoding="utf-8"))["episodes"]
    outside = {e["eoa"].lower() for e in load("direct_evidence/random300/results.json")} | \
              {e["eoa"].lower() for e in load("direct_evidence/known_arb5/results.json")}
    pos = {e["eoa"].lower() for p in ("answer_set/predictions.json", "answer_set/predictions_v2.json")
           for e in load(p) if e["status"] == "arbitrage_validated"}
    return sorted(pos - outside)


def extract(commit, digest_prefix, into):
    """data-pipeline/ at `commit` into `into`; checks direct_evidence.py against the run's code_sha256."""
    blob = subprocess.run(["git", "-C", str(ROOT), "archive", commit, "data-pipeline"], check=True,
                          capture_output=True).stdout
    tarfile.open(fileobj=io.BytesIO(blob)).extractall(into, filter="data")
    path = Path(into) / "data-pipeline" / "direct_evidence.py"
    got = hashlib.sha256(path.read_bytes()).hexdigest()
    if not got.startswith(digest_prefix):
        raise SystemExit(f"{commit}: direct_evidence.py sha256 {got[:8]} != {digest_prefix}")
    return path.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(find_data(ROOT)))
    ap.add_argument("--version", choices=sorted(CODE), required=True)
    ap.add_argument("--n", type=int, default=50, help="transactions per target (random300 used 50)")
    ap.add_argument("--cap", type=int, default=15000, help="stop after this many new requests")
    ap.add_argument("--limit", type=int, help="only the first N targets (to measure the call count)")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--out", help="run folder (default <data>/gnn_fetch/runs/<version>); e.g. an offline reproduction")
    args = ap.parse_args()
    data = Path(args.data)
    base = data / "gnn_fetch"
    base.mkdir(parents=True, exist_ok=True)
    tg = targets(data)[:args.limit] if args.limit else targets(data)
    tfile = base / ("targets.json" if not args.limit else f"targets_first{args.limit}.json")
    tfile.write_text(json.dumps([dict(label="eoa:" + a, group="answer_set_validated_sender", frame="eoa", address=a)
                                 for a in tg], indent=2) + "\n", encoding="utf-8")
    out = Path(args.out) if args.out else base / "runs" / (args.version if not args.limit else
                                                            f"{args.version}_first{args.limit}")
    commit, prefix = CODE[args.version]
    with tempfile.TemporaryDirectory() as tmp:
        code = extract(commit, prefix, tmp)
        cmd = [sys.executable, "-c", RUNNER, str(args.cap), "--targets", str(tfile), "--out", str(out),
               "--cache", str(base), "--n", str(args.n), "--to-block", str(TO_BLOCK)]
        if args.offline:
            cmd.append("--offline")
        env = dict(os.environ, PYTHONPATH=str(code))
        r = subprocess.run(cmd, cwd=code, env=env)
    print(f"{args.version}: {len(tg)} targets, exit {r.returncode}, out {out}")
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
