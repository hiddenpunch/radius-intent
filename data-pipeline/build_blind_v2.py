"""Second blind labeller run: the 300-address transactions direct-evidence-v2 newly validated, mixed with as many
non-validated transactions that have at least two swap events, shuffled, so the labeller cannot tell them apart.

Writes (outside the repository, company data):
  <out>/blind_list.txt                      shuffled transaction hashes, one per line (what the labeller reads)
  <out>/_key_DO_NOT_GIVE_LABELER.json       [{id, tx_hash, source}] id = labeller's positional B###;
                                            source: r300_new_validated | r300_not_validated
  <out>/labeler/                            copy of answer-set-labeler/ with MANUAL emptied: its four manual
                                            judgments are keyed by the v1 list's positional ids and would land on
                                            other transactions here (data, not labelling logic)
Then: cd <out>/labeler && python3 label.py   (reads ../blind_list.txt, writes labels.csv)

Usage: python3 data-pipeline/build_blind_v2.py --v1 radius-data/direct_evidence/random300/results.json \
         --v2 radius-data/direct_evidence/random300_v2/results.json --out radius-data/answer_set/blind_v2 \
         [--cache radius-data/answer_set/blind/labeler/cache]   # seed the labeller cache with the v1 run's responses
"""
import argparse
import json
import random
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CAP, SEED = 150, 20261112
EMPTY_MANUAL = ('"""Manual judgments (label, reason) keyed by positional id. Empty for the second blind run: the\n'
                'v1 entries were keyed by the v1 list\'s ids and would apply to other transactions here."""\n'
                'MANUAL = {}\n')


def swap_events(episode):
    return len(episode.get("swaps", [])) + len(episode.get("vault_swaps", [])) + len(episode.get("swap_decode_errors", []))


def choose(v1, v2, cap=CAP, seed=SEED):
    """(new_validated, not_validated) hash lists, each sorted then sampled with a fixed seed."""
    before = {e["tx_hash"].lower() for e in v1["episodes"] if e["status"] == "arbitrage_validated"}
    new, other = set(), set()
    for e in v2["episodes"]:
        h = e["tx_hash"].lower()
        if e["status"] == "arbitrage_validated":
            if h not in before:
                new.add(h)
        elif swap_events(e) >= 2:
            other.add(h)
    other -= new
    rng = random.Random(seed)
    new = sorted(new)
    if len(new) > cap:
        new = sorted(rng.sample(new, cap))
    other = sorted(rng.sample(sorted(other), min(len(new), len(other))))
    return new, other


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--v1", type=Path, required=True)
    ap.add_argument("--v2", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--cache", type=Path, help="labeller cache to copy in (responses are keyed by request)")
    args = ap.parse_args()
    v1, v2 = (json.loads(p.read_text(encoding="utf-8")) for p in (args.v1, args.v2))
    new, other = choose(v1, v2)
    mixed = [(h, "r300_new_validated") for h in new] + [(h, "r300_not_validated") for h in other]
    random.Random(SEED + 1).shuffle(mixed)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "blind_list.txt").write_text("".join(h + "\n" for h, _ in mixed))
    key = [dict(id=f"B{i:03d}", tx_hash=h, source=s) for i, (h, s) in enumerate(mixed, 1)]
    (args.out / "_key_DO_NOT_GIVE_LABELER.json").write_text(json.dumps(key, indent=1) + "\n")
    lab = args.out / "labeler"
    shutil.copytree(ROOT / "answer-set-labeler", lab, dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "cache", "labels.csv"))
    (lab / "manual.py").write_text(EMPTY_MANUAL)
    if args.cache and not (lab / "cache").exists():
        shutil.copytree(args.cache, lab / "cache")
    print(f"{len(new)} newly validated + {len(other)} not validated -> {args.out}")


if __name__ == "__main__":
    main()
