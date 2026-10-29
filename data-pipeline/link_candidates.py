"""Conservative selection of normalized opposite-side executions (exact quantities).

Same-tx split fills are summed. Explicit execution_id can group previously verified
multi-tx split fills; this module does not guess arbitrary subsets of nearby trades.
A candidate is selected only if it dominates every candidate sharing one of its
transactions in BOTH interval and relative quantity error. Ties/tradeoffs stay pending.
All candidates remain in output; no transaction can be selected twice.
"""
from collections import defaultdict
from fractions import Fraction as F
from criteria_v2 import THRESHOLDS

POLICY = 'time-quantity-dominance-v1'


def select_candidates(fills, *, window=None, tolerance=None):
    window = THRESHOLDS['link_window_seconds'] if window is None else window
    tolerance = THRESHOLDS['quantity_tolerance'] if tolerance is None else F(tolerance)
    if window < 0 or not 0 <= tolerance <= 1:
        raise ValueError('Invalid candidate thresholds')
    groups, seen = defaultdict(list), set()
    for fill in fills:
        # IDs must distinguish split fills; duplicates must never inflate quantity.
        if fill['id'] in seen:
            raise ValueError('Duplicate fill id')
        seen.add(fill['id'])
        if fill['side'] not in ('buy', 'sell') or isinstance(fill['quantity'], float) or F(fill['quantity']) <= 0:
            raise ValueError('Need exact positive quantity and a side')
        if type(fill['time']) is not int:
            raise ValueError('Need integer timestamp')
        key = (fill['subject'].lower(), fill['asset'], fill['side'],
               fill.get('execution_id', f"{fill['chain_id']}:{fill['tx_hash']}"))
        groups[key].append(fill)
    executions = []
    for (subject, asset, side, identity), rows in sorted(groups.items()):
        executions.append(dict(id=f'{subject}:{asset}:{side}:{identity}', subject=subject, asset=asset, side=side,
            quantity=sum((F(r['quantity']) for r in rows), F(0)), start=min(r['time'] for r in rows),
            end=max(r['time'] for r in rows), markets={(r['chain_id'], r['market']) for r in rows},
            transactions={(r['chain_id'], r['tx_hash'].lower()) for r in rows}, fill_ids=sorted(r['id'] for r in rows)))
    candidates = []
    for buy in executions:
        if buy['side'] != 'buy':
            continue
        for sell in executions:
            if (sell['side'] != 'sell' or (buy['subject'], buy['asset']) != (sell['subject'], sell['asset'])
                    or not buy['markets'].isdisjoint(sell['markets'])):
                continue
            interval = max(buy['end'], sell['end']) - min(buy['start'], sell['start'])
            error = abs(buy['quantity'] - sell['quantity']) / max(buy['quantity'], sell['quantity'])
            if interval > window or error > tolerance:
                continue
            candidates.append(dict(id=buy['id']+'|'+sell['id'], buy_fill_ids=buy['fill_ids'], sell_fill_ids=sell['fill_ids'],
                transactions=[list(t) for t in sorted(buy['transactions'] | sell['transactions'])],
                bought_quantity=str(buy['quantity']), sold_quantity=str(sell['quantity']), interval_seconds=interval,
                quantity_error_ratio=str(error), residual_position_quantity=str(buy['quantity']-sell['quantity']),
                residual_within_limit=error <= THRESHOLDS['max_net_position_change']))
    candidates.sort(key=lambda c: c['id'])

    def dominates(a, b):
        av = (a['interval_seconds'], F(a['quantity_error_ratio']))
        bv = (b['interval_seconds'], F(b['quantity_error_ratio']))
        return av[0] <= bv[0] and av[1] <= bv[1] and av != bv

    for c in candidates:
        used = {tuple(t) for t in c['transactions']}
        rivals = [r for r in candidates if r is not c and used.intersection(map(tuple, r['transactions']))]
        c['competing_candidate_ids'] = [r['id'] for r in rivals]
        c['selected'] = all(dominates(c, r) for r in rivals)
        c['selection_reason'] = ('only_candidate' if not rivals else 'closer_in_time_and_quantity') if c['selected'] else 'ambiguous_or_dominated'
    # Show why an unselected candidate is excluded vs genuinely unresolved.
    for c in candidates:
        if not c['selected']:
            winners = [r['id'] for r in candidates if r['selected'] and r['id'] in c['competing_candidate_ids']]
            c['selection_reason'] = 'alternative_selected' if winners else 'ambiguous'
            c['selected_alternative_ids'] = winners
    return dict(policy=POLICY, window_seconds=window, quantity_tolerance=str(tolerance), candidates=candidates,
                selected_count=sum(c['selected'] for c in candidates),
                ambiguous_count=sum(c['selection_reason']=='ambiguous' for c in candidates),
                scope='Normalized executions only; selected linkage is a hypothesis, not strategy ground truth')
