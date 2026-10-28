import copy
from fractions import Fraction as F
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from apply_criteria import ROOT, apply, gas, read_json, render_markdown, serial


class CachedApplicationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read_json(ROOT/'criteria_case_inputs.json')

    def test_replay_is_offline_and_matches_checked_in_outputs(self):
        with patch('socket.socket',side_effect=AssertionError('Network forbidden')):
            result = apply(self.data)
        self.assertEqual(json.loads(json.dumps(result, default=serial)),
                         read_json(ROOT/'criteria_case_results.json'))
        self.assertEqual(render_markdown(result), (ROOT/'CRITERIA_CASE_RESULTS.md').read_text())
        self.assertEqual(len(result['cases']),7)
        self.assertTrue(all(c['decision']['ground_truth_label'] is None for c in result['cases']))

    def test_pokt_conservation_and_conditional_result(self):
        c = next(c for c in apply(self.data)['cases'] if c['kind']=='cross_chain_seed')
        m = c['metrics']
        self.assertEqual(m['bought_quantity'], F('15203.053142'))
        self.assertEqual(m['residual_position_quantity'], F('0.053142'))
        self.assertEqual(m['price_gap_pnl']+m['time_pnl']+m['execution_pnl'],m['gross_pnl'])
        self.assertEqual(c['decision']['rule_status'],'met')
        self.assertEqual(c['decision']['status'],'hold')
        self.assertNotIn('same_asset',c['decision']['pending'])
        self.assertTrue(c['evidence']['same_asset'])
        self.assertTrue(c['evidence']['candidate_link'])
        self.assertIn('alternative_explanations_reviewed',c['decision']['pending'])

    def test_missing_or_failed_asset_proof_stays_pending(self):
        case = next(c for c in apply(self.data, asset_link={})['cases'] if c['kind']=='cross_chain_seed')
        self.assertIsNone(case['evidence']['same_asset'])
        self.assertIn('same_asset',case['decision']['pending'])
        self.assertEqual(case['decision']['status'],'hold')

    def test_atomic_structure_is_not_profit_confirmation(self):
        for c in apply(self.data)['cases']:
            if c['kind']!='atomic_candidate':
                continue
            self.assertEqual(c['metrics']['residual_position_quantity'],0)
            self.assertIsNone(c['decision']['matched_net_pnl'])
            self.assertIn('cost_coverage',c['decision']['pending'])
            self.assertEqual(c['observations']['mentor_confirmation']['status'],'atomic_structure_confirmed')
        first=apply(self.data)['cases'][0]
        self.assertEqual(first['metrics']['gross_pnl'],280963)  # raw USDC, not USD net profit

    def test_one_sided_controls_have_no_invented_pnl_or_negative_label(self):
        for c in apply(self.data)['cases']:
            if c['kind']!='multi_swap_comparison':
                continue
            self.assertEqual(c['metrics']['matched_quantity'],0)
            self.assertFalse(c['evidence']['opposite_sides_distinct_markets'])
            self.assertNotIn('gross_pnl',c['metrics'])
            self.assertEqual(c['decision']['status'],'hold')

    def test_missing_base_l1_fee_stays_unknown(self):
        tx=copy.deepcopy(next(x for x in self.data['transactions'] if x['chain_id']==8453))
        tx['l1_fee_raw']=None
        self.assertIsNone(gas(tx))

    def test_mismatched_pokt_quantities_fail_replay(self):
        data=copy.deepcopy(self.data)
        next(x for x in data['transfers'] if x['chain_id']==1 and x['log_index']==1087)['amount_raw']='1'
        with self.assertRaisesRegex(ValueError,'do not reconcile'):
            apply(data)


if __name__=='__main__':
    unittest.main()
