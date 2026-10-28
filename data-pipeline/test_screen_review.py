"""Review regressions: incomplete evidence must not turn into profit/ground truth."""
import unittest
from concurrent.futures import ThreadPoolExecutor
import screen_addresses as sa
from test_screen_addresses import A, BOB, POOL, ROUTER, TKN, WETH, t, ts, data


class ReviewRegressions(unittest.TestCase):
    def test_same_address_parallel_rule_runs_use_separate_files(self):
        rows = sa.to_rows(data([t('x', ts(2), 'external', A, BOB, 0)], []))
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: sa.bp.rule_results(rows, 'same_name', detail=True), range(8)))
        self.assertTrue(all(r['verdict'] == '판정 보류' for r in results))

    def test_zero_decimals_preserves_quantity_and_relay(self):
        d = data([t('send', ts(2), 'external', A, TKN, 0),
                  t('send', ts(2), 'erc20', A, BOB, 5, 'TKN', '0x0', TKN)],
                 [t(f'in{i}', ts(1, i), 'external', POOL, A, 10**15) for i in range(3)])
        self.assertEqual(sa.to_rows(d)[-1]['tok'][0][2], 5)
        result = sa.screen(A, d)
        self.assertTrue(result['rules']['relay']['hit'])
        self.assertEqual(result['rules']['verdict'], '수신 후 송신 패턴')

    def test_partial_boundary_transaction_cannot_create_gain(self):
        # One outgoing leg of 5 is on the unseen page; keeping this boundary
        # transaction would turn a true -4 delta into an apparent +1.
        d = data([t('swap', ts(2), 'external', A, ROUTER, 0),
                  t('swap', ts(2), 'erc20', A, POOL, 5, 'TKN', '0x0', TKN),
                  t('later', ts(3), 'external', A, BOB, 0)],
                 [t('swap', ts(2), 'erc20', POOL, A, 6, 'TKN', '0x0', TKN)],
                 truncated=(True, False))
        result = sa.screen(A, d)
        self.assertEqual(result['records'], 1)
        self.assertEqual(result['cut_rows'], 1)
        self.assertNotIn('same_token_gain_txs', result['flags'])

    def test_only_boundary_is_missing_evidence_not_crash(self):
        d = data([t('x', ts(2), 'external', A, ROUTER, 0)], [], truncated=(True, False))
        result = sa.screen(A, d)
        self.assertEqual(result['records'], 0)
        self.assertEqual(result['arbitrage_status'], 'unverified')

    def test_token_gain_with_net_loss_is_never_verified_arbitrage(self):
        d = data([t('x', ts(2), 'external', A, ROUTER, 10**18),
                  t('x', ts(2), 'erc20', A, POOL, 5*10**15, 'WETH', '0x12', WETH)],
                 [t('x', ts(2), 'erc20', POOL, A, 10**16, 'WETH', '0x12', WETH)])
        result = sa.screen(A, d)
        self.assertEqual(result['flags']['same_token_gain_txs'], 1)
        self.assertFalse(result['flags']['same_token_gain_evidence'][0]['profit_verified'])
        self.assertEqual(result['arbitrage_status'], 'unverified')
        self.assertIsNone(result['ground_truth_label'])
        self.assertEqual(result['scoring']['level'], 'insufficient')

    def test_zero_value_outgoing_is_not_roundtrip_gain(self):
        d = data([t('x', ts(2), 'external', A, ROUTER, 0),
                  t('x', ts(2), 'erc20', A, POOL, 0, 'TKN', '0x0', TKN)],
                 [t('x', ts(2), 'erc20', POOL, A, 6, 'TKN', '0x0', TKN)])
        self.assertNotIn('same_token_gain_txs', sa.extra_flags(sa.to_rows(d), d))

    def test_daily_peak_is_not_diluted_by_old_inactivity(self):
        out = [t('old', ts(1), 'external', A, BOB, 0)]
        out += [t(str(i), ts(25), 'external', A, BOB, 0) for i in range(100)]
        d = data(out, [])
        flags = sa.extra_flags(sa.to_rows(d), d)
        self.assertLess(flags['out_per_day'], 100)
        self.assertTrue(flags['high_frequency'])
        self.assertEqual(flags['peak_daily_outgoing'], 100)


if __name__ == '__main__':
    unittest.main()
