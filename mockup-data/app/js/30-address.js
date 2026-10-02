/* ── address ── */
const SUMMARY = {
  c1: p => 'EIP-7702로 권한을 위임한 주소다. 8/12에 몇 분 사이 USDT 4,956.66과 남은 ETH를 0xf111…8008로 전부 보냈다. 제보가 검증되지 않아 판정은 보류한다.',
  c2: p => '0x14c3…9041의 자금을 받아 모았다가 9/14 크로스체인 라우터로 다른 체인에 내보냈다. 제보가 검증되지 않아 판정은 보류한다.',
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
    <h1><span class="mono">${short(p.addr)}</span> ${verdictTag(p)}</h1>
    <div class="sub"><span class="mono">${p.addr}</span><button class="iconbtn" id="copy">복사</button><a class="iconbtn" href="${scanAddr(p.addr)}" target="_blank" rel="noopener">Basescan ↗</a></div>
  </div></div>
  <p class="summ">${esc(SUMMARY[p.id](p))}</p>
  ${D.llm && D.llm[p.id] ? `<div class="llmline"><span class="lk">LLM 기준선 · 학습 전</span><b>${esc(D.llm[p.id].label)}</b><span class="muted">3회 중 ${D.llm[p.id].stable.split('/')[0]}회 같은 답 · 확신 ${D.llm[p.id].conf}</span><details><summary>LLM 설명 보기</summary><p>${esc(D.llm[p.id].summary)}</p></details></div>` : ''}
  <div class="af"><span>Nonce <b>${p.nonce != null ? nf(p.nonce) : '–'}</b></span><span>거래 <b>${nf(p.rows.length)}건</b></span><span>기간 <b>${nf(p.f.span_days, 0)}일</b></span><span>상대 <b>${nf(p.f.peers)}곳</b></span><span>출처 <b>${esc(p.origin)}</b></span><span>범위 <b>${esc(p.window)}</b></span></div>

  <section class="sec" id="s-why">${secHead('판정 근거', `${ev.length}개`)}
    <ol class="ev2">${ev.map((e, i) => `<li class="${e.rule ? 'has' : ''}${e.rule && e.rule === open ? ' open' : ''}" data-rule="${e.rule || ''}"><div class="evh"><span class="k k-${e.k}">${KIND[e.k]}</span><span class="t">${e.t}${e.src ? `<span class="src">${esc(e.src)}</span>` : ''}</span>${e.rule ? '<span class="tg">상세</span>' : ''}</div><div class="viz"></div></li>`).join('')}</ol>
    <div class="llm"><div class="h"><span>요약</span><span class="todo">LLM 생성 예정</span></div><p>${fill(p)}</p></div>
    <details class="rules-d"><summary>규칙별 결과 보기</summary><table class="rules">${RK.map(k => `<tr class="${R[k].hit ? 'hit' : ''}"><td><span class="st${R[k].hit ? ' on' + (p.id === 'poison' && k === 'fixed' ? ' risk' : '') : ''}"></span></td><td><span class="nm">${RULES[k].nm}</span><br><span class="th">${RULES[k].th}</span></td><td class="val">${RULES[k].val(R)}</td></tr>`).join('')}</table></details>
  </section>

  <section class="sec" id="s-rel">${secHead('연결된 주소', `${nf(p.f.peers)}곳`)}<div id="graph"></div></section>

  <section class="sec" id="s-hist">${secHead('활동 기록', `${p.rows[0].day} – ${p.rows[p.rows.length - 1].day}`)}
    <div class="cols half">
      <section class="pn"><div class="pn-h"><h3>활동</h3><p id="act-sub"></p></div><div class="pn-b"><div class="chart" id="act"></div><div class="legend" style="margin-top:10px"><span><span class="sw" style="background:#5680EF"></span>거래 수</span>${R.cycle.n ? '<span><span class="sw" style="background:var(--pokt);border-radius:50%"></span>사이클</span>' : ''}${p.id === 'bot' ? '<span><span class="sw" style="background:var(--mark)"></span>예시 거래가 있는 날</span>' : ''}</div></div></section>
      <section class="pn"><div class="pn-h"><h3>시간대별 발신</h3><p>KST · 회색 = 새벽 0–7시</p></div><div class="pn-b"><div class="chart" id="hrs"></div><p class="note">새벽 발신 비율 <b>${pct(p.hrs.slice(0, 7).reduce((a, b) => a + b, 0) / (p.hrs.reduce((a, b) => a + b, 0) || 1))}</b> · 균등도 <b>${R.allday.even.toFixed(2)}</b></p></div></section>
    </div>
    <div id="txs" style="margin-top:16px"></div>
  </section>`;
  $('#copy').addEventListener('click', () => { navigator.clipboard?.writeText(p.addr).then(() => toast('주소를 복사했습니다'), () => toast('복사하지 못했습니다')); });
  $$('.ev2 > li.has > .evh').forEach(h => h.addEventListener('click', () => {
    const li = h.parentElement, was = li.classList.contains('open');
    $$('.ev2 > li.open').forEach(x => { x.classList.remove('open'); $('.viz', x).innerHTML = ''; });
    if (!was) { li.classList.add('open'); patternViz(p, li.dataset.rule, $('.viz', li)); }
  }));
  const first = $('.ev2 > li.open'); if (first) patternViz(p, first.dataset.rule, $('.viz', first));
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
  const memberTable = (rows, cap = 12) => rows.length ? `<div class="xscroll" style="margin-top:14px"><table class="tbl"><thead><tr><th>시간 (KST)</th><th>방향</th><th>내용</th><th class="who">상대</th></tr></thead><tbody>${rows.slice(0, cap).map(r => `<tr class="row${r.h === T.hash ? ' ex' : ''}" data-h="${r.h}"><td class="tm">${r.day.slice(2).replace(/-/g, '.')} ${r.time.slice(0, 5)}</td><td><span class="dir ${r.out ? 'o' : 'i'}">${r.out ? '발신' : '수신'}</span></td><td class="what">${esc(action(r))}</td><td class="who">${r.out ? '→' : '←'} ${esc(peerName(r.peer, r.pn))}</td></tr>`).join('')}</tbody></table></div>${rows.length > cap ? `<p class="note">${nf(rows.length)}건 중 최근 ${cap}건</p>` : ''}` : '';
  if (rule === 'cycle' && R.cycle.n) {
    box.innerHTML = `<div class="cols half">
      <div><div class="legend" style="margin-bottom:10px"><span><span class="sw" style="background:#fff;border:2px solid var(--ink3);border-radius:50%"></span>입금</span><span><span class="sw" style="background:var(--pokt);width:3px"></span>매수</span><span><span class="sw" style="background:var(--ink);transform:rotate(45deg) scale(.8)"></span>브리지 반출</span></div><div class="raster" id="raster" tabindex="0" aria-label="사이클 목록, 위아래 화살표로 선택"></div></div>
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
    body = `<div class="legend" style="margin-bottom:8px"><span><span class="sw" style="background:var(--pokt)"></span>매수</span><span><span class="sw" style="background:var(--ink)"></span>매도</span><span>시간순</span></div><div style="display:flex;flex-wrap:wrap;gap:3px">${sw.map(r => `<span data-tip="${r.day} ${r.time.slice(0, 5)}\n${esc(action(r))}" style="width:12px;height:12px;border-radius:2px;background:${isBuyRow(r) ? 'var(--pokt)' : 'var(--ink)'}"></span>`).join('')}</div>` + memberTable(sw.slice().reverse());
  } else if (rule === 'fixed') {
    const cnt = new Map(); p.rows.filter(r => r.out && r.wei > 0n).forEach(r => cnt.set(String(r.wei), (cnt.get(String(r.wei)) || 0) + 1));
    const top = [...cnt].sort((a, b) => b[1] - a[1]).slice(0, 6), mx = top[0][1];
    body = `<p class="note" style="margin:0 0 10px">금액별 발신 횟수 · 전체 ${nf(R.fixed.of)}건</p><div style="display:grid;gap:6px">${top.map(([w, c], i) => `<div style="display:grid;grid-template-columns:120px minmax(0,1fr) 60px;gap:10px;align-items:center;font-size:13px"><span class="mono" style="font-size:12px">${amt(Number(w) / 1e18)} ETH</span><span style="height:14px;border-radius:3px;background:${i === 0 ? (p.id === 'poison' ? 'var(--risk)' : 'var(--ink)') : '#CFCDC4'};width:${Math.max(2, c / mx * 100)}%"></span><span class="num" style="text-align:right">${nf(c)}회</span></div>`).join('')}</div>` + memberTable(R.fixed.members.slice().reverse());
  } else if (rule === 'relay') {
    const m = R.relay.members, pairs = []; for (let i = 0; i < m.length; i += 2) pairs.push([m[i], m[i + 1]]);
    body = `<div class="xscroll"><table class="tbl"><thead><tr><th>받음</th><th>걸린 시간</th><th>넘김</th></tr></thead><tbody>${pairs.slice(0, 12).map(([a, b]) => `<tr><td><span class="tm">${a.day.slice(5).replace('-', '.')} ${a.time.slice(0, 5)}</span><br><a class="what" href="#/tx/${a.h}">${esc(action(a))}</a><br><span class="muted">← ${esc(peerName(a.peer, a.pn))}</span></td><td class="num">${dur((tms(b) - tms(a)) / 1000)}</td><td><span class="tm">${b.day.slice(5).replace('-', '.')} ${b.time.slice(0, 5)}</span><br><a class="what" href="#/tx/${b.h}">${esc(action(b))}</a><br><span class="muted">→ ${esc(peerName(b.peer, b.pn))}</span></td></tr>`).join('')}</tbody></table></div>`;
  } else if (rule === 'lookalike') {
    const genuine = [...new Set(p.rows.filter(r => r.out).map(r => r.peer.toLowerCase()))];
    const hl = s => s ? `<em>${s.slice(0, 6)}</em>${s.slice(6, -3)}<em>${s.slice(-3)}</em>` : '';
    const cnt = new Map(); R.lookalike.members.forEach(r => cnt.set(r.peer, (cnt.get(r.peer) || 0) + 1));
    const list = [...cnt].sort((a, b) => b[1] - a[1]).slice(0, 6);
    body = `<p class="note" style="margin:0 0 10px">실제 상대와 앞 4자리·끝 3자리가 같은 주소</p><div class="twin" style="display:grid;gap:10px;grid-template-columns:repeat(auto-fill,minmax(280px,1fr))">${list.map(([a, c]) => { const g = genuine.find(x => lookalike(a, x)) || ''; return `<div class="addr"><div class="lb"><b>진짜 · ${esc(peerName(g, ''))}</b><span></span></div><span class="mono">${hl(g)}</span><div class="lb" style="margin-top:8px"><b class="r">위장 · ${c}번 접촉</b></div><span class="mono">${hl(a)}</span></div>`; }).join('')}</div>` + memberTable(R.lookalike.members.slice().reverse(), 8);
  } else if (rule === 'allday') {
    body = `<div class="chart" id="hrs-big"></div>`;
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
  box.innerHTML = `<section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:12px"><h3>거래 내역</h3><div class="filters" style="margin:0">
    <div class="grp">${[['all', '전체'], ['out', '발신'], ['in', '수신']].map(([k, l]) => `<button data-dir="${k}" class="${st.txDir === k ? 'on' : ''}">${l}</button>`).join('')}</div>
    <label><input type="checkbox" data-hit ${st.txHit ? 'checked' : ''}> 규칙 해당만</label><span class="cnt">${nf(rows.length)}건</span></div></div>
  <div class="xscroll"><table class="tbl"><thead><tr><th>시간</th><th>방향</th><th>내용</th><th class="who">상대</th><th>표시</th></tr></thead><tbody>${html || '<tr><td colspan="5" class="empty">조건에 맞는 거래가 없습니다</td></tr>'}</tbody></table></div></section>
  ${rows.length > shown.length ? `<button class="more">${nf(rows.length - shown.length)}건 더 보기</button>` : ''}`;
  $$('[data-dir]', box).forEach(b => b.addEventListener('click', () => { st.txDir = b.dataset.dir; st.txLimit = 100; renderTxList(p, box); }));
  $('[data-hit]', box).addEventListener('change', e => { st.txHit = e.target.checked; st.txLimit = 100; renderTxList(p, box); });
  $('.more', box)?.addEventListener('click', () => { st.txLimit += 300; renderTxList(p, box); });
  bindRows(box);
}
function bindRows(root) { $$('tr.row[data-h]', root).forEach(tr => tr.addEventListener('click', () => { location.hash = '/tx/' + tr.dataset.h; })); }
function openTx(p, h) { location.hash = '/tx/' + h; }

