import unittest
from unittest.mock import Mock
import screen_addresses as sa
from screen_checks import inspect
from audit_screen_gains import native_delta, assess
from test_screen_addresses import A, BOB, POOL, TKN, t, ts, data


class EvidenceChecks(unittest.TestCase):
    def result(self, rate=0.495575, missing=0):
        return dict(flags={}, eth_back_coverage=dict(unobserved=missing,ambiguous=0),
                    rules=dict(roundtrip=dict(buys=50,sells=64,balance=50/114,switchRate=rate,hit=rate>=0.5)))

    def test_threshold_rounding_does_not_change_decision(self):
        r=inspect(self.result())['trade_check']
        self.assertEqual(r['status'],'not_met')
        self.assertTrue(r['near_switch_boundary'])
        self.assertEqual(r['failed_conditions'],['전환율 ≥ 50%'])

    def test_missing_observations_override_threshold_hit(self):
        r=inspect(self.result(rate=0.8,missing=1))['trade_check']
        self.assertEqual(r['status'],'insufficient_observation')
        self.assertTrue(r['observed_hit'])

    def test_cash_flow_keeps_failed_subcalls_out(self):
        node=dict(type='CALL',value='0xa',to=A,**{'from':BOB},calls=[
            dict(type='CALL',value='0x64',to=BOB,**{'from':A},error='revert'),
            dict(type='DELEGATECALL',value='0xa',to=A,**{'from':BOB})])
        self.assertEqual(native_delta(node,A),10)

    def test_backfill_legacy_estimate_preserves_calculation_inputs(self):
        d=data([t('0x1',ts(2),'external',A,TKN,0,block=2),
                t('0x1',ts(2),'erc20',A,POOL,5,'TKN','0x0',TKN,block=2)],[],eth_back={'0x1':'999'})
        receipt=dict(gasUsed='0x2',effectiveGasPrice='0x3',l1Fee='0x1')
        client=Mock(); client.batch.return_value=[receipt,'0x64','0x6e']
        sa.fill_eth_back(client,d,100)
        self.assertEqual(d['eth_back']['0x1'],'17')
        src=d['eth_back_evidence']['0x1']
        self.assertEqual(src['receipt'],receipt)
        self.assertEqual(src['balance_before_raw'],'0x64')
        self.assertEqual(src['fee_wei'],'7')
        self.assertEqual(src['estimated_received_wei'],'17')

    def test_nft_outflow_is_kept_as_alternative_explanation(self):
        from pipeline import TRANSFER
        h='0x'+'1'*64
        tx=dict(hash=h,**{'from':A},to=BOB,blockHash='block',value='0x0')
        topic=lambda a:'0x'+a[2:].rjust(64,'0')
        receipt=dict(transactionHash=h,**{'from':A},blockHash='block',status='0x1',
                     gasUsed='0x2',effectiveGasPrice='0x3',l1Fee='0x1',logs=[
                         dict(address=TKN,topics=[TRANSFER,topic(A),topic(BOB),hex(9)[2:].rjust(64,'0')],data='0x',logIndex='0x1')])
        result=assess(dict(transaction=tx,receipt=receipt),A)
        self.assertEqual(result['nft_transfer_observations'][0]['token_id'],'9')
        self.assertIsNotNone(result['alternative_explanation'])
        self.assertIsNone(result['eth_weth_after_gas_wei'])
        self.assertEqual(result['arbitrage_status'],'pending')


if __name__=='__main__': unittest.main()
