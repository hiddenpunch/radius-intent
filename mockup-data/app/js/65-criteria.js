/* ── 판정 기준 v2 사례 (data-pipeline/criteria_case_results.json 그대로) ── */
const CR = D.criteria;
const CASES = CR ? CR.cases.map((c, i) => ({ ...c, i, hashes: [...new Set(c.legs.map(l => l.tx_hash))] })) : [];
const frac = v => { if (v == null) return null; if (typeof v === 'number') return v; const [a, b] = String(v).split('/'); return b ? Number(a) / Number(b) : Number(a); };
const sig = x => Math.abs(x) >= 1e9 ? x.toExponential(3).replace(/e\+?(-?\d+)/, (_, e) => `×10<sup>${e}</sup>`) : Number(x.toPrecision(6)).toLocaleString('ko-KR', { maximumFractionDigits: 12 });
const ppct = x => x == null ? null : Math.abs(x) > 0 && Math.abs(x) < 1e-4 ? `${Number((x * 100).toPrecision(2))}%` : `${Number((x * 100).toPrecision(3))}%`;
const TOKENS = { '0x833589fcd6edb6e08f4c7c32d4f71b54bda02913': ['USDC', 6], '0x4200000000000000000000000000000000000006': ['WETH', 18] };
const CHAIN = { 1: 'Ethereum', 8453: 'Base' };
const txUrl = (chain, h) => chain === 1 ? `https://etherscan.io/tx/${h}` : scanTx(h);
const MKT = { 'eth:wpokt-weth:univ2': 'WPOKT/WETH · Uniswap V2', 'eth:wpokt-usdt:univ4': 'WPOKT/USDT · Uniswap V4', 'base:weth-pokt:univ3': 'WETH/POKT · Uniswap V3' };
const market = m => MKT[m] || `<a class="mono" href="${scanAddr(m)}" target="_blank" rel="noopener">${short(m)}</a>`;
const rawToken = unit => (/^(0x[0-9a-f]{40}) raw units$/.exec(unit || '') || [])[1];
const unitName = unit => { const t = rawToken(unit); return t ? (TOKENS[t] ? TOKENS[t][0] : `토큰 ${short(t)} 원시 단위`) : esc(unit || ''); };
function qty(v, unit) {
  const x = frac(v); if (x == null) return '<span class="muted">검증 대기</span>';
  const t = rawToken(unit);
  if (t && TOKENS[t]) return `${sig(x / 10 ** TOKENS[t][1])} ${TOKENS[t][0]}`;
  if (t) return `${sig(x)} <span class="muted">${short(t)} 원시 단위</span>`;
  return `${sig(x)} ${esc((unit || '').replace(/ \(.*\)$/, ''))}`;
}
const KINDS = { atomic_candidate: 'Atomic 후보', cross_chain_seed: '체인 간 후보', multi_swap_comparison: '일반 매매 비교 (단방향 분할)' };
const STATUS = { hold: '판단 보류', arbitrage_candidate: '아비트라지 후보', criteria_not_met: '기준 미충족' };
const RULE = { met: '수치 조건 충족', not_met: '수치 조건 미충족', pending: '수치 조건 검증 대기' };
const SCOPE = { atomic_candidate: '멘토가 Atomic 구조 확인 · 순수익·전략 검증 대기', cross_chain_seed: '수익원 분해 계산 완료', multi_swap_comparison: '해석한 스왑은 한 방향 · 일반 매매 여부 미확정' };
const caseName = c => c.kind === 'cross_chain_seed' ? 'POKT · Ethereum 매수 → Base 매도' : `${c.kind === 'atomic_candidate' ? 'Atomic' : '비교'} · ${short(c.hashes[0])}`;
const CHK = {
  link_window: ['연결 시간창', '매수·매도를 한 에피소드로 묶는 범위'],
  quantity_tolerance: ['연결 수량 차이', '|매수 합계 − 매도 합계| / 큰 쪽'],
  price_gap_share: ['가격차 성분 비중', '가격차 성분 / (|가격차| + |시간 변화|)'],
  trade_interval: ['대응 매수·매도 간 시간 간격', '토큰 보유 기간이 아니라 두 체결 사이 간격'],
  residual_position: ['잔여 포지션 비율', '대응되지 않은 수량 / 큰 쪽'],
  cost_coverage: ['가격차 성분 > 비용', '비용 = 가스비 − 실행 성분'],
  same_subject: ['같은 주체', '같은 주소 또는 같은 실행 컨트랙트'],
  same_asset: ['같은 자산', '체인 간이면 토큰 변환 관계 확인 필요'],
  candidate_link: ['복수 후보 연결', '시간·수량 모두 우세한 후보 선택 · 동률·상충은 보류'],
  opposite_sides_distinct_markets: ['서로 다른 시장에서 반대 매매', '한 시장에서 사고 다른 시장에서 팜'],
  alternative_explanations_reviewed: ['대안 설명 검토', '샌드위치·청산·다른 전략 배제'],
  cash_flows_reconciled: ['자금 흐름 대사', '수익이 실제 잔고 변화로 설명되는지'],
};
const CHK_SH = { link_window: '시간창', quantity_tolerance: '수량차', price_gap_share: '가격차 비중', trade_interval: '간격', residual_position: '잔여', cost_coverage: '비용', same_subject: '주체', same_asset: '자산', candidate_link: '후보 연결', opposite_sides_distinct_markets: '반대 매매', alternative_explanations_reviewed: '대안 검토', cash_flows_reconciled: '자금 대사' };
// 근거 상태는 사례별 판정 데이터에서 읽는다. 수치 통과와 근거 확인을 구분한다.
const evidenceChecks = c => Object.entries(c.decision.checks).filter(([, x]) => !('threshold' in x));
const ruleLabel = c => {
  const label = RULE[c.decision.rule_status];
  if (c.decision.rule_status !== 'met') return label;
  const checks = evidenceChecks(c);
  if (checks.some(([, x]) => x.passed === false)) return `${label} · 근거 조건 미충족`;
  return checks.some(([, x]) => x.passed == null) ? `${label} · 근거 검사 남음` : label;
};
const evidenceSummary = c => evidenceChecks(c)
  .filter(([, x]) => x.passed !== true)
  .map(([k, x]) => `${CHK[k][0]}: ${x.passed === false ? '미충족' : '검증 대기'}`).join(' · ');
const PNL_CHECKS = new Set(['price_gap_share', 'cost_coverage']);
const noRound = c => c.metrics.matched_quantity === '0';
function chkState(c, k) {
  const x = c.decision.checks[k];
  if (!x) return 'na';
  if (x.passed === true) return 'pass';
  if (x.passed === false) return 'fail';
  return noRound(c) && PNL_CHECKS.has(k) ? 'na' : 'pending';
}
const STATE = { pass: ['통과', 'k'], fail: ['미충족', 'r'], pending: ['검증 대기', 'o'], na: ['해당 없음', ''] };
const stateFlag = s => `<span class="flag ${STATE[s][1]}">${STATE[s][0]}</span>`;
function chkVal(c, k) {
  const x = c.decision.checks[k];
  if (!x) return ['–', '복수 후보 비교 대상 아님'];
  if (chkState(c, k) === 'na') return ['–', '왕복 매칭 수량 0'];
  if (!('threshold' in x)) return [x.value == null ? '–' : x.value ? '예' : '아니오', '근거 확인 필요'];
  if (k === 'link_window' || k === 'trade_interval') return [x.value == null ? '–' : `${x.value}초`, `≤ ${x.threshold}초`];
  if (k === 'cost_coverage') return [x.value == null ? '–' : qty(x.value, c.pnl_unit), x.threshold == null ? '비용 미산출' : `> ${qty(x.threshold, c.pnl_unit)}`];
  return [x.value == null ? '–' : ppct(frac(x.value)), `${x.operator === '>=' ? '≥' : '≤'} ${ppct(frac(x.threshold))}`];
}
const statusTag = c => `<span class="tag${c.decision.status === 'hold' ? ' pending' : ''}">${STATUS[c.decision.status] || esc(c.decision.status)}</span>`;
const pnl = (c, k) => noRound(c) ? '<span class="muted">해당 없음</span>' : qty(c.metrics[k] ?? c.decision[k], c.pnl_unit);
const flowOf = c => {
  const b = c.legs.filter(l => l.side === 'buy').length, s = c.legs.length - b;
  return b && s ? `매수 ${b} · 매도 ${s} (반대 방향 왕복)` : `${b ? '매수' : '매도'} ${b || s}건 · 한 방향`;
};

// 근거 거래의 블록·원문 로그: 증거 DB 내보내기(criteria_case_inputs.json 의 transactions·transfers·swaps)에서 찾는다. 없으면 미관측.
const CI = D.criteriaInputs || {};
const ciMiss = '<span class="muted">미관측</span>';
const ciTx = (chain, h) => (CI.transactions || []).find(t => t.chain_id === chain && t.hash === h);
const ciUtc = sec => sec == null ? ciMiss : `${new Date(sec * 1000).toISOString().slice(0, 19).replace('T', ' ')} UTC`;
function ciLog(l, i) {
  const tr = (CI.transfers || []).find(x => x.chain_id === l.chain_id && x.tx_hash === l.tx_hash && x.log_index === i);
  const sw = (CI.swaps || []).find(x => x.chain_id === l.chain_id && x.tx_hash === l.tx_hash && x.log_index === i);
  const amt = (v, t) => qty(v, `${t} raw units`);
  if (tr) return `<div>로그 #${i} · Transfer ${amt(tr.amount_raw, tr.token)} <span class="muted mono" style="font-size:11px">${short(tr.sender)} → ${short(tr.recipient)}</span></div>`;
  if (sw) return `<div>로그 #${i} · Swap ${amt(sw.amount_in_raw, sw.token_in)} → ${amt(sw.amount_out_raw, sw.token_out)} <span class="muted mono" style="font-size:11px">풀 ${short(sw.pool)}</span></div>`;
  return `<div>로그 #${i} · 내용 ${ciMiss}</div>`;
}
function legsTable(c) {
  const quote = l => l.value != null ? qty(l.value, c.pnl_unit) : qty(l.quote_amount_raw, `${l.quote_token} raw units`);
  const block = l => { const t = ciTx(l.chain_id, l.tx_hash); return t ? `#${nf(t.block_number)}<div class="muted" style="font-size:11px">블록 안 ${nf(t.tx_index)}번째</div>` : ciMiss; };
  return `<div class="xscroll"><table class="tbl"><thead><tr><th>체인</th><th>거래</th><th>역할</th><th>시장</th><th style="text-align:right">수량</th><th style="text-align:right">대가</th><th>시각 (UTC)</th><th>블록</th><th>근거 로그 (원문 위치·수량)</th></tr></thead><tbody>
  ${c.legs.map(l => `<tr><td>${CHAIN[l.chain_id] || l.chain_id}</td><td><a class="mono" href="${txUrl(l.chain_id, l.tx_hash)}" target="_blank" rel="noopener">${short(l.tx_hash)}</a></td><td><span class="flag${l.side === 'buy' ? ' k' : ''}">${l.side === 'buy' ? '매수' : '매도'}</span></td><td>${market(l.market)}</td><td class="num" style="text-align:right">${qty(l.quantity, c.quantity_unit)}</td><td class="num" style="text-align:right">${quote(l)}</td><td class="tm">${ciUtc(l.time)}</td><td class="num">${block(l)}</td><td style="font-size:12px">${l.source_log_indices.length ? l.source_log_indices.map(i => ciLog(l, i)).join('') : ciMiss}</td></tr>`).join('')}
  </tbody></table></div><p class="note" style="margin:6px 0 0">블록·로그 내용은 <span class="mono">data-pipeline/criteria_case_inputs.json</span>(증거 DB 내보내기)의 거래·전송·스왑 기록입니다. 로그 #은 체인의 로그 인덱스이며 거래 링크(BaseScan·Etherscan)의 로그 탭에서 같은 번호를 찾을 수 있습니다.</p>`;
}
function checksTable(c) {
  return `<table class="rules">${Object.keys(CHK).filter(k => k in c.decision.checks).map(k => { const [v, th] = chkVal(c, k); return `<tr style="cursor:default"><td style="width:84px;padding-top:10px">${stateFlag(chkState(c, k))}</td><td><div class="nm">${CHK[k][0]}</div><div class="th">${CHK[k][1]}</div></td><td class="val">${v}<div class="th">${th}</div></td></tr>`; }).join('')}</table>`;
}
function observations(c) {
  const o = c.observations, out = [];
  if (o.same_asset_verification) {
    const v = o.same_asset_verification;
    const txs = v.transactions;
    const history = v.proxy_history;
    if (history) {
      const points = [...new Set(history.snapshots.map(r => `${CHAIN[r.chain_id]} #${r.block}`))];
      out.push(['프록시 구현 확인 시점', `${history.status === 'observed' ? '기록된 블록 조회 완료' : '일부 조회 검증 대기'}<br>${points.map(esc).join(' · ')}<br><span class="muted">각 블록 종료 시점 · 현재 구현 또는 구간 전체의 무변경을 뜻하지 않음</span>`]);
      for (const [role, label] of [['xpokt', 'xPOKT 구현'], ['adapter', '브리지 어댑터 구현']]) {
        const entries = history.snapshots.filter(r => r.role === role && r.status === 'observed');
        const impls = [...new Set(entries.map(r => r.implementation))];
        out.push([label, `${impls.map(a => `<span class="mono" style="overflow-wrap:anywhere">${esc(a)}</span>`).join('<br>') || '검증 대기'}<br><span class="muted">${history.runtime_equal_at_observed_blocks[role] ? '조회한 블록·양 체인에서 구현 런타임 코드 일치' : '구현 코드 일치 미확인'} · 구현 소스 감사는 별도</span>`]);
      }
    }
    out.push(['동일 자산 관계', `${stateFlag(v.same_asset === true ? 'pass' : 'pending')} WPOKT ↔ Ethereum POKT ↔ Base POKT`]);
    if (txs) out.push(['변환·브리지 근거', `Lockbox 입금 기록 149,994 POKT · <a class="mono" href="${txUrl(1, txs.lockbox)}" target="_blank" rel="noopener">${short(txs.lockbox)}</a><br>200,000 POKT 소각 → 발행 · <a class="mono" href="${txUrl(1, txs.source)}" target="_blank" rel="noopener">Ethereum ${short(txs.source)}</a> → <a class="mono" href="${txUrl(8453, txs.destination)}" target="_blank" rel="noopener">Base ${short(txs.destination)}</a><br><span class="muted">자산 관계 확인용 후속 거래 · 이전 매도의 직접 자금 연결은 아님</span>`]);
  }
  if (o.mentor_confirmation) out.push(['외부 검토', `멘토가 영수증·이벤트로 Atomic 거래임을 확인 <span class="muted">(${esc(o.mentor_confirmation.source)})</span>`]);
  if (o.pre_trade_marginal_gap_bps) out.push(['거래 직전 풀 간 가격차', `${nf(frac(o.pre_trade_marginal_gap_bps), 1)}bp <span class="muted">· 수수료·가스비 차감 전</span>`]);
  if (o.execution_price_gap_bps) out.push(['체결 단가 차이 (16초 간격)', `${nf(frac(o.execution_price_gap_bps), 1)}bp <span class="muted">· 두 거래의 실제 체결가 비교</span>`]);
  if (o.reference_price_gaps) out.push(['같은 시점 시장 간 가격차', o.reference_price_gaps.map(g => `${kst(new Date(g.time * 1000).toISOString().slice(0, 19)).slice(11, 19)} KST · ${MKT[g.market_a] || esc(g.market_a)} 매수 → Base 매도 <b>${nf(frac(g.buy_a_sell_b_bps), 1)}bp</b>`).join('<br>') + '<br><span class="muted">수수료 반영 한계가격 기준 · 해당 수량 전부를 그 가격에 거래할 수 있었다는 뜻은 아님</span>']);
  if (o.settlement_token_deltas_raw) for (const [who, d] of Object.entries(o.settlement_token_deltas_raw)) out.push(['실행 컨트랙트 토큰 변화', Object.entries(d).map(([t, v]) => `${qty(v, `${t} raw units`)}`).join(', ') + ` <span class="muted">· ${short(who)} · 송신자 순수익과 다름</span>`]);
  if (o.gas_cost_eth != null) out.push(['가스비', `${sig(frac(o.gas_cost_eth))} ETH`]);
  if (o.sandwich_screen) { const s = o.sandwich_screen; out.push(['샌드위치 검사 (같은 블록)', `${s.matches.length ? `<b>${s.matches.length}건 일치</b>` : '일치 없음'} · 스왑 ${s.swaps_checked}개 확인 · 블록 ${nf(s.block_number)} <span class="muted">· 다른 지갑·다른 블록은 미검증</span>`]); }
  if (o.additional_event_topics && o.additional_event_topics.length) out.push(['이름 미식별 이벤트', `${o.additional_event_topics.length}개 · ${[...new Set(o.additional_event_topics.map(e => short(e.emitter)))].join(', ')} <span class="muted">· 자금 흐름 설명 여부는 별도 항목</span>`]);
  return out;
}
// 후보 선택을 사용자 말로: candidate_link True/False/None 과 selection_reason 을 같은 세 단어로 옮긴다.
const LINK_WORD = { true: ['선택됨', 'k'], false: ['다른 후보가 더 가까워 탈락', 'r'], null: ['엇갈려서 보류', 'o'] };
const candWord = x => LINK_WORD[x.selected ? true : x.selection_reason === 'alternative_selected' ? false : null];
const linkFlag = ([t, cls]) => `<span class="flag ${cls}">${t}</span>`;
// 통과로 확인되지 않은 조건(미충족·검증 대기)이 보류 사유다. '해당 없음'은 사유가 아니다.
function holdReasons(c) {
  return Object.keys(CHK).filter(k => k in c.decision.checks && ['fail', 'pending'].includes(chkState(c, k))).map(k => {
    const x = c.decision.checks[k], s = chkState(c, k), numeric = 'threshold' in x;
    if (k === 'candidate_link') return { k, s, text: `${CHK[k][0]}: ${LINK_WORD[x.passed][0]}` };
    if (!numeric) return { k, s, text: `${CHK[k][0]}: ${s === 'fail' ? '근거 조건 미충족' : '근거 검증 대기'}` };
    const [v, th] = chkVal(c, k);
    return { k, s, text: `${CHK[k][0]}: ${s === 'fail' ? `수치 조건 미충족 (${v}, 기준 ${th})` : `수치 검증 대기 (${k === 'cost_coverage' && x.threshold == null ? '비용 미산출' : x.value == null ? '값 미산출' : '기준 미산출'})`}` };
  });
}
const NEXT = {
  link_window: '두 거래의 체결 시각을 다시 확인해 연결 시간창 안인지 본다.',
  trade_interval: '두 거래의 체결 시각을 다시 확인해 연결 시간창 안인지 본다.',
  quantity_tolerance: '매수·매도 수량이 맞지 않는 부분이 관측 범위 밖 다른 거래에서 정리됐는지 찾는다.',
  residual_position: '매수·매도 수량이 맞지 않는 부분이 관측 범위 밖 다른 거래에서 정리됐는지 찾는다.',
  price_gap_share: '거래 직전 풀 가격(동적 수수료 포함)을 확보해 가격차 성분을 계산한다.',
  cost_coverage: '가스비·수수료를 같은 단위로 산출해 가격차 성분과 비교한다.',
  same_subject: '두 거래의 송신자나 실행 컨트랙트가 같은 주체인지 확인한다.',
  same_asset: '체인 간 토큰 변환 관계(Lockbox·브리지 기록)를 확인한다.',
  opposite_sides_distinct_markets: '반대 방향 매매가 관측 범위 밖에 있는지 확인한다. 한 방향 매매만으로 일반 매매라고 단정하지 않는다.',
  alternative_explanations_reviewed: '주변 거래에서 샌드위치·청산·다른 전략 같은 대안 설명을 검토한다.',
  cash_flows_reconciled: '가스비·정산 컨트랙트까지 포함한 실제 잔고 변화로 손익이 설명되는지 대사한다.',
};
const NEXT_LINK = { false: '선택된 다른 후보 쪽 연결을 기준으로 이 사례를 다시 본다.', null: '시간과 수량이 엇갈린 후보를 가를 추가 근거를 찾는다.' };
const nextSteps = c => [...new Set(holdReasons(c).map(r => r.k === 'candidate_link' ? NEXT_LINK[c.decision.checks[r.k].passed] : NEXT[r.k]))];
const reasonList = items => items.length ? `<ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7">${items.map(x => `<li>${x}</li>`).join('')}</ul>` : '<p class="note" style="margin:0">없음</p>';
const holdTitle = c => c.decision.status === 'hold' ? '판단 보류인 이유' : `판단 보류 아님 · ${STATUS[c.decision.status] || esc(c.decision.status)}`;
function holdPanels(c) {
  const rs = holdReasons(c);
  return `<div class="cols half" style="margin-top:16px">
    <section class="pn"><div class="pn-h"><h3>보류 사유</h3><p>${holdTitle(c)}</p></div><div class="pn-b"><p class="note" style="margin:0 0 8px">${ruleLabel(c)}</p>${reasonList(rs.map(r => `${stateFlag(r.s)} ${r.text}`))}</div></section>
    <section class="pn"><div class="pn-h"><h3>다음에 확인할 것</h3><p>보류 사유별</p></div><div class="pn-b">${reasonList(nextSteps(c).map(esc))}</div></section>
  </div>`;
}
// 후보 이름: 이 사례가 연결한 거래쌍을 A, 나머지를 B, C… 순서로 붙인다.
function candidateNames(c) {
  const sel = c.observations.candidate_selection, own = new Set(c.legs.map(l => `${l.chain_id}:${l.tx_hash.toLowerCase()}`));
  const key = x => x.transactions.map(([ch, h]) => `${ch}:${h.toLowerCase()}`);
  const mine = sel.candidates.findIndex(x => key(x).length === own.size && key(x).every(k => own.has(k)));
  const order = mine < 0 ? sel.candidates : [sel.candidates[mine], ...sel.candidates.filter((_, i) => i !== mine)];
  return new Map(order.map((x, i) => [x, String.fromCharCode(65 + i)]));
}
function decisionFlow(c) {
  const sel = c.observations.candidate_selection;
  if (!sel) return '';
  const names = candidateNames(c), rest = holdReasons(c).filter(r => r.k !== 'candidate_link'), chosen = [...names].find(([x]) => x.selected);
  const steps = [...names].map(([x, n]) => `<li>후보 ${n} · ${x.transactions.map(([ch, h]) => `${CHAIN[ch]} ${short(h)}`).join(' → ')} · 간격 ${x.interval_seconds}초 · 수량 차이 ${ppct(frac(x.quantity_error_ratio))} → ${linkFlag(candWord(x))}</li>`);
  steps.push(`<li>${rest.length ? `남은 근거: ${rest.map(r => esc(CHK[r.k][0])).join(' · ')}` : '남은 근거 없음'} → ${statusTag(c)}</li>`);
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>판정 흐름</h3><p>후보 선택 → 남은 근거 → 최종</p></div><div class="pn-b"><ol style="margin:0;padding-left:20px;font-size:13.5px;line-height:1.9">${steps.join('')}</ol>
  <p class="note">${chosen ? `<b>후보 ${chosen[1]} 선택은 실제 차익거래 확정이 아닙니다.</b> 이 매도와 시간·수량이 더 가까운 매수를 고른 것일 뿐이며, 남은 근거가 확인되기 전까지 판단 보류입니다.` : '<b>선택된 후보가 없습니다.</b> 연결이 정해지지 않아 판단 보류입니다.'}</p></div></section>`;
}
const kvRows = rows => `<table class="rules">${rows.map(([k, v]) => `<tr style="cursor:default"><td style="width:170px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>`;

function candidatePanel(c) {
  const selection = c.observations.candidate_selection;
  if (!selection) return '';
  const reasons = { only_candidate: '유일 후보', closer_in_time_and_quantity: '시간·수량 모두 우세', alternative_selected: '더 가까운 후보 선택', ambiguous: '동률·상충 또는 거래 중복 · 검증 대기' };
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>연결 후보 비교</h3><p>제보된 매수 2건·매도 1건 비교 · 시간창 ${selection.window_seconds}초 · 수량 오차 ${ppct(frac(selection.quantity_tolerance))}</p></div><div class="pn-b"><div class="xscroll"><table class="tbl"><thead><tr><th>후보</th><th>후보 거래</th><th>매수 / 매도</th><th>간격</th><th>수량 차이</th><th>잔여 3%</th><th>선택 결과</th></tr></thead><tbody>
  ${[...candidateNames(c)].map(([x, n]) => `<tr><td><b>${n}</b></td><td>${x.transactions.map(([chain, h]) => `<a class="mono" href="${txUrl(chain,h)}" target="_blank" rel="noopener">${CHAIN[chain]} ${short(h)}</a>`).join('<br>')}</td><td>${qty(x.bought_quantity,c.quantity_unit)}<br>${qty(x.sold_quantity,c.quantity_unit)}</td><td>${x.interval_seconds}초</td><td>${ppct(frac(x.quantity_error_ratio))}</td><td>${x.residual_within_limit ? '통과' : '미충족'}</td><td>${linkFlag(candWord(x))}<div class="muted">${esc(reasons[x.selection_reason])}</div></td></tr>`).join('')}
  </tbody></table></div><p class="note">시간·수량이 함께 더 가까운 후보만 선택합니다. 두 기준이 상충하거나 동률이면 보류하며, 같은 거래를 중복 선택하지 않습니다. 선택은 동일 전략의 확정이나 7일 전체 탐색 결과가 아닙니다.</p></div></section>`;
}

function renderCriteriaCase(c) {
  document.title = `${caseName(c)} · 판정 근거 · Intent`;
  const m = c.metrics;
  $('#main').innerHTML = `<div class="ent-k">판정 기준 v2 사례</div>
  <div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px">${icTx}</span><div><h1>${esc(caseName(c))}</h1><div class="sub">${KINDS[c.kind]} · ${esc(SCOPE[c.kind])}</div></div></div><div>${statusTag(c)} <span class="chip">${ruleLabel(c)}</span></div></div>
  ${evidenceSummary(c) ? `<p class="note"><b>근거 확인 상태</b> · ${esc(evidenceSummary(c))}</p>` : ''}
  ${decisionFlow(c)}
  ${holdPanels(c)}
  <div class="kpis"><div class="kpi"><span>대응 매수·매도 간격</span><b>${m.trade_interval_seconds}<small>초</small></b></div><div class="kpi"><span>매칭 수량</span><b style="font-size:15px">${qty(m.matched_quantity, c.quantity_unit)}</b></div><div class="kpi"><span>잔여 포지션</span><b style="font-size:15px">${qty(m.residual_position_quantity, c.quantity_unit)}</b></div><div class="kpi"><span>총손익 (가스비 전)</span><b style="font-size:15px">${pnl(c, 'gross_pnl')}</b></div><div class="kpi"><span>순손익 (가스비 후)</span><b style="font-size:15px">${pnl(c, 'matched_net_pnl')}</b></div></div>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>연결한 거래와 역할</h3><p>${flowOf(c)} · 수량 단위 ${unitName(c.quantity_unit)}</p></div><div class="pn-b" style="padding-top:8px">${legsTable(c)}</div></section>
  ${candidatePanel(c)}
  <div class="cols half" style="margin-top:16px">
    <section class="pn"><div class="pn-h"><h3>조건별 결과</h3><p>임계값은 모두 초기 탐색값</p></div><div class="pn-b">${checksTable(c)}</div></section>
    <div class="stack">
      <section class="pn"><div class="pn-h"><h3>수익원 분해</h3><p>단위 ${unitName(c.pnl_unit) || '해당 없음'}</p></div><div class="pn-b">${kvRows([
        ['시장 간 가격차 성분', pnl(c, 'price_gap_pnl')], ['시간 경과 성분', pnl(c, 'time_pnl')], ['실행 성분 (가격 충격 등)', pnl(c, 'execution_pnl')], ['합계', pnl(c, 'gross_pnl')],
        ['미대응 매수 / 매도', `${qty(m.unmatched_buy_quantity, c.quantity_unit)} / ${qty(m.unmatched_sell_quantity, c.quantity_unit)}`]])}</div></section>
      <section class="pn"><div class="pn-h"><h3>관측·계산 근거</h3><p>체인 데이터에서 읽거나 계산한 값 · 외부 검토는 출처 표시</p></div><div class="pn-b">${kvRows(observations(c))}</div></section>
      <section class="pn"><div class="pn-h"><h3>추정·제약 · 남은 검증</h3><p>판단 보류 사유</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">${c.limitations.map(x => `<li>${esc(x.replace('일반 매매 정답은', '일반 매매 여부는'))}</li>`).join('')}</ul></div></section>
    </div>
  </div>
  <p class="note">출처: <span class="mono">data-pipeline/criteria_case_results.json</span> (${esc(CR.criteria_version)}). ${esc(CR.note.replace('정답 라벨', '확정 라벨'))} <a href="#/criteria">사례 목록 →</a>${typeof vfRelated !== 'undefined' && vfRelated(c.case_id).length ? ` · <a href="#/verify/${esc(c.case_id)}">이 사례의 검증 ${vfRelated(c.case_id).length}건 (기대값 ↔ 출력) →</a>` : ''}</p>`;
}

function renderCriteriaList(ai, bi) {
  document.title = '판정 사례 · Intent';
  const keys = Object.keys(CHK);
  const A = CASES[ai] || CASES.find(c => c.kind === 'cross_chain_seed'), B = CASES[bi] || CASES.find(c => c.kind === 'multi_swap_comparison');
  const opt = sel => CASES.map(c => `<option value="${c.i}"${c === sel ? ' selected' : ''}>${esc(caseName(c))}</option>`).join('');
  const row = (label, f) => `<tr><td class="nm" style="white-space:nowrap">${label}</td><td>${f(A)}</td><td>${f(B)}</td></tr>`;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>판정 사례</h1><div class="sub">사례 ${CASES.length}건에 같은 판정 기준 v2를 적용한 결과 · 확정 라벨이 아니라 검토용</div></div></div></div>
  <section class="pn" style="margin-top:20px"><div class="xscroll"><table class="cmp"><thead><tr><th>사례</th><th>최종</th>${keys.map(k => `<th style="text-align:center" title="${esc(CHK[k][0])}">${CHK_SH[k]}</th>`).join('')}</tr></thead><tbody>
  ${CASES.map(c => `<tr><td><a class="who" href="#/criteria/${c.i}"><span class="dotic" style="width:28px;height:28px">${icTx}</span><div><b>${esc(caseName(c))}</b><span>${KINDS[c.kind]}</span></div></a></td><td>${statusTag(c)}<div class="v">${ruleLabel(c)}</div>${evidenceSummary(c) ? `<div class="v">${esc(evidenceSummary(c))}</div>` : ''}</td>${keys.map(k => `<td class="c" data-tip="${esc(CHK[k][0])}\n${esc(STATE[chkState(c, k)][0])}">${stateFlag(chkState(c, k)).replace(/>[^<]*</, '>' + { pass: '●', fail: '✕', pending: '?', na: '–' }[chkState(c, k)] + '<')}</td>`).join('')}</tr>`).join('')}
  </tbody></table></div></section>
  <p class="note">● 통과 · ✕ 미충족 · ? 검증 대기 · – 해당 없음. 수치 조건을 통과해도 근거 검사가 남아 있으면 <b>판단 보류</b>입니다. 한 방향 사례가 미충족이어도 일반 매매로 확정하지 않습니다.</p>
  <section style="margin-top:22px">${secHead('나란히 비교', '같은 기준, 다른 자금 흐름')}
  <div class="pn"><div class="xscroll"><table class="cmp" style="min-width:720px"><thead><tr><th style="width:170px"></th><th><select id="cmp-a">${opt(A)}</select></th><th><select id="cmp-b">${opt(B)}</select></th></tr></thead><tbody>
    ${row('유형', c => KINDS[c.kind])}
    ${row('거래', c => c.legs.map(l => `<a class="mono" href="${txUrl(l.chain_id, l.tx_hash)}" target="_blank" rel="noopener">${CHAIN[l.chain_id]} ${short(l.tx_hash)}</a>`).filter((x, i, a) => a.indexOf(x) === i).join('<br>'))}
    ${row('자금 흐름', c => `${flowOf(c)}<br>${c.legs.map(l => `<span class="flag${l.side === 'buy' ? ' k' : ''}">${l.side === 'buy' ? '매수' : '매도'}</span> ${market(l.market)}`).join('<br>')}`)}
    ${row('대응 매수·매도 간격', c => `${c.metrics.trade_interval_seconds}초`)}
    ${row('매칭 / 잔여 수량', c => `${qty(c.metrics.matched_quantity, c.quantity_unit)} / ${qty(c.metrics.residual_position_quantity, c.quantity_unit)}`)}
    ${row('가격차 성분', c => pnl(c, 'price_gap_pnl'))}
    ${row('총손익 (가스비 전)', c => pnl(c, 'gross_pnl'))}
    ${keys.map(k => row(CHK[k][0], c => `${stateFlag(chkState(c, k))} <span class="v">${chkVal(c, k)[0]}</span>`)).join('')}
    ${row('수치 조건', c => ruleLabel(c))}
    ${row('연결 후보', c => c.observations.candidate_selection ? `${c.observations.candidate_selection.candidates.length}개 중 ${c.observations.candidate_selection.selected_count}개 선택 · 동일 전략 확정 아님` : '별도 후보 비교 없음')}
    ${row('근거 확인 상태', c => esc(evidenceSummary(c) || '근거 조건 통과'))}
    ${row('보류 사유', c => `<span class="v">${holdReasons(c).map(r => r.text).join('<br>') || '없음'}</span>`)}
    ${row('다음에 확인할 것', c => `<span class="v">${nextSteps(c).map(esc).join('<br>') || '없음'}</span>`)}
    ${row('최종', c => `${statusTag(c)} <a href="#/criteria/${c.i}">상세 →</a>`)}
    ${row('남은 검증', c => `<span class="v">${c.limitations.slice(0, 3).map(x => esc(x.replace('일반 매매 정답은', '일반 매매 여부는'))).join('<br>')}</span>`)}
  </tbody></table></div></div></section>`;
  const go = () => { location.hash = `/criteria/vs/${$('#cmp-a').value}/${$('#cmp-b').value}`; route.keepScroll = true; };
  $('#cmp-a').addEventListener('change', go); $('#cmp-b').addEventListener('change', go);
}
const criteriaByHash = h => CASES.find(c => c.hashes.includes((h || '').toLowerCase()));
