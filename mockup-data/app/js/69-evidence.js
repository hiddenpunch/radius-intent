/* ── 직접 근거 검증기 (mockup-data/direct_evidence.json 그대로 · 저장된 결과 조회, 새 분석 아님) ──
   거래 한 건씩 영수증 로그로 아비트라지 구조를 확인한 결과다. 정답 라벨이 아니다. */
const DE = D.direct;
const DE_EVAL = D.answerEval;
const DE_STATUS = { arbitrage_validated: '아비트라지 검증', liquidation: '청산', lp_redemption: 'LP 회수', hold: '보류', not_arbitrage: '비아비트라지' };
const DE_STATUS_ORDER = ['arbitrage_validated', 'liquidation', 'lp_redemption', 'hold', 'not_arbitrage'];
// 7개 근거의 쉬운 설명 (한 줄). 이름은 67-screen.js 의 SR_GATE 와 같다.
const DE_GATE_NAME = { successful_execution: '실행 성공', distinct_markets: '서로 다른 시장', same_asset_quantity: '같은 자산·수량',
  complete_cash_flow: '전체 자금 흐름', net_profit: '순수익', price_gap_source: '가격차 수익원', alternatives: '대안 설명' };
const DE_GATE_TEXT = {
  successful_execution: '거래가 실패하지 않고 끝까지 실행됐습니다.',
  distinct_markets: '서로 다른 두 곳 이상의 거래 풀(시장)을 거쳤습니다.',
  same_asset_quantity: '출발한 토큰으로 돌아왔고, 다른 토큰이 남지 않았습니다.',
  complete_cash_flow: '이 거래에서 오간 모든 토큰·ETH 이동을 설명할 수 있습니다.',
  net_profit: '가스비를 빼고도 남는 돈이 있습니다.',
  price_gap_source: '이익이 시장 사이의 가격 차이에서 나왔습니다.',
  alternatives: '청산·플래시론·유동성 회수 같은 다른 설명이 없습니다.',
};
const DE_GATE_ST = { met: ['충족', 'k'], pending: ['확인 대기', 'o'], not_met: ['미충족', 'r'], alternative_observed: ['대안 정황 있음', 'r'] };
// 보류·비아비트라지 사유 코드의 쉬운 설명
const DE_REASON = {
  no_token_movement: '토큰 이동 없음',
  undecoded_swaps_or_events: '해석하지 못한 스왑·이벤트가 있음',
  no_closed_cycle: '출발한 토큰으로 돌아오는 순환 없음',
  no_swap: '스왑 없음',
  gain_closes_outside_swaps_via_liquidity_redemption: '이득이 스왑 밖 유동성 회수로 닫힘',
  lp_redemption: 'LP 회수',
  liquidation_event: '청산 이벤트',
};
const deReason = r => {
  if (DE_REASON[r]) return DE_REASON[r];
  const m = /^(\w+):(\w+)$/.exec(r);
  return m && DE_GATE_NAME[m[1]] && DE_GATE_ST[m[2]] ? `${DE_GATE_NAME[m[1]]}: ${DE_GATE_ST[m[2]][0]}` : String(r);
};
const deReasons = list => list.length ? list.map(([r, n]) => `${esc(deReason(r))} ${nf(n)}건`).join(' · ') : '<span class="muted">없음</span>';
const deMiss = '<span class="muted">미관측</span>';
const DE_TOK = {};  // 실시간 판정 결과의 토큰 기호 (67-screen.js renderScreenAddr 가 채운다)
const deTok = a => a == null ? deMiss : ((DE_TOK[a] || (DE && DE.tokens[a]) || {}).symbol) || short(a);
const deTokHtml = a => `<a href="${scanAddr(a)}" target="_blank" rel="noopener" class="mono" title="${esc(a)}">${esc(deTok(a))}</a>`;
const deMarket = a => `<a class="mono" href="${scanAddr(a)}" target="_blank" rel="noopener">${short(a)}</a>`;
const deUtc = t => t ? `${String(t).replace('T', ' ').replace(/(\.\d+)?Z$/, '')} UTC` : deMiss;
const deCounts = c => DE_STATUS_ORDER.map(s => `${DE_STATUS[s]} ${nf(c[s] || 0)}`).join(' · ');
const dePct = v => v == null || !isFinite(v) ? deMiss : `${Number((v * 100).toFixed(1))}%`;

// 순환: 출발 토큰에서 시작해 스왑마다 받은 토큰을 이어 적는다 (예: USDC → AXIS → USDC)
function deCycleTokens(ep) {
  const c = ep.cycle;
  return c.start_token ? [c.start_token, ...c.legs.map(l => l.token_out)] : [];
}
// 순이익 요약: 단위(시작 토큰)와 값. 소수 자릿수를 모르면 원시 단위 그대로 둔다.
function deMoney(ep) {
  const m = ep.money, u = m.unit ? esc(m.unit) : deMiss;
  const v = x => x == null ? deMiss : m.decimals == null ? `${esc(x)} <span class="muted">원시 단위</span>` : `${esc(x)} ${u}`;
  return { gain: v(m.gain), gas: v(m.gas), net: v(m.net), gasEth: m.gas_eth == null ? deMiss : `${esc(m.gas_eth)} ETH` };
}
function deGatesHtml(ep) {
  return `<table class="rules">${ep.gates.map(g => {
    const st = DE_GATE_ST[g.status] || [esc(g.status), ''];
    const loc = g.log_indices.length ? `로그 #${g.log_indices.map(esc).join(', #')}` : g.rpc_sources ? '노드 조회 값' : '거래 영수증';
    return `<tr style="cursor:default"><td style="width:96px;padding-top:10px"><span class="flag ${st[1]}">${st[0]}</span></td><td><div class="nm">${DE_GATE_NAME[g.id] || esc(g.id)}</div><div class="th">${DE_GATE_TEXT[g.id] || ''}</div><div class="muted" style="font-size:11.5px;margin-top:2px;word-break:break-all">${esc(g.detail || '')} · 근거 위치 ${loc}${g.rpc_sources ? ` (+ 노드 조회 ${g.rpc_sources}건)` : ''}</div></td></tr>`;
  }).join('')}</table>`;
}
// src: 흐름 그래프 자료 파일 (있으면 펼칠 때 표 위에 그래프)
function deEpisodeHtml(ep, open, src) {
  const mo = deMoney(ep), path = deCycleTokens(ep).map(deTokHtml).join(' → ');
  return `<details class="rules-d"${open ? ' open' : ''}${src ? ` data-fg-src="${esc(src)}" data-fg-tx="${esc(ep.tx)}"` : ''}><summary>${esc(DE_STATUS[ep.status] || ep.status)} · <a class="mono" href="${scanTx(ep.tx)}" target="_blank" rel="noopener">${short(ep.tx)}</a> · 블록 #${nf(ep.block)} · ${deUtc(ep.time)}</summary>
    ${src ? '<div class="fg-slot" style="margin-top:10px"></div>' : ''}<table class="rules" style="margin-top:8px">${[
      ['순환', path || deMiss],
      ['거친 시장', ep.cycle.markets.length ? ep.cycle.markets.map(deMarket).join(' → ') : deMiss],
      ['순증가', mo.gain], ['가스', `${mo.gas} <span class="muted">(${mo.gasEth})</span>`], ['가스 뺀 순이익', `<b>${mo.net}</b>`],
      ['플래시론 사용', ep.flash_loan ? '예' : '아니오']].map(([k, v]) => `<tr style="cursor:default"><td style="width:120px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>
    <div class="muted" style="font-size:12px;margin:10px 0 2px">7개 근거 · 로그 #은 거래 영수증의 로그 번호</div>${deGatesHtml(ep)}</details>`;
}
const DE_EP_SHOW = 3;
// 주소 상세 화면의 '거래 근거' 구역. x·n 을 주면(실시간 판정) 저장된 300개 대신 그 결과를 쓴다.
// fg: 흐름 그래프 자료가 있는가 (저장된 300개는 D.flows, 실시간은 결과의 flows). 있으면 검증 거래마다 그래프, 그 밖의 거래는 접힌 목록
function deAddressSection(addr, x = DE && DE.addresses[String(addr).toLowerCase()], n = DE && DE.meta.n_per_target, fg = !!D.flows) {
  if (!x) return '';
  const eps = x.episodes, src = fg ? fgAddrPath(addr) : null, head = `<p style="margin:0 0 8px;font-size:13.5px">이 주소의 최근 거래 ${nf(x.transactions)}건을 검사했습니다 (주소당 최대 ${nf(n)}건). ${deCounts(x.counts)}</p>`;
  const others = (x.counts.hold || 0) + (x.counts.not_arbitrage || 0);
  const list = src && others ? `<details class="rules-d" data-fg-list="${esc(src)}"><summary>${['hold', 'not_arbitrage'].filter(k => x.counts[k]).map(k => `${DE_STATUS[k]} ${nf(x.counts[k])}건`).join(' · ')} · 펼치면 거래별 그래프</summary><div class="fg-items" style="margin-top:6px"></div></details>` : '';
  const rows = eps.map((e, i) => deEpisodeHtml(e, i === 0, src)), more = rows.length - DE_EP_SHOW;   // 처음 몇 건만, 나머지는 '더 보기'
  const body = eps.length ? `<div class="muted" style="font-size:12px;margin:0 0 4px">검증된 거래 ${nf(eps.length)}건 · 펼치면 ${src ? '흐름 그래프와 ' : ''}7개 근거</div>${rows.slice(0, DE_EP_SHOW).join('')}${more > 0 ? `<div hidden>${rows.slice(DE_EP_SHOW).join('')}</div><button type="button" class="btn ghost" data-de-more style="margin-top:8px">더 보기 (${nf(more)}건)</button>` : ''}${list}`
    : `<p class="note" style="margin:0"><b>아비트라지로 검증된 거래가 없습니다.</b></p>
      ${x.counts.hold ? `<p class="note">보류 ${nf(x.counts.hold)}건의 주요 사유 · ${deReasons(x.hold_reasons)}</p>` : ''}
${list}`;
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>거래 근거</h3><p>직접 근거 검증기</p></div><div class="pn-b">${head}${body}
    <p class="note"><a href="#/evidence">검증기 설명과 결과 →</a></p></div></section>`;
}

/* ── 판정된 거래의 흐름 그래프 (05-flow-graph.js 의 fgGraph, 자료는 site/flows/: build_mockup.py 가 direct_flows.json 을 나눈 것) ── */
const DE_FL_ST = ['arbitrage_validated', 'hold', 'not_arbitrage'];   // 목록 탭 (청산·LP 회수는 무작위 300개에 없다)
const deTime = t => String(t || '').slice(5, 16).replace('T', ' ');
// 줄 오른쪽 한 마디: 통과는 가스 뺀 순이익, 보류·해당 없음은 첫 사유
function deFlowNote(r) {
  if (r.verdict === 'arbitrage_validated' && r.money && r.money.net_raw != null && r.cycle) {
    const t = r.cycle.start_token, v = BigInt(r.money.net_raw);
    return `가스 뺀 순이익 ${v < 0n ? '−' : '+'}${esc(rvShort((v < 0n ? -v : v).toString(), rvTokMeta(t).decimals))} ${esc(rvTokName(t))}`;
  }
  return r.reasons.length ? `${esc(deReason(r.reasons[0]))}${r.reasons.length > 1 ? ` 외 ${r.reasons.length - 1}` : ''}` : '';
}
// 판정된 거래 한 줄 (접힘, 펼치면 그래프). src: 이 줄이 든 자료 파일. withAddr: 주소 칸과 주소 화면 링크
function deFlowRow(r, src, withAddr) {
  const tag = withAddr ? '' : `<b style="font-weight:600">${esc(DE_STATUS[r.verdict] || r.verdict)}</b> · `;
  return `<details class="rules-d fg-row" style="margin-top:6px;padding:8px 10px"${r.f ? ` data-fg-src="${esc(src)}" data-fg-tx="${esc(r.tx)}"` : ''}><summary>${tag}<span class="mono">${short(r.tx)}</span> <span class="muted">${esc(deTime(r.time))}${withAddr ? ` · 주소 <span class="mono">${short(r.a)}</span>` : ''}</span> <span style="font-size:12.5px;color:var(--ink2)">${deFlowNote(r)}${r.f ? '' : ' · 그릴 것 없음'}</span></summary>
    ${r.f ? '<div class="fg-slot" style="margin-top:10px"></div>' : '<p class="note" style="margin:6px 0 0">스왑·토큰 이동 없음</p>'}<p style="margin:6px 0 0;font-size:12.5px"><a href="${scanTx(r.tx)}" target="_blank" rel="noopener">Basescan ↗</a>${withAddr ? ` · <a href="#/screen/${esc(r.a)}">이 주소의 검사 결과 →</a>` : ''}</p></details>`;
}
// 펼칠 때 그린다 (그릴 폭을 그때 잰다). 접힌 목록은 펼칠 때 자료 파일을 불러 줄을 만든다
function deFlowFill(d) {
  if (!d || !d.open || !d.dataset) return;
  if (d.dataset.fgTx) {
    const slot = $('.fg-slot', d);
    if (!slot || slot.dataset.done) return;
    slot.dataset.done = '1'; slot.innerHTML = '<p class="muted" style="margin:0;font-size:12.5px">그래프 불러오는 중</p>';
    fgLoad(d.dataset.fgSrc).then(x => { const r = x.rows.find(r => r.tx === d.dataset.fgTx);
      slot.innerHTML = r ? fgGraph(r) : '<p class="note" style="margin:0">비공개 주소가 낀 거래라 그래프를 싣지 않았습니다.</p>'; })
      .catch(() => { slot.innerHTML = FG_FAIL; delete slot.dataset.done; });
  } else if (d.dataset.fgList) {
    const box = $('.fg-items', d);
    if (!box || box.dataset.done) return;
    box.dataset.done = '1'; box.innerHTML = '<p class="muted" style="margin:0;font-size:12.5px">불러오는 중</p>';
    fgLoad(d.dataset.fgList).then(x => { const rows = x.rows.filter(r => r.verdict !== 'arbitrage_validated');
      box.innerHTML = rows.map(r => deFlowRow(r, d.dataset.fgList, false)).join('') + (x.hidden ? `<p class="note" style="margin:6px 0 0">비공개 주소가 낀 거래 ${nf(x.hidden)}건은 싣지 않았습니다.</p>` : ''); })
      .catch(() => { box.innerHTML = FG_FAIL; delete box.dataset.done; });
  }
}
// 화면을 그린 뒤 처음부터 펼쳐진 것을 채운다. 펼침(toggle)은 퍼지지 않아 문서에서 잡는다(capture)
const deFlowOpen = root => $$('details[open]', root).forEach(deFlowFill);
if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') document.addEventListener('toggle', e => deFlowFill(e.target), true);
// 거래 근거의 '더 보기': 숨긴 검증 거래를 펼치고 버튼은 없앤다
if (typeof document !== 'undefined' && typeof document.addEventListener === 'function') document.addEventListener('click', e => {
  const b = e.target.closest && e.target.closest('[data-de-more]');
  if (b) { b.previousElementSibling.hidden = false; b.remove(); }
});

// #/evidence 의 '판정된 거래' 구역: 상태 탭, 쪽마다 불러와 이어 붙인다 (최근 블록부터)
const deFl = { st: 'arbitrage_validated', page: 0 };
function deFlowsHtml(F) {
  const ex = F.counts, hidden = Object.values(ex).reduce((a, c) => a + (c.hidden || 0), 0), empty = (ex.not_arbitrage || {}).empty || 0;
  return `<section class="pn" style="margin-top:16px" id="de-flows"><div class="pn-h"><h3>판정된 거래</h3><p>무작위 300개 주소 · 누르면 흐름 그래프</p></div><div class="pn-b">
    <div class="filters" style="margin:0 0 8px"><div class="grp" role="tablist" aria-label="판정">${DE_FL_ST.filter(k => F.lists[k]).map(k => `<button type="button" role="tab" data-fl="${k}"${k === deFl.st ? ' class="on" aria-selected="true"' : ''}>${DE_STATUS[k]} ${nf(F.lists[k].n)}</button>`).join('')}</div></div>
    <div id="de-fl-list"></div><p style="margin:8px 0 0"><button type="button" class="btn ghost" id="de-fl-more" hidden>더 보기</button></p>
    <p class="note" style="margin:8px 0 0">${empty ? `스왑·토큰 이동이 없는 비아비트라지 ${nf(empty)}건, ` : ''}비공개 주소가 낀 거래 ${nf(hidden)}건은 목록에 없습니다.</p></div></section>`;
}
function deFlowsPage() {
  const F = D.flows, L = F.lists[deFl.st], k = deFl.page, path = `flows/ev/${deFl.st}-${k}.json`, more = $('#de-fl-more'), box = $('#de-fl-list'), st = deFl.st;
  if (!L || k >= L.pages) return;
  if (more) more.hidden = true;
  fgLoad(path).then(x => { if (deFl.st !== st || !$('#de-fl-list')) return;
    $('#de-fl-list').insertAdjacentHTML('beforeend', x.rows.map(r => deFlowRow(r, path, true)).join(''));
    deFl.page = k + 1; const m = $('#de-fl-more'); if (m) { m.hidden = deFl.page >= L.pages; m.textContent = `더 보기 (${nf(Math.min(L.n, deFl.page * F.page))} / ${nf(L.n)})`; } })
    .catch(() => { if (box) box.insertAdjacentHTML('beforeend', FG_FAIL); });
}
function deFlowsBind() {
  if (!D.flows || !$('#de-flows')) return;
  deFl.page = 0; deFlowsPage();
  $$('#de-flows [data-fl]').forEach(b => b.addEventListener('click', () => {
    deFl.st = b.dataset.fl; deFl.page = 0; $('#de-fl-list').innerHTML = '';
    $$('#de-flows [data-fl]').forEach(x => { x.classList.toggle('on', x === b); x.setAttribute('aria-selected', x === b ? 'true' : 'false'); });
    deFlowsPage(); }));
  $('#de-fl-more').addEventListener('click', deFlowsPage);
}

// 결과 표 한 줄: 검사 거래와 상태별 개수
const deRow = (name, n, c, sub) => `<tr><td>${name}${sub ? `<div class="muted" style="font-size:11.5px">${sub}</div>` : ''}</td><td class="num" style="text-align:right">${nf(n)}</td>${DE_STATUS_ORDER.map(s => `<td class="num" style="text-align:right">${nf(c[s] || 0)}</td>`).join('')}</tr>`;
function deRunRows(run, label) {
  return [deRow(`<b>${label}</b>`, run.transactions, run.counts, `대상 ${run.targets.length}개 · 대상당 최대 ${nf(run.n_per_target)}건`),
    ...run.targets.map(t => deRow(`<span class="mono" style="font-size:12px">${esc(t.label.replace(/^(\w+):/, '$1 '))}</span>`, t.transactions, t.counts, esc(t.group)))];
}
// 정답셋 평가 카드. e 가 없으면 '예비 라벨 작업 중'. 모양은 VERIFY.md 의 answer_set_eval.json.
const DE_HOLD_REASON = {
  undecoded_pool_type: '해석하지 못한 풀 유형(Balancer V3, 공개 시장 등)', v4_hooked_pool: 'V4 훅 풀',
  undecoded_event_third_party: '다른 주체가 낸 이벤트를 해석하지 못함', undecoded_event_own_contract: '봇 자신이 낸 이벤트를 해석하지 못함',
  profit_recipient_not_linked: '이익을 받은 주소가 봇과 연결되지 않음', helper_not_linked: '보조 컨트랙트가 봇과 연결되지 않음',
  pool_fee_transfer_or_price_unsupported: '풀 수수료·전송 수수료·가격을 지원하지 않음', native_eth_v4_or_claims: '네이티브 ETH(V4 정산·청구권) 처리 못 함',
  native_eth_not_reconciled: '네이티브 ETH 잔액을 맞춰 보지 못함' };
const DE_LABEL_GROUP = { arbitrage: '아비트라지', not_arbitrage: '아비트라지 아님', lp_redemption: '아비트라지 아님', liquidation: '아비트라지 아님', unclear: '판단 불가' };
const DE_LABEL_ORDER = ['아비트라지', '아비트라지 아님', '판단 불가'];
const DE_COL = [['arbitrage_validated', '검증'], ['hold', '보류'], ['not_arbitrage', '아님']];
// 비율 객체 {k, n, value, ci} → '19/71 · 26.8%' 와 95% 구간
const deRatioTxt = r => r && r.n != null ? `${nf(r.k)}/${nf(r.n)} · ${dePct(r.value)}` : '';
const deCi = ci => ci ? `95% 구간 ${dePct(ci[0])} ~ ${dePct(ci[1])}` : '';
// 층별 혼동표 한 칸 묶음: 라벨을 세 그룹으로 모은다. 아비트라지 아님 열(not_arbitrage·liquidation·lp_redemption 상태)은 '아님'.
function deConfRows(conf, name) {
  const g = {}; DE_LABEL_ORDER.forEach(l => { g[l] = { arbitrage_validated: 0, hold: 0, not_arbitrage: 0 }; });
  for (const [lab, row] of Object.entries(conf || {})) for (const [st, v] of Object.entries(row)) {
    const col = st === 'arbitrage_validated' || st === 'hold' ? st : 'not_arbitrage';
    g[DE_LABEL_GROUP[lab] || '판단 불가'][col] += v;
  }
  return DE_LABEL_ORDER.map((l, i) => `<tr><td>${i ? '' : esc(name)}</td><td>${l}</td>${DE_COL.map(([c]) => `<td class="num" style="text-align:right">${nf(g[l][c])}</td>`).join('')}</tr>`).join('');
}
function deEvalHtml(e) {
  if (!e) return '<p style="margin:0;font-size:14px"><b>예비 라벨 작업 중</b></p><p class="note">공개 블록에서 검증기와 무관하게 거래를 골라 사람이 라벨을 붙이는 중입니다. 라벨이 모이면 검증기 판단과 대조해 일치 비율·재현율을 여기에 싣습니다. 그 전에는 숫자를 말하지 않습니다.</p>';
  const pd = e.precision_detail || {}, rd = e.recall_detail || {}, da = e.decisive_accuracy || {}, ci = e.ci || {};
  const kpi = (name, expl, main, sub) => `<div class="kpi"><span>${name}</span><b>${main}</b><span>${sub}</span><span style="font-size:11.5px">${expl}</span></div>`;
  const conf = e.confusion || {}, hr = Object.entries(e.hold_reasons || {}), ri = e.r300_implication, lc = e.labeller_check;
  return `<p style="margin:0 0 8px;font-size:13.5px"><span class="tag pending">예비 라벨, 사람 확인 전</span> 라벨 출처 ${esc(e.labels_source)} · 예비 라벨 표본 ${nf(e.n)}건 (아비트라지 여부를 판단할 수 없는 ${nf(((e.unclear || {}).answer_set) || 0)}건 포함)</p>
    <p class="note" style="margin:0 0 8px">예비 라벨은 AI 가 붙였고 사람이 확인하지 않았습니다. 아래 숫자는 성능이 아니라 AI 라벨과의 일치입니다.</p>
    <div class="kpis" style="grid-template-columns:repeat(2,minmax(0,1fr));margin-top:0">
      ${kpi('예비 라벨 일치(통과 중)', '검증기가 아비트라지라고 한 것 중 예비 라벨도 아비트라지인 비율', pd.combined ? deRatioTxt(pd.combined) : dePct(e.precision), deCi(ci.precision))}
      ${kpi('예비 라벨 아비트라지 중 찾은 비율', '예비 라벨 아비트라지 중 검증기가 확인한 비율 (보류는 놓친 것으로 셈)', rd.n != null ? deRatioTxt(rd) : dePct(e.recall), deCi(ci.recall))}
      ${kpi('보류 비율', '검증기가 판단을 미룬 거래의 비율', dePct(e.hold_rate), '')}
      ${kpi('판단한 거래 중 예비 라벨과 일치', '검증기가 판단을 낸 것 중 예비 라벨과 같은 비율', deRatioTxt(da) || deMiss, deCi(ci.decisive_accuracy))}
    </div>
    ${pd.combined ? `<p class="note">예비 라벨 일치(통과 중)는 예비 라벨 표본 ${deRatioTxt(pd.answer_set)}과 무작위 300개 주소의 거래 ${deRatioTxt(pd.r300)}을 합친 값입니다. 예비 라벨 아비트라지 중 찾은 비율은 예비 라벨 표본만으로 셉니다.</p>` : ''}
    ${conf.S1 ? `<div class="xscroll"><table class="tbl" style="margin-top:12px;font-size:12.5px"><thead><tr><th>층</th><th>예비 라벨</th>${DE_COL.map(([, n]) => `<th style="text-align:right">검증기 ${n}</th>`).join('')}</tr></thead><tbody>${deConfRows(conf.S1, 'S1 (여러 풀을 지나는 거래)')}${deConfRows(conf.S2, 'S2 (그 밖)')}</tbody></table></div>
    <p class="note">'아님'은 검증기가 비아비트라지·청산·LP 회수로 판정한 경우이고, 아비트라지 아님 라벨에는 청산·LP 회수 라벨도 포함됩니다.</p>` : ''}
    ${hr.length ? `<div style="margin-top:12px;font-size:13.5px"><b>검증기가 놓친 이유</b> <span class="muted">(재판정한 거래 중 실제 아비트라지인데 보류된 ${nf(hr.reduce((a, [, n]) => a + n, 0))}건)</span><ul style="margin:4px 0 0;padding-left:18px;line-height:1.7">${hr.map(([k, n]) => `<li>${esc(DE_HOLD_REASON[k] || k)} ${nf(n)}건</li>`).join('')}</ul></div>` : ''}
    ${ri ? `<p class="note">무작위 300개 주소에서 검증기 v2 로 아비트라지 에피소드 근거로 오른 ${nf(ri.validated_addresses)}개는 하한입니다. 예비 라벨로 보면 검증기가 보류한 거래 중 아비트라지가 있는 주소가 ${nf(ri.addresses_with_other_arbitrage)}개이고, 이 중 ${nf(ri.not_in_validated_addresses)}개는 검증된 거래가 하나도 없어 위 숫자에 들어 있지 않습니다.</p>` : ''}
    ${lc ? `<p class="note">라벨 점검: 재판정한 ${nf(lc.n)}건 중 독립 에이전트가 맞힌 것은 ${nf(lc.correct)}건입니다.</p>` : ''}
    ${e.notes ? `<p class="note">${esc(e.notes)}</p>` : ''}`;
}

// 검증기 v1 → v2: 무엇을 왜 바꿨나 (규칙 이름은 results.json 의 rules 와 같다. 설명은 DIRECT_EVIDENCE.md 7절)
const DE_V2_CHANGES = [
  ['ETH 와 WETH 를 한 자산으로', 'eth_weth_one_asset · native_outflow_as_cost', 'V4 풀이 내준 네이티브 ETH 와 WETH 포장·풀기를 같은 자산으로 셉니다. 로그 없이 빠져나간 ETH 는 비용으로만 셉니다. 네이티브 잔액을 맞추지 못하면 남은 ETH·WETH 를 이유로 비아비트라지로 확정하지 않습니다.'],
  ['V4 훅 풀', 'v4_settlement_exact · v4_hook_price_check', 'PoolManager 정산액이 스왑 금액과 정확히 같으면 훅 풀 스왑도 받습니다. 그 풀의 직전 가격은, 실제 체결이 수수료 뺀 그 가격보다 좋지 않을 때만 가격 근거로 씁니다.'],
  ['해석 못 하던 시장', 'balancer_v3_swap · generic_market · execution_rate_for_opaque_markets', 'Balancer V3 Swap 이벤트를 해석합니다. 그 밖의 시장은 이 거래의 전송이 정확히 한 토큰 입금·한 토큰 출금이고, 코드가 있으며, 앞뒤 블록에서 무관한 다른 송신자가 쓴 경우에만 한 구간으로 셉니다. 이런 구간은 체결 비율로 값을 매기고, 적어도 한 구간은 체인 상태에서 읽은 가격이어야 합니다.'],
  ['곁가지 이벤트', 'side_events_not_alternatives', '자금 흐름이 다 맞고 네이티브 잔액도 맞으면, 봇 자신·정확히 정산된 시장·어떤 전송에도 끼지 않은 컨트랙트가 낸 모르는 이벤트는 대안 설명으로 보지 않습니다. 청산·대출·유동성 이벤트와 토큰을 옮기는 이벤트(ERC-6909·1155)는 그대로 대안입니다.'],
  ['이익 수령 주소', 'recipient_hardcoded_or_owner', '이익을 받은 주소는 호출한 컨트랙트 코드에 박혀 있거나 그 컨트랙트의 owner() 일 때만 봇 쪽으로 셉니다. 반복 송금 같은 정황으로는 잇지 않습니다.'],
  ['공용 라우터는 봇 쪽이 아님', 'shared_helper_not_subject', '공개 라우터·애그리게이터와, 같은 기간에 서로 무관한 송신자 둘 이상이 쓴 보조 컨트랙트는 봇 쪽에 넣지 않습니다.'],
];
// 검증기 v2 → v3: 사람 검토 114건에서 프로그램이 판단하지 못했거나 다르게 본 경우 (규칙 이름은 results.json 의 rules 와 같다. 설명은 direct_evidence.py RULES)
const DE_V3_CHANGES = [
  ['Aerodrome 풀 수수료', 'aerodrome_pool_fee', '풀이 자기 Fees 기록에 적은 금액과 같은 수수료 송금은 그 풀이 받은 양 안으로 셉니다. 비용이나 출력으로 따로 세지 않습니다.'],
  ['풀이 조금 더 받은 경우', 'pool_overpaid_dust', '풀이 스왑 출력은 정확히 보냈고 받은 쪽만 0.1% 이하로 더 받았으면 풀의 입출금이 맞는 것으로 봅니다. 넘친 양은 풀에 남습니다.'],
  ['순환 토큰의 작은 잔여', 'residual_dust', '순환에 쓴 토큰이 순환에서 가장 크게 움직인 양의 0.1% 이하로 남으면 순환이 닫힌 것으로 보고, 남은 양은 이익 0 으로 셉니다.'],
  ['V4 청구권 기록과 출발 토큰을 받은 주소', 'v4_claims_as_transfers · destination_not_judged', 'V4 PoolManager 의 ERC-6909 이동·발행·소각을 토큰 이동으로 읽습니다(네이티브 ETH 청구권은 그대로 미식별). 출발 토큰을 받기만 한 주소는 어디로 갔는지 따지지 않고 봇 쪽에 넣고, 이익은 순환에서 남은 양을 넘지 않습니다. 두 규칙은 함께만 켭니다. 훅이 수수료로 발행한 청구권은 이익이 아니라 시장 쪽 몫으로 둡니다.'],
  ['순환 없는 거래의 이름 없는 기록', 'no_cycle_non_market_events', '닫힌 순환이 없는 거래에서 EntryPoint·봇 자신·어떤 전송에도 끼지 않은 컨트랙트가 낸 이름 없는 기록은 스왑 근거를 확인 대기로 남기는 이유로 보지 않습니다.'],
  ['USDC 환산 (보고만)', 'usdc_valuation', '판정에는 쓰지 않습니다. 자금 흐름이 다 맞으면 순이익·남은 토큰·가스를 USDC 로 환산한 값과 그 근거를 결과에 남깁니다.'],
];
// 정답셋 지표 한 줄: 버전 블록 b 의 부분집합 k
function deVerRow(name, b) {
  if (!b) return '';
  const p = b.precision || {}, r = b.recall || {};
  return `<tr><td>${name}</td><td class="num" style="text-align:right">${nf(b.n)}</td><td class="num" style="text-align:right">${deRatioTxt(p) || deMiss}</td><td class="num" style="text-align:right">${deRatioTxt(r) || deMiss}</td><td class="num" style="text-align:right">${dePct(b.hold_rate)}</td><td class="num" style="text-align:right">${nf(b.false_positive)}</td><td class="num" style="text-align:right">${nf(b.hard_false_negative)}</td></tr>`;
}
const deVer = v => String(v || '').replace('direct-evidence-', '');
const deReportVer = f => (/deliverables-(v\d+)/.exec(f || '') || [])[1] || '';
// 이 화면의 주소 단계가 나온 보고서 버전 (screen_review.json 원본 경로의 deliverables-vN)
const deScreenReport = () => deReportVer(typeof SR !== 'undefined' && SR ? SR.meta.source_file : '');
const deChangeList = list => `<ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7">${list.map(([n, r, t]) => `<li><b>${n}</b> <span class="muted mono" style="font-size:11px">${r}</span><br>${t}</li>`).join('')}</ul>`;
// 이전 검증기(previous) → 지금 검증기: 규칙, 실행별 개수, 단계가 바뀐 주소
function deVersionHtml(D_) {
  const pv = D_.previous, vc = D_.version_changes || [];
  if (!pv) return '';
  const a = deVer(pv.verifier), b = deVer(D_.meta.verifier);
  const ra = deReportVer((D_.meta.previous_report || {}).file), rb = deScreenReport();
  const now = { random300: D_.random300, known_arb5: D_.runs.known_arb5, controls: D_.runs.controls };
  const names = { random300: '무작위 300개', known_arb5: '알려진 5개', controls: '대조군' };
  const cols = ['arbitrage_validated', 'hold', 'not_arbitrage', 'liquidation', 'lp_redemption'];
  const runRows = Object.keys(names).map(k => `<tr><td>${names[k]}</td><td class="num" style="text-align:right">${nf(pv.runs[k].transactions)}</td>${cols.map(c => `<td class="num" style="text-align:right">${nf(pv.runs[k].counts[c] || 0)} → <b>${nf(now[k].counts[c] || 0)}</b></td>`).join('')}</tr>`).join('');
  const moved = vc.length ? `<div class="xscroll"><table class="tbl" style="margin-top:12px"><thead><tr><th>주소</th><th>${esc(ra)} (검증기 ${esc(a)})</th><th></th><th>${esc(rb)} (검증기 ${esc(b)})</th><th style="text-align:right">검증 거래 ${esc(a)} → ${esc(b)}</th></tr></thead><tbody>${vc.map(c => `<tr class="row" data-href="#/screen/${c.address}"><td><span class="mono" style="font-size:12.5px">${short(c.address)}</span></td><td>${srTag(c.previous_group, 1)}</td><td class="muted">→</td><td>${srTag(c.group, 1)}</td><td class="num" style="text-align:right">${nf(c.validated_previous)} → ${nf(c.validated)}</td></tr>`).join('')}</tbody></table></div>` : `<p class="note">${esc(ra)} → ${esc(rb)} 에서 단계가 바뀐 주소는 없습니다.</p>`;
  return `${b === 'v3' ? `<p style="margin:0 0 8px;font-size:13px">사람 검토 114건에서 프로그램이 판단하지 못했거나 다르게 본 경우를 규칙으로 넣었습니다. 규칙마다 끌 수 있고, 모두 끄면 v2 와 같은 판정이 나옵니다.</p>${deChangeList(DE_V3_CHANGES)}` : ''}
    <div class="xscroll"><table class="tbl" style="margin-top:12px;font-size:12.5px"><thead><tr><th>실행</th><th style="text-align:right">검사 거래</th>${cols.map(c => `<th style="text-align:right">${DE_STATUS[c]} ${esc(a)} → ${esc(b)}</th>`).join('')}</tr></thead><tbody>${runRows}</tbody></table></div>
    <div style="margin-top:12px;font-size:13.5px"><b>${esc(ra)} → ${esc(rb)} 에서 단계가 바뀐 주소 ${nf(vc.length)}개</b></div>${moved}
    <p class="note">예비 라벨 표본으로는 검증기 ${esc(b)} 를 아직 다시 재지 않았습니다. 아래 예비 라벨 표본 평가는 검증기 v2 판단입니다.</p>`;
}
// 검증기 v1 → v2 (이전 변경): 규칙과 정답셋 대조. 정답셋 평가 파일이 있을 때만 표를 붙인다
function deV1V2Html(e) {
  const vs = (e && e.versions) || {}, bl = e && e.blind_v2;
  const verTable = vs.v1 && vs.v2 ? `<div class="xscroll"><table class="tbl" style="margin-top:12px;font-size:12.5px"><thead><tr><th>예비 라벨 표본</th><th style="text-align:right">거래</th><th style="text-align:right">예비 라벨 일치(통과 중)</th><th style="text-align:right">예비 라벨 아비트라지 중 찾은 비율</th><th style="text-align:right">보류 비율</th><th style="text-align:right">거짓 검증</th><th style="text-align:right">아비트라지를 아님으로</th></tr></thead><tbody>
      ${deVerRow('v1 · (a) 라벨 있는 전체', vs.v1.all_labelled)}${deVerRow('v2 · (a) 라벨 있는 전체', vs.v2.all_labelled)}
      ${deVerRow('v1 · (b) 재판정 58건 밖', vs.v1.not_adjudicated)}${deVerRow('v2 · (b) 재판정 58건 밖', vs.v2.not_adjudicated)}</tbody></table></div>
    <p class="note">v2 규칙은 재판정한 58건을 읽고 만들었습니다. 그래서 (a)는 맞춘 쪽으로 기울 수 있고, 덜 맞춘 숫자는 (b)입니다. 판단 불가 라벨은 뺐습니다.</p>` : '';
  const blind = bl ? `<p class="note">2차 블라인드 실행: v2 가 무작위 300개 주소에서 새로 검증한 거래 ${nf(bl.n_new_validated)}건을 검증되지 않은 거래 ${nf(bl.n_not_validated)}건과 섞어 검증기 결과 없이 라벨러에게 보냈습니다. 새로 검증한 거래 중 라벨러도 아비트라지라고 한 비율은 <b>${deRatioTxt(bl.precision_new_validated) || deMiss}</b> (${deCi((bl.precision_new_validated || {}).ci)})입니다. 라벨도 자동 판정이라 '라벨러와 일치하는 비율'입니다.${bl.run1 ? ` 1회차(${deRatioTxt(bl.run1.precision_new_validated) || deMiss})에서 라벨러와 어긋난 ${nf(bl.run1.false_positives.length)}건을 보고 네이티브 ETH 부족분 규칙에 블록 전체 확인을 더한 뒤(그 ${nf((bl.run1.new_validated_now || {}).hold || 0)}건은 지금 보류) 표본을 새로 뽑아 다시 돌린 것이 위 숫자입니다.` : ''}</p>` : '';
  return `${deChangeList(DE_V2_CHANGES)}${verTable}${blind}`;
}

function renderEvidence() {
  document.title = '직접 근거 검증기 · Intent';
  const m = DE.meta, r3 = DE.random300, kn = DE.runs.known_arb5, ct = DE.runs.controls;
  const strongN = DE.stage_changes.length;
  const table = (rows) => `<div class="xscroll"><table class="tbl"><thead><tr><th>대상</th><th style="text-align:right">검사 거래</th>${DE_STATUS_ORDER.map(s => `<th style="text-align:right">${DE_STATUS[s]}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>직접 근거 검증기</h1><div class="sub">거래 한 건씩 영수증 로그로 아비트라지 구조를 확인합니다</div></div></div><div><span class="tag pending">저장된 결과 조회 · 새 분석 아님</span></div></div>
  <p class="note">고정 종료 블록 ${srBlock('0x' + Number(m.to_block).toString(16))} · 대상당 최근 거래 최대 ${nf(m.n_per_target)}건 · 결과 생성 ${esc(m.source_generated_at)}. 판정은 확정 라벨이 아니라 검토용입니다.</p>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>무엇을 확인하나</h3><p>7개 근거를 모두 채워야 '아비트라지 검증'입니다. 확인하지 못한 근거는 '확인 대기'로 남기고 보류합니다.</p></div><div class="pn-b"><table class="rules">${DE.gates.map((g, i) => `<tr style="cursor:default"><td style="width:32px;padding-top:8px"><b>${i + 1}</b></td><td><div class="nm">${DE_GATE_NAME[g]}</div><div class="th">${DE_GATE_TEXT[g]}</div></td></tr>`).join('')}</table>
    <p class="note">상태는 다섯 가지입니다. ${DE_STATUS_ORDER.map(s => `<b>${DE_STATUS[s]}</b>`).join(' · ')}. 청산·LP 회수는 이득이 스왑 차익이 아니라 청산 보상이나 유동성 회수에서 나온 거래입니다. 보류는 로그를 다 해석하지 못해 판단을 미룬 거래입니다.</p></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>검사 결과</h3><p>알려진 5개 · 대조군 · 무작위 300개</p></div>${table([...deRunRows(kn, '알려진 5개'), ...deRunRows(ct, '대조군'), deRow('<b>무작위 300개</b>', r3.transactions, r3.counts, '주소 300개 · 주소당 최대 50건')])}
    <div class="pn-b"><p class="note" style="margin:0">알려진 5개와 대조군의 주소는 앞 4자·끝 4자만 보입니다 (알려진 5개는 협력사에서 비공개로 받았습니다). 알려진 5개에서 검증 ${nf(kn.counts.arbitrage_validated)}건은 아비트라지가 아니라는 뜻이 아니라, 7개 근거를 다 확인하지 못했다는 뜻입니다.${ct.counts.arbitrage_validated ? ` 대조군에서도 ${nf(ct.counts.arbitrage_validated)}건이 검증됐으며, 검증은 거래 구조만 보고 주소가 봇인지는 따로 판단합니다.` : ''}</p></div></section>
  ${D.flows ? deFlowsHtml(D.flows) : ''}
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>검증기를 켜고 단계가 바뀐 주소 ${nf(strongN)}개</h3><p>검증기 도입 전(v6) → 지금(${esc(deScreenReport())}, 검증기 ${esc(deVer(m.verifier))})</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>주소</th><th>이전 단계</th><th></th><th>현재 단계</th><th style="text-align:right">검증된 거래</th></tr></thead><tbody>${DE.stage_changes.map(c => `<tr class="row" data-href="#/screen/${c.address}"><td><span class="mono" style="font-size:12.5px">${short(c.address)}</span></td><td>${srTag(c.v6_group, 1)}</td><td class="muted">→</td><td>${srTag(c.group, 1)}</td><td class="num" style="text-align:right">${nf(c.validated)}</td></tr>`).join('')}</tbody></table></div></section>
  ${DE.previous ? `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>검증기 ${esc(deVer(DE.previous.verifier))} → ${esc(deVer(m.verifier))}</h3><p>무엇을 왜 바꿨고, 숫자가 어떻게 달라졌나</p></div><div class="pn-b">${deVersionHtml(DE)}</div></section>` : ''}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>예비 라벨 표본 평가</h3><p>예비 라벨(자동 판정)과 검증기 v2 판단의 대조</p></div><div class="pn-b">${deEvalHtml(DE_EVAL)}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>검증기 v1 → v2</h3><p>이전에 바꾼 것과 예비 라벨 표본 대조</p></div><div class="pn-b">${deV1V2Html(DE_EVAL)}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>한계</h3><p>이 결과를 읽을 때</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7"><li>한 거래 안에서 끝나는 아비트라지만 봅니다. 여러 거래에 걸친 아비트라지는 보지 않습니다.</li><li>주소마다 최근 거래 최대 ${nf(m.n_per_target)}건만 검사했습니다. 그 밖의 거래는 모릅니다.</li><li>보류가 많습니다. 해석하지 못한 스왑이 있으면 판단을 미룹니다. 보류는 '아니다'가 아닙니다.</li><li>대조에 쓴 라벨은 사람이 붙인 것이 아니라 자동 판정한 예비 라벨입니다. 사람이 확인하기 전까지 예비 라벨 일치(통과 중)와 예비 라벨 아비트라지 중 찾은 비율은 AI 라벨과의 일치일 뿐 성능이 아닙니다.</li></ul>
    <p class="note">출처: <span class="mono">mockup-data/direct_evidence.json</span> ← <span class="mono">${esc(m.source_file)}</span> (SHA-256 <span class="mono">${esc(m.source_sha256.slice(0, 12))}…</span>, 검증기 ${esc(m.verifier)}, 변환 ${esc(m.exported_at)}) <a href="#/screen">주소 목록 →</a></p></div></section>`;
  $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
  deFlowsBind();
}
