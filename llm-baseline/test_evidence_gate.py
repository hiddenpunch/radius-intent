import copy
import json
from pathlib import Path
import tempfile
import unittest
from evidence_gate import gate_output, check_assertion, run_directory, digest
from run_llm import validate_output

A, B = '0x' + 'a' * 64, '0x' + 'b' * 64


def fixture():
    pack = dict(features={'outgoing': 46}, transactions_sample=[
        dict(tx_hash=A, time_utc='2026-01-01T00:01:00', status='ok', method='swap'),
        dict(tx_hash=B, time_utc='2026-01-01T00:02:00Z', status='failed', method='swap')])
    output = dict(label='cross_chain_arbitrage_bot', confidence=1.0,
                  evidence=[dict(kind='transaction', claim_ko='거래 주장', tx_hashes=[A, B])])
    return pack, output


class GateTests(unittest.TestCase):
    def test_existing_hashes_and_high_confidence_do_not_prove_role(self):
        pack, output = fixture()
        result = gate_output(output, pack)
        self.assertEqual(result['decision']['label'], 'insufficient_evidence')
        self.assertIn('matched_counter_trades', result['unmet_requirements'])
        self.assertEqual(result['claims'][0]['failed_cited_transactions'], [B])
        self.assertEqual(result['claims'][0]['prose_support'], 'unverified')
        self.assertIsNone(result['profitability']['net_profit'])

    def test_missing_malformed_and_empty_citations(self):
        pack, output = fixture()
        output['evidence'][0]['tx_hashes'] = ['0xbad']
        result = gate_output(output, pack)
        self.assertIn('invalid_citation', result['reasons'])
        output['evidence'][0]['tx_hashes'] = []
        self.assertIn('transaction_claim_without_citation', gate_output(output, pack)['reasons'])

    def test_order_requires_explicit_predicate(self):
        pack, output = fixture()
        output['evidence'][0]['tx_hashes'] = [B, A]
        self.assertNotIn('contradicted_structured_claim', gate_output(output, pack)['reasons'])
        supplemental = {'0': [dict(type='time_order', tx_hashes=[B, A])]}
        result = gate_output(output, pack, supplemental)
        self.assertIn('contradicted_structured_claim', result['reasons'])
        self.assertEqual(result['claims'][0]['checks'][0]['origin'], 'reviewer_transcription')

    def test_valid_order_equal_time_and_timezone(self):
        pack, _ = fixture()
        index = {t['tx_hash']: t for t in pack['transactions_sample']}
        pred = dict(type='time_order', tx_hashes=[A, B])
        self.assertEqual(check_assertion(pred, index, {}, {A,B})['status'], 'supported_in_pack')
        index[B]['time_utc'] = '2026-01-01T09:01:00+09:00'
        self.assertEqual(check_assertion(pred, index, {}, {A,B})['status'], 'unverified')

    def test_numeric_claim_and_failed_execution(self):
        pack, output = fixture()
        output['evidence'][0]['checks'] = [
            dict(type='feature_equals', field='outgoing', expected='39', tx_hashes=[]),
            dict(type='tx_field_equals', field='status', expected='ok', tx_hashes=[B])]
        result = gate_output(output, pack)
        self.assertEqual([c['status'] for c in result['claims'][0]['checks']], ['contradicted']*2)
        output['evidence'][0]['checks'][0]['expected'] = '46'
        result = gate_output(output, pack)
        self.assertEqual(result['claims'][0]['checks'][0]['status'], 'supported_in_pack')
        self.assertEqual(result['decision']['status'], 'unverified')

    def test_unknown_predicate_missing_fact_and_uncited_hash(self):
        pack, _ = fixture()
        index = {t['tx_hash']: t for t in pack['transactions_sample']}
        for pred in [dict(type='verified_role', verified=True),
                     dict(type='feature_equals', field='absent', expected='1'),
                     dict(type='time_order', tx_hashes=[A,B])]:
            self.assertEqual(check_assertion(pred, index, pack['features'], {A})['status'], 'unverified')

    def test_abstention_and_input_unchanged(self):
        pack, output = fixture()
        output['label'] = 'insufficient_evidence'
        before = copy.deepcopy((pack, output))
        self.assertEqual(gate_output(output, pack)['decision']['status'], 'abstained')
        self.assertEqual((pack, output), before)
        for label in ('human_user', 'compromised_victim_wallet', 'wallet_drainer_or_theft_receiver'):
            output['label'] = label
            self.assertTrue(gate_output(output, pack)['unmet_requirements'])

    def test_input_binding_and_original_preserved(self):
        pack, output = fixture()
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); packs=root/'packs'; runs=root/'runs'
            packs.mkdir(); runs.mkdir()
            (packs/'A1.json').write_text(json.dumps(pack))
            raw=json.dumps(dict(id='A1', output=output, pack_sha256='wrong'))
            (runs/'A1_run1.json').write_text(raw)
            run_directory(runs, packs, root/'out')
            result=json.loads((root/'out/A1_run1.json').read_text())
            self.assertIn('input_binding_mismatch', result['reasons'])
            self.assertEqual((runs/'A1_run1.json').read_text(), raw)
            with self.assertRaises(ValueError):
                run_directory(runs, packs, runs)

    def test_optional_checks_schema_backward_compatibility(self):
        _, output = fixture()
        output.update(automated='unclear', summary_ko='미검증', alternative_label='insufficient_evidence', what_would_change_mind_ko='근거')
        output['evidence'] *= 2
        validate_output(output)
        output['evidence'][0]['checks']=[dict(type='time_order', tx_hashes=[A,B], field='', expected='')]
        validate_output(output)
        output['evidence'][0]['checks'][0]['type']='trust_me'
        with self.assertRaises(ValueError):
            validate_output(output)


if __name__ == '__main__':
    unittest.main()
