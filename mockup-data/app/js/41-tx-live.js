/* ── 실시간 거래 분석: 저장된 자료에 없는 거래 (#/tx/<해시>, 서버 /api/tx · data-pipeline/live_tx.py) ──
   주소 실시간 판정(67-screen.js)과 같은 시작·대기 흐름. 결과는 직접 근거 검증기(69-evidence.js 의 이름·칩)와
   거래별 흐름 그래프(05-flow-graph.js 의 fgGraph) 그대로. #/tx/<해시>/live 는 저장된 거래도 지금 다시 분석한다. */
let tlTimer = 0;
const TL_TIME = '보통 10~60초';
const tlSet = html => { const e = $('#tl'); if (e) e.innerHTML = html; };
const tlStop = () => { clearInterval(tlTimer); tlTimer = 0; };
const tlTag = t => { const e = $('#tl-tag'); if (e) e.textContent = t; };
const tlHead = h => `<div class="ahead"><div class="aid"><span class="dotic" style="width:44px;height:44px;border-radius:11px">${icTx}</span><div><h1 class="mono" title="${esc(h)}">${short(h)}</h1><div class="sub"><button class="iconbtn" id="tl-copy" data-h="${esc(h)}">복사</button><a class="iconbtn" href="${scanTx(h)}" target="_blank" rel="noopener">BaseScan ↗</a></div></div></div><div><span class="tag pending" id="tl-tag">실시간 분석</span></div></div>`;
function tlCopyBind() {
  const b = $('#tl-copy');
  if (b) b.addEventListener('click', () => { navigator.clipboard?.writeText(b.dataset.h).then(() => toast('해시를 복사했습니다'), () => toast('복사하지 못했습니다')); });
}
function tlNoApi() {
  tlStop();
  tlSet(srLiveBox(`<b>실시간 분석 서버에 연결할 수 없습니다</b><p class="muted">서버로 연 사이트(예: radius.hiddenpunch.top)에서 다시 찾아 주세요.</p>`));
}
function tlError(h, msg, retry) {
  tlStop(); tlTag('분석 실패');
  tlSet(srLiveBox(`<b>${esc(msg)}</b><p class="muted">실패한 분석은 하루 횟수에서 빠집니다.</p>${retry ? '<p style="margin:10px 0 0"><button class="btn ghost" id="tl-retry">다시 시도</button></p>' : ''}`));
  const b = $('#tl-retry'); if (b) b.addEventListener('click', () => renderTxLive(h));
}
function tlIntro(h, quota) {
  const q = quota || {}, left = q.limit != null ? Math.max(0, q.limit - q.used) : null;
  tlSet(srLiveBox(`<b>저장된 자료에 없는 거래</b>
    <p>이 거래를 지금 분석합니다 · ${TL_TIME}</p>
    <p style="margin:12px 0 0"><button class="btn" id="tl-start"${left === 0 ? ' disabled' : ''}>분석 시작</button></p>
    <p class="muted" style="font-size:12px">${left != null ? `오늘 남은 횟수 ${nf(left)} / ${nf(q.limit)}` : '하루 분석 횟수 제한 있음'}</p>`));
  const b = $('#tl-start'); if (b) b.addEventListener('click', () => tlStart(h));
}
// 한 줄 결론: 상태 이름 + 주된 이유
function tlConclusion(res) {
  const ep = res.episode, m = ep.money, st = res.status;
  const why = st === 'arbitrage_validated' ? `7개 근거 모두 충족${m.net != null ? ` · 가스 뺀 순이익 ${esc(m.net)} ${esc(m.unit || '')}` : ''}`
    : st === 'liquidation' ? '청산 이벤트가 있는 거래'
    : st === 'lp_redemption' ? '이득이 유동성 회수로 닫힌 거래'
    : ep.reasons.length ? `${esc(deReason(ep.reasons[0]))}${ep.reasons.length > 1 ? ` 외 ${ep.reasons.length - 1}` : ''}` : '';
  return `<b>${esc(DE_STATUS[st] || st)}</b>${why ? ` · ${why}` : ''}`;
}
// 7개 근거: 한 줄에 이름과 칩, 누르면 설명과 검증기 메모
function tlGates(ep) {
  return ep.gates.map(g => {
    const st = DE_GATE_ST[g.status] || [esc(g.status), ''];
    const loc = g.log_indices.length ? `로그 #${g.log_indices.map(esc).join(', #')}` : g.rpc_sources ? '노드 조회 값' : '거래 영수증';
    return `<details class="tl-g"><summary><span>${DE_GATE_NAME[g.id] || esc(g.id)}</span><span class="flag ${st[1]}">${st[0]}</span></summary>
      <div class="th">${DE_GATE_TEXT[g.id] || ''}</div><div class="muted" style="font-size:11.5px;margin-top:2px;word-break:break-all">${esc(g.detail || '')} · 근거 위치 ${loc}</div></details>`;
  }).join('');
}
const tlAddr = a => a ? `<a class="mono" href="${scanAddr(a)}" target="_blank" rel="noopener" title="${esc(a)}">${short(a)}</a>` : deMiss;
function tlMore(res, cached) {
  const t = res.tx, m = res.meta || {}, rq = m.requests || {};
  return `<details class="rules-d sr-more" style="margin-top:16px"><summary>자세히</summary><div style="margin-top:8px">${srKv([
    ['블록', `#${nf(t.block)} · 거래 순번 ${nf(t.tx_index)}`], ['시각', deUtc(t.time)],
    ['보낸 주소 · 받은 곳', `${tlAddr(t.from)} → ${tlAddr(t.to)}`], ['보낸 ETH', `${esc(t.value_eth)} ETH`],
    ['가스비', `${esc(t.gas_fee_eth)} ETH <span class="muted">(L1 수수료 포함)</span>`],
    ['스왑 · 로그', `스왑 ${nf(t.swaps)} · 로그 ${nf(t.logs)}`],
    ['계산', `${esc(String(m.computed_at || '').replace('T', ' '))} KST${m.seconds ? ` · ${nf(m.seconds.total)}초` : ''}${rq.total != null ? ` · Alchemy 요청 ${nf(rq.total)}건` : ''}${cached ? ' · 계산해 둔 결과' : ''}`],
    ['출처', `<span class="mono">/api/tx</span> · <span class="mono">data-pipeline/live_tx.py</span> · 검증기 ${esc((m.versions || {}).verifier || '')}`]])}</div>
    <p class="note">거래 하나가 아비트라지 구조인지만 봅니다. 확정 라벨이 아닙니다. 청산 판정기는 돌리지 않았습니다.</p></details>`;
}
function tlShow(h, res, cached) {
  tlStop();
  if (!res.found) {
    tlTag(res.status === 'not_final' ? '확정 전' : '찾지 못함');
    tlSet(srLiveBox(`<b>${esc(res.message)}</b><p class="muted"><a href="${scanTx(h)}" target="_blank" rel="noopener">BaseScan에서 보기 →</a></p>${res.status === 'not_final' ? '<p style="margin:10px 0 0"><button class="btn ghost" id="tl-retry">다시 시도</button></p>' : ''}`));
    const b = $('#tl-retry'); if (b) b.addEventListener('click', () => renderTxLive(h));
    return;
  }
  const t = res.tx, ep = res.episode, m = ep.money, row = (res.flows.rows || [])[0];
  document.title = `${short(h)} · ${DE_STATUS[res.status] || res.status} · Intent`;
  fgAddTokens(res.flows.tokens); Object.assign(DE_TOK, res.tokens || {});
  tlTag(DE_STATUS[res.status] || res.status);
  const kpi = (l, v, u) => `<div class="kpi"><span>${l}</span><b>${v}${u ? `<small>${u}</small>` : ''}</b></div>`;
  // 숫자 칸은 짧게 (단위는 이름 칸에): 순이익은 흐름 줄의 원시 값을 유효숫자 6자리로, 없으면 검증기 값 그대로
  const mr = row && row.money && row.cycle && row.money.net_raw != null ? BigInt(row.money.net_raw) : null;
  const net = mr != null ? `${mr < 0n ? '−' : ''}${esc(rvShort((mr < 0n ? -mr : mr).toString(), rvTokMeta(row.cycle.start_token).decimals))}` : m.net == null ? '-' : esc(m.net);
  const unit = m.net == null && mr == null ? '' : m.decimals == null ? '원시 단위' : esc(rvClip(String(m.unit || ''), 8));
  tlSet(`<p class="sr-concl">${tlConclusion(res)}</p>
    <div class="kpis k4">${kpi(`순이익${unit ? ` (${unit})` : ''}`, net)}${kpi('가스비 (ETH)', esc(rvShort(t.gas_fee_wei, 18)))}${kpi('토큰 이동', nf(t.token_transfers), '번')}${kpi('실행', t.success ? '성공' : '실패')}</div>
    <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>흐름</h3></div><div class="pn-b" id="tl-graph"></div></section>
    <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>7개 근거</h3><p>누르면 설명</p></div><div class="pn-b">${tlGates(ep)}</div></section>
    <p style="margin:14px 0 0;font-size:13.5px"><a href="#/screen/${esc(t.from)}" title="${esc(t.from)}">보낸 주소 <span class="mono">${short(t.from)}</span> 판정하기 →</a></p>
    ${tlMore(res, cached)}`);
  const g = $('#tl-graph'); if (g) g.innerHTML = row ? fgGraph(row) : '<p class="note" style="margin:0">스왑·토큰 이동 없음</p>';   // 칸이 생긴 뒤 폭을 재서 그린다
}
function tlPoll(h, job, here) {
  const t0 = Date.now(), alive = () => location.hash === here;
  let misses = 0;
  tlSet(srLiveBox(`<b id="tl-step">분석 시작</b><p class="muted" id="tl-sec">${TL_TIME}</p>`, true));
  tlStop();
  tlTimer = setInterval(() => {
    if (!alive()) return tlStop();
    const sec = Math.round((Date.now() - t0) / 1000), e = $('#tl-sec');
    if (e) e.textContent = `${sec}초 경과 · ${TL_TIME}`;
    if (sec > 300) return tlError(h, '분석이 5분 넘게 끝나지 않았습니다', true);
    fetch('/api/job/' + job).then(r => r.json()).then(j => {
      misses = 0;
      if (!alive()) return;
      if (j.status === 'done') tlShow(h, j.result, false);
      else if (j.status === 'error') j.error === '작업을 찾지 못했습니다' ? renderTxLive(h) : tlError(h, j.error, true);
      else if (j.step && $('#tl-step')) $('#tl-step').textContent = j.step;
    }).catch(() => { if (++misses >= 4) tlError(h, '분석 서버와 연결이 끊겼습니다', true); });
  }, 2000);
}
function tlStart(h) {
  const here = location.hash;
  tlSet(srLiveBox('<b>분석 요청 중</b>', true));
  fetch('/api/tx', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ hash: h }) })
    .then(r => r.json()).then(d => {
      if (location.hash !== here) return;
      if (d.status === 'done') return tlShow(h, d.result, d.cached);
      if (d.job) return tlPoll(h, d.job, here);
      tlError(h, d.error || '분석을 시작하지 못했습니다', !d.quota);
    }).catch(() => location.hash === here && tlError(h, '분석 서버에 연결하지 못했습니다', true));
}
function renderTxLive(h) {
  tlStop();
  document.title = `${short(h)} · 실시간 거래 분석 · Intent`;
  const here = location.hash;
  $('#main').innerHTML = `${tlHead(h)}<div id="tl">${srLiveBox('<b>분석 서버 확인 중</b>', true)}</div>`;
  tlCopyBind();
  if (location.protocol === 'file:' || typeof fetch === 'undefined') return tlNoApi();
  fetch('/api/tx/' + h).then(r => r.json()).then(d => {
    if (location.hash !== here) return;
    if (!d || !d.status) return tlNoApi();   // 분석 API 가 없는 서버
    if (d.status === 'done') return tlShow(h, d.result, true);
    if (d.status === 'running' && d.job) return tlPoll(h, d.job, here);
    tlIntro(h, d.quota);
  }).catch(() => location.hash === here && tlNoApi());
}
