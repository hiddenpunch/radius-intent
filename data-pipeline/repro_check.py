"""재현 대조: 화면 데이터 세 개를 원본 결과에서 따로 다시 계산해 같은지 본다 (네트워크 없음).

- screen_review.json: 주소 선별 결과(review-v3·selected-v4 results.json) + 직접 근거 v3 결과 + 청산 판정기 결과로 단계·점수를 다시 계산
- direct_evidence.json: 검증기 결과(results.json)에서 상태별 개수·검증 거래를 다시 셈
- answer_set_eval.json: 블라인드 키·라벨·재판정·예측에서 정밀도·재현율·보류율을 다시 계산
- 주소 선별 보고서 검증기(validate_screen_review.validate) 결과도 함께 모은다

같은 계산 함수를 다시 쓰면 공통 오류를 못 잡으므로 screen_scoring·evaluate_answer_set·export_* 를 가져오지 않고
이 파일 안에서 따로 구현한다. 대조 결과는 정답 여부가 아니라 "화면 숫자가 원본에서 다시 나오는가"다.

사용: python3 data-pipeline/repro_check.py --data <radius-data> [--mockup mockup-data] [--out <radius-data>/repro/repro_check.json]
"""
import argparse
import csv
import hashlib
import json
import math
import os
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# 공식 ERC-4337 EntryPoint (eth-infinitism 배포 주소). screen_scoring 과 따로 적어 둔다.
ENTRYPOINTS = ('0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789', '0x0000000071727de22e5e9d8baf0edac6f37da032',
               '0x4337084d9e255ff0702461cf8895ce9e3b5ff108')
SEVEN = ('successful_execution', 'distinct_markets', 'same_asset_quantity', 'complete_cash_flow',
         'net_profit', 'price_gap_source', 'alternatives')
STATUS = ('arbitrage_validated', 'liquidation', 'lp_redemption', 'hold', 'not_arbitrage')
DETAILED = ('arbitrage_validated', 'liquidation', 'lp_redemption')
NOT_ARB = ('not_arbitrage', 'lp_redemption', 'liquidation')
REPORT = 'liquidation/deliverables-v10-direct-v3/review_report.json'  # 화면 원본 (검증기 v3 + 청산 판정기). 검증기 v2 는 liquidation/deliverables-v9-liquidation
LIQUIDATION = 'liquidation/random300/results.json'
LIQ_GATES = ('successful_execution', 'liquidation_event', 'repay_seize_recovered', 'complete_cash_flow',
             'net_profit', 'bonus_source', 'alternatives')
DIRECT = {'random300': 'direct_evidence/random300_v3/results.json', 'known_arb5': 'direct_evidence/known_arb5_v3/results.json',
          'controls': 'direct_evidence/controls_v3/results.json'}
# direct_evidence.json 의 previous (이전 검증기 v2) 개수
DIRECT_PREVIOUS = {'random300': 'direct_evidence/random300_v2/results.json', 'known_arb5': 'direct_evidence/known_arb5_v2/results.json',
                   'controls': 'direct_evidence/controls_v2/results.json'}
# 정답셋 평가(answer_set_eval.json)는 검증기 v2·v1 예측으로 만들었다. 그 무작위 300개 주소 결과도 같은 버전을 쓴다.
ANSWER_SET_R300 = {'v2': 'direct_evidence/random300_v2/results.json', 'v1': 'direct_evidence/random300/results.json'}
CATEGORIES = {'report': '주소 선별 보고서 검증', 'screen': '주소 검사 화면 단계', 'direct': '직접 근거 화면 숫자',
              'answer_set': '정답셋 평가 숫자'}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def masked(a):
    return a[:6] + '…' + a[-4:]


class Checks:
    def __init__(self, category):
        self.category, self.items = category, []

    def __call__(self, name, passed, detail=None):
        self.items.append(dict(category=self.category, check=name, passed=bool(passed), detail=detail))
        return bool(passed)


# ------------------------------------------------------------------ 주소 검사 화면 (screen_review.json)

def validated_txs(direct):
    """직접 근거 결과에서 주소(eoa)별로, 7개 근거가 모두 met 이고 근거가 붙은 아비트라지 검증 거래 해시."""
    out = {}
    for e in direct.get('episodes', []):
        if e.get('status') != 'arbitrage_validated':
            continue
        g = e.get('gates', {})
        if set(g) == set(SEVEN) and all(g[k].get('status') == 'met' and g[k].get('evidence') for k in SEVEN):
            out.setdefault((e.get('eoa') or '').lower(), set()).add(e['tx_hash'].lower())
    return out


def validated_liquidations(liquidation):
    """청산 판정기 결과에서 주소(eoa)별로, 청산 근거 7개가 모두 met 이고 근거가 붙은 청산 검증 거래 해시."""
    out = {}
    for e in (liquidation or {}).get('episodes', []):
        if e.get('status') != 'liquidation_validated':
            continue
        g = e.get('gates', {})
        if set(g) == set(LIQ_GATES) and all(g[k].get('status') == 'met' and g[k].get('evidence') for k in LIQ_GATES):
            out.setdefault((e.get('eoa') or '').lower(), set()).add(e['tx_hash'].lower())
    return out


def stage(row, n_validated, n_liquidation=0):
    """주소 결과 1개 + 독립 검증 거래 수 (+ 아비트라지와 겹치지 않는 청산 검증 거래 수)
    -> (단계, 점수, 항목별 점수). 이력이 비면 점수 없이 판정 보류. 청산 단계는 아비트라지 단계 다음 순서다."""
    if not row.get('records'):
        return 'pending_data', None, None
    f, rules = row.get('flags', {}), row.get('rules', {})
    short = row.get('inspection', {}).get('trade_check', {}).get('status') == 'insufficient_observation'
    act = 1.0 if f.get('days_at_least_100', 0) >= 2 or rules.get('allday', {}).get('hit') else 0.5 if f.get('high_frequency') else 0.0
    con = 1.0 if f.get('one_contract_repeat') and (f.get('top_peer') or '').lower() not in ENTRYPOINTS else 0.0
    alt = 1.0 if rules.get('roundtrip', {}).get('hit') and not short else 0.0
    total = act + con + alt
    if n_validated >= 2 and total >= 2 and not short:
        g = 'arbitrage_strong'
    elif n_validated:
        g = 'arbitrage_episode'
    elif n_liquidation >= 2 and total >= 2 and not short:
        g = 'liquidation_strong'
    elif n_liquidation:
        g = 'liquidation_episode'
    elif short:
        g = 'pending_data'
    elif total >= 2:
        g = 'automation_suspect'
    else:
        g = 'insufficient'
    return g, total, dict(activity=act, concentration=con, alternating_trades=alt)


def check_screen(screen, report_bytes, base_results, selected_results, direct, direct_bytes=None, liquidation=None):
    """screen_review.json 의 단계·점수를 주소 선별 results + 직접 근거 결과(+ 청산 판정기 결과)로 다시 계산해 대조한다."""
    c = Checks('screen')
    report = json.loads(report_bytes)
    c('source_sha256', screen['meta']['source_sha256'] == sha(report_bytes), 'screen_review.json 이 가리키는 보고서와 파일 해시')
    rows = {r['address']: r for r in base_results}
    rows.update({r['address']: r for r in selected_results})
    shown = {a['address']: a for a in screen['addresses']}
    c('address_set', set(shown) == set(rows) == {r['address'] for r in report['population']}, f'{len(shown)}개')
    val = validated_txs(direct)
    liq = validated_liquidations(liquidation)
    n_liq = lambda a: len(liq.get(a, set()) - val.get(a, set()))  # 아비트라지 검증 거래와 겹치면 세지 않는다
    digest = hashlib.sha256(json.dumps(direct, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    liq_digest = liquidation and hashlib.sha256(json.dumps(liquidation, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    groups, wrong, score_wrong, de_wrong, lq_wrong = Counter(), [], [], [], []
    for a, r in rows.items():
        g, total, comp = stage(r, len(val.get(a, ())), n_liq(a))
        groups[g] += 1
        s = shown.get(a)
        if s is None or s['group'] != g:
            wrong.append(a)
        if s is not None and total is not None and (s['score'] != total or s['components'] != comp):
            score_wrong.append(a)
        de = (s or {}).get('direct_evidence') or {}
        if de.get('sha256') != digest or de.get('validated') != len(val.get(a, ())):
            de_wrong.append(a)
        if liquidation is not None:
            lq = (s or {}).get('liquidation') or {}
            if (lq.get('sha256') != liq_digest or lq.get('validated') != len(liq.get(a, ()))
                    or (s or {}).get('independent_liquidation_episodes') != n_liq(a)):
                lq_wrong.append(a)
    c('stage_per_address', not wrong, f'다른 주소 {len(wrong)}개' + (': ' + ', '.join(map(masked, wrong[:5])) if wrong else ''))
    c('score_per_address', not score_wrong, f'다른 주소 {len(score_wrong)}개')
    c('direct_link_per_address', not de_wrong, f'직접 근거 문서 해시·검증 거래 수가 다른 주소 {len(de_wrong)}개')
    if liquidation is not None:
        c('liquidation_link_per_address', not lq_wrong, f'청산 결과 문서 해시·청산 검증 거래 수가 다른 주소 {len(lq_wrong)}개')
    c('stage_counts', screen['counts'] == {k: groups[k] for k in screen['counts']} and sum(screen['counts'].values()) == len(rows),
      json.dumps(dict(groups), ensure_ascii=False))
    c('arbitrage_stage_total', groups['arbitrage_strong'] + groups['arbitrage_episode'] ==
      screen['counts'].get('arbitrage_strong', 0) + screen['counts'].get('arbitrage_episode', 0),
      f"{groups['arbitrage_strong'] + groups['arbitrage_episode']}개")
    c('report_matches_recomputed', all(stage(r, len(val.get(r['address'], ())), n_liq(r['address']))[0] == r['group']
                                       for r in report['population']), '보고서 population 의 group')
    # 이력이 빈 주소는 직접 근거가 있어도 판정 보류
    empty = [a for a, r in rows.items() if not r.get('records')]
    c('empty_history_pending', all(shown[a]['group'] == 'pending_data' for a in empty if a in shown), f'이력 빈 주소 {len(empty)}개')
    c('weights_shown', screen['weights'] == dict(activity=1, concentration=1, alternating_trades=1) and screen['score_threshold'] == 2,
      '화면에 적힌 가중치·기준점이 계산에 쓴 값(1, 1, 1 / 2)과 같음')
    if direct_bytes is not None:
        c('direct_source_sha256', all(r.get('direct_evidence', {}).get('sha256') == digest for r in report['population']),
          '보고서 행의 직접 근거 문서 해시')
    return c.items, dict(counts=dict(groups), arbitrage=groups['arbitrage_strong'] + groups['arbitrage_episode'],
                         liquidation=groups['liquidation_strong'] + groups['liquidation_episode'])


# ------------------------------------------------------------------ 직접 근거 화면 (direct_evidence.json)

def check_direct(shown, docs, docs_bytes, previous_docs, v6_report, screen):
    """direct_evidence.json 의 개수·검증 거래를 결과 원본에서 다시 센다."""
    c = Checks('direct')
    r300 = docs['random300']
    c('source_sha256', shown['meta']['source_sha256'] == sha(docs_bytes['random300']))
    for name in ('known_arb5', 'controls'):
        c('other_source_sha256:' + name, shown['meta']['other_sources'][name]['sha256'] == sha(docs_bytes[name]))
    c('to_block', shown['meta']['to_block'] == r300['to_block'])
    tot = Counter(e['status'] for e in r300['episodes'])
    c('random300_counts', shown['random300']['counts'] == {s: tot.get(s, 0) for s in STATUS}
      and shown['random300']['transactions'] == len(r300['episodes']), json.dumps(dict(tot)))
    per = {}
    for e in r300['episodes']:
        per.setdefault(e['frame_address'], []).append(e)
    c('address_set', set(per) == set(shown['addresses']), f'{len(per)}개')
    bad_counts, bad_detail = [], []
    for a, eps in per.items():
        s = shown['addresses'].get(a, {})
        n = Counter(e['status'] for e in eps)
        if s.get('transactions') != len(eps) or s.get('counts') != {k: n.get(k, 0) for k in STATUS}:
            bad_counts.append(a)
        want = sorted(e['tx_hash'] for e in eps if e['status'] in DETAILED)
        if sorted(x['tx'] for x in s.get('episodes', [])) != want:
            bad_detail.append(a)
    c('per_address_counts', not bad_counts, f'다른 주소 {len(bad_counts)}개')
    c('per_address_detail_txs', not bad_detail, f'상세 거래가 다른 주소 {len(bad_detail)}개')
    validated = sum(e['status'] == 'arbitrage_validated' for e in r300['episodes'])
    c('validated_total', sum(len([x for x in s['episodes'] if x['status'] == 'arbitrage_validated'])
                             for s in shown['addresses'].values()) == validated, f'{validated}건')
    # 검증 거래 상세의 근거 7개 상태가 원본과 같음
    src = {e['tx_hash']: e for e in r300['episodes']}
    # 원본에 없는 거래가 화면에 있으면 멈추지 않고 실패로 남긴다
    c('detail_gate_status', all(x['tx'] in src and [g['status'] for g in x['gates']] == [src[x['tx']]['gates'][k]['status'] for k in SEVEN]
                                for s in shown['addresses'].values() for x in s['episodes']))
    for name in ('known_arb5', 'controls'):
        d, run = docs[name], shown['runs'][name]
        n = Counter(e['status'] for e in d['episodes'])
        c('run_counts:' + name, run['counts'] == {k: n.get(k, 0) for k in STATUS} and run['transactions'] == len(d['episodes']),
          json.dumps(dict(n)))
        by = Counter()
        for e in d['episodes']:
            by[(e['frame_address'], e['status'])] += 1
        frames = {e['frame_address'] for e in d['episodes']}
        target_counts = sorted(tuple(by[(f, k)] for k in STATUS) for f in frames)
        c('run_targets:' + name, sorted(tuple(t['counts'][k] for k in STATUS) for t in run['targets']) == target_counts
          and all('…' in t['label'] for t in run['targets']), '대상별 개수, 주소는 가림')
    for name, d in previous_docs.items():
        n = Counter(e['status'] for e in d['episodes'])
        c('previous_counts:' + name, shown['previous']['runs'][name]['counts'] == {k: n.get(k, 0) for k in STATUS})
    old = {r['address']: r['group'] for r in v6_report['population']}
    changed = sorted(a['address'] for a in screen['addresses'] if old[a['address']] != a['group'])
    c('stage_changes_v6', sorted(x['address'] for x in shown['stage_changes']) == changed, f'{len(changed)}개')
    return c.items, dict(transactions=len(r300['episodes']), validated=validated)


# ------------------------------------------------------------------ 정답셋 평가 (answer_set_eval.json)

def read_csv(path):
    with open(path, encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def wilson95(k, n):
    if not n:
        return None
    z, p = 1.959963984540054, k / n
    mid = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z / (1 + z * z / n) * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round(max(0.0, mid - half), 4), round(min(1.0, mid + half), 4)]


def label_rows(key, labels, adjudicated, predictions, random300):
    status = {e['tx_hash'].lower(): e['status'] for e in random300['episodes']}
    status.update({e['tx_hash'].lower(): e['status'] for e in predictions['episodes']})  # 정답셋 예측이 우선
    adj = {r['id']: r['true_label'] for r in adjudicated}
    lab = {r['id']: r['label'] for r in labels}
    return [dict(id=k['id'], source=k['source'], status=status[k['tx_hash'].lower()],
                 label=adj.get(k['id'], lab[k['id']]), adjudicated=k['id'] in adj) for k in key]


def counts(rows, drop_unclear):
    rows = [r for r in rows if not (drop_unclear and r['label'] == 'unclear')]
    v = [r for r in rows if r['status'] == 'arbitrage_validated']
    arb = [r for r in rows if r['label'] == 'arbitrage']
    neg = [r for r in rows if r['label'] in NOT_ARB]
    return dict(precision=(sum(r['label'] == 'arbitrage' for r in v), len(v)),
                recall=(sum(r['status'] == 'arbitrage_validated' for r in arb), len(arb)),
                hold=(sum(r['status'] == 'hold' for r in rows), len(rows)),
                false_positive=sum(r['status'] == 'arbitrage_validated' for r in neg),
                hard_false_negative=sum(r['status'] in NOT_ARB for r in arb))


def kn(block):
    return (block['k'], block['n'])


def check_answer_set(shown, inputs, file_hashes):
    """answer_set_eval.json 의 주요 숫자를 키·라벨·재판정·예측에서 다시 계산한다."""
    c = Checks('answer_set')
    for name, h in file_hashes.items():
        c('source_sha256:' + name, shown['generated_from'].get(name) == h)
    out = {}
    for version in ('v2', 'v1'):
        rows = label_rows(inputs['key'], inputs['labels'], inputs['adjudicated'], inputs['predictions_' + version],
                          inputs['random300_' + version])
        ans = [r for r in rows if r['source'] == 'answer_set']
        allc, notadj = counts(ans, True), counts([r for r in ans if not r['adjudicated']], True)
        block = shown['versions'][version]
        for part, mine in (('all_labelled', allc), ('not_adjudicated', notadj)):
            b = block[part]
            c(f'{version}:{part}:precision', kn(b['precision']) == mine['precision'], '%d/%d' % mine['precision'])
            c(f'{version}:{part}:recall', kn(b['recall']) == mine['recall'], '%d/%d' % mine['recall'])
            c(f'{version}:{part}:precision_ci', b['precision']['ci'] == wilson95(*mine['precision']))
            c(f'{version}:{part}:recall_ci', b['recall']['ci'] == wilson95(*mine['recall']))
            c(f'{version}:{part}:hold_rate', b['hold_rate'] == round(mine['hold'][0] / mine['hold'][1], 4))
            c(f'{version}:{part}:errors', (b['false_positive'], b['hard_false_negative']) ==
              (mine['false_positive'], mine['hard_false_negative']))
        out[version] = dict(precision=allc['precision'], recall=allc['recall'])
        if version == 'v2':  # 최상위 = 현재 버전
            top = counts(ans, False)
            r300 = counts([r for r in rows if r['source'] != 'answer_set'], False)
            c('top:n', shown['n'] == len(ans), str(len(ans)))
            c('top:precision_answer_set', kn(shown['precision_detail']['answer_set']) == top['precision'])
            c('top:precision_r300', kn(shown['precision_detail']['r300']) == r300['precision'])
            both = (top['precision'][0] + r300['precision'][0], top['precision'][1] + r300['precision'][1])
            c('top:precision_combined', kn(shown['precision_detail']['combined']) == both, '%d/%d' % both)
            c('top:recall', kn(shown['recall_detail']) == top['recall'], '%d/%d' % top['recall'])
            c('top:hold_rate', shown['hold_rate'] == round(top['hold'][0] / top['hold'][1], 4))
            decisive = [r for r in ans if r['status'] != 'hold' and r['label'] != 'unclear']
            ok = sum((r['label'] == 'arbitrage') == (r['status'] == 'arbitrage_validated') for r in decisive)
            c('top:decisive_accuracy', kn(shown['decisive_accuracy']) == (ok, len(decisive)), f'{ok}/{len(decisive)}')
            c('top:unclear', shown['unclear'] == {s: sum(r['label'] == 'unclear' for r in rows if r['source'] == s)
                                                    for s in shown['unclear']})
    if inputs.get('blind_v2_key') is not None:
        lab = {r['id']: r['label'] for r in inputs['blind_v2_labels']}
        new = [k for k in inputs['blind_v2_key'] if k['source'] == 'r300_new_validated' and lab[k['id']] != 'unclear']
        k = sum(lab[x['id']] == 'arbitrage' for x in new)
        c('blind_v2:precision_new_validated', kn(shown['blind_v2']['precision_new_validated']) == (k, len(new)), f'{k}/{len(new)}')
    c('labels_not_human', '사람 라벨 아님' in shown.get('labels_source', ''), '라벨 출처 문구에 "사람 라벨 아님"')
    return c.items, out


# ------------------------------------------------------------------ 모두 실행

def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def run(data, mockup):
    data, mockup = Path(data), Path(mockup)
    import validate_screen_review as vsr
    items, summary = [], {}
    report_bytes = (data / REPORT).read_bytes()
    report = json.loads(report_bytes)
    docs_bytes = {k: (data / p).read_bytes() for k, p in DIRECT.items()}
    docs = {k: json.loads(b) for k, b in docs_bytes.items()}
    liquidation = load(data / LIQUIDATION)
    # 1) 보고서 검증기 (원문 캐시·코드 해시·수치 재현 + 7.6 허점 검사)
    # 보고서의 자금 흐름 원문 경로는 radius-data 의 상위 폴더 기준 상대 경로라, 그 폴더에서 같은 경로로 다시 계산한다.
    here = os.getcwd()
    os.chdir(data.resolve().parent)
    try:
        v = vsr.validate(report, Path(data.resolve().name) / 'random300/selected-v4/raw', docs['random300'], liquidation)
    finally:
        os.chdir(here)
    items += [dict(category='report', check=x['check'], passed=x['passed'],
                   detail=masked(x['address']) if x.get('address') else None) for x in v['checks']]
    # 두 자료의 시점: 직접 근거는 주소 수집보다 같거나 앞서야 한다 (snapshot:direct_not_after_manifest)
    summary['time_points'] = dict(direct_to_block=docs['random300'].get('to_block'),
                                  manifest_to_block=int(report['collection']['to_block'], 16))
    # 2) 주소 검사 화면
    screen = load(mockup / 'screen_review.json')
    it, summary['screen'] = check_screen(screen, report_bytes, load(data / 'random300/review-v3/results.json')['results'],
                                         load(data / 'random300/selected-v4/results.json')['results'], docs['random300'],
                                         docs_bytes['random300'], liquidation)
    items += it
    # 3) 직접 근거 화면
    it, summary['direct'] = check_direct(load(mockup / 'direct_evidence.json'), docs, docs_bytes,
                                         {k: load(data / p) for k, p in DIRECT_PREVIOUS.items()},
                                         load(data / 'random300/deliverables-v6/review_report.json'), screen)
    items += it
    # 4) 정답셋 평가
    a = data / 'answer_set'
    paths = dict(key=a / 'blind/_key_DO_NOT_GIVE_LABELER.json', labels=a / 'blind/labeler/labels.csv',
                 adjudicated=a / 'adjudication/adjudicated.csv', predictions=a / 'predictions_v2.json',
                 random300=data / ANSWER_SET_R300['v2'], v1_predictions=a / 'predictions.json', v1_random300=data / ANSWER_SET_R300['v1'],
                 blind_v2_key=a / 'blind_v2/_key_DO_NOT_GIVE_LABELER.json', blind_v2_labels=a / 'blind_v2/labeler/labels.csv')
    inputs = dict(key=load(paths['key']), labels=read_csv(paths['labels']), adjudicated=read_csv(paths['adjudicated']),
                  predictions_v2=load(paths['predictions']), random300_v2=load(paths['random300']),
                  predictions_v1=load(paths['v1_predictions']), random300_v1=load(paths['v1_random300']),
                  blind_v2_key=load(paths['blind_v2_key']) if paths['blind_v2_key'].exists() else None,
                  blind_v2_labels=read_csv(paths['blind_v2_labels']) if paths['blind_v2_labels'].exists() else None)
    hashes = {k: sha(p.read_bytes()) for k, p in paths.items() if p.exists()}
    it, summary['answer_set'] = check_answer_set(load(mockup / 'answer_set_eval.json'), inputs, hashes)
    items += it
    by = {k: dict(name=v, checks=sum(i['category'] == k for i in items), passed=sum(i['category'] == k and i['passed'] for i in items))
          for k, v in CATEGORIES.items()}
    sources = {p: sha((data / p).read_bytes()) for p in [REPORT, LIQUIDATION, *DIRECT.values(), *DIRECT_PREVIOUS.values(), *ANSWER_SET_R300.values(),
                                                           'random300/deliverables-v6/review_report.json',
                                                           'random300/review-v3/results.json', 'random300/selected-v4/results.json']}
    sources.update({'mockup-data/' + n: sha((mockup / n).read_bytes())
                    for n in ('screen_review.json', 'direct_evidence.json', 'answer_set_eval.json')})
    return dict(generated_at=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds'),
                code_sha256={f: sha((ROOT / 'data-pipeline' / f).read_bytes()) for f in ('repro_check.py', 'validate_screen_review.py')},
                sources=sources, passed=all(i['passed'] for i in items), total=len(items),
                total_passed=sum(i['passed'] for i in items), by_category=by, summary=summary, checks=items,
                scope='화면 숫자가 원본 결과에서 다시 나오는지만 본다. 라벨이 맞는지, 체인 위 사실이 맞는지는 검사하지 않는다.')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', type=Path, default=ROOT.parent / 'radius-data', help='radius-data 경로')
    ap.add_argument('--mockup', type=Path, default=ROOT / 'mockup-data')
    ap.add_argument('--out', type=Path, help='기본: <data>/repro/repro_check.json')
    args = ap.parse_args()
    result = run(args.data, args.mockup)
    out = args.out or args.data / 'repro' / 'repro_check.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print('checks:', result['total'], 'passed:', result['total_passed'],
          {k: f"{v['passed']}/{v['checks']}" for k, v in result['by_category'].items()})
    if not result['passed']:
        for i in result['checks']:
            if not i['passed']:
                print(i)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
