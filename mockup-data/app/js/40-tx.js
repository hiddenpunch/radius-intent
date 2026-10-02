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
    const c = p.R.cycle.cycles[ci], step = r === c.start ? '입금' : r === c.bridge ? '브리지 반출' : `매수 ${c.buys.indexOf(r) + 1}/${c.buys.length}`;
    return { ci, text: `사이클 #${ci + 1} · ${step} — 입금 → 매수 → 브리지 반출 패턴, 이 주소에서 ${p.R.cycle.n}회` };
  }
  const rs = p.ruleOf.get(r.h) || new Set();
  if (rs.has('lookalike')) { const g = p.rows.filter(x => x.out).map(x => x.peer).find(a => lookalike(r.peer, a)); return { text: `위장 주소 수신 · ${g ? peerName(g, '') + ' (' + short(g) + ') 흉내' : ''}` }; }
  if (p.id === 'poison' && rs.has('fixed')) return { text: `주소 위장 · 먼지 금액 ${amt(Number(p.R.fixed.wei) / 1e18)} ETH 전송, 같은 거래 ${p.R.fixed.n}회` };
  if (rs.has('fixed') && p.R.fixed.hit) return { text: `같은 금액 반복 · ${amt(Number(p.R.fixed.wei) / 1e18)} ETH, ${p.R.fixed.n}회 중 하나` };
  if (rs.has('roundtrip') && p.R.roundtrip.hit) return { text: `왕복 스왑 · ${isBuyRow(r) ? '매수' : '매도'}` };
  if (rs.has('relay') && p.R.relay.hit) return { text: '받아서 넘기기 · 72시간 안에 다른 곳으로' };
  return { text: '해당 규칙 없음' };
}
function partyCard(addr, pn, pc, role) {
  const q = byAddr(addr);
  if (q) return `<a class="party" href="#/a/${q.id}">${identicon(q.addr, 36)}<div><span class="pr">${role}</span><b class="mono">${short(q.addr)}</b><div>${verdictTag(q, 1)}</div></div><span class="go">열기 →</span></a>`;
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
    <h1><span class="mono">${short(h)}</span> <span class="tag ${r.ok ? 'human' : 'risk'} sm">${r.ok ? '성공' : '실패'}</span></h1>
    <div class="sub"><span class="mono">${h}</span><a class="iconbtn" href="${scanTx(h)}" target="_blank" rel="noopener">Basescan ↗</a></div>
  </div></div>
  <div class="txline">${esc(action(r))}</div>
  <div class="af"><span>From <b>${esc(fromName)}</b></span><span>To <b>${esc(toName)}</b></span><span>시간 <b>${r.day} ${r.time} KST</b></span><span>메서드 <b class="mono">${esc(r.m)}</b></span></div>
  <p class="summ">${esc(role.text)}</p>

  <section class="sec" id="s-what">${secHead('토큰 흐름', isEx ? `이동 ${T.legs.length}건` : '')}
    ${isEx ? `<div class="kpis" style="margin-top:0">
      <div class="kpi"><span>보냄</span><b>${amt(T.value_eth)}<small>ETH</small></b></div><div class="kpi"><span>받음</span><b>${nf(poktOut)}<small>POKT</small></b></div>
      <div class="kpi"><span>나뉜 풀</span><b>4<small>곳</small></b></div><div class="kpi"><span>견적 대비</span><b>${(poktOut / expected * 100).toFixed(2)}<small>%</small></b></div><div class="kpi"><span>수수료</span><b>$${(T.fee_eth * ethUsd).toFixed(3)}</b></div></div>
      <section class="pn" style="margin-top:12px"><div class="pn-b"><div class="sankey" id="sankey"></div><div class="legend" style="margin-top:12px"><span><span class="sw" style="background:var(--eth)"></span>ETH · WETH</span><span><span class="sw" style="background:var(--usdc)"></span>USDC</span><span><span class="sw" style="background:var(--pokt)"></span>POKT</span></div></div></section>`
    : `<section class="pn"><div class="pn-b"><div class="flow1"><div class="fp">${esc(fromName)}<span class="mono">${short(from)}</span></div><div class="fa">${[Number(r.wei) > 0 ? `${amt(Number(r.wei) / 1e18)} ETH` : '', ...r.tok.map(x => `${x[0] === '+' ? '받음' : '보냄'} ${amt(x[2])} ${x[1]}`)].filter(Boolean).map(s => `<span>${esc(s)}</span>`).join('') || '<span>금액 없음</span>'}<i>→</i></div><div class="fp">${esc(toName)}<span class="mono">${short(to)}</span></div></div>
      <p class="note">풀 단위 흐름은 예시 거래만 디코드됨</p></div></section>`}
  </section>

  <section class="sec" id="s-who">${secHead('참여 주소')}
    <div class="parties">${partyCard(from, r.out ? '' : r.pn, r.out ? 0 : r.pc, '보낸 주소')}${partyCard(to, r.out ? r.pn : '', r.out ? r.pc : 0, '받은 주소')}${isEx ? [...new Set([271, 275, 278, 281].map(i => Lg(i).from))].map(a => partyCard(a, T.legs.find(l => l.from === a).from_name || 'Pool', 1, '거쳐 간 풀')).join('') : ''}</div>
  </section>

  <section class="sec" id="s-ctx">${secHead('관련 거래')}
    <div class="cols half">
      ${role.ci != null ? `<section class="pn"><div class="pn-h"><h3>사이클 #${role.ci + 1}</h3><p>${p.R.cycle.n}개 중</p></div><div class="pn-b"><ol class="steps">${stepsHtml(p.R.cycle.cycles[role.ci], h)}</ol></div></section>` : ''}
      <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>같은 주소의 전후 거래</h3><p><a href="#/a/${p.id}">전체 보기</a></p></div>
        <div class="xscroll"><table class="tbl"><tbody>${near.map(x => txRowHtml(p, x, x === r).replace('<td class="tm">', `<td class="tm">${x.day.slice(5).replace('-', '.')} `)).join('')}</tbody></table></div></section>
    </div>
  </section>`;
  bindRows($('#s-ctx'));
  drawSankey();
}

