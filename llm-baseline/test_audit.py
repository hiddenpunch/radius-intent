import json
from pathlib import Path
import subprocess
import unittest
from audit_pipeline import evaluate, native_graph
from audit_package import POKT, USDC, deltas, roundtrips


class AuditTests(unittest.TestCase):
    def test_native_duplicate_and_failed(self):
        row = dict(ok=True, wei='7', peer='B', dir='out', h='X', t='2026-01-01')
        events = {'A': [row, dict(row, ok=False, h='Y')], 'B': [dict(row, peer='A', dir='in')]}
        edges = native_graph(events)
        self.assertEqual(len(edges), 1)
        self.assertEqual(edges[0]['same_operator'], 'unknown')

    def test_no_labels_no_accuracy(self):
        r = evaluate([{'case_id': 'a'}], [])
        self.assertIsNone(r['precision'])
        self.assertIsNone(r['recall'])
        self.assertEqual(r['unreviewed_candidates'], 1)

    def test_false_negative_requires_external_review(self):
        reviews = [dict(case_id=k, label=v, reviewer='test', reason='verified', evidence_tx_hashes=['tx'])
                   for k, v in [('a', 'positive'), ('b', 'negative'), ('c', 'positive')]]
        r = evaluate([{'case_id': 'a'}, {'case_id': 'b'}], reviews)
        self.assertEqual(r['counts'], dict(tp=1, fp=1, fn=1, tn=0))
        self.assertEqual(r['precision'], 0.5)
        self.assertEqual(r['recall'], 0.5)
        with self.assertRaises(ValueError):
            evaluate([], reviews + reviews)

    def test_token_identity_self_transfer_and_dedup(self):
        t = dict(logIndex=1, asset=POKT, amountRaw='9007199254740993', **{'from': 'a', 'to': 'b'})
        result = deltas([t, t, dict(t, logIndex=2, **{'to': 'a'})], 'a')
        self.assertEqual(result[POKT], -9007199254740993)

    def test_roundtrip_is_not_arbitrage(self):
        rows = [dict(hash='s', timestamp='1', deltas={POKT: -100, USDC: 20}),
                dict(hash='b', timestamp='2', deltas={POKT: 110, USDC: -20})]
        r = roundtrips(rows)[0]
        self.assertEqual(r['pokt_delta_raw'], '10')
        self.assertEqual(r['arbitrage'], 'unverified')
        self.assertIsNone(r['net_profit_usd'])
        self.assertEqual(roundtrips(rows[:1]), [])
        self.assertEqual(roundtrips([rows[0], dict(hash='x', timestamp='1.5', deltas={USDC: 3}), rows[1]]), [])

    def test_failed_deposit_and_window_boundary(self):
        def event(h, minute, direction, method, wei, tok):
            return dict(h=h, t=f'2026-01-01T00:{minute:02}:00', dir=direction,
                        m=method, wei=str(wei), tok=tok, ok=True, peer='b', peer_name='')
        rows = [event('d', 0, 'in', 'transfer', 10**18, []),
                event('s', 1, 'out', 'swap', 0, [['-', 'USDC', 1], ['+', 'POKT', 2]]),
                event('b', 2, 'out', 'bridge', 0, [])]
        jobs = [rows, rows[1:], [dict(rows[0], ok=False)] + rows[1:]]
        r = subprocess.run(['node', str(Path(__file__).with_name('audit_rules.js'))],
                           input=json.dumps(jobs), text=True, capture_output=True, check=True)
        self.assertEqual([len(x['cycles']) for x in json.loads(r.stdout)], [1, 0, 0])


if __name__ == '__main__':
    unittest.main()
