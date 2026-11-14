"""재현 검증 허점(중간보고서 7.6)과 점수 보정 입력: 변조한 입력이면 실패해야 한다 (네트워크 없음)."""
import copy, hashlib, json, pathlib, tempfile, unittest

import screen_addresses as sa
import validate_screen_review as vsr
import repro_check as rc
import calibration_labels as cl
from calibrate_screen import evaluate, metrics, decide, stage_counts
from screen_flows import investigate
from screen_scoring import apply, DEFAULT, ENTRYPOINTS, GATES
from test_screen_addresses import A, BOB, POOL, t, ts

H = lambda n: '0x' + format(n, '064x')  # 거래 해시 형식


def raw_doc(to_block=0x10):
    out = [dict(t(H(i), ts(1, i % 24), 'external', A, POOL if i % 2 else BOB, 10**15, block=i + 1), uniqueId=f'{H(i)}:external')
           for i in range(8)]
    inc = [dict(t(H(100 + i), ts(1, i), 'external', POOL, A, 10**15, block=i + 1), uniqueId=f'{H(100 + i)}:external') for i in range(3)]
    return dict(address=A, nonce=8, code='0x', to_block=hex(to_block), out=out, **{'in': inc},
                truncated=dict(out=False, **{'in': False}), pages=dict(out=1, **{'in': 1}), fetched_at='2026-10-02T00:00:00Z')


class Fixture:
    """임시 폴더에 원문 1개·manifest·보고서를 만든다. 기본 상태는 validate 를 통과한다."""
    def __init__(self, tmp, direct=None):
        self.dir = pathlib.Path(tmp); (self.dir / 'raw').mkdir()
        self.raw = raw_doc(); self.path = self.dir / 'raw' / f'{A}.json'
        self.path.write_text(json.dumps(self.raw))
        self.manifest = dict(to_block='0x10', chain_id=8453)
        (self.dir / 'collection_manifest.json').write_text(json.dumps(self.manifest))
        cur = sa.screen(A, self.raw)
        cur.update(fund_flow=investigate(self.raw, self.path), gain_audit=[],
                   source_sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())
        if direct is not None:
            apply(cur, None, direct=direct)
        self.report = dict(code_sha256={f: hashlib.sha256((sa.ROOT / f).read_bytes()).hexdigest() for f in vsr.REQUIRED_CODE},
                           reference_sha256='0' * 64, collection=dict(self.manifest),
                           population=[copy.deepcopy(cur)], selected=[dict(previous={}, current=cur)])

    def run(self, report=None, direct=None):
        return vsr.validate(report or self.report, self.dir / 'raw', direct)


def failed(result):
    return {c['check'] for c in result['checks'] if not c['passed']}


class ValidatorHoles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.f = Fixture(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def direct_fixture(self, direct):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        return Fixture(tmp.name, direct=direct)

    def test_baseline_passes(self):
        r = self.f.run()
        self.assertTrue(r['passed'], failed(r))

    # (1) 빈 보고서·필수 해시 누락
    def test_empty_report_fails(self):
        r = self.f.run(dict(self.f.report, population=[], selected=[]))
        self.assertFalse(r['passed'])
        self.assertTrue({'nonempty:population', 'nonempty:selected'} <= failed(r))

    def test_missing_required_hash_fails(self):
        rep = copy.deepcopy(self.f.report)
        del rep['code_sha256']['data-pipeline/screen_scoring.py']
        del rep['selected'][0]['current']['source_sha256']
        rep['reference_sha256'] = None
        bad = failed(self.f.run(rep))
        self.assertIn('required_hash:code_sha256:data-pipeline/screen_scoring.py', bad)
        self.assertIn('required_hash:source_sha256', bad)
        self.assertIn('required_hash:reference_sha256', bad)
        rep = copy.deepcopy(self.f.report); rep['code_sha256'] = {}
        self.assertFalse(self.f.run(rep)['passed'])

    def test_missing_review_and_population_hash_fails(self):
        rep = copy.deepcopy(self.f.report)
        rep['selected'][0]['current']['episode_review_sha256'] = None
        self.assertIn('required_hash:episode_review_sha256', failed(self.f.run(rep)))
        rep = copy.deepcopy(self.f.report)
        rep['population'][0]['source_sha256'] = 'abc'  # 64자 16진수가 아님
        self.assertIn('required_hash:population_source_sha256', failed(self.f.run(rep)))

    # (2) 캐시와 manifest 범위 불일치
    def test_manifest_mismatch_fails(self):
        (self.f.dir / 'collection_manifest.json').write_text(json.dumps(dict(to_block='0xf', chain_id=8453)))
        bad = failed(self.f.run())
        self.assertIn('manifest:matches_report', bad)
        self.assertIn('cache_range:to_block_matches_manifest', bad)
        (self.f.dir / 'collection_manifest.json').unlink()
        self.assertIn('manifest:present', failed(self.f.run()))

    def test_cache_block_beyond_manifest_fails(self):
        raw = raw_doc(); raw['out'][0]['blockNum'] = hex(0x11)  # 범위 밖 블록이 원문에 섞임
        self.f.path.write_text(json.dumps(raw))
        rep = copy.deepcopy(self.f.report)
        rep['selected'][0]['current']['source_sha256'] = hashlib.sha256(self.f.path.read_bytes()).hexdigest()
        self.assertIn('cache_range:blocks_within_manifest', failed(self.f.run(rep)))

    # (3) 서로 다른 시점이 섞임
    def test_mixed_to_block_fails(self):
        rep = copy.deepcopy(self.f.report)
        other = copy.deepcopy(rep['population'][0]); other['address'] = '0x' + 'b' * 40; other['to_block'] = '0x11'
        rep['population'].append(other)
        self.assertIn('snapshot:population_to_block', failed(self.f.run(rep)))
        rep = copy.deepcopy(self.f.report); rep['selected'][0]['current']['to_block'] = '0xf'
        self.assertIn('snapshot:selected_to_block', failed(self.f.run(rep)))

    def test_population_to_block_missing_fails(self):
        rep = copy.deepcopy(self.f.report)
        del rep['population'][0]['to_block']  # 이력이 있는데 종료 블록이 없으면 어느 시점 자료인지 모른다
        self.assertIn('snapshot:population_to_block_recorded', failed(self.f.run(rep)))

    def test_direct_after_manifest_fails(self):
        # 직접 근거 문서가 주소 수집(manifest 0x10 = 16)보다 뒤 시점이면 실패. 자기 종료 블록 안에 있어도 마찬가지.
        late = dict(verifier='direct-evidence-v2', to_block=999,
                    episodes=[dict(eoa='0x' + 'e' * 40, tx_hash=H(1), block_number=900, status='hold', gates={})])
        bad = failed(self.direct_fixture(late).run(direct=late))
        self.assertIn('snapshot:direct_not_after_manifest', bad)
        self.assertNotIn('snapshot:direct_within_to_block', bad)
        # 종료 블록은 앞서지만 거래가 manifest 뒤에 있는 문서도 실패
        odd = dict(late, to_block=16, episodes=[dict(late['episodes'][0], block_number=17)])
        self.assertIn('snapshot:direct_not_after_manifest', failed(self.direct_fixture(odd).run(direct=odd)))
        # 직접 근거가 더 앞선 시점(실제 데이터: 53,182,362 < 53,200,187)은 허용
        early = dict(late, to_block=15, episodes=[dict(late['episodes'][0], block_number=15)])
        r = self.direct_fixture(early).run(direct=early)
        self.assertTrue(r['passed'], failed(r))

    def test_two_direct_documents_fail(self):
        d1 = dict(verifier='direct-evidence-v2', to_block=16, episodes=[])
        f = self.direct_fixture(d1)
        self.assertTrue(f.run(direct=d1)['passed'])
        rep = copy.deepcopy(f.report)
        other = copy.deepcopy(rep['population'][0]); other['address'] = '0x' + 'b' * 40
        other['direct_evidence']['sha256'] = 'f' * 64
        rep['population'].append(other)
        bad = failed(f.run(rep, d1))
        self.assertIn('snapshot:one_direct_document', bad)
        late = dict(d1, episodes=[dict(eoa='0x' + 'e' * 40, tx_hash=H(1), block_number=17, status='hold', gates={})])
        self.assertIn('snapshot:direct_within_to_block', failed(f.run(direct=late)))

    def test_direct_document_required(self):
        d1 = dict(verifier='direct-evidence-v2', to_block=16, episodes=[])
        f = self.direct_fixture(d1)
        bad = failed(f.run())
        self.assertIn('direct:document_supplied', bad)
        self.assertIn('direct:digest_matches', failed(f.run(direct=dict(d1, to_block=15))))

    def test_liquidation_document_required(self):
        # 청산 판정기를 켠 보고서는 그 결과 문서 없이, 또는 다른 문서로는 통과하지 않는다 (통합 뒤 v9 보고서)
        liq = dict(version='liquidation-v1', episodes=[])
        rep = copy.deepcopy(self.f.report)
        for r in (rep['population'][0], rep['selected'][0]['current']):
            apply(r, None, liquidation=liq)
        rep['selected'][0]['current'] = rep['population'][0]
        run = lambda doc: failed(vsr.validate(rep, self.f.dir / 'raw', None, doc))
        self.assertEqual(run(liq), set())
        self.assertIn('liquidation:document_supplied', run(None))
        self.assertIn('reproduce:scoring', run(None))  # 청산 입력 없이 점수를 다시 내면 행과 다르다
        self.assertIn('liquidation:digest_matches', run(dict(liq, rules={})))

    # (5) 이력이 빈 양성은 보류
    def test_empty_history_positive_fails(self):
        rep = copy.deepcopy(self.f.report)
        rep['population'].append(dict(address='0x' + 'c' * 40, records=0, group='automation_suspect', reasons=[]))
        self.assertIn('empty_history_pending', failed(self.f.run(rep)))
        rep['population'][-1]['group'] = 'pending_data'
        self.assertNotIn('empty_history_pending', failed(self.f.run(rep)))

    # 대표 사례·표시 단계 변조 (PDF·CSV 산출물 쪽)
    def test_selected_display_tamper_fails(self):
        rep = copy.deepcopy(self.f.report)
        rep['selected'][0]['current']['group'] = 'arbitrage_strong'
        rep['selected'][0]['current']['assessment'] = '아비트라지 봇 확정'
        bad = failed(self.f.run(rep))
        self.assertIn('selected:matches_population', bad)
        rep['population'][0] = copy.deepcopy(rep['selected'][0]['current'])  # 둘 다 바꿔도 scoring 과 다르면 실패
        self.assertIn('scoring:display_fields', failed(self.f.run(rep)))

    def test_duplicate_population_row_fails(self):
        rep = copy.deepcopy(self.f.report)
        rep['population'].append(copy.deepcopy(rep['population'][0]))
        self.assertIn('population:unique_addresses', failed(self.f.run(rep)))

    # (6) 근거 해시 형식
    def test_bad_review_hash_fails(self):
        rep = copy.deepcopy(self.f.report)
        rep['selected'][0]['current']['episode_review'] = dict(address=A, episodes=[dict(tx_hashes=['0x1234'])])
        bad = failed(self.f.run(rep))
        self.assertIn('hash_format', bad)
        self.assertIn('reproduce:scoring', bad)  # 형식이 틀린 검토 입력은 멈추지 않고 실패로 남는다
        rep = copy.deepcopy(self.f.report)
        rep['population'][0]['direct_evidence'] = dict(verifier='direct-evidence-v2', sha256='0' * 64, validated_tx_hashes=['0xzz'])
        self.assertIn('hash_format:population_validated', failed(self.f.run(rep)))


# ------------------------------------------------------------------ (4) 최종 표시 판정 대조 · 화면 숫자 재계산

def row(address, records=50, days=0, allday=False, high=False, repeat=False, top=None, roundtrip=False, short=False):
    return dict(address=address, records=records, flags=dict(days_at_least_100=days, high_frequency=high, one_contract_repeat=repeat,
                                                            top_peer=top),
                rules=dict(allday=dict(hit=allday), roundtrip=dict(hit=roundtrip)),
                inspection=dict(trade_check=dict(status='insufficient_observation' if short else 'met')))


def episode(eoa, h, status='arbitrage_validated', block=10, frame=None):
    return dict(eoa=eoa, frame_address=frame or eoa, tx_hash=h, block_number=block, status=status,
                gates={g: dict(status='met' if status == 'arbitrage_validated' else 'pending', evidence=[{'log_indices': [1]}]) for g in GATES})


class ScreenStage(unittest.TestCase):
    def setUp(self):
        a, b, c, d, e = ('0x' + x * 40 for x in 'abcde')
        self.rows = [row(a, days=2, repeat=True, top='0x' + '9' * 40),       # 2점, 검증 2건 -> 정황 강함
                     row(b, days=2, repeat=True, top=sorted(ENTRYPOINTS)[0]),  # EntryPoint 는 집중 0 -> 1점
                     row(c, high=True, roundtrip=True, short=True),           # 매도 관측 부족 -> 보류
                     dict(address=d, records=0),                                # 빈 이력 + 검증 1건 -> 보류
                     row(e, allday=True, repeat=True, top='0x' + '8' * 40)]   # 2점 -> 자동화 의심
        self.direct = dict(verifier='direct-evidence-v2', to_block=20,
                           episodes=[episode(a, H(1)), episode(a, H(2)), episode(d, H(3)), episode(b, H(4), 'hold')])
        self.expected = {a: 'arbitrage_strong', b: 'insufficient', c: 'pending_data', d: 'pending_data', e: 'automation_suspect'}
        val = rc.validated_txs(self.direct)
        digest = hashlib.sha256(json.dumps(self.direct, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.report = dict(population=[dict(r, group=self.expected[r['address']], direct_evidence=dict(sha256=digest)) for r in self.rows])
        self.report_bytes = json.dumps(self.report).encode()
        addresses = []
        for r in self.rows:
            g, total, comp = rc.stage(r, len(val.get(r['address'], ())))
            addresses.append(dict(address=r['address'], group=g, score=total, components=comp,
                                  direct_evidence=dict(sha256=digest, validated=len(val.get(r['address'], ())))))
        from collections import Counter
        self.screen = dict(meta=dict(source_sha256=hashlib.sha256(self.report_bytes).hexdigest()),
                           counts=dict(Counter(x['group'] for x in addresses)), addresses=addresses,
                           weights=dict(activity=1, concentration=1, alternating_trades=1), score_threshold=2)

    def check(self, screen=None, rows=None):
        items, _ = rc.check_screen(screen or self.screen, self.report_bytes, rows or self.rows, [], self.direct, b'')
        return {i['check'] for i in items if not i['passed']}

    def test_independent_stage_values(self):
        val = rc.validated_txs(self.direct)
        self.assertEqual({r['address']: rc.stage(r, len(val.get(r['address'], ())))[0] for r in self.rows}, self.expected)
        self.assertEqual(self.check(), set())

    def test_empty_history_stage_is_pending(self):
        d = '0x' + 'd' * 40
        self.assertEqual(rc.stage(dict(address=d, records=0), 5), ('pending_data', None, None))
        screen = copy.deepcopy(self.screen)
        next(x for x in screen['addresses'] if x['address'] == d)['group'] = 'arbitrage_episode'
        self.assertIn('empty_history_pending', self.check(screen))

    def test_screen_stage_tamper_fails(self):
        screen = copy.deepcopy(self.screen); screen['addresses'][1]['group'] = 'automation_suspect'
        self.assertIn('stage_per_address', self.check(screen))
        screen = copy.deepcopy(self.screen); screen['addresses'][0]['score'] = 3.0
        self.assertIn('score_per_address', self.check(screen))
        screen = copy.deepcopy(self.screen); screen['addresses'][0]['direct_evidence']['validated'] = 1
        self.assertIn('direct_link_per_address', self.check(screen))

    def test_screen_count_tamper_fails(self):
        screen = copy.deepcopy(self.screen); screen['counts']['automation_suspect'] += 1
        self.assertIn('stage_counts', self.check(screen))
        screen = copy.deepcopy(self.screen); screen['meta']['source_sha256'] = '0' * 64
        self.assertIn('source_sha256', self.check(screen))
        screen = copy.deepcopy(self.screen); screen['score_threshold'] = 1.5
        self.assertIn('weights_shown', self.check(screen))

    def test_liquidation_stage_after_arbitrage(self):
        a, e = self.rows[0], self.rows[4]  # 둘 다 2점
        self.assertEqual(rc.stage(e, 0, 2)[0], 'liquidation_strong')
        self.assertEqual(rc.stage(e, 0, 1)[0], 'liquidation_episode')
        self.assertEqual(rc.stage(a, 1, 2)[0], 'arbitrage_episode')  # 아비트라지 단계가 먼저
        self.assertEqual(rc.stage(self.rows[2], 0, 3)[0], 'liquidation_episode')  # 매도 관측 부족이면 강함으로 올리지 않는다
        gates = {g: dict(status='met', evidence=[1]) for g in rc.LIQ_GATES}
        liq = dict(episodes=[dict(eoa=e['address'], tx_hash=H(7), status='liquidation_validated', gates=gates),
                             dict(eoa=e['address'], tx_hash=H(8), status='liquidation_validated',
                                  gates=dict(gates, net_profit=dict(status='met', evidence=[]))),
                             dict(eoa=a['address'], tx_hash=H(9), status='hold', gates=gates)])
        self.assertEqual(rc.validated_liquidations(liq), {e['address']: {H(7)}})

    def test_liquidation_link_tamper_fails(self):
        liq = dict(version='liquidation-v1', episodes=[])
        digest = hashlib.sha256(json.dumps(liq, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        screen = copy.deepcopy(self.screen)
        for x in screen['addresses']:
            x.update(liquidation=dict(version='liquidation-v1', sha256=digest, validated=0), independent_liquidation_episodes=0)
        run = lambda sc: {i['check'] for i in rc.check_screen(sc, self.report_bytes, self.rows, [], self.direct, b'', liq)[0]
                          if not i['passed']}
        self.assertEqual(run(screen), set())
        screen['addresses'][0]['liquidation']['validated'] = 1
        self.assertIn('liquidation_link_per_address', run(screen))

    def test_gate_without_evidence_is_not_validated(self):
        ep = episode(self.rows[4]['address'], H(9)); ep['gates']['net_profit']['evidence'] = []
        self.assertNotIn(self.rows[4]['address'], rc.validated_txs(dict(episodes=[ep])))


class DirectNumbers(unittest.TestCase):
    def setUp(self):
        a, b = '0x' + 'a' * 40, '0x' + 'b' * 40
        eps = [episode(a, H(1)), episode(a, H(2), 'hold'), episode(b, H(3), 'not_arbitrage')]
        self.docs = dict(random300=dict(to_block=20, episodes=eps),
                         known_arb5=dict(episodes=[episode('0x' + 'c' * 40, H(4), 'liquidation')]),
                         controls=dict(episodes=[episode('0x' + 'd' * 40, H(5), 'hold')]))
        self.bytes = {k: json.dumps(v).encode() for k, v in self.docs.items()}
        z = {s: 0 for s in rc.STATUS}
        gates = [dict(status='met') for _ in GATES]
        self.shown = dict(
            meta=dict(source_sha256=rc.sha(self.bytes['random300']), to_block=20,
                      other_sources={k: dict(sha256=rc.sha(self.bytes[k])) for k in ('known_arb5', 'controls')}),
            random300=dict(transactions=3, counts=dict(z, arbitrage_validated=1, hold=1, not_arbitrage=1)),
            addresses={a: dict(transactions=2, counts=dict(z, arbitrage_validated=1, hold=1),
                               episodes=[dict(tx=H(1), status='arbitrage_validated', gates=gates)]),
                       b: dict(transactions=1, counts=dict(z, not_arbitrage=1), episodes=[])},
            runs=dict(known_arb5=dict(transactions=1, counts=dict(z, liquidation=1), targets=[dict(label='eoa:0xcccc…cccc', counts=dict(z, liquidation=1))]),
                      controls=dict(transactions=1, counts=dict(z, hold=1), targets=[dict(label='eoa:0xdddd…dddd', counts=dict(z, hold=1))])),
            previous=dict(runs={k: dict(counts=dict(z)) for k in ('random300',)}), stage_changes=[])
        self.v1 = dict(random300=dict(episodes=[]))
        self.v6 = dict(population=[dict(address=a, group='insufficient'), dict(address=b, group='insufficient')])
        self.screen = dict(addresses=[dict(address=a, group='insufficient'), dict(address=b, group='insufficient')])

    def bad(self, shown):
        items, _ = rc.check_direct(shown, self.docs, self.bytes, self.v1, self.v6, self.screen)
        return {i['check'] for i in items if not i['passed']}

    def test_untampered_passes(self):
        self.assertEqual(self.bad(self.shown), set())

    def test_direct_count_tamper_fails(self):
        s = copy.deepcopy(self.shown); s['random300']['counts']['arbitrage_validated'] = 2
        self.assertIn('random300_counts', self.bad(s))
        s = copy.deepcopy(self.shown); s['addresses']['0x' + 'a' * 40]['counts']['hold'] = 0
        self.assertIn('per_address_counts', self.bad(s))
        s = copy.deepcopy(self.shown); s['addresses']['0x' + 'a' * 40]['episodes'] = []
        self.assertIn('per_address_detail_txs', self.bad(s))
        s = copy.deepcopy(self.shown); s['runs']['known_arb5']['targets'][0]['label'] = 'eoa:' + '0x' + 'c' * 40
        self.assertIn('run_targets:known_arb5', self.bad(s))  # 가리지 않은 주소도 실패
        s = copy.deepcopy(self.shown); s['stage_changes'] = [dict(address='0x' + 'a' * 40)]
        self.assertIn('stage_changes_v6', self.bad(s))

    def test_unknown_detail_tx_fails_not_crashes(self):
        s = copy.deepcopy(self.shown); s['addresses']['0x' + 'a' * 40]['episodes'][0]['tx'] = H(99)
        self.assertIn('detail_gate_status', self.bad(s))


class AnswerSetNumbers(unittest.TestCase):
    def setUp(self):
        key = [dict(id=f'B{i}', tx_hash=H(i), source='answer_set') for i in range(1, 5)]
        pred = dict(episodes=[dict(tx_hash=H(1), status='arbitrage_validated'), dict(tx_hash=H(2), status='hold'),
                              dict(tx_hash=H(3), status='not_arbitrage'), dict(tx_hash=H(4), status='hold')])
        self.inputs = dict(key=key, labels=[dict(id='B1', label='arbitrage'), dict(id='B2', label='not_arbitrage'),
                                            dict(id='B3', label='not_arbitrage'), dict(id='B4', label='unclear')],
                           adjudicated=[dict(id='B2', true_label='arbitrage')], predictions_v2=pred, random300_v2=dict(episodes=[]),
                           predictions_v1=pred, random300_v1=dict(episodes=[]))
        r = lambda k, n: dict(k=k, n=n, ci=rc.wilson95(k, n))
        block = dict(all_labelled=dict(precision=r(1, 1), recall=r(1, 2), hold_rate=0.3333, false_positive=0, hard_false_negative=0),
                     not_adjudicated=dict(precision=r(1, 1), recall=r(1, 1), hold_rate=0.0, false_positive=0, hard_false_negative=0))
        self.shown = dict(generated_from=dict(key='0' * 64), versions=dict(v2=copy.deepcopy(block), v1=copy.deepcopy(block)), n=4,
                          precision_detail=dict(answer_set=r(1, 1), r300=dict(k=0, n=0), combined=r(1, 1)),
                          recall_detail=r(1, 2), hold_rate=0.5, decisive_accuracy=r(2, 2), unclear=dict(answer_set=1),
                          labels_source='독립 판정 + 재판정. 사람 라벨 아님')

    def bad(self, shown):
        items, _ = rc.check_answer_set(shown, self.inputs, dict(key='0' * 64))
        return {i['check'] for i in items if not i['passed']}

    def test_untampered_passes(self):
        self.assertEqual(self.bad(self.shown), set())

    def test_wilson_known_values(self):
        self.assertEqual(rc.wilson95(1, 1), [0.2065, 1.0])
        self.assertEqual(rc.wilson95(46, 46), [0.9229, 1.0])
        self.assertEqual(rc.wilson95(46, 71), [0.5318, 0.7488])

    def test_answer_set_precision_tamper_fails(self):
        s = copy.deepcopy(self.shown); s['versions']['v2']['all_labelled']['recall']['k'] = 2
        self.assertIn('v2:all_labelled:recall', self.bad(s))
        s = copy.deepcopy(self.shown); s['precision_detail']['answer_set']['n'] = 2
        self.assertIn('top:precision_answer_set', self.bad(s))
        s = copy.deepcopy(self.shown); s['generated_from']['key'] = '1' * 64
        self.assertIn('source_sha256:key', self.bad(s))
        s = copy.deepcopy(self.shown); s['labels_source'] = '사람 라벨'
        self.assertIn('labels_not_human', self.bad(s))

    def test_answer_set_ci_tamper_fails(self):
        s = copy.deepcopy(self.shown); s['versions']['v1']['not_adjudicated']['precision']['ci'] = [0.5, 1.0]
        self.assertIn('v1:not_adjudicated:precision_ci', self.bad(s))


# ------------------------------------------------------------------ 점수 보정 입력

def labelled(address, label, split, group=None, hashes=None, records=50, **kw):
    r = row(address, records=records, **kw)
    lab = dict(address=address, automation_label=label, split=split, reviewer='test', rationale='synthetic',
               evidence_tx_hashes=hashes or [H(1)], group=group)
    return r, lab


class CalibrationInputs(unittest.TestCase):
    def test_bad_label_hash_rejected(self):
        rows = [labelled('0x' + str(i) * 40, i % 2 == 0, 'train' if i < 2 else 'validation', hashes=['0x12'] if i == 0 else None) for i in range(4)]
        with self.assertRaisesRegex(ValueError, '64 hex'):
            evaluate([r for r, _ in rows], [l for _, l in rows])

    def test_operator_group_in_both_splits_rejected(self):
        rows = [labelled('0x' + str(i) * 40, i % 2 == 0, 'train' if i < 2 else 'validation', group='same') for i in range(4)]
        with self.assertRaisesRegex(ValueError, 'both splits'):
            evaluate([r for r, _ in rows], [l for _, l in rows])

    def test_empty_history_positive_is_abstain_not_negative(self):
        empty = dict(address='0x' + 'e' * 40, records=0, flags={}, rules={}, inspection={})
        m = metrics([(empty, True), (empty, False)], DEFAULT)
        self.assertEqual((m['abstain'], m['positive_abstain'], m['tn'], m['fn']), (2, 1, 0, 0))
        self.assertEqual(m['recall'], 0)

    def test_decide_keeps_current_with_few_labels(self):
        better = dict(f1=1.0, fp=0); worse = dict(f1=0.2, fp=0)
        other = dict(weights=dict(activity=1.5, concentration=1, alternating_trades=1), threshold=1.5)
        d = decide(worse, better, dict(positive=10, negative=1), other)
        self.assertFalse(d['apply']); self.assertEqual(d['config'], DEFAULT)
        d = decide(worse, better, dict(positive=6, negative=6), other)
        self.assertTrue(d['apply']); self.assertEqual(d['config'], other)
        self.assertFalse(decide(worse, dict(f1=1.0, fp=1), dict(positive=6, negative=6), other)['apply'])
        # 이유에는 실제로 모자란 쪽만 적는다
        reason = decide(worse, better, dict(positive=10, negative=1), other)['reason']
        self.assertIn('음성 1개', reason); self.assertNotIn('양성', reason)

    def test_stage_counts_applies_config_and_keeps_empty_pending(self):
        a, e, x = '0x' + 'a' * 40, '0x' + 'e' * 40, '0x' + 'f' * 40
        pop = [dict(row(a, days=2, repeat=True, top='0x' + '9' * 40), scoring={}),  # 활동 1 + 집중 1 = 2점
               dict(address=e, records=0, group='pending_data'), dict(address=x, group='error')]
        self.assertEqual(stage_counts(pop, DEFAULT), {a: 'automation_suspect', e: 'pending_data'})
        high = dict(DEFAULT, threshold=2.5)
        self.assertEqual(stage_counts(pop, high), {a: 'insufficient', e: 'pending_data'})

    def test_bundler_needs_many_senders_and_entrypoint_events(self):
        ep = sorted(ENTRYPOINTS)[0]; me = '0x' + 'a' * 40
        def rc_(i, sender, to=ep, frm=me):
            return dict(transactionHash=H(i), to=to, **{'from': frm},
                        logs=[dict(address=to, topics=[cl.USER_OP_EVENT, H(i), '0x' + '0' * 24 + sender[2:], H(0)])])
        many = [rc_(i, '0x' + format(i, '040x')) for i in range(12)]
        self.assertTrue(cl.bundler_evidence(me, many)['is_bundler'])
        self.assertFalse(cl.bundler_evidence(me, [rc_(i, me) for i in range(12)])['is_bundler'])  # 자기 계정만
        self.assertFalse(cl.bundler_evidence(me, [rc_(i, '0x' + format(i, '040x'), to='0x' + '7' * 40) for i in range(12)])['is_bundler'])
        self.assertFalse(cl.bundler_evidence(me, many[:5])['is_bundler'])  # 표본이 너무 적음

    def test_manager_judgments_only_non_pending(self):
        md = ('| 구분 | 주소 | 담당자 판정 |\n| --- | --- | --- |\n'
              f"| 판정 나옴 | [`{'0x' + 'a' * 40}`](x) | 검토 대기 |\n| 판정 없음 | [`{'0x' + 'b' * 40}`](x) | 사람 |\n")
        self.assertEqual(cl.manager_judgments(md), [('0x' + 'b' * 40, '사람')])
        self.assertIs(cl.manager_label('사람'), False)
        self.assertIs(cl.manager_label('봇'), True)
        self.assertIsNone(cl.manager_label('모름'))

    def test_split_keeps_groups_together_and_both_classes(self):
        rows = [dict(automation_label=True, group='g1'), dict(automation_label=True, group='g1'), dict(automation_label=True, group='g2'),
                dict(automation_label=True, group='g3'), dict(automation_label=False, group='n1'), dict(automation_label=False, group='n2')]
        cl.split_groups(rows)
        self.assertEqual(rows[0]['split'], rows[1]['split'])
        for label in (True, False):
            self.assertEqual({r['split'] for r in rows if r['automation_label'] is label}, {'train', 'validation'})


if __name__ == '__main__':
    unittest.main()
