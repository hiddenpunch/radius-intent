/* ── 주소 검사 결과 300개 (mockup-data/screen_review.json 그대로 · 저장된 결과 조회, 새 분석 아님) ── */
const SR = D.screen;
const SR_ADDRS = SR ? SR.addresses : [];
const SR_BY = new Map(SR_ADDRS.map(a => [a.address.toLowerCase(), a]));
const SR_REP = new Map(SR ? SR.representatives.map((r, i) => [r.address.toLowerCase(), { ...r, n: i + 1 }]) : []);
const SR_GROUP = {
  automation_suspect: ['자동화 의심', ''], insufficient: ['근거 부족', ' human'], pending_data: ['판정 보류', ' pending'],
  arbitrage_episode: ['아비트라지 에피소드 근거', ''], arbitrage_strong: ['아비트라지 정황 강함', ''],
  liquidation_episode: ['청산 에피소드 근거', ''], liquidation_strong: ['청산 봇 정황 강함', ''],
};
const SR_ORDER = ['automation_suspect', 'insufficient', 'pending_data'];
const SR_ARB = ['arbitrage_strong', 'arbitrage_episode'];
const SR_LIQ = ['liquidation_strong', 'liquidation_episode'];  // 청산 판정기(71-liquidation.js) 결과로 정해지는 단계
const SR_NEXT = {
  automation_suspect: '점수 구성과 반복 거래를 확인하고, 실제 거래 근거(호출 컨트랙트의 거래)를 검토한다.',
  insufficient: '관측 기간·수집 범위와 근거 항목을 확인한다. 정상 주소로 단정하지 않는다.',
  pending_data: '표시된 보류 사유(예: 매도 후 ETH 수령 미관측)를 추가 확인한다.',
  arbitrage_episode: '아래 거래 근거의 검증된 거래를 BaseScan에서 확인한다. 봇인지는 아직 판단하지 않는다.',
  arbitrage_strong: '아래 거래 근거의 검증된 거래를 BaseScan에서 확인한다. 확정 라벨은 사람이 붙여야 한다.',
  liquidation_episode: '아래 청산 근거의 검증된 청산을 BaseScan에서 확인한다. 청산 봇인지는 아직 판단하지 않는다.',
  liquidation_strong: '아래 청산 근거의 검증된 청산을 BaseScan에서 확인한다. 확정 라벨은 사람이 붙여야 한다.',
};
const SR_EV = { gain: '한 거래 안 같은 토큰 순증가 (수익 미검증)', buy: '매수 추정', sell: '매도 추정', relay_in: '수신 (수신 후 송신 쌍)', relay_out: '송신 (수신 후 송신 쌍)', fixed: '같은 금액 반복', lookalike: '유사 주소 접촉' };
const SR_GATE = { successful_execution: '실행 성공', distinct_markets: '서로 다른 시장', same_asset_quantity: '같은 자산·수량', complete_cash_flow: '전체 자금 흐름', net_profit: '순수익', price_gap_source: '가격차 수익원', alternatives: '대안 설명' };
const SR_GATE_ST = { met: ['확인', 'k'], alternative_observed: ['대안 정황 있음', 'r'], pending: ['검증 대기', 'o'] };
const SR_LEVEL = { transfer_screen: '전송 이력 선별', balance_sources_recorded: '매도 후보 잔고 원문 보존' };
const srRound = t => String(t).replace(/\d+\.\d{3,}/g, m => String(Number(Number(m).toFixed(2))));
const srMiss = '<span class="muted">미관측</span>';
const srOv = (v, f = x => x) => v == null ? srMiss : f(v);
const srP1 = v => `${Number((v * 100).toFixed(1))}%`;
const srPt = v => v == null ? srMiss : `${+v}점`;
const srTag = (g, sm) => `<span class="tag${sm ? ' sm' : ''}${(SR_GROUP[g] || ['', ' pending'])[1]}">${esc((SR_GROUP[g] || [g])[0])}</span>`;
const srUtc = t => t ? `${String(t).replace('T', ' ').replace(/(\.\d+)?Z$/, '')} UTC` : srMiss;
const srBlock = h => h ? `#${nf(parseInt(h, 16))} <span class="muted mono">(${esc(h)})</span>` : srMiss;
const srKv = rows => `<table class="rules">${rows.map(([k, v]) => `<tr style="cursor:default"><td style="width:150px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>`;
const srTx = h => `<a class="mono" href="${scanTx(h)}" target="_blank" rel="noopener">${short(h)}</a>`;
const srByAddr = a => SR_BY.get((a || '').toLowerCase());
// 근거 거래 한 건의 수량: 원문 원시 수량과 소수 자릿수로 표시 (정확한 원시 값은 title)
function srAmt(m) {
  if (m.raw == null) return srMiss;
  const sym = m.sym ? esc(m.sym) : m.token ? `<span class="mono">${short(m.token)}</span>` : '자산 미관측';
  if (m.dec == null) return `${esc(m.raw)} <span class="muted">원시 단위</span> ${sym}`;
  const r = String(m.raw).padStart(m.dec + 1, '0'), i = r.slice(0, r.length - m.dec), f = m.dec ? r.slice(-m.dec).replace(/0+$/, '') : '';
  const x = Number(`${i}.${f || '0'}`);
  return `<span title="원시 수량 ${esc(m.raw)} · 소수 ${m.dec}자리">${x.toLocaleString('ko-KR', { maximumFractionDigits: x && Math.abs(x) < 1e-4 ? 12 : 6 })}</span> ${sym}`;
}
const srPos = m => `${m.pos === 'external' ? '거래 본체' : /^log:/.test(m.pos || '') ? `로그 #${esc(m.pos.slice(4))}` : esc(m.pos || '미관측')} <span class="muted mono" style="font-size:11px">${esc(m.ptr || '')}</span>`;
// 점수 항목 ↔ 근거 거래 종류: 교대는 매수·매도 추정 예시, 집중은 예시 중 최다 상대와의 거래, 활동은 저장된 예시가 없다.
const SR_ITEM_EV = { buy: '교대', sell: '교대' };
function srItemEvidence(a, item) {
  if (item === '교대') return a.evidence.filter(e => e.kind === 'buy' || e.kind === 'sell');
  if (item === '집중') {
    const top = (a.concentration.top_peer || '').toLowerCase(), seen = new Set();
    return top ? a.evidence.filter(e => (e.peer || '').toLowerCase() === top && !seen.has(e.h) && seen.add(e.h)) : [];
  }
  return [];
}
function srEvTable(a, rows, item) {
  const moves = e => e.moves && e.moves.length ? e.moves.map(m => `<div>${m.d === '-' ? '보냄' : m.d === '+' ? '받음' : '이동'} ${srAmt(m)}</div>`).join('') : srMiss;
  const pos = e => e.moves && e.moves.length ? e.moves.map(m => `<div>${srPos(m)}</div>`).join('') : srMiss;
  const sig = e => `${esc(SR_EV[e.kind] || e.kind)}${item ? '' : `<div class="muted" style="font-size:11px">${SR_ITEM_EV[e.kind] ? `점수 항목 · ${SR_ITEM_EV[e.kind]}` : '점수 외 신호'}</div>`}`;
  return `<div class="xscroll"><table class="tbl" style="font-size:12.5px"><thead><tr><th>신호</th><th>거래 (BaseScan)</th><th>시각 (UTC)</th><th>블록</th><th>토큰·수량 (이 주소 기준)</th><th>원문 위치</th></tr></thead><tbody>${rows.map(e => `<tr><td>${sig(e)}</td><td>${srTx(e.h)}</td><td class="tm">${e.time || e.t ? srUtc(e.time || e.t) : srMiss}</td><td class="num">${e.block == null ? srMiss : `#${nf(e.block)}`}</td><td class="num">${moves(e)}</td><td>${pos(e)}</td></tr>`).join('')}</tbody></table></div>`;
}
// 점수 항목을 펼치면: 그 항목의 근거 거래와 그 항목이 본 관측 범위(기간·건수·수집 잘림)
function srItemDetail(a, item, head = '') {
  const tr = a.truncated || {}, ac = a.activity, co = a.concentration, t = a.trades, cov = a.eth_back_coverage || {};
  const cut = `송신 ${tr.out == null ? srMiss : tr.out ? '<b>잘림</b>' : '없음'} · 수신 ${tr.in == null ? srMiss : tr.in ? '<b>잘림</b>' : '없음'}${a.cut_rows ? ` · 공통 구간 밖 ${nf(a.cut_rows)}행 제외` : ''}`;
  const span = a.window ? `${srUtc(a.window[0])} ~ ${srUtc(a.window[1])} · ${srOv(a.span_days)}일` : srMiss;
  const count = {
    활동: `송신 ${srOv(a.outgoing, nf)}건 · 송신이 있던 날 ${srOv(ac.active_days, nf)}일 · 하루 최대 ${srOv(ac.peak_daily_outgoing, nf)}건${ac.peak_day ? ` (${esc(ac.peak_day)} UTC)` : ''} · 100건 이상 ${srOv(ac.days_at_least_100)}일 · 송신 기간 ${srOv(ac.out_span_days, x => x.toFixed(1))}일`,
    집중: `송신 ${srOv(a.outgoing, nf)}건 중 최다 상대 ${srOv(co.top_peer_share, srP1)}${co.top_peer ? ` · <a class="mono" href="${scanAddr(co.top_peer)}" target="_blank" rel="noopener">${short(co.top_peer)}</a>` : ''}`,
    교대: `추정 매매 ${t.buys == null || t.sells == null ? srMiss : nf(t.buys + t.sells)}건 (매수 ${srOv(t.buys, nf)} · 매도 ${srOv(t.sells, nf)}) · 매도 후보 ${srOv(cov.candidates, nf)}건 중 ETH 수령 확인 ${srOv(cov.estimated, nf)} · 미관측 ${srOv(cov.unobserved, nf)} · 판단 불가 ${srOv(cov.ambiguous, nf)}`,
  }[item];
  const rows = srItemEvidence(a, item);
  const none = { 활동: '저장된 결과에 고빈도·24시간 활동 신호의 거래 예시가 남아 있지 않습니다. 위 건수와 분포만 기록돼 있습니다.',
    집중: '저장된 근거 예시 중 최다 상대와의 거래가 없습니다. 최다 상대 비중만 기록돼 있습니다.',
    교대: '저장된 매수·매도 추정 예시가 없습니다.' }[item];
  const what = { 활동: '', 집중: '저장된 근거 예시 중 최다 상대와 주고받은 거래', 교대: '매수·매도 추정 예시 (종류별 최대 2건)' }[item];
  return `<details class="rules-d" data-item="${item}"><summary>기준 · 근거 거래 ${nf(rows.length)}건 · 관측 범위</summary>${head}${srKv([['관측 구간', span], ['이 항목이 센 건수', count], ['수집 잘림', cut]])}
    ${rows.length ? `<div class="muted" style="font-size:12px;margin:8px 0 4px">${what}</div>${srEvTable(a, rows, item)}` : `<p class="note" style="margin:8px 0 0"><b>이 항목의 근거 거래 예시 없음</b> · ${none}</p>`}</details>`;
}

// 판정 순서: screen_scoring.score 의 if/elif 순서와 같다. 단계는 저장된 group 을 그대로 쓴다.
const srDecided = a => /^(arbitrage|liquidation)/.test(a.group) ? 0 : a.group === 'pending_data' ? 1 : a.group === 'automation_suspect' ? 2 : 3;

function srHoldReasons(a) {
  const c = a.eth_back_coverage || {}, out = [], of = c.candidates == null ? '' : `매도 후보 ${nf(c.candidates)}건 중 `;
  if (c.unobserved) out.push(`${of}${nf(c.unobserved)}건: 매도 후 ETH 수령 미관측 (잔고 조회를 하지 않음)`);
  if (c.ambiguous) out.push(`${of}${nf(c.ambiguous)}건: 같은 블록의 다른 이동 등으로 ETH 수령 판단 불가`);
  if (c.unavailable) out.push(`${of}${nf(c.unavailable)}건: 잔고·영수증 조회 실패`);
  if (c.source_missing) out.push(`${of}${nf(c.source_missing)}건: 잔고 계산 원문 없음`);
  if (!out.length && a.group === 'pending_data') out.push('매도 관측 부족 (세부 사유 미기록)');
  return out;
}

function srScoreRows(a) {
  const T = SR.thresholds, c = a.components, ac = a.activity, co = a.concentration, tr = a.trades;
  const met = x => x ? '<span class="flag k">충족</span>' : '<span class="flag">미충족</span>';
  const trState = tr.status === 'insufficient_observation' ? '<span class="flag o">매도 관측 부족 → 0점</span>'
    : tr.status === 'met' ? met(true) : `${met(false)} <span class="muted">${esc(tr.failed_conditions.join(' · '))}</span>`;
  return [
    ['활동', c.activity, `하루 ${T.daily_peak}건 이상인 날이 1일이면 0.5점 · 2일 이상이거나 24시간 고른 활동(송신 기간 ${T.allday_days}일·송신 ${T.allday_min_out}건 이상, 시간대 균등도 ${T.allday_evenness} 이상)이면 1점 (중복 없이 최대 1점)`,
      `하루 최대 ${srOv(ac.peak_daily_outgoing, nf)}건${ac.peak_day ? ` (${esc(ac.peak_day)})` : ''} · ${T.daily_peak}건 이상 ${srOv(ac.days_at_least_100)}일<br>시간대 균등도 ${srOv(ac.evenness, x => x.toFixed(2))} · 송신 기간 ${srOv(ac.out_span_days, x => x.toFixed(1))}일 · 송신 ${srOv(a.outgoing, nf)}건 · 24시간 고른 활동 ${met(ac.allday_hit)}`],
    ['집중', c.concentration, `송신 ${T.concentration_min_out}건 이상이고 최다 상대가 ${pct(T.concentration_share)} 이상이면 1점 · 최다 상대가 ERC-4337 EntryPoint 공식 주소면 0점`,
      `최다 상대 비중 ${srOv(co.top_peer_share, srP1)} · 송신 ${srOv(a.outgoing, nf)}건 · ${met(co.hit)}${co.top_peer ? `<br>최다 상대 <a class="mono" href="${scanAddr(co.top_peer)}" target="_blank" rel="noopener">${short(co.top_peer)}</a>` : ''}${a.entrypoint_match ? `<br><b>최다 상대가 ERC-4337 EntryPoint 공식 주소라 0점</b> <span class="muted">· ${esc(a.entrypoint_note || '')}</span>` : ''}`],
    ['교대', c.alternating_trades, `추정 매매 ${T.trade_count}건 이상 · 적은 방향 ${pct(T.trade_balance)} 이상 · 방향 전환 ${pct(T.trade_switch_rate)} 이상이면 1점 · 매도 관측이 부족하면 0점`,
      `매수 ${srOv(tr.buys, nf)} · 매도 ${srOv(tr.sells, nf)} · 적은 방향 ${srOv(tr.balance, srP1)} · 전환 ${srOv(tr.switch_rate, srP1)}<br>${trState}${tr.near_switch_boundary ? ' <span class="flag o">전환율 경계 ±1%p</span>' : ''}`],
  ];
}

function srSteps(a) {
  const d = srDecided(a), gates = SR.gates.map(g => [g.id, a.gates[g.id] || 'pending']);  // 이 주소의 검사 요약. 거래별 7개 근거는 거래 근거 구역
  // 주소 단위 7개 근거는 대부분 평가하지 않은 기본값(pending)이라, 모두 pending 이면 상태 개수를 적지 않는다
  const gateSum = Object.entries(gates.reduce((m, [, s]) => (m[s] = (m[s] || 0) + 1, m), {})).map(([s, n]) => `${SR_GATE_ST[s] ? SR_GATE_ST[s][0] : esc(s)} ${n}`).join(' · ');
  const steps = [
    ['에피소드 근거', `검증된 독립 에피소드 ${srOv(a.independent_episodes)}건`,
      `<div class="sr-tap"><details class="rules-d"><summary>필수 근거 ${gates.length}개${gates.every(([, st]) => st === 'pending') ? '' : ` · ${gateSum}`}</summary><p class="note" style="margin:6px 0 0">${a.independent_episodes ? '직접 근거 검증기가 검증한 거래입니다. 아래 거래 근거에 7개 근거가 있습니다.' : '직접 근거 검증기가 검증한 거래가 없어 이 단계로는 판정되지 않습니다.'}${a.independent_liquidation_episodes != null ? `<br>청산 판정기가 검증한 독립 청산 ${nf(a.independent_liquidation_episodes)}건 · 아비트라지 단계가 없을 때 2건 이상이고 점수 기준을 넘으면 청산 봇 정황 강함` : ''}</p><table class="rules">${gates.map(([id, s]) => `<tr><td style="width:96px"><span class="flag ${(SR_GATE_ST[s] || ['', ''])[1]}">${(SR_GATE_ST[s] || [esc(s)])[0]}</span></td><td><div class="nm">${SR_GATE[id] || esc(id)}</div><div class="th">${esc(SR.gates.find(g => g.id === id).required_evidence)}</div></td></tr>`).join('')}</table></details></div>`],
    ['매도 관측 부족이면 보류', a.trades.status === 'insufficient_observation' ? '매도 후보의 ETH 수령을 다 확인하지 못함' : '매도 관측 부족 아님'],
    [`점수 ${SR.score_threshold}점 이상이면 자동화 의심`, `점수 합계 ${srPt(a.score)}`],
    ['그 외는 근거 부족', ''],
  ];
  return `<table class="rules sr-steps">${steps.map(([t, v, more], i) => `<tr style="cursor:default"><td style="width:84px">${i === d ? '<span class="flag k">여기서 결정</span>' : i < d ? '<span class="flag">해당 안 됨</span>' : '<span class="flag">–</span>'}</td><td><div class="nm">${i + 1}. ${t}${v ? ` <span class="sr-res">${v}</span>` : ''}</div>${more || ''}</td></tr>`).join('')}</table>`;
}

function srEvidence(a, rep) {
  let html = a.evidence.length ? srEvTable(a, a.evidence)
    : '<p class="note" style="margin:0">저장된 근거 거래 예시가 없습니다.</p>';
  if (rep) {
    html += `<h4 style="margin:16px 0 6px;font-size:13px">이전 문서가 근거로 든 거래 ${rep.previous_source_hashes.length}건</h4><div style="font-size:12.5px;line-height:1.9">${rep.previous_source_hashes.map(srTx).join(' · ') || '<span class="muted">없음</span>'}</div>`;
    if (rep.gain_audit.length) html += `<h4 style="margin:16px 0 6px;font-size:13px">토큰 순증가 거래 원문 검사 ${rep.gain_audit.length}건</h4><table class="rules">${rep.gain_audit.map(g => `<tr style="cursor:default"><td style="width:110px">${srTx(g.tx_hash)}</td><td>영수증 성공 ${g.receipt_success == null ? srMiss : g.receipt_success ? '예' : '아니오'}${g.alternative_explanation ? ` · ${esc(g.alternative_explanation)}` : ''}</td></tr>`).join('')}</table>`;
    html += `<h4 style="margin:16px 0 6px;font-size:13px">자금 흐름 · 관측 전송 이벤트 ${nf(rep.fund_flow.edges)}건의 주요 상대</h4><table class="rules">${rep.fund_flow.top_counterparties.map(x => `<tr style="cursor:default"><td style="width:110px"><a class="mono" href="${scanAddr(x.address)}" target="_blank" rel="noopener">${short(x.address)}</a></td><td>${nf(x.transfer_events)} 이벤트</td></tr>`).join('')}</table><p class="note">1-hop 관측 전송이며 같은 소유자·수익·인과관계는 추정하지 않습니다.</p>`;
  }
  return html;
}

// 한 줄 결론: 단계 이름과 그 단계로 정해진 주된 이유 (저장된 값만 쓴다)
function srConclusion(a, hold) {
  const T = SR.score_threshold, g = a.group;
  const hit = srScoreRows(a).filter(([, v]) => v > 0).map(([nm, v]) => `${nm} ${srPt(v)}`).join(' + ');
  const why = /^arbitrage/.test(g) ? `검증된 독립 에피소드 ${srOv(a.independent_episodes, nf)}건`
    : /^liquidation/.test(g) ? `검증된 독립 청산 ${srOv(a.independent_liquidation_episodes, nf)}건`
    : g === 'pending_data' ? `${esc((hold[0] || '').replace(/ \([^)]*\)$/, ''))}${hold.length > 1 ? ` 외 ${hold.length - 1}건` : ''}`
    : g === 'automation_suspect' ? `${hit || `점수 ${srPt(a.score)}`} · 기준 ${T}점 이상`
    : `점수 ${srPt(a.score)} · 기준 ${T}점 미만`;
  return `<b>${esc(a.label)}</b> · ${why}`;
}
// 화면 맨 아래 접힌 '자세히': 관측 범위 · 판정 신호 · 한계 · 출처 (첫 화면에서 뺀 설명을 모두 여기에)
function srMore(a, live, rep, hold, lq) {
  const tr = a.truncated || {}, ul = xs => `<ul style="margin:0;padding-left:18px;line-height:1.7">${xs.map(x => `<li>${x}</li>`).join('')}</ul>`;
  return `<details class="rules-d sr-more" style="margin-top:16px"><summary>자세히 (관측 범위 · 한계 · 출처)</summary>
    <p class="note" style="margin:10px 0 0"><b>${live ? '실시간 판정 (저장된 300개와 같은 코드로 지금 계산)' : '저장된 검사 결과 조회 (새 분석 아님)'}</b></p>
    ${live ? srLiveNote(live) : ''}
    <div style="margin-top:8px">${srKv([
    ['다음에 확인할 것', esc(SR_NEXT[a.group] || '단계별 안내 없음')],
    [live ? '판정 신호 (이번 계산)' : '판정 신호', `${a.reasons.length ? ul(a.reasons.map(x => esc(srRound(x)))) : '<span class="muted">걸린 신호 없음</span>'}${a.evidence_note ? `<div style="margin-top:4px"><b>근거 메모</b> · ${esc(a.evidence_note)}</div>` : ''}`],
    ['보류 사유', hold.length ? ul(hold.map(esc)) : '<span class="muted">보류 사유 없음</span>'],
    ...(rep ? [['대표 10건 재검토', `이전 단계 <b>${esc(rep.previous_stage)}</b> → 현재 단계 <b>${esc((SR_GROUP[rep.current_group] || [rep.current_group])[0])}</b> · 송신 ${nf(rep.previous.outgoing)} → ${srOv(a.outgoing, nf)}건 · 하루 최대 ${nf(rep.previous.peak_daily_outgoing)} → ${srOv(a.activity.peak_daily_outgoing, nf)}건 <span class="muted">· 수집 시점이 달라 변화 전부를 기준 수정 효과로 볼 수 없음</span>`]] : []),
    ['공통 관측 구간', a.window ? `${srUtc(a.window[0])} ~ ${srUtc(a.window[1])} · ${srOv(a.span_days)}일` : srMiss],
    ['관측 행 / 송신', `${srOv(a.records, nf)}행 / ${srOv(a.outgoing, nf)}건`],
    ['수집 잘림', `송신 ${tr.out == null ? srMiss : tr.out ? '<b>잘림</b>' : '없음'} · 수신 ${tr.in == null ? srMiss : tr.in ? '<b>잘림</b>' : '없음'}${a.pages ? ` <span class="muted">· 받은 페이지 송신 ${a.pages.out} · 수신 ${a.pages.in}</span>` : ''}<br><span class="muted">잘림 = 수집 상한에 걸려 더 오래된 기록을 받지 못함 · 이 범위 밖의 거래는 보지 않았습니다</span>`],
    ['공통 구간 밖 제외', a.common_start ? `${srUtc(a.common_start)} 이전 ${nf(a.cut_rows)}행 제외 <span class="muted">· 잘린 쪽 경계 이후만 사용</span>` : `${srOv(a.cut_rows, nf)}행`],
    ['분석 블록 · 수집 시각', `${srBlock(a.to_block)} · ${srUtc(a.fetched_at)}`],
    ['분석 수준', esc(SR_LEVEL[a.analysis_level] || a.analysis_level || '전송 이력 선별')],
    ['평가하지 못한 규칙', esc(SR.unevaluable.join(' · '))]])}</div>
    <h4 style="margin:14px 0 6px;font-size:13px">이 결과의 한계 <span class="muted" style="font-weight:400">· 모든 주소 공통</span></h4>
    <div style="font-size:13px;color:var(--ink2)">${ul([...SR.limitations.map(esc), '점수 항목은 0~1점이며 가중치는 미보정 초기값입니다.', '거래 근거의 검증은 거래 하나가 아비트라지 구조인지만 뜻합니다. 이 주소가 봇인지는 판정 순서에서 따로 봅니다.', '비아비트라지는 스왑 순환이 없거나 닫히지 않은 거래입니다.',
      ...(lq ? ['청산 검증은 판정기 기준으로 7개 근거를 모두 확인했다는 뜻입니다(검토용이며 확정 라벨이 아닙니다). 이 주소가 청산 봇인지는 판정 순서(검증된 독립 청산 2건 이상 + 점수)로 따로 봅니다.'] : []), '아비트라지 여부와 확정 라벨은 이 결과로 정하지 않습니다.'])}</div>
    ${a.evidence.length && a.raw_source ? `<p class="note">근거 거래 원문 <span class="mono">${esc(a.raw_source.file)}</span> (SHA-256 <span class="mono">${esc(a.raw_source.sha256.slice(0, 12))}…</span>) · 원문 위치의 <span class="mono">/out/N</span>·<span class="mono">/in/N</span>은 이 파일 안 JSON 포인터, 로그 #은 체인의 로그 인덱스</p>` : ''}
    ${live ? `<p class="note">출처: 실시간 계산 (<span class="mono">/api/screen</span> · <span class="mono">data-pipeline/live_screen.py</span> · ${esc(live.meta.versions.criteria)} · 검증기 ${esc(live.meta.versions.verifier)}) · <a href="#/screen">저장된 300개 목록 →</a></p>` : `<p class="note">출처: <span class="mono">mockup-data/screen_review.json</span> (${esc(SR.meta.criteria_version)} · 원본 SHA-256 <span class="mono">${esc(SR.meta.source_sha256.slice(0, 12))}…</span>) <a href="#/screen">주소 목록 →</a>${typeof vfRelated !== 'undefined' && vfRelated(a.address.toLowerCase()).length ? ` · <a href="#/verify/${esc(a.address.toLowerCase())}">이 주소의 점수 검증 (기대값 ↔ 출력) →</a>` : ''}</p>`}</details>`;
}
const srHeadAddr = addr => `<div class="aid">${identicon(addr, 48)}<div><h1 class="mono" title="${esc(addr)}">${short(addr)}</h1><div class="sub"><button class="iconbtn" id="sr-copy" data-addr="${esc(addr)}">복사</button><a class="iconbtn" href="${scanAddr(addr)}" target="_blank" rel="noopener">BaseScan ↗</a></div></div></div>`;
function srCopyBind() {
  const b = $('#sr-copy');
  if (b) b.addEventListener('click', () => { navigator.clipboard?.writeText(b.dataset.addr).then(() => toast('주소를 복사했습니다'), () => toast('복사하지 못했습니다')); });
}
const srBar = v => `<span class="sr-bar"><i style="width:${v == null ? 0 : Math.max(0, Math.min(1, v)) * 100}%"></i></span>`;

// a: 화면 행 (screen_review.json addresses 한 줄과 같은 모양). live: 실시간 판정 결과 {direct, tokens, meta, cached} (없으면 저장된 300개)
function renderScreenAddr(a, live) {
  const rep = live ? null : SR_REP.get(a.address.toLowerCase()), hold = srHoldReasons(a), T = SR.score_threshold;
  const dx = live ? live.direct : typeof DE !== 'undefined' && DE ? DE.addresses[a.address.toLowerCase()] : null;
  document.title = `${short(a.address)} · ${live ? '실시간 판정' : '주소 검사 결과'} · Intent`;
  if (live && typeof DE_TOK !== 'undefined') Object.assign(DE_TOK, live.tokens || {});
  if (live && live.flows) fgPut(fgAddrPath(a.address), live.flows);   // 실시간 판정의 거래별 흐름 그래프 자료 (live_screen.py)
  const kpi = (l, v, u) => `<div class="kpi"><span>${l}</span><b>${v}${u ? `<small>${u}</small>` : ''}</b></div>`;
  const tr = a.trades, lq = typeof lqAddressSection === 'undefined' ? '' : live ? lqAddressSection(a.address, live.liquidation) : lqAddressSection(a.address);
  const chip = { 교대: tr.status === 'insufficient_observation' ? '<span class="flag o">매도 관측 부족</span>' : '', 집중: a.entrypoint_match ? '<span class="flag">EntryPoint</span>' : '', 활동: '' };
  $('#main').innerHTML = `<div class="ahead">${srHeadAddr(a.address)}<div>${srTag(a.group)}${rep ? ` <span class="chip">대표 ${rep.n}번</span>` : ''}${live ? ' <span class="chip">실시간</span>' : ''}</div></div>
  <p class="sr-concl">${srConclusion(a, hold)}</p>
  ${live ? srLiveWarn(live) : ''}
  <div class="kpis k4">${kpi('점수 합계', a.score == null ? srMiss : +a.score, `점 / 기준 ${T}점`)}${dx ? kpi('검사한 거래', nf(dx.transactions), '건') + kpi('아비트라지 검증', nf(dx.episodes.length), '건') : ''}${kpi('관측 기간', srOv(a.span_days), a.span_days == null ? '' : '일')}</div>
  <div class="cols half" style="margin-top:16px">
    <section class="pn"><div class="pn-h"><h3>판정 순서</h3><p>처음 해당하는 단계로 결정</p></div><div class="pn-b">${srSteps(a)}</div></section>
    <section class="pn"><div class="pn-h"><h3>점수 구성</h3><p>항목별 0~1점</p></div><div class="pn-b"><table class="rules sr-score">${srScoreRows(a).map(([nm, v, th, ob]) => `<tr style="cursor:default"><td style="width:48px"><b>${srPt(v)}</b></td><td><div class="sr-item"><span class="nm">${nm}</span>${srBar(v)}${chip[nm]}</div><div class="sr-tap">${srItemDetail(a, nm, `<div class="th" style="margin-top:8px">기준 · ${th}</div><div style="margin:4px 0 8px;font-size:12.5px;color:var(--ink2)">${ob}</div>`)}</div></td></tr>`).join('')}
    <tr style="cursor:default"><td><b>${srPt(a.score)}</b></td><td><div class="nm">합계</div><div class="th">${T}점 이상이면 자동화 의심</div></td></tr></table></div></section>
  </div>
  ${live ? deAddressSection(a.address, live.direct, live.meta.n_per_target, !!live.flows) : deAddressSection(a.address)}
  ${lq}
  ${!live && typeof opPatternSection === 'function' ? opPatternSection(a.address) : ''}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>근거 거래</h3><p>${rep ? '대표 10건 · 잔고 원문 포함' : '전송 이력 예시'}</p></div><div class="pn-b">${srEvidence(a, rep)}</div></section>
  ${srMore(a, live, rep, hold, lq)}`;
  srCopyBind();
  deFlowOpen($('#main'));
}

function renderScreenList(g) {
  document.title = '주소 검사 결과 · Intent';
  const cnt = k => SR_ADDRS.filter(a => a.group === k).length;
  const arb = SR_ADDRS.filter(a => /^arbitrage/.test(a.group)).length;
  const isRep = a => SR_REP.has(a.address.toLowerCase());
  const shown = SR_ADDRS.filter(a => !g || (g === 'rep' ? isRep(a) : a.group === g))
    .sort((x, y) => y.score - x.score || SR_ORDER.indexOf(x.group) - SR_ORDER.indexOf(y.group) || (x.address < y.address ? -1 : 1));
  const m = SR.meta, kpi = (label, n, sub) => `<div class="kpi"><span>${label}</span><b>${nf(n)}<small>개</small></b>${sub ? `<span>${sub}</span>` : ''}</div>`;
  const comp = v => `<td class="num" style="text-align:right">${srPt(v)}</td>`;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>주소 검사 결과</h1><div class="sub">무작위 활동 주소 ${nf(SR_ADDRS.length)}개 · 자동화 보조 점수와 판정 단계</div></div></div><div><span class="tag pending">저장된 검사 결과 조회 · 새 분석 아님</span></div></div>
  <p class="note">분석 블록 ${srBlock(m.collection.to_block)} · 수집 시작 ${srUtc(m.collection.started_at)} · 보고서 작성 ${esc(m.source_generated_at)} · 기준 <span class="mono">${esc(m.criteria_version)}</span></p>
  <div class="kpis">${kpi('전체', SR_ADDRS.length)}${kpi('자동화 의심', cnt('automation_suspect'))}${kpi('근거 부족', cnt('insufficient'))}${kpi('판정 보류', cnt('pending_data'))}${kpi('아비트라지 단계', arb, arb ? '검증기 결과' : '구조상 0')}</div>
  <p class="note"><b>아비트라지 단계 ${arb}개</b> · ${arb ? `직접 근거 검증기가 거래 단위로 확인한 주소입니다 (정황 강함 ${cnt('arbitrage_strong')} · 에피소드 근거 ${cnt('arbitrage_episode')}). 나머지 주소는 검증기가 최근 거래 일부만 보았으므로 아비트라지가 아니라는 뜻이 아닙니다. <a href="#/evidence">검증기 설명 →</a>` : '직접 근거 검증기 비활성이라 구조상 0입니다. 아비트라지 주소가 없다는 뜻이 아닙니다.'} 근거 부족도 정상 주소라는 뜻이 아닙니다.</p>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>대표 10건</h3><p>이전 문서 단계 → 이번 재검토 단계</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>번호</th><th>주소</th><th>이전 단계</th><th></th><th>현재 단계</th><th style="text-align:right">점수 합계</th></tr></thead><tbody>
  ${SR.representatives.map((r, i) => { const a = srByAddr(r.address); return `<tr class="row" data-href="#/screen/${a.address}"><td class="num">${i + 1}</td><td><span class="mono" style="font-size:12.5px">${short(a.address)}</span></td><td>${esc(r.previous_stage)}</td><td class="muted">→</td><td>${srTag(r.current_group, 1)}</td><td class="num" style="text-align:right">${srPt(a.score)}</td></tr>`; }).join('')}
  </tbody></table></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>주소 ${nf(SR_ADDRS.length)}개</h3><div class="filters" style="margin:0"><div class="grp">${[['', '전체'], ...SR_ARB.filter(k => cnt(k)).map(k => [k, SR_GROUP[k][0]]), ...SR_LIQ.filter(k => cnt(k)).map(k => [k, SR_GROUP[k][0]]), ...SR_ORDER.map(k => [k, SR_GROUP[k][0]]), ['rep', '대표 10건']].map(([k, l]) => `<button data-g="${k}" class="${(g || '') === k ? 'on' : ''}">${l}</button>`).join('')}</div><span class="cnt">${nf(shown.length)}개 표시 · 점수 높은 순</span></div></div>
  <div class="xscroll"><table class="tbl"><thead><tr><th>주소</th><th>단계</th><th style="text-align:right">점수 합계</th><th style="text-align:right">활동</th><th style="text-align:right">집중</th><th style="text-align:right">교대</th><th style="text-align:right">송신</th></tr></thead><tbody>
  ${shown.map(a => `<tr class="row" data-href="#/screen/${a.address}"><td><span style="display:inline-flex;align-items:center;gap:8px">${identicon(a.address, 22)}<span class="mono" style="font-size:12.5px">${short(a.address)}</span>${isRep(a) ? `<span class="flag">대표 ${SR_REP.get(a.address.toLowerCase()).n}</span>` : ''}</span></td><td>${srTag(a.group, 1)}</td><td class="num" style="text-align:right"><b>${srPt(a.score)}</b></td>${comp(a.components.activity)}${comp(a.components.concentration)}${comp(a.components.alternating_trades)}<td class="num" style="text-align:right">${srOv(a.outgoing, nf)}</td></tr>`).join('')}
  </tbody></table></div></section>
  <p class="note">출처: <span class="mono">mockup-data/screen_review.json</span> ← <span class="mono">${esc(m.source_file)}</span> (SHA-256 <span class="mono">${esc(m.source_sha256.slice(0, 12))}…</span>, 변환 ${esc(m.exported_at)}). 점수 가중치와 기준은 미보정 탐색값이며, 단계는 확정 라벨이 아니라 검토용입니다.</p>`;
  $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
  $$('#main [data-g]').forEach(b => b.addEventListener('click', () => { route.keepScroll = true; location.hash = b.dataset.g ? `/screen/f/${b.dataset.g}` : '/screen'; }));
}

/* ── 실시간 판정: 저장된 300개에 없는 주소 (서버 /api/screen) ──
   결과는 위 renderScreenAddr 로 그린다. 판정 코드·기준은 300개와 같고 기준 블록만 다르다. */
let srLiveTimer = 0;
const SR_LIVE_TIME = '보통 1~3분 걸립니다 (거래가 많은 주소는 더 걸릴 수 있음)';
// 300개를 만든 코드와 이번 계산 코드의 SHA-256 비교 (겹치는 파일만)
function srLiveCode(meta) {
  const base = Object.assign({}, SR.meta.system_code_sha256 || {});
  if (typeof DE !== 'undefined' && DE && DE.meta.verifier_code_sha256) base['data-pipeline/direct_evidence.py'] = DE.meta.verifier_code_sha256;
  const cur = meta.code_sha256 || {}, common = Object.keys(base).filter(f => cur[f]);
  return { common, changed: common.filter(f => cur[f] !== base[f]) };
}
// 판정 코드가 바뀌었으면 첫 화면에 경고 (바뀌지 않았으면 아무것도 없음)
function srLiveWarn(live) {
  const c = srLiveCode(live.meta);
  return c.common.length && c.changed.length
    ? `<p class="note"><b>주의</b> · 300개 결과를 만든 뒤 판정 코드가 바뀌었습니다 (<span class="mono">${c.changed.map(esc).join(', ')}</span>). 단계의 뜻이 같은지 변경 내역을 확인하세요.</p>` : '';
}
function srLiveNote(live) {
  const m = live.meta, rq = m.requests || {}, c = srLiveCode(m);
  return `<p class="note"><b>실시간으로 계산한 결과</b> · 기준 블록 ${srBlock(m.to_block_hex)}${m.to_block_time ? ` (${srUtc(m.to_block_time)})` : ''} · 계산 시각 ${esc(String(m.computed_at || '').replace('T', ' '))} KST${m.seconds ? ` · 걸린 시간 ${nf(m.seconds.total)}초` : ''}${rq.total != null ? ` · Alchemy 요청 ${nf(rq.total)}건` : ''}${live.cached ? ' · 오늘 계산해 둔 결과' : ''}<br>
    단계의 뜻은 저장된 300개 주소와 같습니다. 같은 판정 코드${c.common.length && !c.changed.length ? `(파일 ${c.common.length}개 SHA-256 일치)` : ''}·같은 기준으로, 송신·수신 최근 1,000건과 검증기 최근 거래 최대 ${nf(m.n_per_target)}건을 봤습니다. 300개는 블록 ${srBlock(SR.meta.collection.to_block)} 기준이라 시점만 다릅니다.</p>`;
}
const srLiveShell = (addr, inner) => `<div class="ahead">${srHeadAddr(addr)}<div><span class="tag pending" id="srl-tag">실시간 판정</span></div></div>
  <div id="srl">${inner}</div>`;
const srLiveBox = (body, spin) => `<section class="pn live-wait" style="margin-top:16px">${spin ? '<div class="spin"></div>' : ''}<div>${body}</div></section>`;
function srLiveSet(html) { const e = $('#srl'); if (e) e.innerHTML = html; }
// 서버 API 가 없을 때 (파일로 연 정적 빌드 등): 실패 대신 안내
function srLiveNoApi(addr) {
  clearInterval(srLiveTimer); srLiveTimer = 0;
  srLiveSet(srLiveBox(`<b>실시간 판정 서버에 연결할 수 없습니다</b><p class="muted">이 페이지는 판정 서버(<span class="mono">site-server/server.py</span>) 없이 열렸습니다 (예: 파일로 연 정적 빌드). 저장된 300개 주소만 볼 수 있습니다. 서버로 연 사이트(예: radius.hiddenpunch.top)에서 다시 찾아 주세요.</p>`));
}
function srLiveError(addr, msg, retry) {
  clearInterval(srLiveTimer); srLiveTimer = 0;
  const tag = $('#srl-tag'); if (tag) tag.textContent = '판정 실패';
  srLiveSet(srLiveBox(`<b>${esc(msg)}</b><p class="muted">실패한 판정은 하루 횟수에서 빠집니다.</p>${retry ? '<p style="margin:10px 0 0"><button class="btn ghost" id="srl-retry">다시 시도</button></p>' : ''}`));
  const b = $('#srl-retry'); if (b) b.addEventListener('click', () => renderScreenLive(addr));
}
function srLiveIntro(addr, quota) {
  const q = quota || {}, left = q.limit != null ? Math.max(0, q.limit - q.used) : null;
  srLiveSet(srLiveBox(`<b>저장된 300개에 없는 주소</b>
    <p>최근 거래로 지금 판정합니다 · 보통 1~3분</p>
    <p style="margin:12px 0 0"><button class="btn" id="srl-start"${left === 0 ? ' disabled' : ''}>실시간 판정 시작</button></p>
    <p class="muted" style="font-size:12px">${q.limit != null ? `오늘 남은 횟수 ${nf(left)} / ${nf(q.limit)} (UTC 기준)` : '하루 판정 횟수 제한 있음'}</p>
    <details class="rules-d sr-tap"><summary>자세히</summary><p class="muted" style="font-size:12px">Alchemy 에서 이 주소의 송신·수신 최근 1,000건과 최근 거래 50건의 영수증을 받아, 300개 주소와 같은 코드로 점수·단계와 거래 근거(7개 근거)를 계산합니다. ${SR_LIVE_TIME}. 같은 날 같은 주소는 저장된 결과를 바로 보여 줍니다. 판정 시점의 블록까지 본 결과이며 확정 라벨이 아닙니다.</p></details>`));
  const b = $('#srl-start'); if (b) b.addEventListener('click', () => srLiveStart(addr));
}
function srLiveShow(res, cached) {
  clearInterval(srLiveTimer); srLiveTimer = 0;
  renderScreenAddr(res.screen_row, { ...res, cached });
}
function srLivePoll(addr, job, here) {
  const t0 = Date.now(), alive = () => location.hash === here;
  let misses = 0;
  srLiveSet(srLiveBox(`<b id="srl-step">판정 시작</b><p class="muted" id="srl-sec">${SR_LIVE_TIME}</p>`, true));
  clearInterval(srLiveTimer);
  srLiveTimer = setInterval(() => {
    if (!alive()) { clearInterval(srLiveTimer); srLiveTimer = 0; return; }
    const sec = Math.round((Date.now() - t0) / 1000), e = $('#srl-sec');
    if (e) e.textContent = `${sec}초 경과 · ${SR_LIVE_TIME}`;
    if (sec > 900) return srLiveError(addr, '판정이 15분 넘게 끝나지 않았습니다', true);
    fetch('/api/job/' + job).then(r => r.json()).then(j => {
      misses = 0;
      if (!alive()) return;
      if (j.status === 'done') srLiveShow(j.result, false);
      else if (j.status === 'error') j.error === '작업을 찾지 못했습니다' ? renderScreenLive(addr) : srLiveError(addr, j.error, true);
      else if (j.step && $('#srl-step')) $('#srl-step').textContent = j.step;
    }).catch(() => { if (++misses >= 4) srLiveError(addr, '판정 서버와 연결이 끊겼습니다', true); });
  }, 2500);
}
function srLiveStart(addr) {
  const here = location.hash;
  srLiveSet(srLiveBox('<b>판정 요청 중</b><p class="muted">주소 확인 (EOA 여부)</p>', true));
  fetch('/api/screen', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ address: addr }) })
    .then(r => r.json()).then(d => {
      if (location.hash !== here) return;
      if (d.status === 'done') return srLiveShow(d.result, d.cached);
      if (d.job) return srLivePoll(addr, d.job, here);
      srLiveError(addr, d.error || '판정을 시작하지 못했습니다', !d.contract && !d.quota);
    }).catch(() => location.hash === here && srLiveError(addr, '판정 서버에 연결하지 못했습니다', true));
}
function renderScreenLive(addr) {
  clearInterval(srLiveTimer); srLiveTimer = 0;
  document.title = `${short(addr)} · 실시간 판정 · Intent`;
  const here = location.hash;
  $('#main').innerHTML = srLiveShell(addr, srLiveBox('<b>판정 서버 확인 중</b>', true));
  srCopyBind();
  if (location.protocol === 'file:' || typeof fetch === 'undefined') return srLiveNoApi(addr);
  fetch('/api/screen/' + addr).then(r => r.json()).then(d => {
    if (location.hash !== here) return;
    if (!d || !d.status) return srLiveNoApi(addr);   // 판정 API 가 없는 서버 (예: 예전 서버의 {"error":"not found"})
    if (d.status === 'done') return srLiveShow(d.result, true);
    if (d.status === 'running' && d.job) return srLivePoll(addr, d.job, here);
    srLiveIntro(addr, d.quota);
  }).catch(() => location.hash === here && srLiveNoApi(addr));
}
