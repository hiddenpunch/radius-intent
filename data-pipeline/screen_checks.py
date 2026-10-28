"""Versioned, transparent screening checks. Exploratory thresholds, no truth labels."""
VERSION = 'screen-checks-v1'
THRESHOLDS = dict(daily_peak=100, concentration_min_out=20, concentration_share=0.8,
                  allday_min_out=50, allday_days=7, allday_evenness=0.9,
                  trade_count=30, trade_balance=0.35, trade_switch_rate=0.5)


def inspect(result):
    f, r = result['flags'], result['rules']
    coverage = result['eth_back_coverage']
    incomplete = any(coverage.get(k, 0) for k in ('unobserved', 'ambiguous', 'unavailable', 'source_missing'))
    rt = r['roundtrip']
    conditions = [
        ('매매 수 ≥ 30', rt['buys'] + rt['sells'] >= THRESHOLDS['trade_count']),
        ('적은 방향 ≥ 35%', rt['balance'] >= THRESHOLDS['trade_balance']),
        ('전환율 ≥ 50%', rt['switchRate'] >= THRESHOLDS['trade_switch_rate'])]
    near = abs(rt['switchRate'] - THRESHOLDS['trade_switch_rate']) <= 0.01
    trade_state = 'insufficient_observation' if incomplete else 'met' if rt['hit'] else 'not_met'
    gates = [dict(id=key, status='pending', required_evidence=desc) for key, desc in [
        ('successful_execution', '근거 거래 영수증 성공 상태와 송신자 대조'),
        ('distinct_markets', '공식 풀·시장 확인 및 반대 방향 Swap 로그'),
        ('same_asset_quantity', '경제적으로 동일한 자산과 매수·매도 수량 연결'),
        ('complete_cash_flow', 'ERC20·네이티브·정산 컨트랙트·재고 변화 포함 전체 자금 흐름'),
        ('net_profit', '같은 단위로 환산한 수익과 가스비·수수료'),
        ('price_gap_source', '거래 직전 시장 가격차와 실제 수익의 연결'),
        ('alternatives', '청산·샌드위치·보상·환급 등 대안 설명 검토')]]
    return dict(version=VERSION, thresholds=THRESHOLDS, calibrated=False,
                trade_check=dict(status=trade_state, observed_hit=rt['hit'],
                    failed_conditions=[label for label, passed in conditions if not passed],
                    near_switch_boundary=near,
                    switch_rate_percent=rt['switchRate'] * 100,
                    balance_percent=rt['balance'] * 100,
                    note='블록 잔고 매도 추정은 실행 추적으로 확인된 매매가 아님'),
                arbitrage_gates=gates, arbitrage_status='pending',
                analysis_level='balance_sources_recorded' if coverage.get('source_recorded',0) else 'transfer_screen',
                human_label=None)
