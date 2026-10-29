"""Offline v2 application to cached pilot evidence; no network or review DB writes."""
import argparse
from collections import Counter
from fractions import Fraction as F
import hashlib
import json
from pathlib import Path
import sqlite3

from criteria_v2 import VERSION, decompose, evaluate
from verify_pokt_link import derive as derive_asset_link
from replay_pokt_candidates import replay as replay_candidates

ROOT = Path(__file__).resolve().parent


def read_json(path):
    return json.loads(path.read_text())


def serial(value):
    if isinstance(value, F):
        # Exact rational strings, including very small residuals. Never binary floats.
        return str(value)
    raise TypeError(type(value).__name__)


def quantities(legs):
    buy = sum((x['quantity'] for x in legs if x['side'] == 'buy'), F(0))
    sell = sum((x['quantity'] for x in legs if x['side'] == 'sell'), F(0))
    matched = min(buy, sell)
    return dict(bought_quantity=buy, sold_quantity=sell, matched_quantity=matched,
                residual_position_quantity=buy-sell, unmatched_buy_quantity=buy-matched,
                unmatched_sell_quantity=sell-matched,
                net_position_change_ratio=(buy-sell)/max(buy,sell) if max(buy,sell) else None,
                trade_interval_seconds=max(x['time'] for x in legs)-min(x['time'] for x in legs),
                order='same_tx' if len({x['tx_hash'] for x in legs}) == 1 else
                min(legs, key=lambda x:x['time'])['side']+'_first')


def collect(cache):
    """Export a small portable input with exact DB rows and source-file digests."""
    reports = read_json(cache/'case_analysis.json')
    atomic = [x for x in reports if x['kind'] == 'atomic_candidate']
    cross = next(x for x in reports if x['kind'] == 'cross_chain_seed')
    controls = sorted((x for x in reports if x.get('topology', {}).get('pattern') ==
                       'split_swap_same_direction'), key=lambda x:x['case_id'])[:2]
    # Keep only fields used by this adapter; raw evidence stays in the cache.
    used = {'case_id','kind','transactions','same_sender','native_transfers',
            'bought_token_units','execution_price_gap_bps','pools','flow','price',
            'event_screen','sandwich_screen'}
    chosen = [{k:v for k,v in x.items() if k in used} for x in atomic + [cross] + controls]
    pairs = {(t['chain_id'],t['tx_hash']) for t in cross['transactions']}
    pairs.update((8453,x['case_id'].split(':')[-1]) for x in atomic+controls)
    dbpath = cache/'evidence.sqlite'
    db = sqlite3.connect(dbpath.resolve().as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    transactions, transfers, swaps = [], [], []
    try:
        for chain, tx in sorted(pairs):
            row = db.execute('SELECT t.*, b.timestamp FROM transactions t JOIN blocks b '
                             'ON b.chain_id=t.chain_id AND b.number=t.block_number '
                             'WHERE t.chain_id=? AND t.hash=?', (chain, tx)).fetchone()
            if row is None:
                raise ValueError(f'Missing transaction {chain}:{tx}')
            transactions.append(dict(row))
            for table, dest in [('token_transfers', transfers), ('swaps', swaps)]:
                dest.extend(dict(r) for r in db.execute(f'SELECT * FROM {table} '
                            'WHERE chain_id=? AND tx_hash=? ORDER BY log_index', (chain, tx)))
    finally:
        db.close()
    prices = cache/'price_snapshots.json'
    return dict(schema_version=1, reports=chosen, transactions=transactions,
                transfers=transfers, swaps=swaps, prices=read_json(prices),
                provenance=[dict(file=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                            for p in [cache/'case_analysis.json', prices, dbpath]],
                scope='Selected cached evidence export, not raw RPC recollection or ground truth')


def gas(tx):
    if tx['gas_used'] is None or tx['gas_price_raw'] is None:
        return None
    if tx['chain_id'] == 8453 and tx['l1_fee_raw'] is None:
        return None
    return F(int(tx['gas_used'])*int(tx['gas_price_raw'])+int(tx['l1_fee_raw'] or 0),10**18)


def apply(data, *, asset_link=None, competing_buy=None):
    asset_link = read_json(ROOT/'pokt_link_evidence.json') if asset_link is None else asset_link
    competing_buy = read_json(ROOT/'pokt_competing_buy.json') if competing_buy is None else competing_buy
    asset_finding = derive_asset_link(asset_link)
    txs = {(x['chain_id'],x['hash']): x for x in data['transactions']}
    results = []
    for report in data['reports']:
        kind = report['kind']
        evidence = dict(same_subject=True, same_asset=True,
                        opposite_sides_distinct_markets=True,
                        alternative_explanations_reviewed=None, cash_flows_reconciled=None)
        notes, observations, legs = [], {}, []
        cost = None
        if kind == 'cross_chain_seed':
            pair = report['transactions']
            buy = next(x for x in pair if x['chain_id']==1)
            sell = next(x for x in pair if x['chain_id']==8453)
            transfers = {(x['chain_id'],x['log_index']):x for x in data['transfers']
                         if (x['chain_id'],x['tx_hash']) in {(t['chain_id'],t['tx_hash']) for t in pair}}
            # This is an explicit adapter for the reviewed seed, not a generic linker.
            for market, quantity_log, value_log in [('eth:wpokt-weth:univ2',1087,1086),
                                                     ('eth:wpokt-usdt:univ4',1096,1090)]:
                legs.append(dict(chain_id=1,tx_hash=buy['tx_hash'],market=market,side='buy',
                    quantity=F(transfers[1,quantity_log]['amount_raw'])/10**6,
                    value=F(transfers[1,value_log]['amount_raw'])/10**18,time=buy['timestamp'],
                    source_log_indices=[quantity_log,value_log]))
            legs.append(dict(chain_id=8453,tx_hash=sell['tx_hash'],market='base:weth-pokt:univ3',
                side='sell',quantity=F(transfers[8453,385]['amount_raw'])/10**6,
                value=F(transfers[8453,384]['amount_raw'])/10**18,time=sell['timestamp'],
                source_log_indices=[385,384]))
            if sum(x['quantity'] for x in legs if x['side']=='buy') != F(report['bought_token_units']):
                raise ValueError('POKT buy quantities do not reconcile')
            snapshot = next(x for x in data['prices'] if x['case_id']==report['case_id'])
            lookup = {(p['market'],p['time']):p for p in snapshot['points']}
            metrics = decompose(legs,lambda m,t,s:F(lookup[m,t]['ask_eth' if s=='buy' else 'bid_eth']))
            fees = [gas(txs[t['chain_id'],t['tx_hash']]) for t in pair]
            cost = sum(fees,F(0)) if all(x is not None for x in fees) else None
            evidence['same_subject'] = report['same_sender']
            evidence['same_asset'] = asset_finding['same_asset']
            evidence['cash_flows_reconciled'] = True if all(
                x['internal_calls_complete'] for x in report['native_transfers'].values()) else None
            observations = dict(execution_price_gap_bps=report['execution_price_gap_bps'],
                                reference_price_gaps=snapshot['cross_chain_gaps'],
                                gas_cost_eth=cost)
            selection = replay_candidates(legs, competing_buy)
            expected_txs = {(l['chain_id'], l['tx_hash'].lower()) for l in legs}
            candidate = next((c for c in selection['candidates']
                              if {tuple(t) for t in c['transactions']} == expected_txs), None)
            # Losing to a selected rival is evidence against this pair; a tie,
            # tradeoff or absent candidate still leaves linkage unverified.
            evidence['candidate_link'] = (
                True if candidate and candidate['selected'] else
                False if candidate and candidate['selection_reason'] == 'alternative_selected' else None)
            observations['candidate_selection'] = selection
            observations['same_asset_verification'] = asset_finding
            notes = [('WPOKT–Ethereum POKT–Base POKT 변환 관계 확인: Lockbox 1:1 및 VAA·소각/발행 대조'
                      if evidence['same_asset'] else '동일 자산 검증 대기: Lockbox·브리지 근거 검사 미완료'),
                     'Lockbox 소스는 Sourcify 부분 일치 검증이며 당시 런타임 코드·설정을 대조함; 독립 재컴파일 및 VAA 서명 재검증은 하지 않음',
                     'xPOKT·어댑터는 업그레이드 가능한 프록시: 구현 주소·코드는 기록한 블록 종료 시점 관측이며 현재 구현이나 구간 전체 무변경을 보증하지 않음',
                     '9/28 브리지·9/29 입금은 자산 관계의 근거이며 9/26 매도의 직접 자금 유입 근거가 아님',
                     '후보 비교는 제보된 매수 2건·매도 1건 범위이며 7일 전체 탐색 재현은 아님',
                     'Base 매도 직전 잔고 78,056.003271 POKT, 매수~매도 사이 유입 0건: 기존 재고로 매도(잔고 관측)',
                     '두 거래를 하나의 전략으로 연결한 것은 추정',
                     'V4 매수 ETH 원가는 WETH→USDT 경유 경로 전체에 배분',
                     *snapshot['limitations']]
            unit, asset_unit = 'ETH', ('POKT' if evidence['same_asset'] else 'POKT (동일 자산 가정)')
        else:
            txhash = report['case_id'].split(':')[-1]
            tx = txs[8453,txhash]
            swaps = [x for x in data['swaps'] if x['chain_id']==8453 and x['tx_hash']==txhash]
            if not swaps:
                raise ValueError('Missing cached swap legs')
            # Quantities stay in raw units, so no guessed token decimals enter ratios.
            asset = swaps[0]['token_in']
            if kind == 'atomic_candidate':
                settlement_tokens = {token for deltas in report['flow']['non_pool_token_deltas'].values()
                                     for token, amount in deltas.items() if int(amount) != 0}
                tokens = {s[k] for s in swaps for k in ('token_in','token_out')}
                if len(tokens - settlement_tokens) != 1 or len(settlement_tokens) != 1:
                    raise ValueError('Ambiguous atomic asset/settlement token')
                asset = next(iter(tokens - settlement_tokens))
            for s in swaps:
                side = 'sell' if s['token_in']==asset else 'buy'
                if asset not in (s['token_in'],s['token_out']):
                    raise ValueError('Unsupported asset route')
                legs.append(dict(chain_id=8453,tx_hash=txhash,market=s['pool'],side=side,
                    quantity=F(s['amount_in_raw'] if side=='sell' else s['amount_out_raw']),
                    quote_amount_raw=s['amount_out_raw'] if side=='sell' else s['amount_in_raw'],
                    quote_token=s['token_out'] if side=='sell' else s['token_in'],
                    time=tx['timestamp'],source_log_indices=[s['log_index']]))
            metrics = quantities(legs)
            evidence['opposite_sides_distinct_markets'] = (
                {x['side'] for x in legs} == {'buy','sell'} and len({x['market'] for x in legs})>1)
            observations = dict(gas_cost_eth=gas(tx), decoded_swaps=swaps,
                                additional_event_topics=report['event_screen']['additional_event_topics'])
            asset_unit, unit = asset+' raw units', None
            if kind=='atomic_candidate':
                metrics['time_pnl'] = F(0)
                unit = legs[0]['quote_token']+' raw units'
                metrics['gross_pnl'] = sum((F(x['quote_amount_raw']) *
                    (1 if x['side']=='sell' else -1) * metrics['matched_quantity'] /
                    metrics['sold_quantity' if x['side']=='sell' else 'bought_quantity']
                    for x in legs), F(0))
                observations.update(settlement_token_deltas_raw=report['flow']['non_pool_token_deltas'],
                    pre_trade_marginal_gap_bps=report['price']['pre_trade_marginal_gap_bps'],
                    mentor_confirmation=dict(status='atomic_structure_confirmed',
                        source='사용자가 2026-10-25 대화에 전달한 멘토 회신'),
                    sandwich_screen=report['sandwich_screen'])
                notes = ['Atomic 구조 확인과 최종 순수익 확인은 별개',
                         '거래 직전 동적 수수료 미확인: v2 수익원 분해 보류',
                         '가스비 차감 순수익 검증 대기', '주변 거래 샌드위치 연관성 검증 대기',
                         '정산 컨트랙트 토큰 증가량은 송신자 지갑의 순수익이 아님']
            else:
                notes = ['해석한 스왑은 같은 방향의 분할 매도이며 반대 매수 다리가 없음',
                         '매칭된 왕복 수량이 없어 수익원 분해는 해당 없음',
                         '미지원 이벤트·관측 범위 밖 거래가 있어 일반 매매 정답은 보류',
                         '잔여 수량은 해석한 스왑 범위의 수량이며 지갑 전체 잔고가 아님']
        decision = evaluate(metrics,gas_cost=cost,evidence=evidence)
        results.append(dict(case_id=report['case_id'],kind=kind,legs=legs,metrics=metrics,
                            pnl_unit=unit,quantity_unit=asset_unit,evidence=evidence,
                            decision=decision,observations=observations,limitations=notes))
    return dict(schema_version=1,criteria_version=VERSION,cases=results,
                counts=dict(Counter(x['kind'] for x in results)),provenance=[*data['provenance'],
                    *[dict(file=name, sha256=hashlib.sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest(),
                           digest_basis='canonical JSON: sort_keys=True') for name,doc in
                      [('pokt_link_evidence.json',asset_link),('pokt_competing_buy.json',competing_buy)]]],
                note='수치 조건 통과와 근거 확인·정답 라벨은 별개. 모든 결과는 검토용.')



def render_markdown(result):
    from decimal import Decimal, localcontext

    def number(value):
        if value is None:
            return '검증 대기'
        if isinstance(value, bool):
            return str(value)
        if isinstance(value, (str, int, F)):
            try:
                f = F(value)
                with localcontext() as context:
                    context.prec = 40
                    return format(Decimal(f.numerator)/Decimal(f.denominator), '.12g')
            except ValueError:
                return str(value)
        return str(value)

    lines = ['# 실제 캐시 사례 v2 적용 결과', '',
             '이 문서는 `apply_criteria.py`가 JSON 결과와 함께 생성한다. 정답 라벨은 생성하지 않는다.', '',
             '검증 대기: 아직 확인하거나 계산하지 못함. 해당 없음: 이 사례에 계산을 적용할 수 없음. 숫자 임계값이 없는 근거 검사는 True 여부를 확인한다.', '',
             '## 비교 요약', '', '| 사례 | 확인된 범위 | 수치 조건 | 최종 검토 상태 |', '| --- | --- | --- | --- |']
    for c in result['cases']:
        confirmed = {'atomic_candidate': '멘토 Atomic 구조 확인 · 순수익/전략 검증 대기',
                     'cross_chain_seed': '수익원 분해 계산 완료 · '+('동일 자산 근거 확인' if c['evidence']['same_asset'] else '동일 자산 검증 대기'),
                     'multi_swap_comparison': '해석한 스왑은 단방향 · 일반 매매 정답 미확정'}[c['kind']]
        lines.append(f"| {c['case_id']} | {confirmed} | {c['decision']['rule_status']} | {c['decision']['status']} |")
    for c in result['cases']:
        one_sided = c['kind'] == 'multi_swap_comparison' and c['metrics']['matched_quantity'] == 0
        lines += ['', '## '+c['case_id'], '',
                  '수익원 단위: '+str(c['pnl_unit'] or '해당 없음 (왕복 매칭 수량 0)')+' · 수량 단위: '+c['quantity_unit'], '',
                  '| 체인 | 거래 | 역할 | 시장 | 수량 | 근거 로그 |', '| --- | --- | --- | --- | --- | --- |']
        for leg in c['legs']:
            lines.append(f"| {leg['chain_id']} | {leg['tx_hash']} | {leg['side']} | {leg['market']} | {number(leg['quantity'])} | {leg['source_log_indices']} |")
        lines += ['', '| 분해·수량 항목 | 값 |', '| --- | --- |']
        for key in ['price_gap_pnl','time_pnl','execution_pnl','gross_pnl','trade_interval_seconds',
                    'residual_position_quantity','net_position_change_ratio']:
            value = ('해당 없음 (왕복 매칭 수량 0)' if one_sided and key.endswith('_pnl')
                     else number(c['metrics'].get(key)))
            lines.append(f"| {key} | {value} |")
        net = '해당 없음 (왕복 매칭 수량 0)' if one_sided else number(c['decision']['matched_net_pnl'])
        lines += [f"| matched_net_pnl | {net} |", '',
                  '| 검사 | 값 | 임계값 | 통과 |', '| --- | --- | --- | --- |']
        for key, check in c['decision']['checks'].items():
            state = '검증 대기' if check['passed'] is None else '통과' if check['passed'] else '미충족'
            threshold = ('True (근거 확인)' if 'threshold' not in check else
                         f"{check.get('operator', '')} {number(check['threshold'])}")
            value = number(check['value'])
            if one_sided and key in ('price_gap_share', 'cost_coverage'):
                value, threshold, state = '해당 없음 (왕복 매칭 수량 0)', '—', '해당 없음'
            lines.append(f"| {key} | {value} | {threshold} | {state} |")
        lines += ['', '관측 근거는 JSON의 `observations`에 보존한다. 아래는 해석·제약 사항이다.', '']
        lines += ['- '+note for note in c['limitations']]
    return '\n'.join(lines)+'\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,help='Export inputs from an existing local cache')
    parser.add_argument('--input',type=Path,default=ROOT/'criteria_case_inputs.json')
    parser.add_argument('--report',type=Path,default=ROOT/'CRITERIA_CASE_RESULTS.md')
    parser.add_argument('--output',type=Path,default=ROOT/'criteria_case_results.json')
    args = parser.parse_args()
    if args.cache:
        data = collect(args.cache)
        args.input.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n')
    else:
        data = read_json(args.input)
    result = apply(data)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2,default=serial)+'\n')
    args.report.write_text(render_markdown(result))
    for case in result['cases']:
        print(case['case_id'],case['decision']['rule_status'],case['decision']['status'])


if __name__=='__main__':
    main()
