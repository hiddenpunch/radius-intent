"""Offline evidence audit. No API/LLM calls; unknown is never a negative label."""
import argparse
import collections
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n')


def case_id(address, anchor):
    return f'8453:{address.lower()}:{anchor.lower()}'


def native_graph(events):
    """Only top-level successful native value; token counterparties were lost upstream."""
    edges = {}
    for address, rows in events.items():
        for r in rows:
            if not r['ok'] or int(r['wei']) <= 0 or not r.get('peer'):
                continue
            src, dst = (address, r['peer']) if r['dir'] == 'out' else (r['peer'], address)
            key = (r['h'].lower(), src.lower(), dst.lower())
            if key in edges and edges[key]['value_wei'] != str(r['wei']):
                raise ValueError(f'Conflicting transfer observations: {key}')
            edges[key] = dict(chain_id=8453, tx_hash=key[0], source=key[1], target=key[2],
                              value_wei=str(r['wei']), time=r['t'], asset='native:8453',
                              evidence='observed_top_level_value', same_operator='unknown')
    return sorted(edges.values(), key=lambda e: (e['time'], e['tx_hash']))


def evaluate(candidates, reviews):
    """Explicitly reviewed episodes only, including positives outside detector output.

    Review key is chain:address:anchor_tx, where anchor is the terminal bridge.
    This evaluates this candidate detector, not all arbitrage structures.
    """
    detected = {c['case_id'] for c in candidates}
    seen, counts, errors = set(), collections.Counter(), []
    for r in reviews:
        key = r['case_id']
        if key in seen:
            raise ValueError(f'Duplicate review: {key}')
        seen.add(key)
        if r['label'] not in ('positive', 'negative', 'unknown'):
            raise ValueError('label must be positive, negative or unknown')
        if r['label'] == 'unknown':
            continue
        if not r.get('reviewer') or not r.get('evidence_tx_hashes') or not r.get('reason'):
            raise ValueError('Reviewed labels require reviewer, evidence_tx_hashes and reason')
        cell = ('tp' if key in detected else 'fn') if r['label'] == 'positive' else ('fp' if key in detected else 'tn')
        counts[cell] += 1
        if cell in ('fp', 'fn'):
            errors.append(dict(case_id=key, error=cell, reason=r['reason']))
    tp, fp, fn = (counts[k] for k in ('tp', 'fp', 'fn'))
    return dict(scope='reviewed episodes only; not population performance',
                counts={k: counts[k] for k in ('tp', 'fp', 'fn', 'tn')},
                precision=tp / (tp + fp) if tp + fp else None,
                recall=tp / (tp + fn) if tp + fn else None,
                unreviewed_candidates=len(detected - {r['case_id'] for r in reviews if r['label'] != 'unknown'}),
                errors=errors)


def claim_queue(packs_dir, results_dir):
    queue = []
    for path in sorted(results_dir.glob('*_run*.json')):
        run = read(path)
        pack_path = packs_dir / f"{run['id']}.json"
        if not pack_path.exists():
            continue
        pack = read(pack_path)
        index = {t['tx_hash'].lower(): t for t in pack['transactions_sample']}
        for i, evidence in enumerate(run['output']['evidence']):
            hashes = [h.lower() for h in evidence['tx_hashes']]
            queue.append(dict(id=f'{path.stem}:{i}', pack_id=run['id'],
                claim=evidence['claim_ko'], kind=evidence['kind'], tx_hashes=hashes,
                missing_hashes=[h for h in hashes if h not in index],
                cited_transactions=[index[h] for h in hashes if h in index],
                hash_check='not_applicable' if not hashes else ('present' if all(h in index for h in hashes) else 'missing'),
                semantic_support='unreviewed', reviewer=None, reason=None))
    return queue


def run(events_path, out, reviews_path=None):
    events = {a.lower(): sorted(rows, key=lambda r: (r['t'], r['h'])) for a, rows in read(events_path).items()}
    jobs, metadata = [], []
    for addr, rows in events.items():
        if not rows:
            continue
        jobs.append(rows)
        metadata.append((addr, 'full', None))
        end = datetime.fromisoformat(rows[-1]['t'])
        for days in (1, 7, 30):
            start = (end - timedelta(days=days)).isoformat()
            jobs.append([r for r in rows if r['t'] >= start])
            metadata.append((addr, f'last_{days}d', start))
    process = subprocess.run(['node', str(ROOT / 'audit_rules.js')],
                             input=json.dumps(jobs), text=True, capture_output=True, check=True)
    results = json.loads(process.stdout)
    candidates, windows, full = [], [], {}
    for (addr, window, start), result in zip(metadata, results):
        if window == 'full':
            full[addr] = result
            for cycle in result['cycles']:
                candidates.append(dict(case_id=case_id(addr, cycle['anchor_tx']), address=addr,
                    **cycle, pattern='fund_buy_bridge_candidate', arbitrage='unverified',
                    profitability='unknown', net_profit=None, bridge_purpose='unknown',
                    missing_evidence=['identified_market_pair', 'counter_market_trade',
                        'contemporaneous_price_gap', 'bridge_message_and_destination',
                        'complete_inventory_and_costs'], label='unknown', reviewer=None,
                    evidence_tx_hashes=[], reason=None))
        else:
            expected = {c['anchor_tx'] for c in full[addr]['cycles'] if c['end'] >= start}
            actual = {c['anchor_tx'] for c in result['cycles']}
            windows.append(dict(address=addr, window=window, start=start,
                end=events[addr][-1]['t'], verdict=result['verdict'],
                full_verdict=full[addr]['verdict'], candidates=len(actual),
                lost_anchors=sorted(expected - actual),
                added_anchors=sorted(actual - expected),
                interpretation='same stored history cropped; detection sensitivity, not proven behavior change',
                collection_completeness='unknown'))
    graph = native_graph(events)
    claims = claim_queue(ROOT / 'packs', ROOT / 'results' / 'sonnet')
    evaluation = evaluate(candidates, read(reviews_path) if reviews_path else [])
    # Prioritize counterpart addresses already observed, without asserting ownership.
    peers = collections.defaultdict(lambda: {'tx_hashes': set(), 'directions': set()})
    seeds = set(events)
    for e in graph:
        for addr, direction in ((e['source'], 'sent'), (e['target'], 'received')):
            peers[addr]['tx_hashes'].add(e['tx_hash'])
            peers[addr]['directions'].add(direction)
    expansion = [dict(address=a, already_collected=a in seeds, observed_native_txs=len(v['tx_hashes']),
                      directions=sorted(v['directions']), same_operator='unknown',
                      next_step='fetch paginated txs, token transfers, traces; resolve service contracts before hop 2')
                 for a, v in sorted(peers.items(), key=lambda kv: (-len(kv[1]['tx_hashes']), kv[0]))]
    out.mkdir(parents=True, exist_ok=True)
    for name, value in [('candidates', candidates), ('native_transfers', graph),
                        ('window_audit', windows), ('claim_review_queue', claims),
                        ('expansion_queue', expansion), ('evaluation', evaluation)]:
        write(out / f'{name}.json', value)
    summary = dict(input_sha256=hashlib.sha256(events_path.read_bytes()).hexdigest(),
        rule_sha256=hashlib.sha256((ROOT.parent / 'mockup-data/rules.js').read_bytes()).hexdigest(),
        addresses=len(events), event_rows=sum(map(len, events.values())),
        candidates=len(candidates), candidates_by_address=dict(collections.Counter(c['address'] for c in candidates)),
        observed_native_transfers=len(graph), claim_reviews=len(claims),
        claims_with_missing_hashes=sum(bool(c['missing_hashes']) for c in claims),
        boundary_lost_candidates=sum(len(w['lost_anchors']) for w in windows),
        arbitrage_confirmed=None, profitable_confirmed=None,
        limitations=['Public-history audit only; supplied company package is audited separately by audit_package.py',
                     'Token contract/log index and token endpoints absent from legacy events',
                     'No destination-chain evidence, complete fees or inventory',
                     'Existing LLM outputs predate stricter prompt; not rerun'], evaluation=evaluation)
    write(out / 'summary.json', summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--events', type=Path, default=ROOT.parent / 'mockup-data/events.json')
    ap.add_argument('--out', type=Path, default=ROOT / 'audit-output')
    ap.add_argument('--reviews', type=Path)
    args = ap.parse_args()
    run(args.events, args.out, args.reviews)
