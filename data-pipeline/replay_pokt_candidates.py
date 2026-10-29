"""Reproduce the reported 16s/148s competition, not a seven-day exhaustive backtest.

--collect refreshes the competing buy from the public Ethereum explorer.
Default replays the checked-in raw logs + existing selected-case fills offline.
"""
import argparse
from datetime import datetime
from fractions import Fraction as F
import json
from pathlib import Path

from link_candidates import select_candidates
from verify_pokt_link import CASE, WPOKT, TRANSFER, address, word, Collector

ROOT = Path(__file__).resolve().parent
COMPETING = ROOT/'pokt_competing_buy.json'
COMPETING_HASH = '0x88e0332df04150d8ded8bf31794c87c9d85f48d272fb3e202b93e7513323a0d9'


def collect(out):
    c = Collector(out)
    url = 'https://eth.blockscout.com/api/v2/transactions/' + COMPETING_HASH
    return dict(transaction=c.fetch(url), logs=c.pages(url+'/logs', '0000', 20), provenance=c.entries)


def replay(legs, competing):
    """Original split fills stay separate, but are summed by transaction for linking."""
    tx, logs = competing['transaction'], competing['logs']
    if (tx['hash'] != COMPETING_HASH or tx['status'] != 'ok' or not logs['exhausted']
            or address(tx['from']['hash']) != CASE['trader'] or int(tx['value']) <= 0
            or tx['method'] != 'swapExactAmountIn'):
        raise ValueError('Competing buy is not a complete successful trader swap')
    quantity, log_indices, seen = 0, [], set()
    for log in logs['items']:
        if log['transaction_hash'] != tx['hash'] or log['index'] in seen:
            raise ValueError('Wrong transaction or duplicate log')
        seen.add(log['index'])
        topics = [t for t in log['topics'] if t]
        if address(log['address']['hash']) == WPOKT and topics[0] == TRANSFER and len(topics) == 3:
            delta = word(log['data']) * ((address(topics[2]) == CASE['trader']) - (address(topics[1]) == CASE['trader']))
            quantity += delta
            if delta:
                log_indices.append(log['index'])
    if quantity <= 0:
        raise ValueError('No positive net WPOKT received')
    fills = [dict(id=f"{l['chain_id']}:{l['tx_hash']}:{i}", chain_id=l['chain_id'], tx_hash=l['tx_hash'],
                  subject=CASE['trader'], asset='POKT', side=l['side'], quantity=str(l['quantity']),
                  time=l['time'], market=l['market']) for i, l in enumerate(legs)]
    fills.append(dict(id='1:'+tx['hash'], chain_id=1, tx_hash=tx['hash'], subject=CASE['trader'], asset='POKT', side='buy',
                      quantity=str(F(quantity, 10**6)), time=int(datetime.fromisoformat(tx['timestamp'].replace('Z','+00:00')).timestamp()),
                      market='eth:wpokt:split-route'))
    result = select_candidates(fills)
    result.update(competing_buy=dict(tx_hash=tx['hash'], quantity_raw=str(quantity), source_log_indices=log_indices),
                  scope='Reported competition only: two Ethereum buys and one Base sell; not a full 7-day search')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--collect', action='store_true')
    args = parser.parse_args()
    if args.collect:
        COMPETING.write_text(json.dumps(collect(ROOT/'output/pokt-link'), indent=2)+'\n')
    # apply() invokes replay using the input legs and attaches the result to the screen data.
    from apply_criteria import apply, read_json
    case = next(c for c in apply(read_json(ROOT/'criteria_case_inputs.json'))['cases'] if c['kind']=='cross_chain_seed')
    print(json.dumps(case['observations']['candidate_selection'], ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
