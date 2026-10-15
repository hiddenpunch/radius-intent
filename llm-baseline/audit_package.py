"""Audit the supplied package without modifying or copying its source files.

Outputs contain company-derived data: keep them under ignored audit-output/.
"""
import argparse
import collections
import hashlib
from decimal import Decimal
from pathlib import Path
from audit_pipeline import read, write

POKT = '0x764a726d9ced0433a8d7643335919deb03a9a935'
USDC = '0x833589fcd6edb6e08f4c7c32d4f71b54bda02913'


def deltas(transfers, wallet):
    values = collections.Counter()
    seen = set()
    for t in transfers:
        key = (t['logIndex'], t['asset'].lower())
        if key in seen:
            continue
        seen.add(key)
        asset = t['asset'].lower()
        amount = int(t['amountRaw'])
        values[asset] += amount * ((t['to'].lower() == wallet) - (t['from'].lower() == wallet))
    return dict(values)


def roundtrips(rows):
    """Minimal non-overlapping sell/buy sequences closing USDC exactly.

    Every POKT/USDC movement is included; unrelated movement breaks the candidate.
    This narrow baseline deliberately leaves open inventory as unclassified.
    """
    found, active, balance, pokt = [], [], 0, 0
    for r in rows:
        p, u = r['deltas'].get(POKT, 0), r['deltas'].get(USDC, 0)
        sell, buy = p < 0 < u, u < 0 < p
        if not sell and not buy:
            if p or u:
                active, balance, pokt = [], 0, 0
            continue
        if not active and not sell:
            continue
        active.append(r)
        balance += u
        pokt += p
        if balance == 0:
            found.append(dict(tx_hashes=[x['hash'] for x in active], start=active[0]['timestamp'],
                end=r['timestamp'], pokt_delta_raw=str(pokt), usdc_delta_raw='0',
                classification='inventory_round_trip_candidate', arbitrage='unverified',
                profitability='unknown', net_profit_usd=None))
            active, balance, pokt = [], 0, 0
        elif balance < 0:
            active, balance, pokt = [], 0, 0
    return found


def history_ledger(sample, wallet):
    groups = {}
    seen = set()
    for history in sample['history']:
        if history['address'].lower() != wallet or history['kind'] != 'token-transfers':
            continue
        for t in history['items']:
            token = (t.get('token') or {}).get('address_hash', '').lower()
            if token not in (POKT, USDC):
                continue
            key = (t['transaction_hash'].lower(), t['log_index'])
            if key in seen:
                continue
            seen.add(key)
            r = groups.setdefault(key[0], dict(hash=key[0], timestamp=t['timestamp'], deltas=collections.Counter()))
            amount = int(t['total']['value'])
            r['deltas'][token] += amount * ((t['to']['hash'].lower() == wallet) - (t['from']['hash'].lower() == wallet))
    return sorted(groups.values(), key=lambda r: (r['timestamp'], r['hash']))


def detailed_graph(samples):
    edges = {}
    for sample in samples:
        for tx in sample['transactions']:
            if tx['status'] != 'ok':
                continue
            for t in tx['transfers']:
                if int(t['amountRaw']) == 0:
                    continue
                key = (sample['chainId'], tx['hash'], 'log', t['logIndex'], t['asset'])
                edges[key] = dict(chain_id=sample['chainId'], tx_hash=tx['hash'], time=tx['timestamp'],
                    source=t['from'], target=t['to'], asset=t['asset'], amount_raw=t['amountRaw'],
                    locator=dict(log_index=t['logIndex']), evidence='indexed_token_transfer', same_operator='unknown')
            for t in tx['nativeTransfers']:
                if int(t['amountWei']) == 0:
                    continue
                key = (sample['chainId'], tx['hash'], 'trace', t['frameId'])
                edges[key] = dict(chain_id=sample['chainId'], tx_hash=tx['hash'], time=tx['timestamp'],
                    source=t['from'], target=t['to'], asset=f"native:{sample['chainId']}", amount_raw=t['amountWei'],
                    locator=dict(frame_id=t['frameId']), evidence='successful_trace_value', same_operator='unknown')
    return list(edges.values())


def run(package, out):
    arb = read(package / 'data/base-arbitrage/sample.json')
    inv = read(package / 'data/base-investigation/sample.json')
    supplied = read(package / 'data/base-arbitrage/arbitrage-sample.json')
    wallet = supplied['wallet'].lower()
    index = {t['hash']: t for t in arb['transactions']}
    checks, totals, fees = [], collections.Counter(), 0
    for leg in supplied['profitEpisode']['legs']:
        tx = index[leg['hash']]
        if tx['status'] != 'ok':
            raise ValueError('Reference episode contains failed transaction')
        values = deltas(tx['transfers'], wallet)
        fee = int(tx['cost']['totalFeeWei'])
        fees += fee
        for asset in (POKT, USDC):
            totals[asset] += values.get(asset, 0)
        states = {(s.get('token') or {}).get('address_hash', 'native:8453').lower(): int(s['change'])
                  for s in tx['stateChanges'] if s['address']['hash'].lower() == wallet and s.get('change') is not None}
        native = sum(int(t['amountWei']) * ((t['to'].lower() == wallet) - (t['from'].lower() == wallet))
                     for t in tx['nativeTransfers'])
        if tx['cost']['payer'].lower() == wallet:
            native -= fee
        calculated = {POKT: values.get(POKT, 0), USDC: values.get(USDC, 0), 'native:8453': native}
        checks.append(dict(tx_hash=tx['hash'], timestamp=tx['timestamp'],
            calculated_raw={k: str(v) for k, v in calculated.items()},
            matches_state_changes={k: states.get(k) == v if k in states else None for k, v in calculated.items()},
            pools=sorted({s['pool'] for s in tx['swaps']}),
            effective_usdc_per_pokt=str(abs(Decimal(values[USDC]) / Decimal(values[POKT]))),
            gas_fee_wei=str(fee)))
    ledger = history_ledger(arb, wallet)
    episodes = roundtrips(ledger)
    reference = {l['hash'] for l in supplied['profitEpisode']['legs']}
    matches = [e for e in episodes if set(e['tx_hashes']) == reference]
    graph = detailed_graph([arb, inv])
    seeds = {a.lower() for s in (arb, inv) for a in s['request']['targets']}
    direct = [e for e in graph if e['source'].lower() in seeds and e['target'].lower() in seeds]
    bridges = [dict(tx_hash=b['hash'], time=b['timestamp'],
                    destination_chain_id=b.get('destinationEvmChainId'), recipient=b.get('recipient'),
                    source_evidence='supplied decoded bridge call and source events',
                    source_tx_present=b['hash'] in index,
                    destination_verified=False, purpose='unknown',
                    required=['destination message/fulfillment match', 'counter-market trades before and after',
                              'inventory snapshots before matching trades']) for b in supplied['bridgeInitiations']]
    summary = dict(reference_trade_count=len(reference), reference_episode_count=1,
        reproduced_reference_episode_count=len(matches), detected_inventory_episodes=len(episodes),
        additional_inventory_episodes=sum(set(e['tx_hashes']) != reference for e in episodes),
        pokt_delta=str(Decimal(totals[POKT]) / 10**6), usdc_delta=str(Decimal(totals[USDC]) / 10**6),
        gas_eth=str(Decimal(fees) / 10**18), net_profit_usd=None, arbitrage='unverified',
        reconciliation_all_match=all(v is True for c in checks for v in c['matches_state_changes'].values()),
        detailed_transfer_edges=len(graph), seed_to_seed_edges=len(direct),
        verified_behavior_cases=sum(len(s['labels']['verifiedBehaviorCases']) for s in (arb, inv)),
        coverage={'arbitrage': arb['coverage'], 'investigation': inv['coverage']},
        interpretation='Five transactions form one reference inventory episode, not five independent arbitrage labels.',
        limitations=['Only exact USDC closure detected; partial inventory and other assets can be missed',
                     'No destination-chain execution or same-time cross-market prices',
                     'Detailed graph covers 25 selected transactions, not complete address histories',
                     'State/transfer agreement within the package is not independent consensus verification'])
    out.mkdir(parents=True, exist_ok=True)
    write(out / 'manifest.json', {
        'inputs': {str(p.relative_to(package)): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in (package / 'data/base-arbitrage/sample.json',
                             package / 'data/base-investigation/sample.json',
                             package / 'data/base-arbitrage/arbitrage-sample.json')},
        'code_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    })
    for name, data in [('summary', summary), ('reference_checks', checks), ('inventory_episodes', episodes),
                       ('transfer_graph', graph), ('seed_connections', direct), ('bridge_review', bridges)]:
        write(out / f'{name}.json', data)
    print({k: v for k, v in summary.items() if k not in ('coverage', 'limitations')})


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--package', type=Path, required=True)
    ap.add_argument('--out', type=Path, default=Path(__file__).resolve().parent / 'audit-output/package')
    args = ap.parse_args()
    run(args.package, args.out)
