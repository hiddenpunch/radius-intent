import unittest
from screen_scoring import score, GATES, ENTRYPOINTS
from calibrate_screen import evaluate


def result():
 return dict(address='0x'+'a'*40,flags=dict(high_frequency=True,days_at_least_100=1,one_contract_repeat=True,top_peer='0x'+'b'*40),
             rules=dict(allday=dict(hit=False),roundtrip=dict(hit=True)),inspection=dict(trade_check=dict(status='met')))

class ScoringTests(unittest.TestCase):
 def test_repetition_and_dedup(self):
  r=result();self.assertEqual(score(r)['components']['activity'],0.5)
  r['flags']['days_at_least_100']=4;r['rules']['allday']['hit']=True
  self.assertEqual(score(r)['components']['activity'],1)
 def test_ep_exact_not_prefix(self):
  r=result();r['flags']['top_peer']=next(iter(ENTRYPOINTS));self.assertEqual(score(r)['components']['concentration'],0)
  r['flags']['top_peer']='0x4337'+'0'*36;self.assertEqual(score(r)['components']['concentration'],1)
 def test_max_support_never_arb_without_evidence(self):
  r=result();r['flags']['days_at_least_100']=2;self.assertEqual(score(r)['level'],'automation_suspect')
 def test_verified_independent_episodes_required(self):
  r=result();e=dict(tx_hashes=['0x'+'1'*64],checks={k:True for k in GATES},evidence={k:'source explanation' for k in GATES})
  review=dict(address=r['address'],reviewer='reviewer',rationale='reviewed',episodes=[e,e])
  self.assertEqual(score(r,review)['level'],'automation_suspect')
  review['episodes']=[e,dict(e,tx_hashes=['0x'+'2'*64])]
  self.assertEqual(score(r,review)['level'],'automation_suspect')
  review['episodes'][0]['checks']['net_profit']=None
  self.assertNotEqual(score(r,review)['level'],'arbitrage_strong')
 def test_missing_evidence_overrides_score(self):
  r=result();r['inspection']['trade_check']['status']='insufficient_observation'
  self.assertEqual(score(r)['level'],'pending_data');self.assertEqual(score(r)['components']['alternating_trades'],0)
 def test_abstentions_count_in_overall_recall(self):
  from calibrate_screen import metrics
  from screen_scoring import DEFAULT
  r=result(); pending=result();pending['inspection']['trade_check']['status']='insufficient_observation'
  m=metrics([(r,True)]+[(pending,True)]*9,DEFAULT)
  self.assertEqual(m['recall'],0.1);self.assertEqual(m['selective_recall'],1)
  self.assertEqual(m['positive_abstain'],9)
 def test_review_is_preserved_without_promotion(self):
  from screen_scoring import apply
  r=result(); review=dict(address=r['address'],reviewer='test',rationale='unverified',episodes=[])
  apply(r,review);self.assertEqual(r['episode_review'],review)
  self.assertEqual(r['arbitrage_status'],'unverified')
 def test_empty_labels_do_not_calibrate(self):
  self.assertEqual(evaluate([result()],[])['status'],'awaiting_reviewed_labels')
 def test_validation_split_and_metrics(self):
  pop=[];labels=[]
  for i in range(4):
   r=result();r['address']='0x'+str(i)*40
   if i%2: r['flags']={};r['rules']['roundtrip']['hit']=False
   pop.append(r);labels.append(dict(address=r['address'],automation_label=i%2==0,split='train' if i<2 else 'validation',reviewer='test',evidence_tx_hashes=['0x'+'1'*64],rationale='synthetic test only'))
  out=evaluate(pop,labels);self.assertEqual(out['validation']['fp'],0);self.assertFalse(out['auto_applied'])

if __name__=='__main__':unittest.main()
