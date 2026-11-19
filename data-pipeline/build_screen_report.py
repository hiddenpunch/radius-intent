"""Build a Korean review PDF from cached screen results, never from invented labels.

Python dependency: reportlab>=4.2,<5 (Python 3.9 supported).
Private input/output paths belong under radius-data/ or data-pipeline/output/.
"""
import argparse
import csv
from collections import Counter
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import re
from xml.sax.saxutils import escape

import screen_addresses as sa
from screen_checks import VERSION as CHECK_VERSION


def load(path):
    return json.loads(path.read_text())


def reference_cases(path):
    """Only explicit, parseable values from the supplied report; preserve source hash."""
    text = path.read_text()
    cases = []
    for part in re.split(r'\n(?=\d+\. 0x)', text)[1:]:
        address = re.search(r'^\d+\. (0x[0-9a-f]{40})', part)[1]
        compact = re.sub(r'\s+', '', part)
        outgoing = int(re.search(r'nonce(\d+)·송신(\d+)건', compact)[2])
        peak = int(re.search(r'하루최대(\d+)건', compact)[1])
        gain = int(re.search(r'한거래안같은토큰순증가\((?:안걸림|걸림)\):(\d+)건', compact)[1])
        cases.append(dict(address=address, outgoing=outgoing, peak_daily_outgoing=peak,
                          same_token_gain_txs=gain,
                          claimed_stage=compact.split('단계:', 1)[1].split('(활동강도', 1)[0],
                          source_hashes=list(dict.fromkeys(re.findall(r'0x[0-9a-f]{64}', part)))))
    if len(cases) != 10 or len({c['address'] for c in cases}) != 10:
        raise ValueError('Expected ten distinct numbered addresses in reference')
    return cases


def assemble(all_path, selected_dir, reference, episode_reviews=None, direct=None, liquidation=None):
    from screen_scoring import apply
    from screen_flows import investigate
    reviews = episode_reviews or {}
    prior = reference_cases(reference)
    bundle = load(all_path)
    all_results = {r['address']: r for r in bundle['results']}
    selected = []
    gain_path = selected_dir/'gain_audit.json'
    gain_audit = load(gain_path) if gain_path.exists() else []
    for old in prior:
        raw_path = selected_dir / 'raw' / (old['address'] + '.json')
        raw = load(raw_path)
        new = sa.screen(old['address'], raw)
        if not new['records']:
            raise ValueError('No complete evidence for selected address: ' + old['address'])
        new['fund_flow'] = investigate(raw, raw_path)
        new['source_sha256'] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        audits = [a for a in gain_audit if a['address'] == old['address']]
        new['gain_audit'] = audits
        if audits and all(a['assessment'].get('identity_matches') and a['assessment'].get('receipt_success') for a in audits):
            new['inspection']['arbitrage_gates'][0]['status'] = 'met'
        if any(a['assessment'].get('alternative_explanation') for a in audits):
            new['evidence_note'] = 'NFT형 전송 동반 · 수익원 검증 대기'
            new['inspection']['arbitrage_gates'][-1]['status'] = 'alternative_observed'
        new['analysis_level'] = ('전체 매도후보 잔고 원문 보충' if
            new['eth_back_coverage']['unobserved'] == 0 else '매도후보 일부 보충')
        apply(new, reviews.get(old['address']), direct=direct, liquidation=liquidation)
        selected.append(dict(previous=old, current=new))
        all_results[old['address']] = new
    if direct is not None or liquidation is not None:  # explicit verifier output only; without it nothing is re-scored
        for address, r in all_results.items():
            if 'scoring' in r and address not in {c['current']['address'] for c in selected}:
                apply(r, None, direct=direct, liquidation=liquidation)
    return dict(criteria_version=sa.VERSION,
                generated_at=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds'),
                reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest(),
                code_sha256={str(p.relative_to(sa.ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in [Path(sa.__file__), Path(__file__), sa.ROOT/'data-pipeline/screen_checks.py',
                                       sa.ROOT/'data-pipeline/screen_scoring.py',sa.ROOT/'data-pipeline/screen_flows.py',sa.ROOT/'data-pipeline/audit_screen_gains.py',sa.ROOT/'llm-baseline/build_packs.py',
                                       sa.ROOT/'llm-baseline/run_rules.js', sa.ROOT/'mockup-data/rules.js']},
                reference_comparison='New collection: differences include time/window changes, not just code fixes.',
                collection=load(selected_dir/'collection_manifest.json'),
                checks_version=CHECK_VERSION,
                population=list(all_results.values()), selected=selected,
                scope='300 address transfer screening; selected ten additionally have balance sources for all available candidates, with ambiguities explicit. No arbitrage ground truth.')


def build_pdf(report, output, font_path):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak
    from reportlab.graphics.shapes import Drawing, Rect, String, Line

    pdfmetrics.registerFont(TTFont('Korean', str(font_path)))
    ink, muted, blue = colors.HexColor('#17283D'), colors.HexColor('#52667C'), colors.HexColor('#2463A7')
    pale = colors.HexColor('#EDF3F9')
    styles = {
        'title': ParagraphStyle('title', fontName='Korean', fontSize=25, leading=35, textColor=ink, spaceAfter=16),
        'h1': ParagraphStyle('h1', fontName='Korean', fontSize=18, leading=25, textColor=ink, spaceAfter=10),
        'h2': ParagraphStyle('h2', fontName='Korean', fontSize=12, leading=18, textColor=blue, spaceBefore=10, spaceAfter=6),
        'body': ParagraphStyle('body', fontName='Korean', fontSize=9, leading=14, textColor=ink, wordWrap='CJK', spaceAfter=6),
        'small': ParagraphStyle('small', fontName='Korean', fontSize=7.8, leading=11.5, textColor=muted, wordWrap='CJK', spaceAfter=4),
        'hash': ParagraphStyle('hash', fontName='Courier', fontSize=7, leading=10, textColor=blue, splitLongWords=True, spaceAfter=3),
        'cell': ParagraphStyle('cell', fontName='Korean', fontSize=8, leading=12, textColor=ink, wordWrap='CJK'),
    }
    story = []

    def p(text, style='body'):
        return Paragraph(escape(str(text)).replace('\n', '<br/>'), styles[style])

    def add(text, style='body'):
        story.append(p(text, style))

    def table(rows, widths, header=True):
        t = Table([[p(v, 'cell') for v in row] for row in rows], colWidths=widths, repeatRows=1 if header else 0,
                  hAlign='LEFT')
        commands = [('VALIGN', (0,0), (-1,-1), 'TOP'), ('LEFTPADDING',(0,0),(-1,-1),8),
                    ('RIGHTPADDING',(0,0),(-1,-1),8), ('TOPPADDING',(0,0),(-1,-1),6),
                    ('BOTTOMPADDING',(0,0),(-1,-1),6),
                    ('LINEBELOW',(0,0),(-1,-1),0.35,colors.HexColor('#D8E2EC'))]
        if header:
            commands += [('BACKGROUND',(0,0),(-1,0),pale)]
        t.setStyle(TableStyle(commands)); story.append(t)

    def tx(h):
        if not re.fullmatch(r'0x[0-9a-fA-F]{64}', h):
            raise ValueError('Invalid evidence hash')
        story.append(Paragraph(f'<link href="https://basescan.org/tx/{h}">{h}</link>', styles['hash']))

    def chart(hours):
        draw = Drawing(490, 104)
        maximum = max(hours) or 1
        for i, n in enumerate(hours):
            x = 12+i*20
            height = 62*n/maximum
            draw.add(Rect(x, 22, 13, height, fillColor=blue, strokeColor=None))
            draw.add(String(x+6.5, 8, str(i), fontName='Helvetica',fontSize=6,textAnchor='middle',fillColor=muted))
            draw.add(String(x+6.5, 26+height, str(n),fontName='Helvetica',fontSize=6,textAnchor='middle',fillColor=ink))
        draw.add(Line(8,22,488,22,strokeColor=muted,strokeWidth=0.4))
        story.append(draw)

    people = report['population']; valid = [r for r in people if r['group'] != 'error']
    observed = [r for r in valid if r.get('records')]
    gains = sum(bool(r.get('flags',{}).get('same_token_gain_txs')) for r in valid)
    selected = report['selected']
    add('BASE ADDRESS REVIEW / 2026', 'small')
    add('무작위 활동 EOA 300개 중\n선정한 10건 재검토', 'title')
    add('코드 리뷰 반영 · 신규 수집 · 검증 상태를 분리한 재검토본', 'h2')
    add('이 보고서는 아비트라지 봇을 검증한 결과가 아닙니다. 전송 이력으로 관측한 패턴과 자동화 보조 신호를 정리하고, 아비트라지 여부는 거래별 검증 대기로 남깁니다.')
    table([['구분','이번 실행 결과'], ['입력 주소', f'{len(people)}개'],
           ['처리 성공 / 오류',f'{len(valid)}개 / {len(people)-len(valid)}개'],
           ['완전한 공통 구간 있음',f'{len(observed)}개'],
           ['토큰 순증가 신호',f'{gains}개 주소 — 전체 자산 수익과 다름'],
           ['아비트라지 검증 상태','이번 절차로 검증 완료한 사례 없음'],
           ['대표 사례','기존 문서와 같은 10개 주소를 유지'],
           ['수집 상한 블록',str(int(report['collection']['to_block'],16))],
           ['작성 시각 (KST)',report['generated_at']]], [145,350])
    add('대표 10건 요약', 'h2')
    table([['번호 / 주소','송신','재검토 상태']] + [[f"{i}. {r['current']['address'][:6]}…{r['current']['address'][-4:]}",
           str(r['current']['outgoing']),r['current']['assessment']] for i,r in enumerate(selected,1)], [130,50,315])
    add('주소·거래 해시가 포함된 담당자 검토용 문서입니다. 기존 보고서와 수집 시점이 달라 숫자의 변화 전부를 버그 수정 효과로 해석할 수 없습니다.', 'small')
    story.append(PageBreak())

    add('판정 기준과 이번 수정', 'h1')
    table([['항목','수정·해석 기준'],
           ['페이지 경계','송신 또는 수신이 잘린 경우, 경계 시각과 같은 거래도 제외. 일부 Transfer만으로 순증가를 계산하지 않음.'],
           ['토큰 소수점','decimals=0도 정상 값으로 처리. 메타데이터 누락과 숫자 0을 구분.'],
           ['토큰 순증가','양수 송신·수신이 모두 있는 같은 컨트랙트의 raw 수량 차이. 0원 전송은 왕복 근거에서 제외. 전체 자산 수익 판정은 하지 않음.'],
           ['고빈도','UTC 날짜별 최대 송신 100건 이상. 기간 평균은 참고 환산치. 100건 이상인 날짜 수도 표시.'],
           ['상대 집중','송신 20건 이상, 최다 상대 80% 이상. 토큰 수신자일 수도 있어 컨트랙트 호출이라고 단정하지 않음.'],
           ['24시간 분포','송신 50건 이상, 송신 기간 7일 이상, 시간대 엔트로피/ln(24) ≥ 0.9. 여러 날 합산 분포이지 매일 무중단 활동의 증명은 아님.'],
           ['교대 패턴','추정 매매 30건 이상, 적은 방향 ≥35%, 전환율 ≥50%. 같은 자산이나 별도 시장인지 미검증.'],
           ['자동화 보조 점수','활동: 하루만 100건 이상 0.5점, 2일 이상 반복 또는 24시간 분포 충족 1점(중복 없음). 집중·교대 각 1점. 공식 EntryPoint 주소 일치 상대는 집중 0점. 2점 이상 자동화 의심. 관측 부족은 보류.'],
           ['기타 행동','소액 반복·수신 후 송신·유사 주소 접촉은 관측 태그. 공격 의도나 거래소 운영을 입증하지 않음.']], [95,400])
    add('수집 범위와 한계', 'h2')
    add('전체 300개는 전송 이력 선별입니다. 선정한 10개는 수집 범위 내 모든 ETH 매도 후보의 잔고·영수증 원문을 보충했습니다. 같은 블록의 다른 관측 거래 등은 판단 불가로 남깁니다. 두 분석 수준은 CSV에 구분되어 있으며 동일 조건의 성능 비교 자료가 아닙니다.')
    add('관측 부족 / 기준 미충족 / 조건 충족을 분리합니다. 누락·판단 불가 매도 후보가 있으면 교대 패턴 판정은 보류합니다. 전환율이 50%의 ±1%p 안이면 경계 사례로 우선 검토합니다. 임계값은 탐색값이며 검증된 정확도를 의미하지 않습니다.', 'small')
    add('아비트라지 확인에 필요한 추가 근거', 'h2')
    add('서로 다른 시장의 대응 매수·매도 → 동일 자산·수량 연결 → ETH/WETH 및 다른 자산의 전체 흐름 → 가스비 차감 → 가격차 수익과 청산·샌드위치·보상 등 다른 원인의 구분. 이 조건을 검토한 에피소드만 주소 수준 결과에 집계해야 합니다.')
    add('“안 걸림”과 “근거 부족”은 사람이거나 비아비트라지라는 정답이 아닙니다. 기존 대표 10건은 선별된 사례이므로 전체 모집단의 정확도·재현율 계산에 쓰지 않습니다.', 'small')
    story.append(PageBreak())

    for number, case in enumerate(selected,1):
        old, r = case['previous'], case['current']; f, rules = r['flags'], r['rules']
        add(f'{number:02d}  주소별 재검토', 'h1')
        add(r['address'], 'hash')
        add(r['assessment'], 'h2')
        if r.get('evidence_note'): add(r['evidence_note'], 'small')
        add('아비트라지: 미검증 / 정답 라벨: 없음 / 자동화 보조 신호: '+str(r['automation_score'])+'/3')
        add(f"송신 {r['outgoing']}건 · nonce {r['nonce']} · 전체 관측 행 {r['records']}건\n공통 구간 {r['window'][0]} ~ {r['window'][1]} UTC · 제외 {r['cut_rows']}행")
        add('수치와 조건별 결과', 'h2')
        hit=lambda x: '조건 충족' if x else '조건 미충족'
        rt=rules['roundtrip']; relay=rules['relay']; fixed=rules['fixed']
        dust=fixed['hit'] and fixed.get('wei') is not None and int(fixed['wei'])<10**13
        rows=[['항목','수치 / 근거','조건'],
              ['고빈도',f"하루 최대 {f['peak_daily_outgoing']}건 ({f['peak_day']})\n100건 이상 {f['days_at_least_100']}일",hit(f.get('high_frequency'))],
              ['상대 집중',f"최다 상대 비중 {f['top_peer_share']:.0%}",hit(f.get('one_contract_repeat'))],
              ['24시간 분포',f"균등도 {rules['allday']['even']:.4f} · 송신 기간 {rules['allday']['spanD']:.1f}일",hit(rules['allday']['hit'])],
              ['매매 교대',f"매수 {rt['buys']} / 매도 {rt['sells']}\n적은 쪽 {rt['balance']:.2%} (기준 35%)\n전환 {rt['switchRate']:.2%} (기준 50%)",
               '관측 부족' if r['inspection']['trade_check']['status']=='insufficient_observation' else hit(rt['hit'])],
              ['수신 후 송신',f"시간상 연결 {relay['n']}쌍 · 송신 상대 {relay['peers']}곳",hit(relay['hit'])],
              ['소액 동일 금액',f"최빈 금액 {fixed.get('wei') or 0} wei\n{fixed['n']}/{fixed['of']}건",hit(dust)],
              ['유사 주소 접촉',f"{rules['lookalike']['n']}건",hit(rules['lookalike']['hit'])],
              ['같은 토큰 순증가',f"{f.get('same_token_gain_txs',0)}건 · 전체 손익 미검증",'관측' if f.get('same_token_gain_txs') else '미관측']]
        table(rows,[85,320,90])
        add('시간대별 송신 수 · KST', 'h2'); chart(r['outgoing_by_hour_kst'])
        add('기존 문서와 비교', 'h2')
        add(f"송신 {old['outgoing']} → {r['outgoing']}건 / 하루 최대 {old['peak_daily_outgoing']} → {f['peak_daily_outgoing']}건 / 토큰 순증가 {old['same_token_gain_txs']} → {f.get('same_token_gain_txs',0)}건", 'small')
        add('새 수집과 기준 수정이 함께 반영된 비교입니다. 원래 캐시가 없어 변화 원인을 버그 수정만으로 분리할 수 없습니다.', 'small')
        story.append(PageBreak())

        add(f'{number:02d}  근거 거래와 검증 과제', 'h1')
        add(r['address'], 'hash')
        add('데이터 품질', 'h2')
        cov=r['eth_back_coverage']
        add(f"수집 잘림: 송신 {r['truncated']['out']} / 수신 {r['truncated']['in']}\nETH 매도 후보 {cov['candidates']}건: 잔고 추정 {cov['estimated']}건 / 판단 불가 {cov['ambiguous']}건 / 미관측 {cov['unobserved']}건\n계산 원문 보존 {cov['source_recorded']}건 / 원문 없는 추정 {cov['source_missing']}건")
        add('잔고 추정은 거래별 실행 추적과 다릅니다. 또한 수신 후 송신 쌍은 같은 송신 거래가 여러 수신에 반복 연결될 수 있어 독립 에피소드 수가 아닙니다.', 'small')
        add('최다 상대 주소', 'h2'); add(f['top_peer'],'hash')
        evidence=f.get('same_token_gain_evidence',[])
        if evidence:
            add(f'토큰 순증가 근거 · {len(evidence)}건 중 1건 예시 (전체는 JSON·감사 부록)', 'h2')
            for e in evidence[:1]:
                tx(e['tx_hash'])
                for token,amount in e['token_deltas_raw'].items():
                    add(f'{token}: +{amount} raw', 'small')
                add(f"같은 거래의 송신 ETH: {e['native_sent_wei']} wei · 수익 검증 안 됨", 'small')
        else:
            add('토큰 순증가 신호 없음', 'h2')
            add('현재 수집·지원 범위에서 탐지되지 않았다는 뜻입니다. 컨트랙트에 정산되거나 다른 자산으로 이익을 받는 경우는 놓칠 수 있습니다.', 'small')
        add('매매·수신 후 송신·유사 주소 근거 예시', 'h2')
        for side,title in [('buys','매수 추정'),('sells','매도 추정')]:
            for row in rt['examples'][side][:1]:
                add(title,'small'); tx(row['h'])
        for pair in rules['relay']['example_pairs'][:1]:
            elapsed=(sa.bp.ts(pair[1]['t'])-sa.bp.ts(pair[0]['t'])).total_seconds()/3600
            add(f'수신 → 송신 연결 쌍 (간격 {elapsed:.2f}시간, 자산 연결 미검증)','small')
            tx(pair[0]['h']); tx(pair[1]['h'])
        for key,title in [('fixed','금액 반복'),('lookalike','유사 주소 접촉')]:
            for row in rules[key].get('members',[])[:1]:
                add(title,'small'); tx(row['h'])
        story.append(PageBreak())
        add(f'{number:02d}  검사 결과와 담당자 판정표', 'h1')
        add(r['address'],'hash')
        check=r['inspection']['trade_check']
        add('점수와 직접 근거', 'h2')
        add(f"활동 {r['scoring']['components']['activity']} + 집중 {r['scoring']['components']['concentration']} + 교대 {r['scoring']['components']['alternating_trades']} = {r['scoring']['score']} / 기준 {r['scoring']['threshold']}")
        add('활동 신호들은 한 묶음에서 최대 1점입니다. 독립적인 검토 근거가 있는 아비트라지 에피소드 2개 이상과 보조 점수 기준을 함께 충족해야 봇 정황 강함으로 표시합니다. 가중치는 아직 미보정 초기값입니다.', 'small')
        add('교대 패턴 검사', 'h2')
        add('관측 수치의 미충족 조건: '+(', '.join(check['failed_conditions']) or '없음'))
        add('판정 상태: '+{'insufficient_observation':'관측 부족 — 미관측·판단 불가 후보 때문에 최종 판정 보류',
                             'not_met':'현재 관측분에서 기준 미충족','met':'관측분에서 조건 충족 (실제 매매·자동화는 미확정)'}[check['status']])
        if check['near_switch_boundary']: add('전환율이 50% 기준의 ±1%p 안에 있어 경계 사례로 우선 검토합니다.')
        add('아비트라지 에피소드 검사 — 필수 근거', 'h2')
        table([['검사','상태','필요한 근거']] + [[g['id'], {'met':'확인','alternative_observed':'대안 정황 있음'}.get(g['status'],'검증 대기'),g['required_evidence']]
              for g in r['inspection']['arbitrage_gates']], [125,65,305])
        add('모든 항목이 확인된 에피소드에만 아비트라지 판단을 기록합니다. 영수증 성공만으로 수익원·운영 의도까지 확인되는 것은 아닙니다.', 'small')
        add('담당자 확인 항목', 'h2')
        if evidence:
            todo='위 순증가 거래의 풀별 Swap과 NFT를 포함한 전체 자산 흐름을 대조하고, 취득 원가·ETH/WETH 지출·가스비 등을 반영한 가격차 수익인지 확인해 주세요.'
        elif rt['buys'] or rt['sells']:
            todo='매도 추정을 영수증·실행 추적과 대조하고, 같은 자산의 대응 매매인지와 자동화 실행 여부를 확인해 주세요.'
        elif dust:
            todo='소액 반복의 목적을 확인해 주세요. 위장한 주소나 피해 대상 근거 없이는 주소 위장 공격으로 확정하지 않습니다.'
        else:
            todo='반복 상대의 실제 기능, 자동화 여부와 관측 범위 밖 거래를 확인해 주세요. 신호가 없더라도 일반 사용자 정답으로 확정하지 않습니다.'
        add(todo)
        add('검토자: __________  검토일: __________\n아비트라지: 확인 / 배제 / 확인 불가    자동화: 확인 / 배제 / 확인 불가\n근거 거래·판정 이유: __________________________________________________', 'small')
        add('원본 캐시 SHA-256', 'small')
        add(r['source_sha256'],'hash')
        if number != len(selected): story.append(PageBreak())

    story.append(PageBreak())
    add('자금 흐름 조사 · 관측 범위와 근거', 'h1')
    add('Arkham의 거래 흐름 추적 방식을 참고해 주소별 상대방과 원문 위치를 연결했습니다. 외부 엔티티 라벨이나 Arkham API를 사용한 결과는 아닙니다.')
    add('자금흐름_거래근거.csv 및 자금흐름_조사.json에서 거래 해시, 시각, 송수신 주소, 자산 컨트랙트, 원시 수량, 원문 JSON 위치와 SHA256을 확인할 수 있습니다.')
    add('전체 캐시의 1-hop 관측 전송입니다. 선별 계산의 공통 시간창과 범위가 다릅니다. 0 ETH 호출도 포함하며, 이벤트 수는 거래 수가 아닙니다. 자산 간 합산·동일 소유자·수익·거래 인과관계는 추정하지 않습니다.')
    for case in selected:
        r=case['current']; flow=r['fund_flow']
        add(r['address'], 'hash')
        add('관측 전송 이벤트 '+str(len(flow['edges']))+'건 / 검토 입력 상태: '+r['episode_review_status'], 'small')
        for peer in flow['top_counterparties'][:2]:
            add(str(peer['address'])+' · '+str(peer['transfer_events'])+' 이벤트', 'small')
    add('검토자의 체크와 서술은 원문·해시와 함께 보존하지만, 경제적 근거를 독립 검증하는 기능이 없어 자동 단계 승격에는 사용하지 않습니다. 가중치도 아직 실측 보정 전입니다.', 'small')
    gain_rows=[a for c in selected for a in c['current'].get('gain_audit',[])]
    if gain_rows:
        story.append(PageBreak()); add('부록 · 토큰 순증가 거래별 원문 검사', 'h1')
        add('영수증·거래 원문을 보존하고 실행 추적의 확보 여부를 구분했습니다. 추적 미확보이면 ETH 합계는 미확인입니다. NFT 처분에 따른 수령액은 취득 원가를 확인하기 전 순수익으로 보지 않습니다.')
        add('ERC-721 이벤트 형식 기준: https://eips.ethereum.org/EIPS/eip-721 (컨트랙트의 표준 준수 전체를 인증하는 검사는 아님)', 'small')
        for i,a in enumerate(gain_rows):
            if i and i%4==0: story.append(PageBreak()); add('부록 · 거래별 원문 검사 (계속)', 'h1')
            tx(a['tx_hash']); x=a['assessment']
            show=lambda v: '미확인' if v is None else str(v)
            add(f"영수증 성공: {x.get('receipt_success','미확인')} / 실행 추적 확보·대조: {x.get('trace_identity_matches',False)}\nV2/V3 형식 Swap 발생 주소: {x.get('recognized_pool_count','미확인')}곳\n네이티브 변화: {show(x.get('native_delta_wei'))} wei / 가스비: {show(x.get('transaction_fee_wei'))} wei\nETH/WETH 가스 차감 부분 합계: {show(x.get('eth_weth_after_gas_wei'))} wei", 'small')
            for nft in x.get('nft_transfer_observations',[]):
                add(f"ERC-721 형식 전송 {nft['direction']} / tokenId {nft['token_id']}\n계약 {nft['contract']}", 'small')
            if x.get('alternative_explanation'): add(x['alternative_explanation'],'small')
            add('지원하지 않는 프로토콜과 다른 자산 흐름은 이 집계만으로 배제할 수 없습니다. 아비트라지 판단은 검증 대기입니다.', 'small')

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(colors.HexColor('#D8E2EC')); canvas.line(48,39,547,39)
        canvas.setFont('Korean',7); canvas.setFillColor(muted)
        canvas.drawString(48,27,'Radius · 주소 선별 재검토 | '+sa.VERSION)
        canvas.drawRightString(547,27,str(doc.page))
        canvas.restoreState()

    doc=SimpleDocTemplate(str(output),pagesize=A4,rightMargin=50,leftMargin=50,topMargin=42,bottomMargin=52,
                          title='무작위 활동 EOA 300개 중 선정한 10건 재검토',author='Radius Intent')
    doc.build(story,onFirstPage=footer,onLaterPages=footer)


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--all-results',type=Path,required=True)
    ap.add_argument('--selected-dir',type=Path,required=True)
    ap.add_argument('--reference',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--font',type=Path,default=Path('/System/Library/Fonts/Supplemental/AppleGothic.ttf'))
    ap.add_argument('--episode-reviews',type=Path,help='주소별 검토자·에피소드·검사별 근거 JSON')
    ap.add_argument('--direct-evidence',type=Path,help='direct_evidence.py results.json (주면 아비트라지 단계 활성화)')
    ap.add_argument('--liquidation',type=Path,help='liquidation.py results.json (주면 청산 봇 단계 활성화)')
    args=ap.parse_args()
    report=assemble(args.all_results,args.selected_dir,args.reference,load(args.episode_reviews) if args.episode_reviews else None,
                    load(args.direct_evidence) if args.direct_evidence else None,
                    load(args.liquidation) if args.liquidation else None)
    args.out.mkdir(parents=True,exist_ok=True)
    flows=[case['current']['fund_flow'] for case in report['selected']]
    (args.out/'자금흐름_조사.json').write_text(json.dumps(flows,ensure_ascii=False,indent=2))
    edges=[dict(subject_address=f['address'],**e) for f in flows for e in f['edges']]
    if edges:
        with (args.out/'자금흐름_거래근거.csv').open('w',encoding='utf-8-sig',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(edges[0]));writer.writeheader();writer.writerows(edges)
    output=args.out/'선정한10건_재검토_검사표.pdf'
    (args.out/'review_report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
    with (args.out/'300주소_재검토요약.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream)
        writer.writerow(['주소','처리상태','판정','송신수','하루최대','토큰순증가거래수','아비트라지검증','기준버전','분석수준','매도미관측','매도판단불가'])
        for r in report['population']:
            f=r.get('flags',{})
            writer.writerow([r['address'],r['group'],r.get('assessment',r.get('note',r.get('error',''))),
                             r.get('outgoing',''),f.get('peak_daily_outgoing',''),f.get('same_token_gain_txs',0),
                             '미검증',r.get('criteria_version',report['criteria_version']),
                             r.get('analysis_level','전송 이력 선별'),r.get('eth_back_coverage',{}).get('unobserved','미집계'),
                             r.get('eth_back_coverage',{}).get('ambiguous','미집계')])
    checklist=[dict(address=c['current']['address'], criteria_version=CHECK_VERSION,
                    checks=c['current']['inspection']['arbitrage_gates'], submitted_review=c['current']['episode_review'],
                    review_status=c['current']['episode_review_status'], reviewer=None,
                    evidence_tx_hashes=[], episode_type='unknown', rationale=None) for c in report['selected']]
    (args.out/'담당자_검사표.json').write_text(json.dumps(checklist,ensure_ascii=False,indent=2))
    build_pdf(report,output,args.font)
    print(output)


if __name__=='__main__':
    main()
