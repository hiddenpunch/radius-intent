from fractions import Fraction as F
import unittest
from link_candidates import select_candidates
from apply_criteria import apply, read_json, ROOT


def fill(identity, side, quantity, time, **kw):
    return dict(id=identity, subject='wallet', asset='TOKEN', side=side, quantity=str(quantity),
                time=time, chain_id=1, tx_hash=identity, market=side, **kw)


class CandidateTests(unittest.TestCase):
    def test_reported_real_competition_and_tighter_threshold(self):
        case=next(c for c in apply(read_json(ROOT/'criteria_case_inputs.json'))['cases'] if c['kind']=='cross_chain_seed')
        result=case['observations']['candidate_selection']
        self.assertEqual((len(result['candidates']),result['selected_count']),(2,1))
        self.assertTrue(all(c['residual_within_limit'] for c in result['candidates']))
        chosen=next(c for c in result['candidates'] if c['selected'])
        self.assertEqual(chosen['interval_seconds'],16)
        self.assertEqual(F(chosen['bought_quantity']),F('15203.053142'))
        other=next(c for c in result['candidates'] if not c['selected'])
        self.assertEqual(other['interval_seconds'],148)
        self.assertEqual(F(other['bought_quantity']),F('15671.448187'))
        self.assertGreater(F(other['quantity_error_ratio']),F(1,100))

    def test_equal_rank_and_time_quantity_tradeoff_stay_ambiguous(self):
        for rows in ([fill('a','buy',100,0),fill('b','buy',100,0),fill('s','sell',100,10)],
                     [fill('a','buy',100,0),fill('b','buy',101,9),fill('s','sell',100,10)]):
            result=select_candidates(rows)
            self.assertEqual(result['selected_count'],0)
            self.assertEqual(result['ambiguous_count'],2)

    def test_sell_first_split_fills_and_input_order_independence(self):
        rows=[fill('s','sell',100,0),fill('a','buy',60,10),fill('b','buy',40,10)]
        rows[1]['tx_hash']=rows[2]['tx_hash']='buy'
        result=select_candidates(rows)
        self.assertEqual(result['selected_count'],1)
        self.assertEqual(result['candidates'][0]['bought_quantity'],'100')
        self.assertEqual(result,select_candidates(rows[::-1]))

    def test_explicit_multitx_bundle_and_no_arbitrary_nearby_sum(self):
        rows=[fill('a','buy',60,1),fill('b','buy',40,2),fill('s','sell',100,3)]
        self.assertEqual(select_candidates(rows)['selected_count'],0)
        rows[0]['execution_id']=rows[1]['execution_id']='known-split'
        self.assertEqual(select_candidates(rows)['selected_count'],1)

    def test_no_transaction_reuse_with_two_sells(self):
        rows=[fill('a','buy',100,0),fill('s','sell',100,1),fill('t','sell',100,2)]
        result=select_candidates(rows)
        self.assertEqual(result['selected_count'],1)
        selected=[c for c in result['candidates'] if c['selected']]
        used=[tuple(t) for c in selected for t in c['transactions']]
        self.assertEqual(len(used),len(set(used)))

    def test_boundaries_same_market_subject_asset_and_duplicate_rejection(self):
        a,b=fill('a','buy',100,0),fill('b','sell',90,300)
        self.assertEqual(select_candidates([a,b])['selected_count'],1)
        for field,value in [('time',301),('quantity','89.9'),('market','buy'),('subject','other'),('asset','other')]:
            changed=dict(b,**{field:value})
            self.assertEqual(select_candidates([a,changed])['selected_count'],0)
        with self.assertRaises(ValueError):select_candidates([a,a,b])
        with self.assertRaises(ValueError):select_candidates([dict(a,quantity=0.1),b])


if __name__ == '__main__':
    unittest.main()
