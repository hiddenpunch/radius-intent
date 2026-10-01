/* ── 실시간 분석 (서버 /api) ── */
let liveTimer = 0;
function renderLive(v) {
  clearInterval(liveTimer);
  renderLive.cur = v;
  const isAddr = v.length === 42;
  document.title = `${short(v)} · 실시간 분석 · Intent`;
  $('#main').innerHTML = `
  <div class="ent-k">${isAddr ? '주소' : '거래'} · 실시간 분석</div>
  <div class="aid">${isAddr ? identicon(v, 44) : `<span class="dotic" style="width:44px;height:44px;border-radius:11px">${icTx}</span>`}<div>
    <h1><span class="mono">${short(v)}</span> <span class="tag pending" id="lv-tag">분석 중</span></h1>
    <div class="sub"><span class="mono">${v}</span><a class="iconbtn" href="${isAddr ? scanAddr(v) : scanTx(v)}" target="_blank" rel="noopener">Basescan ↗</a></div>
  </div></div>
  <div id="live"><section class="pn live-wait"><div class="spin"></div><div><b id="lv-step">분석 요청 중</b><p class="muted" id="lv-sec">보통 40~80초 걸립니다</p></div></section></div>`;
  const t0 = Date.now(), here = location.hash;
  let job = null, misses = 0;
  const alive = () => location.hash === here;
  const fail = msg => { clearInterval(liveTimer); liveTimer = 0; if (!alive()) return; $('#lv-tag').textContent = '분석 실패'; $('#live').innerHTML = `<section class="pn live-wait"><div><b>${esc(msg)}</b><p class="muted">잠시 뒤 다시 시도해 주세요. 이미 끝난 분석이면 저장된 결과가 바로 나옵니다.</p><p style="margin:10px 0 0"><button class="btn ghost" id="lv-retry">다시 시도</button></p></div></section>`; $('#lv-retry').addEventListener('click', () => renderLive(v)); };
  const done = (res, cached) => { clearInterval(liveTimer); liveTimer = 0; if (!alive()) return; res.kind === 'address' ? showLiveAddr(res, cached) : showLiveTx(res, cached); };
  const start = (tries = 0) => fetch('/api/analyze', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ value: v }) })
    .then(r => r.json()).then(d => {
      if (d.status === 'done') return done(d.result, d.cached);
      if (!d.job) return fail(d.error || '분석을 시작하지 못했습니다');
      job = d.job; misses = 0;
    }).catch(() => tries < 3 ? setTimeout(() => start(tries + 1), 2000) : fail('분석 서버에 연결하지 못했습니다'));
  start();
  liveTimer = setInterval(() => {
    if (!alive()) { clearInterval(liveTimer); liveTimer = 0; return; }
    const sec = Math.round((Date.now() - t0) / 1000), e1 = $('#lv-sec');
    if (e1) e1.textContent = `${sec}초 경과 · 보통 40~80초 걸립니다`;
    if (sec > 300) return fail('분석이 5분 넘게 끝나지 않았습니다');
    if (!job) return;
    fetch('/api/job/' + job).then(r => r.json()).then(j => {
      misses = 0;
      if (j.status === 'done') done(j.result, false);
      else if (j.status === 'error') j.error === '작업을 찾지 못했습니다' ? (job = null, start()) : fail(j.error);
      else if (j.step && $('#lv-step')) $('#lv-step').textContent = j.step;
    }).catch(() => { if (++misses >= 3) { job = null; misses = 0; start(); } });
  }, 2500);
}
const md = x => esc(x).replace(/`([^`]+)`/g, '<span class="mono">$1</span>');
const liveFoot = (cached, extra) => `<p class="note" style="margin-top:14px">${extra} · LLM 판정은 학습 전 기준선 (Claude Sonnet)${cached ? ' · 저장된 결과' : ''}</p>`;
function quotaLine() { fetch('/api/quota').then(r => r.json()).then(q => { const e = $('#lv-quota'); if (e) e.textContent = `실시간 분석 ${q.used}/${q.limit}회 사용`; }).catch(() => {}); }
function showLiveAddr(res, cached) {
  const L = res.llm, f = res.features, R = res.rules;
  $('#lv-tag').textContent = L.label_ko; $('#lv-tag').className = 'tag';
  $('#live').innerHTML = `
  <p class="summ">${md(L.summary_ko)}</p>
  <div class="af"><span>규칙 판정 <b>${esc(R.verdict)}</b></span><span>LLM 확신 <b>${L.confidence}</b></span><span>다른 후보 <b>${esc(L.alt_ko)}</b></span><span>기록 <b>${nf(res.records)}건</b></span><span>기간 <b>${res.window[0].slice(0, 10)} – ${res.window[1].slice(0, 10)}</b></span>${res.flags && res.flags.proxy_type ? `<span>계정 <b>${esc(res.flags.proxy_type)}</b></span>` : ''}</div>
  <section class="sec">${secHead('판정 근거', `${L.evidence.length}개`)}
    <ol class="ev2">${L.evidence.map(e => `<li><div class="evh"><span class="k k-${e.kind === 'transaction' ? 'check' : e.kind === 'counterparty' ? 'feat' : 'rule'}">${{ feature: '특징', counterparty: '상대', transaction: '거래' }[e.kind]}</span><span class="t">${md(e.claim_ko)}${e.tx_hashes.length ? `<span class="src">${e.tx_hashes.slice(0, 4).map(h => `<a href="#/live/${h}">${short(h)}</a>`).join(' · ')}</span>` : ''}</span><span></span></div></li>`).join('')}</ol>
    <div class="llm"><div class="h"><span>판정이 바뀔 조건</span></div><p>${md(L.what_would_change_mind_ko)}</p></div>
  </section>
  <section class="sec">${secHead('활동 요약')}
    <div class="kpis" style="margin-top:0"><div class="kpi"><span>발신</span><b>${nf(f.outgoing)}<small>건</small></b></div><div class="kpi"><span>수신</span><b>${nf(f.incoming)}<small>건</small></b></div><div class="kpi"><span>발신 간격 중앙값</span><b>${f.outgoing_gap_seconds.median != null ? dur(f.outgoing_gap_seconds.median) : '–'}</b></div><div class="kpi"><span>시간대 균등도</span><b>${f.hour_evenness_0to1}</b></div><div class="kpi"><span>보낸 상대</span><b>${nf(f.distinct_counterparties_out)}<small>곳</small></b></div></div>
    <section class="pn" style="margin-top:12px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>자주 오간 상대</h3><p id="lv-quota"></p></div>
      <div class="xscroll"><table class="tbl"><thead><tr><th>상대</th><th class="who">주소</th><th style="text-align:right">보냄</th><th style="text-align:right">받음</th></tr></thead><tbody>${res.counterparties.map(c => `<tr class="row" data-href="#/live/${c.address.toLowerCase()}"><td class="what">${esc(c.label)}</td><td class="who mono" style="font-size:12px">${short(c.address)}</td><td class="num" style="text-align:right">${c.out}</td><td class="num" style="text-align:right">${c.in}</td></tr>`).join('')}</tbody></table></div></section>
    ${liveFoot(cached, `공개 탐색기 최근 ${nf(res.records)}건 기준, 전체 이력 아님`)}
  </section>`;
  $$('#live tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
  quotaLine();
}
function showLiveTx(res, cached) {
  const L = res.llm, t = res.tx;
  $('#lv-tag').textContent = L.type_ko; $('#lv-tag').className = 'tag';
  $('#live').innerHTML = `
  <p class="summ" style="font-size:16px;color:var(--ink)">${md(L.summary_ko)}</p>
  <div class="af"><span>From <b><a href="#/live/${t.from.address.toLowerCase()}">${esc(t.from.label === 'EOA' ? short(t.from.address) : t.from.label)}</a></b></span><span>To <b>${esc(t.to.label === 'EOA' ? short(t.to.address) : t.to.label)}</b></span><span>시간 <b>${esc((t.timestamp_utc || '').slice(0, 19).replace('T', ' '))} UTC</b></span><span>메서드 <b class="mono">${esc(t.method || '-')}</b></span><span>상태 <b>${esc(t.status || '-')}</b></span><span>LLM 확신 <b>${L.confidence}</b></span></div>
  <section class="sec">${secHead('흐름')}<ol class="steps">${L.flow_ko.map((s2, i) => `<li class="step buy"><span class="pin">${i + 1}</span><div><div class="what">${md(s2)}</div></div></li>`).join('')}</ol></section>
  <section class="sec">${secHead('보낸 주소 맥락')}<p class="summ" style="margin-top:0">${md(L.sender_context_ko)}</p><p style="margin:10px 0 0"><a class="btn ghost" href="#/live/${t.from.address.toLowerCase()}">보낸 주소 분석하기</a></p></section>
  <section class="sec">${secHead('근거', `${L.evidence.length}개`)}<ol class="ev2">${L.evidence.map(e => `<li><div class="evh"><span class="k k-rule">근거</span><span class="t">${md(e.claim_ko)}</span><span></span></div></li>`).join('')}</ol></section>
  ${res.transfers.length ? `<section class="sec">${secHead('토큰 이동', `${res.transfers.length}건`)}<section class="pn" style="overflow:hidden"><div class="xscroll"><table class="tbl"><thead><tr><th>보낸 곳</th><th>받은 곳</th><th style="text-align:right">수량</th></tr></thead><tbody>${res.transfers.map(x => `<tr><td>${esc(x.from.label === 'EOA' ? short(x.from.address) : x.from.label)}</td><td>${esc(x.to.label === 'EOA' ? short(x.to.address) : x.to.label)}</td><td class="num" style="text-align:right">${amt(x.amount)} ${esc(x.token || '')}</td></tr>`).join('')}</tbody></table></div></section></section>` : ''}
  <p class="note" id="lv-quota"></p>${liveFoot(cached, '공개 탐색기 기준')}`;
  quotaLine();
}

