"""Compare saved reruns with historical baseline; never score agreement as accuracy."""
import argparse
import collections
from pathlib import Path
from audit_pipeline import read, write, claim_queue
from evidence_gate import gate_output

ROOT = Path(__file__).resolve().parent


def summarize(directory, pid):
    runs = [read(p) for p in sorted(directory.glob(f'{pid}_run*.json'))]
    counts = collections.Counter(r['output']['label'] for r in runs)
    pack = read(ROOT / 'packs' / f'{pid}.json')
    decisions = [gate_output(r['output'], pack)['decision'] for r in runs]
    return dict(runs=len(runs), labels=dict(counts),
                gated_labels=dict(collections.Counter(d['label'] for d in decisions)),
                gated_statuses=dict(collections.Counter(d['status'] for d in decisions)),
                unanimous_three=len(runs) == 3 and len(counts) == 1,
                summaries=[r['output']['summary_ko'] for r in runs],
                reported_models=sorted({m for r in runs for m in r.get('reported_models', [])}))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('directory', type=Path)
    args = ap.parse_args()
    manifest = read(args.directory / 'manifest.json')
    rows = [dict(id=pid, before=summarize(ROOT / 'results/sonnet', pid),
                 after=summarize(args.directory, pid)) for pid in manifest['ids']]
    queue = claim_queue(ROOT / 'packs', args.directory)
    report = dict(experiment_complete=all(r['after']['runs'] == manifest['requested_runs_per_pack'] for r in rows),
                  comparisons=rows, claims=len(queue),
                  missing_hash_claims=sum(bool(q['missing_hashes']) for q in queue),
                  semantic_support='requires review; hash presence is not support',
                  limitations=['Historical baseline, not concurrent fixed-model experiment',
                               'Same sampled evidence packs; no new destination-chain evidence',
                               'Consistency is not independently verified accuracy'])
    write(args.directory / 'comparison.json', report)
    write(args.directory / 'claim_review_queue.json', queue)
    for row in rows:
        print(row['id'], 'raw:', row['before']['labels'], '->', row['after']['labels'],
              'gated:', row['after']['gated_labels'])
    print('Complete:', report['experiment_complete'], 'Claims:', len(queue), 'Missing hash claims:', report['missing_hash_claims'])
