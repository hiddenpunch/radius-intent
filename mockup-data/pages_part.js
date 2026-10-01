/* ── 눈여겨볼 거래 ── */
const NOTABLE = (() => {
  const bc = P.bot.R.cycle.cycles[exCycle];
  const list = [
    { h: T.hash, why: '예시 거래 · 토큰 흐름까지 디코드' },
    { h: bc.bridge.h, why: `같은 사이클의 브리지 반출` },
    { h: P.poison.R.fixed.members[0]?.h, why: '위장 주소가 보낸 먼지 금액' },
    { h: P.relay.rows.find(r => r.out && /바이낸스/.test(ADDR_NAMES[r.peer.toLowerCase()] || ''))?.h, why: '중계 지갑이 거래소로 넘김' },
    { h: P.roundtrip.R.roundtrip.members[P.roundtrip.R.roundtrip.members.length - 1]?.h, why: '왕복 스왑 중 하나' },
  ].filter(x => x.h);
  return list.map(x => ({ ...x, ...txLookup(x.h) }));
})();
function txLookup(h) {
  const hits = D.profiles.map(p => ({ p, r: p.byH.get(h) })).filter(x => x.r);
  if (!hits.length) return {};
  const x = hits.find(x => x.r.out) || hits[0];
  return { p: x.p, r: x.r, hits };
}

/* ── sidebar ── */
function renderSide(active) {
  $('#side').innerHTML = `<a href="#/" class="${active === 'home' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)"><svg viewBox="0 0 24 24" width="60%" height="60%" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 11 12 4l8 7v9h-5v-6H9v6H4z"/></svg></span><span class="t"><b>홈</b><span>주소·거래 조사</span></span></a>
  <h6>주소</h6>${D.profiles.map(p => `<a href="#/a/${p.id}" class="${active === p.id ? 'on' : ''}">${identicon(p.addr, 32)}<span class="t"><b>${esc(p.R.verdict)}</b><span class="mono">${short(p.addr)}</span></span></a>`).join('')}
  <h6>거래</h6>${NOTABLE.map(x => `<a href="#/tx/${x.h}" class="${active === x.h ? 'on' : ''}"><span class="dotic">${icTx}</span><span class="t"><b>${esc(action(x.r))}</b><span class="mono">${short(x.h)}</span></span></a>`).join('')}
  <div class="foot">실제 Base 메인넷 데이터 (${D.measuredAt} 수집). 판정은 규칙 기반 시범이고, 라벨은 공개 정보로 추정한 것입니다. <a href="#/compare">주소 유형 비교 →</a></div>`;
}

/* ── router ── */
const st = { cyc: exCycle, txDir: 'all', txHit: false, txLimit: 100 };
function route() {
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  if (curGraph) curGraph.destroy();
  if (parts[0] === 'a' && P[parts[1]]) { renderSide(parts[1]); renderAddr(P[parts[1]], parts[2] === 'why' ? parts[3] : null); }
  else if (parts[0] === 'tx' && parts[1]) { renderSide(parts[1]); renderTxPage(parts[1]); }
  else if (parts[0] === 'compare') { renderSide('compare'); renderCompare(); }
  else { renderSide('home'); renderHome(); }
  if (!route.keepScroll) scrollTo(0, 0);
  route.keepScroll = false;
}
addEventListener('hashchange', route);
const secHead = (n, t, s) => `<div class="sec-h"><span class="sn">${n}</span><div><h2>${t}</h2>${s ? `<p>${s}</p>` : ''}</div></div>`;
const jumpNav = list => `<nav class="jump">${list.map(([id, t]) => `<button data-jump="${id}">${t}</button>`).join('')}</nav>`;
const bindJump = () => $$('[data-jump]').forEach(b => b.addEventListener('click', () => { const t = document.getElementById(b.dataset.jump); if (t) scrollTo({ top: t.getBoundingClientRect().top + scrollY - 70, behavior: reduce ? 'auto' : 'smooth' }); }));

/* ── home ── */
function renderHome() {
  document.title = 'Intent · Base 주소·거래 조사';
  $('#main').innerHTML = `<div class="home2">
    <h1>주소와 거래를 조사합니다</h1>
    <p class="lead2">Base의 주소나 거래 해시를 넣으면 <b>무엇인지</b>, <b>누구와 연결됐는지</b>, <b>언제 무엇을 했는지</b>를 근거와 함께 보여줍니다.</p>
    <div class="search big" id="home-search"></div>
  </div>
  <div class="cols half" style="margin-top:22px">
    <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>주소 ${D.profiles.length}개</h3><p>이 PoC에서 분석해 둔 주소</p></div>
      <table class="tbl"><tbody>${D.profiles.map(p => `<tr class="row" data-href="#/a/${p.id}"><td style="width:40px">${identicon(p.addr, 28)}</td><td><span class="mono" style="font-size:12.5px">${short(p.addr)}</span><br><span class="muted" style="font-size:12px">${esc(p.origin)}</span></td><td style="text-align:right">${verdictTag(p, 1)}</td></tr>`).join('')}</tbody></table></section>
    <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>거래 예시</h3><p>위 주소들의 거래 ${nf(D.profiles.reduce((s, p) => s + p.rows.length, 0))}건 중 몇 개</p></div>
      <table class="tbl"><tbody>${NOTABLE.map(x => `<tr class="row" data-href="#/tx/${x.h}"><td style="width:40px"><span class="dotic" style="width:28px;height:28px">${icTx}</span></td><td><b style="font-size:13px">${esc(action(x.r))}</b><br><span class="muted" style="font-size:12px">${esc(x.why)} · <span class="mono">${short(x.h)}</span></span></td><td class="tm" style="text-align:right">${x.r.day.slice(2).replace(/-/g, '.')}</td></tr>`).join('')}</tbody></table></section>
  </div>
  <section style="margin-top:22px">${secHead('', '주소 사이의 연결', '분석한 주소들이 함께 쓰는 상대와 서로 오간 거래')}<div id="graph"></div></section>`;
  $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
  mountSearch($('#home-search'));
  GraphView($('#graph'), D.profiles);
}

/* ── address ── */
const SUMMARY = {
  bot: p => `바이낸스에서 ETH가 들어오면 1분 안에 POKT를 나눠 사고, 몇 분 뒤 브리지로 다른 체인에 내보낸다. 이 사이클이 ${p.R.cycle.n}번 반복된다.`,
  human: p => `상대 ${p.f.peers}곳, 기능 ${p.f.methods}가지를 불규칙하게 쓰고 새벽에는 멈춘다. 반복되는 자동화 패턴이 없다.`,
  roundtrip: p => `라우터 한 곳에서 CHEESE를 ${p.R.roundtrip.buys}번 사고 ${p.R.roundtrip.sells}번 파는 일을 24시간 번갈아 한다.`,
  relay: p => `예시 지갑에게 받은 USDC·ETH를 72시간 안에 바이낸스 쪽으로 넘긴다 (${p.R.relay.n}회).`,
  poison: p => `진짜 거래 상대를 흉내 낸 주소다. 0.0000001 ETH를 ${p.R.fixed.n}번 보내 상대의 거래 내역에 섞여 든다.`,
};
function evidence(p) {
  const R = p.R, out = [];
  if (R.cycle.hit) out.push({ k: 'rule', rule: 'cycle', t: `입금 → 매수 → 브리지 반출 사이클 <b>${R.cycle.n}회</b> · 입금 후 첫 매수까지 중앙값 <b>${Math.round(R.cycle.delay / 1000)}초</b>` });
  if (R.roundtrip.hit) out.push({ k: 'rule', rule: 'roundtrip', t: `매수 <b>${R.roundtrip.buys}회</b>와 매도 <b>${R.roundtrip.sells}회</b>를 번갈아 함 (방향 전환 ${pct(R.roundtrip.switchRate)})` });
  if (R.fixed.hit) out.push({ k: 'rule', rule: 'fixed', t: `같은 금액 <b>${amt(Number(R.fixed.wei) / 1e18)} ETH</b>를 <b>${nf(R.fixed.n)}번</b> 보냄 (금액 있는 발신의 ${pct(R.fixed.share)})` });
  if (R.relay.hit) out.push({ k: 'rule', rule: 'relay', t: `받은 뒤 72시간 안에 다른 곳으로 넘김 <b>${R.relay.n}회</b> · 보내는 곳 <b>${R.relay.peers}곳</b>` });
  if (R.allday.hit) out.push({ k: 'rule', rule: 'allday', t: `${nf(R.allday.spanD, 0)}일 동안 24시간 고르게 발신 (균등도 <b>${R.allday.even.toFixed(2)}</b>)` });
  if (p.id === 'bot') out.push({ k: 'feat', t: `발신 ${nf(p.f.sent)}건 중 <b>${nf(p.bridgeOut)}건</b>이 브리지 반출` });
  if (p.id === 'human') {
    out.push({ k: 'feat', t: `거래 상대 <b>${nf(p.f.peers)}곳</b>, 쓴 기능 <b>${p.f.methods}가지</b> · 상위 3개 기능 비중 ${pct(p.f.top3_method_share)}` });
    out.push({ k: 'feat', rule: 'allday', t: `새벽 0–7시 발신 <b>${p.hrs.slice(0, 7).reduce((a, b) => a + b, 0)}건</b> · 발신 간격 중앙값 ${dur(p.f.gap_median_s)}` });
  }
  if (p.id === 'poison') out.push({ k: 'feat', t: `받는 곳이 <b>${nf(p.f.peers)}곳</b>뿐 · 가스비를 다른 주소가 조금씩 채워 줌` });
  (p.extra || []).forEach(x => out.push({ k: 'check', t: esc(x.text), src: x.src }));
  if (R.lookalike.hit && p.id !== 'poison') out.push({ k: 'note', rule: 'lookalike', t: `위장 주소 <b>${R.lookalike.from.length}곳</b>이 <b>${R.lookalike.n}번</b> 접촉 · 이 주소가 노려지고 있다는 신호` });
  if (!out.some(e => e.k === 'rule')) out.unshift({ k: 'rule', t: '걸린 규칙이 없음 · 반복되는 자동화 패턴이 보이지 않음' });
  return out;
}
const KIND = { rule: '규칙', feat: '특징', check: '확인', note: '참고' };
function fill(p) {
  const v = { sent: nf(p.f.sent), span: nf(p.f.span_days, 0), bridge: nf(p.bridgeOut), cycles: nf(p.R.cycle.n), buys: nf(p.R.roundtrip.buys), sells: nf(p.R.roundtrip.sells), fixedN: nf(p.R.fixed.n), relayN: nf(p.R.relay.n), gap: dur(p.f.gap_median_s), peers: nf(p.f.peers), methods: nf(p.f.methods), top3: pct(p.f.top3_method_share) };
  return esc(p.explain).replace(/\{(\w+)\}/g, (_, k) => v[k] != null ? `<b class="num">${v[k]}</b>` : _);
}

function renderAddr(p, openRule) {
  document.title = `${short(p.addr)} · ${p.R.verdict} · Intent`;
  const R = p.R, ev = evidence(p);
  const open = openRule || (ev.find(e => e.rule) || {}).rule;
  $('#main').innerHTML = `
  <div class="ent-k">주소</div>
  <div class="aid">${identicon(p.addr, 44)}<div>
    <h1 class="mono">${short(p.addr)}</h1>
    <div class="sub"><span class="mono">${p.addr}</span><button class="iconbtn" id="copy">복사</button><a class="iconbtn" href="${scanAddr(p.addr)}" target="_blank" rel="noopener">Basescan ↗</a></div>
  </div></div>
  <section class="answer">
    <div class="aq">이 주소는 무엇을 하나</div>
    <div class="aa">${verdictTag(p)}</div>
    <p class="as">${esc(SUMMARY[p.id](p))}</p>
    <div class="af"><span>전체 발신 <b>${p.nonce != null ? nf(p.nonce) : '–'}</b></span><span>분석한 거래 <b>${nf(p.rows.length)}</b></span><span>기간 <b>${nf(p.f.span_days, 0)}일</b></span><span>상대 <b>${nf(p.f.peers)}곳</b></span><span class="muted">${esc(p.origin)} · ${esc(p.window)}</span></div>
    ${jumpNav([['s-why', '① 판단 근거'], ['s-rel', '② 연관 주소'], ['s-hist', '③ 히스토리']])}
  </section>

  <section class="sec" id="s-why">${secHead(1, '왜 이렇게 판단했나', '규칙이 거래 기록에서 찾은 근거 · 근거를 누르면 그림이 펼쳐집니다')}
    <ol class="ev2">${ev.map((e, i) => `<li class="${e.rule ? 'has' : ''}${e.rule === open ? ' open' : ''}" data-rule="${e.rule || ''}"><div class="evh"><span class="n">${i + 1}</span><span class="k k-${e.k}">${KIND[e.k]}</span><span class="t">${e.t}${e.src ? `<span class="src">${esc(e.src)}</span>` : ''}</span>${e.rule ? '<span class="tg">그림</span>' : ''}</div><div class="viz"></div></li>`).join('')}</ol>
    <div class="llm"><div class="h"><span>설명</span><span class="todo">LLM이 위 근거만 보고 쓸 자리 · 지금은 사람이 씀</span></div><p>${fill(p)}</p></div>
    <details class="rules-d"><summary>규칙 6개 전체 결과 · ${RK.filter(k => R[k].hit).length}개 걸림</summary><table class="rules">${RK.map(k => `<tr class="${R[k].hit ? 'hit' : ''}"><td><span class="st${R[k].hit ? ' on' + (p.id === 'poison' && k === 'fixed' ? ' risk' : '') : ''}"></span></td><td><span class="nm">${RULES[k].nm}</span><br><span class="th">${RULES[k].th}</span></td><td class="val">${RULES[k].val(R)}</td></tr>`).join('')}</table></details>
  </section>

  <section class="sec" id="s-rel">${secHead(2, '누구와 연결돼 있나', '왼쪽은 이 주소에 주로 보내는 상대, 오른쪽은 주로 받아 가는 상대')}<div id="graph"></div></section>

  <section class="sec" id="s-hist">${secHead(3, '언제 무엇을 했나', `${p.rows[0].day} ~ ${p.rows[p.rows.length - 1].day} · 거래 ${nf(p.rows.length)}건`)}
    <div class="cols half">
      <section class="pn"><div class="pn-h"><h3>활동</h3><p id="act-sub"></p></div><div class="pn-b"><div class="chart" id="act"></div><div class="legend" style="margin-top:10px"><span><span class="sw" style="background:#5680EF"></span>거래 수</span>${R.cycle.n ? '<span><span class="sw" style="background:var(--pokt);border-radius:50%"></span>사이클</span>' : ''}${p.id === 'bot' ? '<span><span class="sw" style="background:var(--mark)"></span>예시 거래가 있는 날</span>' : ''}</div></div></section>
      <section class="pn"><div class="pn-h"><h3>시간대별 발신</h3><p>KST · 회색 = 새벽 0–7시</p></div><div class="pn-b"><div class="chart" id="hrs"></div><p class="note">새벽 발신 비율 <b>${pct(p.hrs.slice(0, 7).reduce((a, b) => a + b, 0) / (p.hrs.reduce((a, b) => a + b, 0) || 1))}</b> · 균등도 <b>${R.allday.even.toFixed(2)}</b></p></div></section>
    </div>
    <div id="txs" style="margin-top:16px"></div>
  </section>`;
  $('#copy').addEventListener('click', () => { navigator.clipboard?.writeText(p.addr).then(() => toast('주소를 복사했습니다'), () => toast('복사하지 못했습니다')); });
  bindJump();
  $$('.ev2 li.has .evh').forEach(h => h.addEventListener('click', () => {
    const li = h.parentElement, was = li.classList.contains('open');
    $$('.ev2 li.open').forEach(x => { x.classList.remove('open'); $('.viz', x).innerHTML = ''; });
    if (!was) { li.classList.add('open'); patternViz(p, li.dataset.rule, $('.viz', li)); }
  }));
  const first = $('.ev2 li.open'); if (first) patternViz(p, first.dataset.rule, $('.viz', first));
  GraphView($('#graph'), [p], { focus: p });
  drawActivity(p); drawHours(p, $('#hrs'), 110);
  renderTxList(p, $('#txs'));
  if (openRule && first) setTimeout(() => scrollTo({ top: first.getBoundingClientRect().top + scrollY - 80 }), 0);
}

function drawActivity(p) {
  const box = $('#act'); if (!box) return; box.innerHTML = '';
  const rows = p.rows, d0 = new Date(rows[0].day + 'T00:00:00Z'), d1 = new Date(rows[rows.length - 1].day + 'T00:00:00Z');
  const nDays = Math.round((d1 - d0) / 864e5) + 1, weekly = nDays > 200, binDays = weekly ? 7 : 1, nb = Math.ceil(nDays / binDays);
  const bins = Array.from({ length: nb }, (_, i) => ({ n: 0, cyc: 0, ex: false, d: new Date(d0.getTime() + i * binDays * 864e5).toISOString().slice(0, 10) }));
  const bi = day => Math.floor(Math.round((new Date(day + 'T00:00:00Z') - d0) / 864e5) / binDays);
  rows.forEach(r => { bins[bi(r.day)].n++; if (r.h === T.hash) bins[bi(r.day)].ex = true; });
  p.R.cycle.cycles.forEach(c => bins[bi(c.start.day)].cyc++);
  $('#act-sub').textContent = `${weekly ? '주별' : '날짜별'} 거래 수`;
  const W = Math.max(260, box.clientWidth), H = 150, L = 28, B = 20, Tp = 12, bw = (W - L) / nb;
  const mx = Math.max(...bins.map(b => b.n)), niceMax = Math.ceil(mx / 10) * 10 || 1;
  const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` }, box);
  [0, 0.5, 1].forEach(f => { const y = Tp + (1 - f) * (H - Tp - B); el('line', { x1: L, x2: W, y1: y, y2: y, stroke: f ? '#EEEDE7' : '#CFCDC4' }, svg); el('text', { x: L - 6, y: y + 3.5, 'font-size': 10, fill: '#8A8981', 'text-anchor': 'end' }, svg).textContent = Math.round(niceMax * f); });
  let lastM = '';
  bins.forEach((b, i) => {
    const x = L + i * bw, h = b.n / niceMax * (H - Tp - B), y = H - B - h;
    if (b.ex) el('rect', { x: x - 1, y: Tp, width: bw + 2, height: H - Tp - B, fill: '#FFE14D', opacity: .55 }, svg);
    el('rect', { x: x + Math.min(1, bw * 0.15), y, width: Math.max(1, bw - Math.min(2, bw * 0.3)), height: h, fill: b.n > mx * 0.6 ? '#2F5AD8' : '#5680EF', rx: Math.min(2, bw / 3) }, svg);
    if (b.cyc) el('circle', { cx: x + bw / 2, cy: Math.max(Tp + 3, y - 5), r: 2.6, fill: '#EC7428' }, svg);
    el('rect', { x, y: Tp, width: bw, height: H - Tp - B, fill: 'transparent', 'data-tip': `${weekly ? b.d + ' 주' : b.d + ' (' + WD[new Date(b.d + 'T00:00:00Z').getUTCDay()] + ')'}\n거래 ${b.n}건${b.cyc ? `\n사이클 ${b.cyc}번` : ''}${b.ex ? '\n예시 거래가 있는 날' : ''}` }, svg);
    const m = b.d.slice(0, 7);
    if (m !== lastM) { lastM = m; if (x < W - 24) el('text', { x, y: H - 5, 'font-size': 10, fill: '#8A8981', class: 'mlab' }, svg).textContent = `${b.d.slice(2, 4)}.${b.d.slice(5, 7)}`; }
  });
  let lx = -99; $$('text.mlab', svg).forEach(t => { const x = +t.getAttribute('x'); if (x - lx < 34) t.remove(); else lx = x; });
}

function drawHours(p, box, H = 100) {
  if (!box) return; box.innerHTML = '';
  const tot = p.hrs.reduce((a, b) => a + b, 0) || 1, share = p.hrs.map(c => c / tot);
  const W = Math.max(240, box.clientWidth), B = 16, bw = W / 24, max = Math.max(0.1, ...share);
  const svg = el('svg', { width: W, height: H + B, viewBox: `0 0 ${W} ${H + B}` }, box);
  el('rect', { x: 0, y: 0, width: bw * 7, height: H, fill: '#F2F0EA' }, svg);
  el('line', { x1: 0, x2: W, y1: H + .5, y2: H + .5, stroke: '#CFCDC4' }, svg);
  share.forEach((s, h) => {
    const bh = s ? Math.max(2, s / max * (H - 8)) : 0;
    el('rect', { x: h * bw + 1.5, y: H - bh, width: Math.max(1, bw - 3), height: bh, rx: 2, fill: '#111110' }, svg);
    el('rect', { x: h * bw, y: 0, width: bw, height: H, fill: 'transparent', 'data-tip': `${String(h).padStart(2, '0')}시 · ${p.hrs[h]}건 (${(s * 100).toFixed(1)}%)` }, svg);
    if (h % 6 === 0) el('text', { x: h * bw + 2, y: H + 12, 'font-size': 10, fill: '#8A8981' }, svg).textContent = `${String(h).padStart(2, '0')}시`;
  });
}

/* 근거 하나를 그림으로 */
function patternViz(p, rule, box) {
  const R = p.R;
  const memberTable = (rows, cap = 12) => rows.length ? `<div class="xscroll" style="margin-top:14px"><table class="tbl"><thead><tr><th>시간 (KST)</th><th>방향</th><th>내용</th><th class="who">상대</th></tr></thead><tbody>${rows.slice(0, cap).map(r => `<tr class="row${r.h === T.hash ? ' ex' : ''}" data-h="${r.h}"><td class="tm">${r.day.slice(2).replace(/-/g, '.')} ${r.time.slice(0, 5)}</td><td><span class="dir ${r.out ? 'o' : 'i'}">${r.out ? '발신' : '수신'}</span></td><td class="what">${esc(action(r))}</td><td class="who">${r.out ? '→' : '←'} ${esc(peerName(r.peer, r.pn))}</td></tr>`).join('')}</tbody></table></div>${rows.length > cap ? `<p class="note">해당 거래 ${nf(rows.length)}건 중 최근 ${cap}건 · 전체는 ③ 히스토리에서 "규칙에 걸린 거래만"으로</p>` : ''}` : '';
  if (rule === 'cycle' && R.cycle.n) {
    box.innerHTML = `<div class="cols half">
      <div><div class="legend" style="margin-bottom:10px"><span><span class="sw" style="background:#fff;border:2px solid var(--ink3);border-radius:50%"></span>입금</span><span><span class="sw" style="background:var(--pokt);width:3px"></span>매수</span><span><span class="sw" style="background:var(--ink);transform:rotate(45deg) scale(.8)"></span>브리지 반출</span><span>· 줄 하나 = 사이클 하나, 누르면 오른쪽에</span></div><div class="raster" id="raster" tabindex="0" aria-label="사이클 목록, 위아래 화살표로 선택"></div></div>
      <div><div class="det-h"><b id="det-h"></b> <span id="det-p"></span></div><div style="display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 12px" id="det-sum"></div><ol class="steps" id="det"></ol><p class="note" id="det-note"></p></div>
    </div>`;
    if (st.cyc >= R.cycle.n || p.id !== 'bot') st.cyc = p.id === 'bot' ? exCycle : 0;
    drawRaster(p); renderCycle(p);
    $('#raster').addEventListener('keydown', e => { if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); selCycle(p, st.cyc + (e.key === 'ArrowDown' ? 1 : -1)); } });
    return;
  }
  let body = '';
  if (rule === 'roundtrip') {
    const sw = R.roundtrip.members;
    body = `<div class="legend" style="margin-bottom:8px"><span><span class="sw" style="background:var(--pokt)"></span>매수</span><span><span class="sw" style="background:var(--ink)"></span>매도</span><span>· 칸 하나 = 스왑 하나, 시간순</span></div><div style="display:flex;flex-wrap:wrap;gap:3px">${sw.map(r => `<span data-tip="${r.day} ${r.time.slice(0, 5)}\n${esc(action(r))}" style="width:12px;height:12px;border-radius:2px;background:${isBuyRow(r) ? 'var(--pokt)' : 'var(--ink)'}"></span>`).join('')}</div>` + memberTable(sw.slice().reverse());
  } else if (rule === 'fixed') {
    const cnt = new Map(); p.rows.filter(r => r.out && r.wei > 0n).forEach(r => cnt.set(String(r.wei), (cnt.get(String(r.wei)) || 0) + 1));
    const top = [...cnt].sort((a, b) => b[1] - a[1]).slice(0, 6), mx = top[0][1];
    body = `<p class="note" style="margin:0 0 10px">금액 있는 발신 ${nf(R.fixed.of)}건을 금액별로 셌습니다.</p><div style="display:grid;gap:6px">${top.map(([w, c], i) => `<div style="display:grid;grid-template-columns:120px minmax(0,1fr) 60px;gap:10px;align-items:center;font-size:13px"><span class="mono" style="font-size:12px">${amt(Number(w) / 1e18)} ETH</span><span style="height:14px;border-radius:3px;background:${i === 0 ? (p.id === 'poison' ? 'var(--risk)' : 'var(--ink)') : '#CFCDC4'};width:${Math.max(2, c / mx * 100)}%"></span><span class="num" style="text-align:right">${nf(c)}회</span></div>`).join('')}</div>` + memberTable(R.fixed.members.slice().reverse());
  } else if (rule === 'relay') {
    const m = R.relay.members, pairs = []; for (let i = 0; i < m.length; i += 2) pairs.push([m[i], m[i + 1]]);
    body = `<div class="xscroll"><table class="tbl"><thead><tr><th>받음</th><th>걸린 시간</th><th>넘김</th></tr></thead><tbody>${pairs.slice(0, 12).map(([a, b]) => `<tr><td><span class="tm">${a.day.slice(5).replace('-', '.')} ${a.time.slice(0, 5)}</span><br><a class="what" href="#/tx/${a.h}">${esc(action(a))}</a><br><span class="muted">← ${esc(peerName(a.peer, a.pn))}</span></td><td class="num">${dur((tms(b) - tms(a)) / 1000)}</td><td><span class="tm">${b.day.slice(5).replace('-', '.')} ${b.time.slice(0, 5)}</span><br><a class="what" href="#/tx/${b.h}">${esc(action(b))}</a><br><span class="muted">→ ${esc(peerName(b.peer, b.pn))}</span></td></tr>`).join('')}</tbody></table></div>`;
  } else if (rule === 'lookalike') {
    const genuine = [...new Set(p.rows.filter(r => r.out).map(r => r.peer.toLowerCase()))];
    const hl = s => s ? `<em>${s.slice(0, 6)}</em>${s.slice(6, -3)}<em>${s.slice(-3)}</em>` : '';
    const cnt = new Map(); R.lookalike.members.forEach(r => cnt.set(r.peer, (cnt.get(r.peer) || 0) + 1));
    const list = [...cnt].sort((a, b) => b[1] - a[1]).slice(0, 6);
    body = `<p class="note" style="margin:0 0 10px">이 주소가 실제로 돈을 보낸 상대와 앞 4자리·끝 3자리가 같은 주소들입니다. 먼지 금액을 보내 거래 내역에 섞여 들어가, 주소를 복사할 때 가짜를 집게 만듭니다.</p><div class="twin" style="display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))">${list.map(([a, c]) => { const g = genuine.find(x => lookalike(a, x)) || ''; return `<div class="addr"><div class="lb"><b>진짜 · ${esc(peerName(g, ''))}</b><span></span></div><span class="mono">${hl(g)}</span><div class="lb" style="margin-top:8px"><b class="r">위장 · ${c}번 접촉</b></div><span class="mono">${hl(a)}</span></div>`; }).join('')}</div>` + memberTable(R.lookalike.members.slice().reverse(), 8);
  } else if (rule === 'allday') {
    body = `<div class="chart" id="hrs-big"></div><p class="note">시간대별 발신 비율이 고를수록 균등도가 1에 가깝습니다. 사람은 자는 시간에 멈추고, 프로그램은 멈추지 않습니다.</p>`;
  }
  box.innerHTML = body;
  if (rule === 'allday') drawHours(p, $('#hrs-big', box), 120);
  bindRows(box);
}
const isBuyRow = r => r.out && r.ok && (/ETHForTokens/i.test(r.m) || (/swap/i.test(r.m) && r.tok.some(x => x[0] === '+') && (r.wei > 0n || r.tok.some(x => x[0] === '-'))));

function drawRaster(p) {
  const box = $('#raster'); if (!box) return; box.innerHTML = '';
  const cyc = p.R.cycle.cycles, W = Math.max(260, box.clientWidth), rh = 13, L = 46, Tp = 18, Rm = 6;
  const maxS = Math.max(...cyc.map(c => c.dur / 1000)), XM = Math.min(1800, Math.ceil(maxS / 300) * 300);
  const X = s => L + Math.min(s, XM) / XM * (W - L - Rm), H = Tp + cyc.length * rh + 2;
  const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` }, box);
  for (let m = 0; m <= XM / 60; m += 5) { el('line', { x1: X(m * 60), x2: X(m * 60), y1: Tp - 4, y2: H, stroke: '#EEEDE7' }, svg); el('text', { x: X(m * 60), y: 10, 'font-size': 10, fill: '#8A8981', 'text-anchor': !m ? 'start' : m * 60 >= XM ? 'end' : 'middle' }, svg).textContent = m ? `+${m}분` : '입금'; }
  cyc.forEach((c, i) => {
    const y = Tp + i * rh, t0 = tms(c.start), off = r => (tms(r) - t0) / 1000;
    const g = el('g', { class: 'rrow' + (i === st.cyc ? ' sel' : ''), 'data-i': i, 'data-tip': `#${i + 1} · ${c.start.day} ${c.start.time.slice(0, 5)}\n입금 ${amt(Number(c.start.wei) / 1e18)} ETH → 매수 ${c.buys.length}번 → ${mmss(c.dur / 1000)} 뒤 반출` }, svg);
    el('rect', { class: 'bg', x: 0, y, width: W, height: rh, rx: 3 }, g);
    const isEx = p.id === 'bot' && i === exCycle;
    el('text', { x: 3, y: y + rh - 3.5, 'font-size': 9.5, fill: isEx ? '#111110' : '#8A8981', 'font-weight': isEx ? 700 : 400, 'font-family': 'JetBrains Mono, monospace' }, g).textContent = c.start.day.slice(5).replace('-', '.');
    el('line', { x1: X(0), x2: X(c.dur / 1000), y1: y + rh / 2, y2: y + rh / 2, stroke: '#D9D7CF' }, g);
    el('circle', { cx: X(0), cy: y + rh / 2, r: 3.2, fill: '#fff', stroke: '#8A8981', 'stroke-width': 1.5 }, g);
    c.buys.forEach(b => el('rect', { x: X(off(b)) - 1.25, y: y + 2, width: 2.5, height: rh - 4, rx: 1, fill: '#EC7428' }, g));
    const bx = X(off(c.bridge)), by = y + rh / 2;
    el('path', { d: `M${bx},${by - 4.2} L${bx + 4.2},${by} L${bx},${by + 4.2} L${bx - 4.2},${by} Z`, fill: '#111110' }, g);
    g.addEventListener('click', () => selCycle(p, i));
  });
}
function selCycle(p, i) { st.cyc = Math.max(0, Math.min(p.R.cycle.n - 1, i)); $$('#raster .rrow').forEach(g => g.classList.toggle('sel', +g.dataset.i === st.cyc)); renderCycle(p); }
const stepsHtml = (c, curH) => {
  const t0 = tms(c.start);
  return c.members.map(r => {
    const off = (tms(r) - t0) / 1000, kind = r === c.start ? 'in' : r === c.bridge ? 'br' : 'buy', cur = r.h === curH;
    return `<li class="step ${kind}${cur ? ' ex' : ''}"><span class="pin">${kind === 'in' ? '↘' : kind === 'buy' ? '＋' : '↗'}</span><div><div class="when"><b>${off ? '+' + mmss(off) : '0초'}</b>${r.time} KST</div><div class="what"><a href="#/tx/${r.h}">${esc(kind === 'in' ? action(r).replace('받음', '입금') : kind === 'br' ? action(r) : action(r) + ' 매수')}</a> ${cur ? '<span class="flag k">이 거래</span>' : r.h === T.hash ? '<span class="flag">예시 거래</span>' : ''}</div><div class="who">${r.out ? '→' : '←'} ${esc(peerName(r.peer, r.pn))}${kind === 'br' ? ' · 다른 체인으로' : ''}</div></div></li>`;
  }).join('');
};
function renderCycle(p) {
  const c = p.R.cycle.cycles[st.cyc], isEx = p.id === 'bot' && st.cyc === exCycle;
  $('#det-h').textContent = `사이클 #${st.cyc + 1} · ${+c.start.day.slice(5, 7)}월 ${+c.start.day.slice(8)}일 ${c.start.time.slice(0, 5)}`;
  $('#det-p').innerHTML = isEx ? '<span class="flag k">예시 거래가 든 사이클</span>' : '';
  const bought = c.buys.reduce((s, b) => s + ((b.tok.find(x => x[0] === '+') || [])[2] || 0), 0);
  const sentOut = (c.bridge.tok.find(x => x[0] === '-') || [])[2] || 0;
  $('#det-sum').innerHTML = `<span class="chip">첫 매수까지 <b>${mmss(c.delay / 1000)}</b></span><span class="chip">매수 <b>${c.buys.length}번</b> · ${nf(bought)} POKT</span><span class="chip">반출까지 <b>${mmss(c.dur / 1000)}</b></span>`;
  $('#det').innerHTML = stepsHtml(c, null);
  $('#det-note').innerHTML = sentOut > bought * 1.05 ? `반출한 POKT(<b>${nf(sentOut)}</b>)가 이번 사이클에 산 양(<b>${nf(bought)}</b>)보다 많습니다. 앞 사이클에서 사 둔 물량까지 모아 내보냅니다.` : '';
}

/* 거래 목록 */
function txRowHtml(p, r, cur) {
  const rs = p.ruleOf.get(r.h), fl = [];
  if (rs) rs.forEach(k => { if (p.R[k].hit || k === 'lookalike') fl.push(`<span class="flag${k === 'lookalike' ? ' r' : k === 'cycle' ? ' o' : ''}">${k === 'lookalike' ? '위장 주소' : RULES[k].sh}</span>`); });
  if (r.h === T.hash) fl.unshift('<span class="flag k">예시 거래</span>');
  if (!r.ok) fl.push('<span class="flag">실패</span>');
  return `<tr class="row${cur ? ' ex' : ''}${r.ok ? '' : ' fail'}" data-h="${r.h}"><td class="tm">${r.time.slice(0, 5)}</td><td><span class="dir ${r.out ? 'o' : 'i'}">${r.out ? '발신' : '수신'}</span></td><td class="what">${esc(action(r))}</td><td class="who">${r.out ? '→' : '←'} ${esc(peerName(r.peer, r.pn))}</td><td><span class="fl">${fl.join('')}</span></td></tr>`;
}
function renderTxList(p, box) {
  const rows = p.rows.slice().reverse().filter(r => (st.txDir === 'all' || (st.txDir === 'out') === r.out) && (!st.txHit || p.ruleOf.has(r.h)));
  const shown = rows.slice(0, st.txLimit);
  let html = '', lastDay = '';
  for (const r of shown) {
    if (r.day !== lastDay) { lastDay = r.day; html += `<tr class="day"><td colspan="5">${r.day} (${WD[new Date(r.day + 'T00:00:00Z').getUTCDay()]})</td></tr>`; }
    html += txRowHtml(p, r, false);
  }
  box.innerHTML = `<section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:12px"><h3>거래 기록</h3><div class="filters" style="margin:0">
    <div class="grp">${[['all', '전체'], ['out', '발신'], ['in', '수신']].map(([k, l]) => `<button data-dir="${k}" class="${st.txDir === k ? 'on' : ''}">${l}</button>`).join('')}</div>
    <label><input type="checkbox" data-hit ${st.txHit ? 'checked' : ''}> 규칙에 걸린 거래만</label><span class="cnt">${nf(rows.length)}건 · 최신순 · 누르면 거래 조사</span></div></div>
  <div class="xscroll"><table class="tbl"><thead><tr><th>시간</th><th>방향</th><th>내용</th><th class="who">상대</th><th>표시</th></tr></thead><tbody>${html || '<tr><td colspan="5" class="empty">조건에 맞는 거래가 없습니다</td></tr>'}</tbody></table></div></section>
  ${rows.length > shown.length ? `<button class="more">${nf(rows.length - shown.length)}건 더 보기</button>` : ''}`;
  $$('[data-dir]', box).forEach(b => b.addEventListener('click', () => { st.txDir = b.dataset.dir; st.txLimit = 100; renderTxList(p, box); }));
  $('[data-hit]', box).addEventListener('change', e => { st.txHit = e.target.checked; st.txLimit = 100; renderTxList(p, box); });
  $('.more', box)?.addEventListener('click', () => { st.txLimit += 300; renderTxList(p, box); });
  bindRows(box);
}
function bindRows(root) { $$('tr.row[data-h]', root).forEach(tr => tr.addEventListener('click', () => { location.hash = '/tx/' + tr.dataset.h; })); }
function openTx(p, h) { location.hash = '/tx/' + h; }

/* ── 거래 페이지 ── */
const SK = {
  N: {
    W:  { t: '예시 지갑', s: `${amt(T.value_eth)} ETH 보냄`, col: 0, w: 1 },
    X:  { t: 'Paraswap', s: '주문을 풀 4곳으로 나눔', col: 1 },
    A:  { ts: '풀 A', t: '풀 A · WETH→POKT', s: `${amt(Lg(272).amt)} WETH → ${nf(Lg(271).amt)} POKT`, col: 2 },
    B:  { ts: '풀 B', t: '풀 B · WETH→USDC', s: `${amt(Lg(276).amt)} WETH → ${nf(Lg(275).amt, 2)} USDC`, col: 2 },
    C:  { ts: '풀 C', t: '풀 C · USDC→POKT', s: `${nf(Lg(279).amt, 2)} USDC → ${nf(Lg(278).amt)} POKT`, col: 3 },
    D:  { ts: '풀 D · Uniswap V3', t: '풀 D · Uniswap V3', s: `${nf(Lg(282).amt, 2)} USDC → ${nf(Lg(281).amt)} POKT`, col: 3 },
    W2: { t: '예시 지갑', s: `${nf(poktOut)} POKT 받음`, col: 4, w: 1, hl: 1 },
  },
  E: [
    ['W', 'X', T.value_eth, 'eth'], ['X', 'A', Lg(272).amt, 'eth'], ['X', 'B', Lg(276).amt, 'eth'],
    ['B', 'C', Lg(276).amt * Lg(279).amt / Lg(275).amt, 'usdc'], ['B', 'D', Lg(276).amt * Lg(282).amt / Lg(275).amt, 'usdc'],
    ['A', 'W2', Lg(271).amt / poktOut * T.value_eth, 'pokt'], ['C', 'W2', Lg(278).amt / poktOut * T.value_eth, 'pokt'], ['D', 'W2', Lg(281).amt / poktOut * T.value_eth, 'pokt'],
  ],
};
function drawSankey() {
  const box = $('#sankey'); if (!box) return;
  const W = box.clientWidth, horiz = W >= 860;
  box.innerHTML = '';
  const px = 36 / T.value_eth, pos = {}; let H, chH = 58;
  if (horiz) {
    const cw = Math.min(190, (W - 4 * 36) / 5); H = 400; const step = (W - cw) / 4; if (cw < 170) chH = 68;
    const cy = { W: 200, X: 200, A: 58, B: 262, C: 196, D: 336, W2: 200 };
    for (const k in SK.N) pos[k] = { x: cw / 2 + SK.N[k].col * step, y: cy[k], w: cw };
  } else {
    const narrow = W < 520; chH = narrow ? 76 : 60; const rs = chH + (narrow ? 44 : 52); H = chH + 4 * rs + 4;
    const big = Math.min(240, W - 16), two = Math.min(230, (W - 8) / 2 - 4);
    pos.W = { x: W / 2, y: chH / 2, w: big }; pos.X = { x: W / 2, y: chH / 2 + rs, w: big };
    pos.A = { x: 4 + (W - 8) * 0.25, y: chH / 2 + rs * 2, w: two }; pos.B = { x: 4 + (W - 8) * 0.75, y: chH / 2 + rs * 2, w: two };
    const laneX = pos.A.x - two / 2 + 14, rl = laneX + 14, rw = W - 4 - rl, cw3 = Math.min(230, (rw - 8) / 2);
    pos.lane = laneX;
    pos.C = { x: rl + rw * 0.25, y: chH / 2 + rs * 3, w: cw3 }; pos.D = { x: rl + rw * 0.75, y: chH / 2 + rs * 3, w: cw3 };
    if (pos.C.x - cw3 / 2 < rl) { pos.C.x = rl + cw3 / 2; pos.D.x = W - 4 - cw3 / 2; }
    pos.W2 = { x: W / 2, y: chH / 2 + rs * 4, w: big };
    box.classList.toggle('narrow', narrow);
  }
  box.style.height = H + 'px';
  const svg = el('svg', { width: W, height: H, viewBox: `0 0 ${W} ${H}` }, box);
  const outOff = {}, inOff = {}, tot = (k, dir) => SK.E.filter(e => e[dir] === k).reduce((s, e) => s + e[2] * px, 0);
  SK.E.forEach(([a, b, v, c], i) => {
    const th = Math.max(2, v * px), A = pos[a], B = pos[b];
    outOff[a] = outOff[a] ?? -tot(a, 0) / 2; inOff[b] = inOff[b] ?? -tot(b, 1) / 2;
    const so = outOff[a] + th / 2, to = inOff[b] + th / 2; outOff[a] += th; inOff[b] += th;
    let d;
    if (horiz) { const x1 = A.x + A.w / 2, y1 = A.y + so, x2 = B.x - B.w / 2, y2 = B.y + to, mx = (x1 + x2) / 2; d = `M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`; }
    else if (a === 'A' && b === 'W2') { const lx = pos.lane, y1 = A.y + chH / 2, x2 = B.x + to, y2 = B.y - chH / 2, yl = pos.C.y + chH / 2 - 6; d = `M${lx},${y1} L${lx},${yl} C${lx},${(yl + y2) / 2 + 6} ${x2},${(yl + y2) / 2 - 6} ${x2},${y2}`; }
    else { const x1 = A.x + so, y1 = A.y + chH / 2, x2 = B.x + to, y2 = B.y - chH / 2, my = (y1 + y2) / 2; d = `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`; }
    el('path', { d, class: `rib ${c}`, 'stroke-width': th }, svg);
    if (!reduce) { const f = el('path', { d, class: 'flowdash', 'stroke-width': Math.min(3, th * .5) }, svg); f.style.animationDelay = (i * -0.13) + 's'; }
  });
  for (const k in SK.N) {
    const n = SK.N[k], q = pos[k], d = document.createElement('div');
    d.className = 'sk-card' + (n.w ? ' w' : '') + (n.hl ? ' hl' : '');
    d.style.cssText = `left:${q.x - q.w / 2}px;top:${q.y - chH / 2}px;width:${q.w}px;height:${chH}px`;
    d.innerHTML = `<b>${esc(horiz || W >= 520 ? n.t : (n.ts || n.t))}</b><span>${esc(n.s)}</span>`;
    box.appendChild(d);
  }
}

/* 이 거래가 주소 기록 안에서 무엇이었나 */
function txRole(p, r) {
  const ci = p.R.cycle.cycles.findIndex(c => c.members.includes(r));
  if (ci >= 0) {
    const c = p.R.cycle.cycles[ci], step = r === c.start ? '입금 (사이클의 시작)' : r === c.bridge ? '브리지 반출 (사이클의 끝)' : `${c.buys.indexOf(r) + 1}번째 매수`;
    return { ci, text: `${short(p.addr)}의 입금 → 매수 → 반출 사이클 #${ci + 1}의 ${step}입니다. 같은 사이클이 ${p.R.cycle.n}번 반복됩니다.` };
  }
  const rs = p.ruleOf.get(r.h) || new Set();
  if (rs.has('lookalike')) { const g = p.rows.filter(x => x.out).map(x => x.peer).find(a => lookalike(r.peer, a)); return { text: `위장 주소가 보낸 거래입니다. ${short(p.addr)}의 진짜 상대 ${g ? peerName(g, '') + '(' + short(g) + ')' : ''}를 흉내 낸 주소입니다.` }; }
  if (rs.has('fixed') && p.R.fixed.hit) return { text: `${short(p.addr)}가 같은 금액(${amt(Number(p.R.fixed.wei) / 1e18)} ETH)으로 ${p.R.fixed.n}번 보낸 거래 중 하나입니다.` };
  if (rs.has('roundtrip') && p.R.roundtrip.hit) return { text: `${short(p.addr)}가 매수와 매도를 번갈아 하는 왕복 스왑 중 ${isBuyRow(r) ? '매수' : '매도'}입니다.` };
  if (rs.has('relay') && p.R.relay.hit) return { text: `${short(p.addr)}가 받은 돈을 72시간 안에 넘기는 흐름의 일부입니다.` };
  return { text: `${short(p.addr)}의 거래 ${nf(p.rows.length)}건 중 하나로, 걸린 규칙은 없습니다.` };
}
function partyCard(addr, pn, pc, role) {
  const q = byAddr(addr);
  if (q) return `<a class="party" href="#/a/${q.id}">${identicon(q.addr, 36)}<div><span class="pr">${role}</span><b class="mono">${short(q.addr)}</b><div>${verdictTag(q, 1)}</div></div><span class="go">주소 조사 →</span></a>`;
  const kind = ontoKind(addr, pn, pc, false);
  return `<a class="party" href="${scanAddr(addr)}" target="_blank" rel="noopener"><span class="oico" style="width:36px;height:36px;background:${OT[kind].c}"><svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICON[OT[kind].ic]}</svg></span><div><span class="pr">${role}</span><b>${esc(peerName(addr, pn))}</b><div class="muted mono" style="font-size:11.5px">${short(addr)} · ${OT[kind].ko}</div></div><span class="go">Basescan ↗</span></a>`;
}
function renderTxPage(h) {
  const L = txLookup(h);
  if (!L.p) { $('#main').innerHTML = `<div class="empty" style="padding:80px 0"><b>이 PoC에 없는 거래입니다</b>분석한 주소 다섯 곳의 거래만 조사할 수 있습니다.<div style="margin-top:14px"><a class="btn ghost" href="#/">홈으로</a></div></div>`; return; }
  const { p, r } = L, isEx = h === T.hash;
  document.title = `거래 ${short(h)} · Intent`;
  const from = r.out ? p.addr : r.peer, to = r.out ? r.peer : p.addr;
  const role = txRole(p, r);
  const idx = p.rows.indexOf(r), near = p.rows.slice(Math.max(0, idx - 5), idx + 6);
  const expected = isEx ? +T.swapData[4] / 1e6 : 0, ethUsd = Lg(275).amt / Lg(276).amt;
  const fromName = byAddr(from) ? short(from) : peerName(from, r.out ? '' : r.pn), toName = byAddr(to) ? short(to) : peerName(to, r.out ? r.pn : '');
  $('#main').innerHTML = `
  <div class="ent-k">거래</div>
  <div class="aid"><span class="dotic" style="width:44px;height:44px;border-radius:11px">${icTx}</span><div>
    <h1 class="mono">${short(h)}</h1>
    <div class="sub"><span class="mono">${h}</span><a class="iconbtn" href="${scanTx(h)}" target="_blank" rel="noopener">Basescan ↗</a></div>
  </div></div>
  <section class="answer">
    <div class="aq">이 거래는 무엇이었나</div>
    <div class="aa tx">${esc(action(r))}${r.ok ? '' : ' <span class="flag">실패</span>'}</div>
    <p class="as"><b>${esc(fromName)}</b> → <b>${esc(toName)}</b> · ${r.day} ${r.time} KST<br>${esc(role.text)}</p>
    ${jumpNav([['s-what', '① 무슨 일이 있었나'], ['s-who', '② 연관 주소'], ['s-ctx', '③ 앞뒤 맥락']])}
  </section>

  <section class="sec" id="s-what">${secHead(1, '무슨 일이 있었나', isEx ? `토큰 이동 ${T.legs.length}건을 흐름으로 풀었습니다 · 선 굵기 = 옮긴 금액` : '이 거래로 오간 자산')}
    ${isEx ? `<div class="kpis" style="margin-top:0">
      <div class="kpi"><span>보냄</span><b>${amt(T.value_eth)}<small>ETH</small></b></div><div class="kpi"><span>받음</span><b>${nf(poktOut)}<small>POKT</small></b></div>
      <div class="kpi"><span>나뉜 풀</span><b>4<small>곳</small></b></div><div class="kpi"><span>견적 대비</span><b>${(poktOut / expected * 100).toFixed(2)}<small>%</small></b></div><div class="kpi"><span>수수료</span><b>$${(T.fee_eth * ethUsd).toFixed(3)}</b></div></div>
      <section class="pn" style="margin-top:12px"><div class="pn-b"><div class="sankey" id="sankey"></div><div class="legend" style="margin-top:12px"><span><span class="sw" style="background:var(--eth)"></span>ETH · WETH</span><span><span class="sw" style="background:var(--usdc)"></span>USDC</span><span><span class="sw" style="background:var(--pokt)"></span>POKT</span></div></div></section>`
    : `<section class="pn"><div class="pn-b"><div class="flow1"><div class="fp">${esc(fromName)}<span class="mono">${short(from)}</span></div><div class="fa">${[Number(r.wei) > 0 ? `${amt(Number(r.wei) / 1e18)} ETH` : '', ...r.tok.map(x => `${x[0] === '+' ? '받음' : '보냄'} ${amt(x[2])} ${x[1]}`)].filter(Boolean).map(s => `<span>${esc(s)}</span>`).join('') || '<span>금액 없음</span>'}<i>→</i></div><div class="fp">${esc(toName)}<span class="mono">${short(to)}</span></div></div>
      <dl class="okv"><dt>메서드</dt><dd class="mono">${esc(r.m)}</dd><dt>상태</dt><dd>${r.ok ? '성공' : '실패'}</dd><dt>시간</dt><dd>${r.day} ${r.time} KST</dd></dl>
      <p class="note">토큰 흐름을 풀 단위까지 그린 건 이 PoC에서 예시 거래 한 건뿐입니다. 나머지는 주소 기준 입출금만 보여줍니다.</p></div></section>`}
  </section>

  <section class="sec" id="s-who">${secHead(2, '연관 주소', '이 거래에 참여한 주소')}
    <div class="parties">${partyCard(from, r.out ? '' : r.pn, r.out ? 0 : r.pc, '보낸 주소')}${partyCard(to, r.out ? r.pn : '', r.out ? r.pc : 0, '받은 주소')}${isEx ? T.legs.filter(l => l.from_name === 'UniswapV3Pool').map(l => partyCard(l.from, 'UniswapV3Pool', 1, '거쳐 간 풀')).join('') : ''}</div>
  </section>

  <section class="sec" id="s-ctx">${secHead(3, '앞뒤 맥락', `${short(p.addr)}의 기록에서 이 거래 전후`)}
    <div class="cols half">
      ${role.ci != null ? `<section class="pn"><div class="pn-h"><h3>같은 사이클 #${role.ci + 1}</h3><p>입금부터 반출까지</p></div><div class="pn-b"><ol class="steps">${stepsHtml(p.R.cycle.cycles[role.ci], h)}</ol></div></section>` : ''}
      <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>같은 주소의 앞뒤 거래</h3><p><a href="#/a/${p.id}">${short(p.addr)} 전체 기록 →</a></p></div>
        <div class="xscroll"><table class="tbl"><tbody>${near.map(x => txRowHtml(p, x, x === r).replace('<td class="tm">', `<td class="tm">${x.day.slice(5).replace('-', '.')} `)).join('')}</tbody></table></div></section>
    </div>
  </section>`;
  bindJump(); bindRows($('#s-ctx'));
  drawSankey();
}

