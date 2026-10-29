import copy
import json
import unittest
from unittest.mock import patch
from verify_pokt_link import derive, EVIDENCE, TRANSFER, dynamic_bytes, proxy_history


class PoktLinkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.saved = json.loads(EVIDENCE.read_text())

    def test_offline_replay_and_all_required_checks(self):
        with patch('socket.socket', side_effect=AssertionError('Network forbidden')):
            result = derive(self.saved)
        self.assertEqual(result, self.saved['findings'])
        self.assertIs(result['same_asset'], True)
        self.assertTrue(all(result['checks'].values()))
        self.assertEqual(result['bridge']['source_message']['sequence'], '96647')

    def test_historical_implementation_addresses_and_code_match(self):
        result = proxy_history(self.saved['historical'])
        self.assertEqual(result['status'], 'observed')
        self.assertEqual(len(result['snapshots']), 10)
        self.assertTrue(all(r['matches_reported_address'] for r in result['snapshots']))
        self.assertEqual(result['runtime_equal_at_observed_blocks'], dict(xpokt=True, adapter=True))
        self.assertFalse(result['source_code_audited'])

    def test_same_implementation_address_does_not_prove_same_code(self):
        rows = copy.deepcopy(self.saved['historical'])
        rows[-1]['proxies']['adapter']['implementation_code'] = '0x6000'
        result = proxy_history(rows)
        self.assertTrue(all(r['matches_reported_address'] for r in result['snapshots']))
        self.assertFalse(result['runtime_equal_at_observed_blocks']['adapter'])

    def test_missing_proxy_or_empty_code_stays_pending(self):
        for missing in ('slot', 'code'):
            rows = copy.deepcopy(self.saved['historical'])
            if missing == 'slot':
                del rows[0]['proxies']
            else:
                rows[0]['proxies']['xpokt']['implementation_code'] = '0x'
            result = proxy_history(rows)
            self.assertEqual(result['status'], 'pending')
            self.assertFalse(result['runtime_equal_at_observed_blocks']['xpokt'])

    def assert_rejected(self, mutate):
        data = copy.deepcopy(self.saved)
        mutate(data)
        self.assertIsNone(derive(data)['same_asset'])

    def test_reviewed_source_runtime_and_tokens_required(self):
        self.assert_rejected(lambda d: d['contract'].update(source_code='unreviewed code'))
        self.assert_rejected(lambda d: d['contract'].update(is_verified=False))
        self.assert_rejected(lambda d: d['historical'][0].update(lockbox_code='0x00'))
        self.assert_rejected(lambda d: d['historical'][0].update(wpokt_decimals='0x'+f'{18:064x}'))
        self.assert_rejected(lambda d: d['historical'][0].update(lockbox_erc20='0x'+'0'*64))
        self.assert_rejected(lambda d: d['historical'].pop())

    def test_actual_burn_and_mint_amounts_required(self):
        def change(d, name):
            logs = d[name]['logs']['items'] if name != 'destination' else d[name]['receipt']['logs']
            next(l for l in logs if l['topics'][0] == TRANSFER)['data'] = '0x'+f'{1:064x}'
        for name in ('source', 'destination', 'lockbox'):
            with self.subTest(name=name):
                self.assert_rejected(lambda d: change(d, name))

    def test_status_complete_logs_trusted_sender_required(self):
        self.assert_rejected(lambda d: d['destination']['receipt'].update(status='0x0'))
        self.assert_rejected(lambda d: d['source']['transaction'].update(status='error'))
        self.assert_rejected(lambda d: d['source']['logs'].update(exhausted=False))
        self.assert_rejected(lambda d: d['source']['logs']['items'][0].update(transaction_hash='0x'+'0'*64))
        self.assert_rejected(lambda d: d['destination']['receipt']['logs'][0].update(removed=True))
        self.assert_rejected(lambda d: d['historical'][-1].update(trusted='0x'+'0'*64))
        self.assert_rejected(lambda d: d['destination']['transaction'].update(hash='0x'+'0'*64))

    def test_vaa_payload_mismatch_and_truncation(self):
        def change(d):
            tx=d['destination']['transaction']
            # Last byte belongs to ABI padding; alter the VAA itself at its body payload.
            encoded=dynamic_bytes('0x'+tx['input'][10:],1)
            tx['input']=tx['input'].replace(encoded[2:], encoded[2:-2]+('01' if encoded[-2:]!='01' else '02'))
        self.assert_rejected(change)
        self.assert_rejected(lambda d: d['destination']['transaction'].update(input='0xa60eb4c8'))
        self.assertIsNone(derive({})['same_asset'])


if __name__ == '__main__':
    unittest.main()
