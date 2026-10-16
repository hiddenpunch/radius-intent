"""Deterministic evidence checks; sampled facts cannot certify wallet identity.

Role promotion is intentionally disabled for legacy packs: they contain no
independent role/ownership, cross-market or complete-cost evidence contract.
LLM confidence and asserted 'verified' flags are never trusted as proof.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
VERSION = '1.0'
HASH = re.compile(r'^0x[0-9a-fA-F]{64}$')
REQUIREMENTS = {
    'cross_chain_arbitrage_bot': ['identified_markets', 'matched_counter_trades', 'contemporaneous_price_gap', 'destination_fulfillment', 'automation_execution'],
    'dex_arbitrage_or_market_making_bot': ['separate_arbitrage_from_market_making', 'matched_market_structure', 'automation_execution'],
    'round_trip_volume_bot': ['same_asset_closed_round_trip', 'volume_intent', 'automation_execution'],
    'exchange_deposit_relay': ['verified_exchange_endpoint', 'matched_forwarding_flow'],
    'address_poisoning_attacker': ['verified_sender_role', 'lookalike_target_relation', 'attack_attribution'],
    'wallet_drainer_or_theft_receiver': ['independently_verified_theft', 'matched_stolen_asset_flow', 'receiver_role'],
    'compromised_victim_wallet': ['independently_verified_compromise', 'unauthorized_outflow'],
    'bridge_solver_or_relayer': ['matched_protocol_fulfillment', 'verified_solver_role'],
    'exchange_or_service_wallet': ['independent_service_attribution'],
    'human_user': ['independent_manual_operation_evidence'],
    'other_automated': ['automation_execution'],
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def timestamp(text):
    dt = datetime.fromisoformat(text.replace('Z', '+00:00'))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def check_assertion(check, index, features, cited):
    """Checks structured predicates only; never infer order from citation order."""
    try:
        kind = check['type']
        hashes = [h.lower() for h in check.get('tx_hashes', [])]
        if any(h not in cited for h in hashes):
            return dict(status='unverified', reason='check_references_uncited_transaction')
        if any(h not in index for h in hashes):
            return dict(status='unverified', reason='check_transaction_missing')
        if kind == 'time_order':
            if len(hashes) < 2:
                raise ValueError('time_order needs at least two transactions')
            actual = [index[h]['time_utc'] for h in hashes]
            times = [timestamp(t) for t in actual]
            if any(a > b for a, b in zip(times, times[1:])):
                return dict(status='contradicted', actual=actual, reason='reversed_time_order')
            if any(a == b for a, b in zip(times, times[1:])):
                return dict(status='unverified', actual=actual, reason='equal_timestamp_needs_block_position')
            return dict(status='supported_in_pack', actual=actual)
        if kind == 'feature_equals':
            actual = features
            for part in check['field'].split('.'):
                actual = actual[part]
            expected = json.loads(check['expected'])
        elif kind == 'tx_field_equals':
            if len(hashes) != 1 or check['field'] not in ('status', 'method', 'direction', 'counterparty_address'):
                raise ValueError('unsupported transaction field or arity')
            actual = index[hashes[0]][check['field']]
            expected = check['expected']
        else:
            raise ValueError('unsupported check type')
        # Type-aware comparison avoids treating true as 1. No numeric coercion.
        same_type = type(actual) is type(expected) or (type(actual) in (int, float) and type(expected) in (int, float))
        return dict(status='supported_in_pack' if same_type and actual == expected else 'contradicted',
                    actual=actual, expected=expected)
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return dict(status='unverified', reason='invalid_or_unavailable_check', detail=str(error))


def gate_output(output, pack, supplemental=None):
    index = {}
    duplicate_hashes = []
    for tx in pack.get('transactions_sample', []):
        key = tx['tx_hash'].lower()
        if key in index:
            duplicate_hashes.append(key)
        index[key] = tx
    findings = []
    for i, item in enumerate(output.get('evidence', [])):
        hashes = [h.lower() for h in item.get('tx_hashes', [])]
        missing = [h for h in hashes if h not in index]
        malformed = [h for h in hashes if not HASH.fullmatch(h)]
        checks = list(item.get('checks', []))
        extra = (supplemental or {}).get(str(i), [])
        results = [dict(origin='llm_structured', predicate=c,
                        **check_assertion(c, index, pack.get('features', {}), set(hashes))) for c in checks]
        results += [dict(origin='reviewer_transcription', predicate=c,
                         **check_assertion(c, index, pack.get('features', {}), set(hashes))) for c in extra]
        findings.append(dict(evidence_index=i, claim=item.get('claim_ko'),
            missing_hashes=missing, malformed_hashes=malformed,
            failed_cited_transactions=[h for h in hashes if h in index and index[h].get('status') == 'failed'],
            citation_check='invalid' if missing or malformed else ('present' if hashes else 'not_applicable'),
            transaction_claim_without_citation=item.get('kind') == 'transaction' and not hashes,
            checks=results, prose_support='unverified'))
    reasons = []
    if duplicate_hashes:
        reasons.append('ambiguous_duplicate_transactions')
    if not findings:
        reasons.append('no_evidence_items')
    if any(f['missing_hashes'] or f['malformed_hashes'] for f in findings):
        reasons.append('invalid_citation')
    if any(f['transaction_claim_without_citation'] for f in findings):
        reasons.append('transaction_claim_without_citation')
    if any(c['status'] == 'contradicted' for f in findings for c in f['checks']):
        reasons.append('contradicted_structured_claim')
    label = output.get('label')
    requirements = REQUIREMENTS.get(label, ['unsupported_label']) if label != 'insufficient_evidence' else []
    if requirements:
        reasons.append('role_evidence_not_available_in_legacy_pack')
    return dict(gate_version=VERSION, original_label=label,
        decision=dict(label='insufficient_evidence', status='abstained' if label == 'insufficient_evidence' and not reasons else 'unverified',
                      display_ko='미검증 · 판정 보류', confidence=None),
        reasons=reasons, unmet_requirements=requirements,
        claims=findings, duplicate_hashes=duplicate_hashes,
        profitability=dict(status='unknown', net_profit=None, reason='complete_inventory_and_costs_not_verified'),
        limitations=['Only structured predicates are checked; free prose is not automatically understood',
                     'Supported in pack is not independent on-chain verification',
                     'No identity/strategy label promotion from legacy sampled packs'])


def run_directory(directory, packs, out, assertions=None):
    paths = sorted(p for p in directory.iterdir() if re.fullmatch(r'.+_run\d+\.json', p.name))
    if not paths:
        raise ValueError('No saved run files found')
    if out.resolve() == directory.resolve():
        raise ValueError('Output must be separate from original run directory')
    assertions = assertions or {}
    unknown_runs = assertions.keys() - {p.stem for p in paths}
    if unknown_runs:
        raise ValueError(f'Assertions reference unknown runs: {sorted(unknown_runs)}')
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for path in paths:
        raw = json.loads(path.read_text())
        if not re.fullmatch(r'[A-Za-z0-9_-]+', raw['id']):
            raise ValueError('Invalid pack ID')
        pack_path = packs / f"{raw['id']}.json"
        pack_bytes = pack_path.read_bytes()
        supplement = assertions.get(path.stem, {})
        if set(supplement) - {str(i) for i in range(len(raw['output'].get('evidence', [])))}:
            raise ValueError('Assertions reference nonexistent evidence index')
        result = gate_output(raw['output'], json.loads(pack_bytes), supplement)
        actual_hash = digest(pack_bytes)
        expected_hash = raw.get('pack_sha256')
        result['input_binding'] = 'match' if expected_hash == actual_hash else ('missing' if not expected_hash else 'mismatch')
        if result['input_binding'] != 'match':
            result['reasons'].append('input_binding_' + result['input_binding'])
            result['decision']['status'] = 'unverified'
        result.update(run_id=path.stem, source_sha256=digest(path.read_bytes()), pack_sha256=actual_hash,
                      checker_sha256=digest(Path(__file__).read_bytes()))
        (out / path.name).write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
        results.append(result)
    summary = dict(runs=len(results), decisions=dict(Counter(r['decision']['status'] for r in results)),
        original_labels=dict(Counter(r['original_label'] for r in results)),
        claims=sum(len(r['claims']) for r in results),
        missing_hash_references=sum(len(c['missing_hashes']) for r in results for c in r['claims']),
        structured_checks=dict(Counter(c['status'] for r in results for f in r['claims'] for c in f['checks'])),
        supplemental_checks_used=bool(assertions),
        assertions_sha256=digest(json.dumps(assertions, sort_keys=True).encode()),
        note='Unverified is not a negative label or proof the LLM prediction is false')
    (out / 'summary.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('directory', type=Path)
    ap.add_argument('--packs', type=Path, default=ROOT / 'packs')
    ap.add_argument('--out', type=Path)
    ap.add_argument('--assertions', type=Path, help='Optional reviewer-transcribed structured predicates; not ground truth labels')
    args = ap.parse_args()
    run_directory(args.directory, args.packs, args.out or args.directory / 'gated',
                  json.loads(args.assertions.read_text()) if args.assertions else None)
