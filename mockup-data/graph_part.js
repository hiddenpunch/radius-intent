/* ── 관계 그래프 (온톨로지 뷰) ── */
const OT = {
  profile: { c: '#1C2127', ko: '분석한 지갑', ic: 'wallet' },
  cex:     { c: '#2D72D2', ko: '거래소', ic: 'cex' },
  bridge:  { c: '#C87619', ko: '브리지', ic: 'bridge' },
  dex:     { c: '#7961DB', ko: 'DEX · 컨트랙트', ic: 'dex' },
  token:   { c: '#238C2C', ko: '토큰', ic: 'token' },
  eoa:     { c: '#738091', ko: '일반 지갑', ic: 'eoa' },
  poison:  { c: '#CD4246', ko: '위장 주소', ic: 'poison' },
};
const ICON = {
  wallet: '<path d="M4 7h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2zM4 7l10-3v3M15.5 13h1.5"/>',
  cex: '<path d="M3 9.5 12 4l9 5.5M5.5 10v7.5M10 10v7.5M14 10v7.5M18.5 10v7.5M3.5 20h17"/>',
  bridge: '<path d="M2 17h20M4 17c0-5 3.6-8 8-8s8 3 8 8M8 17v-4.5M16 17v-4.5"/>',
  dex: '<path d="M4 8.5h14l-3.5-3.5M20 15.5H6l3.5 3.5"/>',
  token: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3.5"/>',
  eoa: '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20.5c0-4 3.4-6 7.5-6s7.5 2 7.5 6"/>',
  poison: '<path d="M12 3.5 21.5 20h-19zM12 10v4.5M12 17.3v.2"/>',
  group: '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
};
const RCOL = { cycle: '#D9822B', lookalike: '#CD4246', relay: '#2D72D2', fixed: '#7961DB', roundtrip: '#238C2C', allday: '#5F6B7C' };
let curGraph = null;

function ontoKind(addr, pn, pc, isPoison) {
  const a = addr.toLowerCase(), nm = ADDR_NAMES[a] || '', pnm = NAMES[pn] || pn || '';
  if (byAddr(a)) return 'profile';
  if (isPoison) return 'poison';
  if (/바이낸스|Gate|거래소/.test(nm)) return 'cex';
  if (/브리지|Bridge|Wormhole|CCTP|LayerZero|GasZip/.test(nm + ' ' + pnm) || isBridge('', pn)) return 'bridge';
  if (/토큰|USD Coin|USDC 컨트랙트|Wrapped Ether|Token|WETH/i.test(nm + ' ' + pnm)) return 'token';
  if (pc || pn) return 'dex';
  return 'eoa';
}

/* 각 분석 지갑의 상대를 객체로 모은다 */
function counterparties(p) {
  const m = new Map(), poison = new Set(p.R.lookalike.from.map(a => a.toLowerCase()));
  for (const r of p.rows) {
    const id = r.peer.toLowerCase(); let o = m.get(id);
    if (!o) { o = { id, addr: r.peer, pn: r.pn, pc: r.pc, evs: [], rules: new Set() }; m.set(id, o); }
    o.evs.push(r);
    const rs = p.ruleOf.get(r.h); if (rs) rs.forEach(k => { if (p.R[k].hit) o.rules.add(k); });
  }
  for (const o of m.values()) {
    o.kind = ontoKind(o.addr, o.pn, o.pc, poison.has(o.id));
    o.title = o.kind === 'profile' ? byAddr(o.id).name : peerName(o.addr, o.pn);
    o.n = o.evs.length; o.first = tms(o.evs[0]);
  }
  return [...m.values()];
}

function GraphView(host, profs, opts = {}) {
  if (curGraph) curGraph.destroy();
  const focusP = opts.focus || null;
  const expanded = new Set();
  const st2 = { hl: '', sel: null, tCur: Infinity, playing: false };

  const allEvs = [];
  profs.forEach(p => p.rows.forEach(r => allEvs.push({ ms: tms(r), r, p })));
  allEvs.sort((a, b) => a.ms - b.ms);
  const tMin = allEvs[0].ms, tMax = allEvs[allEvs.length - 1].ms; st2.tCur = tMax;
  const cps = new Map(profs.map(p => [p.id, counterparties(p)]));

  host.innerHTML = `<div class="gwrap onto"><div class="gbody">
    <div class="gcanvas"><svg aria-label="관계 그래프"></svg>
      <div class="gtools">
        <div class="grp" role="group" aria-label="패턴 강조"><button data-hl="" class="on">패턴 강조 없음</button>${RK.filter(k => k !== 'allday' && profs.some(p => p.R[k].hit)).map(k => `<button data-hl="${k}"><i style="background:${RCOL[k]}"></i>${RULES[k].sh}</button>`).join('')}</div>
      </div>
      <div class="gzoom"><button data-z="in" aria-label="확대">+</button><button data-z="out" aria-label="축소">−</button><button data-z="fit" aria-label="전체 보기">⤢</button><button data-z="full" aria-label="크게 보기">⛶</button></div>
    </div>
    <aside class="gpanel"></aside></div>
    <div class="gtime"><button class="gplay" aria-label="재생">▶</button><div class="gtrack"><svg class="ghist"></svg><input type="range" min="0" max="1000" value="1000" aria-label="시점"></div><span class="gdate mono"></span></div>
  </div>`;
  const wrap = $('.gwrap', host), canvas = $('.gcanvas', host), panel = $('.gpanel', host), range = $('input[type=range]', host), dateEl = $('.gdate', host), playBtn = $('.gplay', host);

  const svg = d3.select($('svg', canvas));
  const defs = svg.append('defs');
  const marker = col => { const id = 'oa' + col.slice(1); if (!defs.select('#' + id).size()) defs.append('marker').attr('id', id).attr('viewBox', '0 -5 10 10').attr('refX', 9).attr('refY', 0).attr('markerWidth', 8).attr('markerHeight', 8).attr('markerUnits', 'userSpaceOnUse').attr('orient', 'auto').append('path').attr('d', 'M0,-4.5L9,0L0,4.5').attr('fill', col); return `url(#${id})`; };
  const root = svg.append('g'), gE = root.append('g'), gL = root.append('g'), gP = root.append('g'), gN = root.append('g');
  const zoom = d3.zoom().scaleExtent([0.3, 3]).on('zoom', e => root.attr('transform', e.transform));
  svg.call(zoom).on('dblclick.zoom', null);

  let items = [], edges = [];
  const CW = 212, CH = 50, GAP = 12;

  /* 한 지갑 중심: 왼쪽 = 주로 보내오는 상대, 오른쪽 = 주로 받아 가는 상대 */
  function layoutFocus() {
    const p = focusP, objs = cps.get(p.id);
    const narrow = canvas.clientWidth < 600;
    const center = { id: 'P:' + p.id, kind: 'profile', prof: p, objs: [], title: short(p.addr), sub: p.R.verdict, x: 0, y: 0, w: 244, h: 66, focus: true };
    items = [center]; edges = [];
    const side = o => { const out = o.evs.filter(r => r.out).length; return out >= o.n - out ? 'R' : 'L'; };
    const ORDER = { L: ['cex', 'profile', 'poison', 'eoa', 'dex', 'token', 'bridge'], R: ['dex', 'bridge', 'token', 'cex', 'profile', 'eoa', 'poison'] };
    for (const S of ['L', 'R']) {
      const col = [];
      for (const kind of ORDER[S]) {
        const list = objs.filter(o => o.kind === kind && side(o) === S).sort((a, b) => b.n - a.n);
        if (!list.length) continue;
        const key = S + ':' + kind, open = expanded.has(key);
        let solo, rest;
        if (kind === 'profile' || kind === 'cex' || list.length <= 2) { solo = list; rest = []; }
        else if (open) { solo = []; rest = list; }
        else { solo = kind === 'poison' || kind === 'eoa' ? [] : list.filter(o => o.n >= 30).slice(0, 2); rest = list.filter(o => !solo.includes(o)); if (rest.length === 1) { solo = solo.concat(rest); rest = []; } }
        solo.forEach(o => col.push({ id: 'O:' + o.id, kind, obj: o, objs: [o], title: o.title, sub: `${OT[kind].ko} · ${short(o.addr)}` }));
        if (rest.length) {
          if (open) {
            col.push({ id: 'G:' + key + ':open', kind, group: true, open: true, key, objs: rest, title: `${OT[kind].ko} ${rest.length}곳`, sub: '－ 접기', noEdge: true });
            rest.slice(0, 10).forEach(o => col.push({ id: 'O:' + o.id, kind, obj: o, objs: [o], title: o.title, sub: short(o.addr), member: true }));
            if (rest.length > 10) col.push({ id: 'M:' + key, kind, more: true, objs: rest.slice(10), title: `외 ${rest.length - 10}곳`, sub: '', member: true, noEdge: true });
          } else col.push({ id: 'G:' + key, kind, group: true, key, objs: rest, title: `${OT[kind].ko} ${rest.length}곳`, sub: '＋ 펼치기' });
        }
      }
      if (narrow) {
        const rows = Math.ceil(col.length / 2), sign = S === 'L' ? -1 : 1;
        col.forEach((it, i) => {
          it.w = CW - 22; it.h = it.member ? 38 : CH;
          const r = Math.floor(i / 2), c = i % 2, rr = S === 'L' ? rows - 1 - r : r;
          it.x = (c ? 1 : -1) * (it.w / 2 + 8); it.y = sign * (center.h / 2 + 90 + rr * (CH + GAP) + CH / 2); it.side = S; it.noLabel = rr > 0; items.push(it);
          if (!it.noEdge) edges.push({ id: 'E:' + it.id, a: S === 'L' ? it : center, b: S === 'L' ? center : it, item: it, prof: p });
        });
        continue;
      }
      const tot = col.reduce((s, it) => s + (it.member ? 38 : CH) + GAP, -GAP);
      let y = -tot / 2;
      col.forEach(it => {
        it.w = it.member ? CW - 16 : CW; it.h = it.member ? 38 : CH;
        it.x = (S === 'L' ? -1 : 1) * (it.member ? 406 : 398); it.y = y + it.h / 2; y += it.h + GAP; it.side = S; items.push(it);
        if (!it.noEdge) edges.push({ id: 'E:' + it.id, a: S === 'L' ? it : center, b: S === 'L' ? center : it, item: it, prof: p });
      });
    }
  }

  /* 전체: 분석 지갑들, 둘 이상이 함께 쓰는 상대, 지갑끼리 직접 오간 거래 */
  function layoutGlobal() {
    const POS = { human: [-620, 0], bot: [0, 0], relay: [620, 0], poison: [0, 300], roundtrip: [620, 300] };
    items = []; edges = [];
    const pItem = {};
    profs.forEach(p => { const it = { id: 'P:' + p.id, kind: 'profile', prof: p, objs: [], title: short(p.addr), sub: p.R.verdict, x: POS[p.id][0], y: POS[p.id][1], w: 236, h: 66 }; pItem[p.id] = it; items.push(it); });
    const shared = new Map();
    profs.forEach(p => cps.get(p.id).forEach(o => { if (o.kind === 'profile') return; let s = shared.get(o.id); if (!s) { s = { o, by: [] }; shared.set(o.id, s); } s.by.push({ p, o }); }));
    const groups = new Map();
    [...shared.values()].filter(s => s.by.length >= 2).sort((a, b) => b.by.reduce((t, x) => t + x.o.n, 0) - a.by.reduce((t, x) => t + x.o.n, 0)).forEach(s => {
      const key = s.by.map(x => x.p.id).sort().join('+'); if (!groups.has(key)) groups.set(key, []); groups.get(key).push(s);
    });
    const top = [];
    for (const [key, list] of groups) {
      const ps = key.split('+'), shown = list.slice(0, 6);
      if (ps.length === 2) {
        const cx = (POS[ps[0]][0] + POS[ps[1]][0]) / 2, cy = (POS[ps[0]][1] + POS[ps[1]][1]) / 2, tot = shown.length * (CH + GAP) - GAP;
        shown.forEach((s, i) => place(s, cx, cy - tot / 2 + i * (CH + GAP) + CH / 2));
      } else top.push(...shown);
    }
    top.forEach((s, i) => place(s, (i - (top.length - 1) / 2) * (CW + 24), -230));
    function place(s, x, y) {
      const it = { id: 'O:' + s.o.id, kind: s.o.kind, obj: s.o, objs: s.by.map(x => x.o), title: s.o.title, sub: `${OT[s.o.kind].ko} · 지갑 ${s.by.length}곳이 사용`, x, y, w: CW, h: CH, shared: s.by };
      items.push(it);
      s.by.forEach(x => { const out = x.o.evs.filter(r => r.out).length, toObj = out >= x.o.n - out; edges.push({ id: `E:${x.p.id}:${it.id}`, a: toObj ? pItem[x.p.id] : it, b: toObj ? it : pItem[x.p.id], item: it, prof: x.p, objs: [x.o] }); });
    }
    profs.forEach(p => cps.get(p.id).forEach(o => {
      const q = byAddr(o.id); if (!q || !pItem[q.id] || q.id === p.id) return;
      const out = o.evs.filter(r => r.out).length; if (out < o.n - out) return;
      edges.push({ id: `E:${p.id}>${q.id}`, a: pItem[p.id], b: pItem[q.id], item: pItem[q.id], prof: p, objs: [o], bend: Math.abs(pItem[p.id].y - pItem[q.id].y) < 10 ? 190 : 0 });
    }));
    profs.forEach(p => { pItem[p.id].sub2 = `상대 ${cps.get(p.id).length}곳 · 거래 ${nf(p.rows.length)}건`; });
  }

  const edgePath = (a, b, bend) => {
    const dx = b.x - a.x, dy = b.y - a.y;
    if (bend) { const x1 = a.x + a.w * 0.25, y1 = a.y + a.h / 2, x2 = b.x - b.w * 0.25, y2 = b.y + b.h / 2 + 3, cy = Math.max(y1, y2) + bend; return { d: `M${x1},${y1} C${x1},${cy} ${x2},${cy} ${x2},${y2}`, mx: (x1 + x2) / 2, my: y1 + bend * 0.75 }; }
    if (Math.abs(dx) > (a.w + b.w) / 2 + 20) {
      const s = Math.sign(dx), x1 = a.x + s * a.w / 2, x2 = b.x - s * (b.w / 2 + 3), xm = (x1 + x2) / 2;
      const t = a.focus ? 0.8 : b.focus ? 0.2 : 0.5, u = 1 - t, bx = u * u * u * x1 + 3 * u * u * t * xm + 3 * u * t * t * xm + t * t * t * x2, by = u * u * u * a.y + 3 * u * u * t * a.y + 3 * u * t * t * b.y + t * t * t * b.y;
      return { d: `M${x1},${a.y} C${xm},${a.y} ${xm},${b.y} ${x2},${b.y}`, mx: bx, my: by };
    }
    const s = Math.sign(dy) || 1, y1 = a.y + s * a.h / 2, y2 = b.y - s * (b.h / 2 + 3), ym = (y1 + y2) / 2;
    const lp = a.focus ? { mx: b.x, my: y2 - s * 16 } : b.focus ? { mx: a.x, my: y1 + s * 16 } : { mx: (a.x + b.x) / 2, my: ym };
    return { d: `M${a.x},${y1} C${a.x},${ym} ${b.x},${ym} ${b.x},${y2}`, ...lp };
  };
  const evsOfEdge = E => (E.objs || E.item.objs).flatMap(o => o.evs).filter(r => tms(r) <= st2.tCur);
  const edgeLabel = E => {
    const ev = evsOfEdge(E); if (!ev.length || E.item.noLabel) return '';
    if (st2.hl) { const k = ev.filter(r => E.prof.ruleOf.get(r.h)?.has(st2.hl)).length; return k ? `${RULES[st2.hl].sh} ${nf(k)}` : ''; }
    const out = ev.filter(r => r.out).length, inn = ev.length - out;
    const fromProf = E.a.prof === E.prof && !E.a.obj;
    const main = fromProf ? out : inn, back = fromProf ? inn : out;
    return back ? `${nf(main)}건 · 반대 ${nf(back)}` : `${nf(main)}건`;
  };
  const edgeHot = E => !!st2.hl && (E.objs || E.item.objs).some(o => o.rules.has(st2.hl));
  const itemFirst = it => it.obj || (it.objs && it.objs.length) ? Math.min(...(it.objs.length ? it.objs : [it.obj]).map(o => o.first)) : -Infinity;

  function render(animate) {
    const T0 = reduce || !animate ? 0 : 420;
    const ns = gN.selectAll('g.onode').data(items, d => d.id);
    ns.exit().transition().duration(T0 / 2).style('opacity', 0).remove();
    const ne = ns.enter().append('g').attr('class', d => 'onode' + (d.focus ? ' focus' : '') + (d.member ? ' mem' : '')).attr('transform', d => `translate(${d.x},${d.y})`).style('opacity', 0);
    ne.each(function (d) {
      const g = d3.select(this), w = d.w, h = d.h, col = OT[d.kind].c;
      if (d.group && !d.open) { g.append('rect').attr('class', 'stk').attr('x', -w / 2 + 6).attr('y', -h / 2 - 6).attr('width', w).attr('height', h).attr('rx', 8); g.append('rect').attr('class', 'stk').attr('x', -w / 2 + 3).attr('y', -h / 2 - 3).attr('width', w).attr('height', h).attr('rx', 8); }
      g.append('rect').attr('class', 'card' + (d.group && d.open ? ' ghead' : '')).attr('x', -w / 2).attr('y', -h / 2).attr('width', w).attr('height', h).attr('rx', 8);
      const isz = d.member ? 22 : d.focus ? 40 : 32;
      g.append('rect').attr('x', -w / 2 + 9).attr('y', -isz / 2).attr('width', isz).attr('height', isz).attr('rx', 6).attr('fill', d.more ? '#ABB3BF' : col);
      g.append('g').attr('transform', `translate(${-w / 2 + 9 + isz * 0.18},${-isz / 2 + isz * 0.18}) scale(${isz * 0.64 / 24})`).attr('fill', 'none').attr('stroke', '#fff').attr('stroke-width', 2).attr('stroke-linecap', 'round').attr('stroke-linejoin', 'round').html(ICON[d.group || d.more ? 'group' : OT[d.kind].ic]);
      const tx = -w / 2 + 9 + isz + 10, maxc = d.member ? 15 : d.focus ? 22 : 17;
      const clip = s => s.length > maxc ? s.slice(0, maxc - 1) + '…' : s;
      g.append('text').attr('class', 't1' + (d.focus ? ' big' : '') + (d.kind === 'profile' && !d.obj ? ' mono' : '')).attr('x', tx).attr('y', d.member ? 4 : (d.sub2 ? -9 : -3)).text(clip(d.title));
      if (!d.member) g.append('text').attr('class', 't2' + (d.kind === 'profile' && !d.obj ? ' vd' : '') + (d.prof && d.prof.id === 'poison' ? ' risk' : '')).attr('x', tx).attr('y', d.sub2 ? 7 : 13).text(clip(d.sub));
      if (d.sub2) g.append('text').attr('class', 't2').attr('x', tx).attr('y', 22).text(d.sub2);
      if (d.member && d.obj) g.append('text').attr('class', 't2 n').attr('x', w / 2 - 10).attr('y', 4).attr('text-anchor', 'end').text(nf(d.obj.n));
    });
    const all = ne.merge(ns);
    if (T0) all.transition().duration(T0).attr('transform', d => `translate(${d.x},${d.y})`).style('opacity', 1).on('end', function () { d3.select(this).style('opacity', null); });
    else all.attr('transform', d => `translate(${d.x},${d.y})`).style('opacity', null);
    all.on('click', (e, d) => { e.stopPropagation(); onItem(d); })
      .on('dblclick', (e, d) => { e.stopPropagation(); if (d.prof && !d.obj && d.prof !== focusP) location.hash = `/a/${d.prof.id}/graph`; })
      .attr('data-tip', d => d.group ? `${d.title} · 눌러서 ${d.open ? '접기' : '펼치기'}` : d.prof && !d.obj ? `${d.prof.name}${d.prof !== focusP ? '\n두 번 누르면 이 지갑 중심으로' : ''}` : `${d.title}\n${OT[d.kind].ko} · 거래 ${d.obj ? nf(d.obj.n) : ''}건`);
    all.call(d3.drag().on('drag', function (e, d) { d.x += e.dx; d.y += e.dy; d3.select(this).attr('transform', `translate(${d.x},${d.y})`); drawEdges(); }));
    drawEdges(T0);
    paint();
  }
  function drawEdges(T0 = 0) {
    edges.forEach(d => { d.geo = edgePath(d.a, d.b, d.bend); });
    const es = gE.selectAll('path').data(edges, d => d.id);
    es.exit().remove();
    const all = es.enter().append('path').attr('class', 'oe').attr('d', d => d.geo.d).merge(es);
    (T0 ? all.transition().duration(T0) : all).attr('d', d => d.geo.d);
    const ls = gL.selectAll('g').data(edges, d => d.id);
    ls.exit().remove();
    const le = ls.enter().append('g').attr('class', 'ol').attr('transform', d => `translate(${d.geo.mx},${d.geo.my})`);
    le.append('rect').attr('rx', 9).attr('height', 18).attr('y', -9);
    le.append('text').attr('y', 4).attr('text-anchor', 'middle');
    const lall = le.merge(ls);
    (T0 ? lall.transition().duration(T0) : lall).attr('transform', d => `translate(${d.geo.mx},${d.geo.my})`);
    labelText();
  }
  function labelText() {
    gL.selectAll('g').each(function (d) {
      const t = edgeLabel(d), g = d3.select(this);
      g.style('display', t ? null : 'none'); g.select('text').text(t);
      const w = [...t].reduce((s, ch) => s + (/[가-힣]/.test(ch) ? 11 : 6.6), 0) + 14; g.select('rect').attr('x', -w / 2).attr('width', w);
    });
  }
  function paint() {
    const sel = st2.sel, near = new Set();
    if (sel) { near.add(sel.id); edges.forEach(E => { if (E.a === sel || E.b === sel) { near.add(E.a.id); near.add(E.b.id); } }); }
    const hot = new Set(); if (st2.hl) edges.forEach(E => { if (edgeHot(E)) { hot.add(E.id); hot.add(E.a.id); hot.add(E.b.id); } });
    const col = E => edgeHot(E) ? RCOL[st2.hl] : '#8F99A8';
    gE.selectAll('path').attr('stroke', col).attr('marker-end', E => marker(col(E)))
      .attr('stroke-width', E => Math.min(4.5, 1.2 + Math.log10(evsOfEdge(E).length + 1) * 1.3))
      .classed('dim', E => (sel && !(E.a === sel || E.b === sel)) || (st2.hl && !hot.has(E.id)))
      .classed('late', E => !evsOfEdge(E).length);
    gL.selectAll('g').classed('dim', E => (sel && !(E.a === sel || E.b === sel)) || (st2.hl && !hot.has(E.id))).classed('hot', E => edgeHot(E));
    gN.selectAll('g.onode').classed('sel', d => d === sel).classed('dim', d => (sel && !near.has(d.id)) || (st2.hl && !hot.has(d.id) && !d.focus)).classed('late', d => itemFirst(d) > st2.tCur);
  }

  /* 패널: 선택한 객체의 속성과 거래 */
  const kv = rows => `<dl class="okv">${rows.filter(Boolean).map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join('')}</dl>`;
  const icoBox = (kind, grp, s = 36) => `<span class="oico" style="width:${s}px;height:${s}px;background:${OT[kind].c}"><svg viewBox="0 0 24 24" width="${s * 0.62}" height="${s * 0.62}" fill="none" stroke="#fff" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICON[grp ? 'group' : OT[kind].ic]}</svg></span>`;
  function panelDefault() {
    if (focusP) {
      const p = focusP, objs = cps.get(p.id), ev = evidence(p).filter(e => e.k === 'rule').slice(0, 3);
      const byK = {}; objs.forEach(o => { byK[o.kind] = (byK[o.kind] || 0) + 1; });
      panel.innerHTML = `<div class="oh">${icoBox('profile')}<div><div class="otype">분석한 지갑</div><b class="mono">${short(p.addr)}</b></div></div>
        <div style="margin-top:10px">${verdictTag(p)}</div>
        <ul class="gp-ev">${ev.map(e => `<li>${e.t}</li>`).join('')}</ul><a class="gp-more" href="#/a/${p.id}/overview">근거 전체 보기 →</a>
        <div class="gp-sec">연결된 객체 ${objs.length}개</div>
        <div class="otypes">${Object.keys(OT).filter(k => byK[k]).map(k => `<div>${icoBox(k, false, 22)}<span>${OT[k].ko}</span><b>${byK[k]}</b></div>`).join('')}</div>
        <p class="gp-note">왼쪽은 주로 이 지갑에 보내는 상대, 오른쪽은 주로 받아 가는 상대입니다. 묶음을 누르면 펼쳐지고, 카드를 누르면 오간 거래를 봅니다.</p>`;
    } else {
      panel.innerHTML = `<b style="font-size:14px">분석한 지갑 ${profs.length}개</b>
        <p class="gp-note" style="margin-top:6px">둘 이상의 지갑이 함께 쓰는 상대와, 분석한 지갑끼리 직접 오간 거래만 그렸습니다. 지갑을 두 번 누르면 그 지갑 중심으로 봅니다.</p>
        <div class="gp-sec">분석한 지갑</div>${profs.map(p => `<a class="gp-row" href="#/a/${p.id}/graph">${identicon(p.addr, 22)}<span>${esc(p.R.verdict)}</span><b class="mono" style="font-weight:500">${short(p.addr)}</b></a>`).join('')}`;
    }
  }
  function panelItem(it) {
    if (it.prof && !it.obj) {
      const p = it.prof;
      panel.innerHTML = `<button class="gp-back">← 전체</button><div class="oh">${icoBox('profile')}<div><div class="otype">분석한 지갑</div><b class="mono">${short(p.addr)}</b></div></div><div style="margin-top:10px">${verdictTag(p)}</div>
        ${kv([['주소', `<span class="mono">${p.addr}</span>`], ['분석한 거래', `${nf(p.rows.length)}건`], ['상대', `${cps.get(p.id).length}곳`], ['기간', `${p.rows[0].day} ~ ${p.rows[p.rows.length - 1].day}`], ['걸린 규칙', RK.filter(k => p.R[k].hit).map(k => RULES[k].sh).join(', ') || '없음']])}
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:12px">${p !== focusP ? `<a class="btn" href="#/a/${p.id}/graph">이 지갑 중심으로</a>` : ''}<a class="btn ghost" href="#/a/${p.id}/overview">분석 보기</a></div>`;
    } else if (it.group || it.more) {
      const list = it.objs.slice().sort((a, b) => b.n - a.n);
      panel.innerHTML = `<button class="gp-back">← 전체</button><div class="oh">${icoBox(it.kind, true)}<div><div class="otype">묶음 · ${OT[it.kind].ko}</div><b>${list.length}곳 · 거래 ${nf(list.reduce((s, o) => s + o.n, 0))}건</b></div></div>
        ${it.key ? `<button class="btn ghost" style="margin-top:12px" data-tg>${it.open ? '그래프에서 접기' : '그래프에 펼치기'}</button>` : ''}
        ${it.kind === 'poison' ? `<div class="gp-warn">진짜 거래 상대와 앞 4자리·끝 3자리가 같은 주소들입니다. 먼지 금액을 보내 거래 내역에 섞여 들어옵니다.</div>` : ''}
        <div class="gp-sec">구성 객체</div>${list.slice(0, 60).map(o => `<button class="gp-row" data-o="${o.id}">${icoBox(o.kind, false, 20)}<span>${esc(o.title)}</span><b>${nf(o.n)}</b></button>`).join('')}`;
      $('[data-tg]', panel)?.addEventListener('click', () => toggleGroup(it.key));
      $$('[data-o]', panel).forEach(b => b.addEventListener('click', () => {
        if (it.key && !expanded.has(it.key)) toggleGroup(it.key, true);
        const t = items.find(x => x.obj && x.obj.id === b.dataset.o);
        if (t) select(t); else panelObj(it.objs.find(o => o.id === b.dataset.o));
      }));
    } else panelObj(it.obj, it);
    $('.gp-back', panel)?.addEventListener('click', () => select(null));
  }
  function panelObj(o, it) {
    const p = focusP || (it && it.shared ? it.shared[0].p : profs[0]);
    const ev = (it ? it.objs.flatMap(x => x.evs) : o.evs).filter(r => tms(r) <= st2.tCur).sort((a, b) => a.t < b.t ? 1 : -1);
    const out = ev.filter(r => r.out).length, eth = ev.reduce((s, r) => s + Number(r.wei) / 1e18, 0);
    const genuine = o.kind === 'poison' ? cps.get(p.id).find(x => x.kind !== 'poison' && lookalike(o.addr, x.addr)) : null;
    const hl2 = s => `<em>${s.slice(0, 6)}</em>${s.slice(6, -3)}<em>${s.slice(-3)}</em>`;
    panel.innerHTML = `<button class="gp-back">← 전체</button>
      <div class="oh">${icoBox(o.kind)}<div><div class="otype">${OT[o.kind].ko}</div><b>${esc(o.title)}</b></div></div>
      ${genuine ? `<div class="gp-warn">진짜 상대 <b>${esc(genuine.title)}</b>를 흉내 냅니다<div class="mono gp-addr">${hl2(genuine.addr)}</div><div class="mono gp-addr">${hl2(o.addr)}</div></div>` : ''}
      ${kv([['주소', `<span class="mono">${o.addr}</span>`], it && it.shared ? ['쓰는 지갑', it.shared.map(x => short(x.p.addr)).join(', ')] : null, ['지갑 → 객체', `${nf(out)}건`], ['객체 → 지갑', `${nf(ev.length - out)}건`], eth ? ['ETH', `${amt(eth)} ETH`] : null, ['기간', ev.length ? `${ev[ev.length - 1].day} ~ ${ev[0].day}` : '–'], o.rules.size ? ['패턴', [...o.rules].map(k => `<span class="flag${k === 'lookalike' ? ' r' : ''}">${RULES[k].sh}</span>`).join(' ')] : null])}
      <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:10px">${byAddr(o.id) ? `<a class="btn" href="#/a/${byAddr(o.id).id}/graph">이 지갑 중심으로</a>` : ''}<a class="btn ghost" href="${scanAddr(o.addr)}" target="_blank" rel="noopener">Basescan ↗</a></div>
      <div class="gp-sec">거래 ${nf(ev.length)}건${ev.length > 40 ? ' · 최근 40건' : ''}</div>
      <div class="gp-evs">${ev.slice(0, 40).map((r, i) => `<button class="gp-ev1${r.h === T.hash ? ' ex' : ''}" data-i="${i}"><span class="mono">${r.day.slice(2).replace(/-/g, '.')} ${r.time.slice(0, 5)}</span><span>${r.out ? '→' : '←'} ${esc(action(r))}</span></button>`).join('')}</div>`;
    const list = ev.slice(0, 40);
    $$('.gp-ev1', panel).forEach(b => b.addEventListener('click', () => { const r = list[+b.dataset.i]; openTx(D.profiles.find(q => q.byH.get(r.h) === r) || p, r.h); }));
    $('.gp-back', panel).addEventListener('click', () => select(null));
  }
  function select(it) { st2.sel = it; paint(); if (it) panelItem(it); else panelDefault(); }
  function onItem(d) { if (d.group) { toggleGroup(d.key); return; } select(st2.sel === d ? null : d); }
  function toggleGroup(key, quiet) {
    if (expanded.has(key) && !quiet) expanded.delete(key); else expanded.add(key);
    layout(); render(true); fit(420);
    const g = items.find(x => x.key === key && x.group); if (!quiet) select(g || null);
  }
  svg.on('click', () => { if (st2.sel) select(null); });

  $$('[data-hl]', host).forEach(b => b.addEventListener('click', () => { st2.hl = b.dataset.hl; $$('[data-hl]', host).forEach(x => x.classList.toggle('on', x === b)); labelText(); paint(); }));
  function fit(dur = 0) {
    const W = canvas.clientWidth, H = canvas.clientHeight; if (!items.length || !W) return;
    const x0 = Math.min(...items.map(i => i.x - i.w / 2)) - 24, x1 = Math.max(...items.map(i => i.x + i.w / 2)) + 24, y0 = Math.min(...items.map(i => i.y - i.h / 2)) - 24, y1 = Math.max(...items.map(i => i.y + i.h / 2)) + 24;
    let k = Math.min(1.1, W / (x1 - x0), (H - 56) / (y1 - y0)), cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
    if (!focusP && W < 600) { k = Math.max(k, 0.55); const b = items.find(i => i.prof && i.prof.id === 'bot'); if (b) { cx = b.x; cy = b.y; } }
    const t = d3.zoomIdentity.translate(W / 2 - k * cx, (H + 44) / 2 - k * cy).scale(k);
    (dur && !reduce ? svg.transition().duration(dur) : svg).call(zoom.transform, t);
  }
  $$('[data-z]', host).forEach(b => b.addEventListener('click', () => {
    const z = b.dataset.z;
    if (z === 'in') svg.transition().call(zoom.scaleBy, 1.3);
    else if (z === 'out') svg.transition().call(zoom.scaleBy, 1 / 1.3);
    else if (z === 'fit') fit(400);
    else { wrap.classList.toggle('full'); document.body.style.overflow = wrap.classList.contains('full') ? 'hidden' : ''; drawHist(); fit(); }
  }));

  /* 시간 */
  const bins = 120, hist = new Array(bins).fill(0);
  allEvs.forEach(e => { hist[Math.min(bins - 1, Math.floor((e.ms - tMin) / (tMax - tMin + 1) * bins))]++; });
  function drawHist() {
    const hs = d3.select($('.ghist', host)), w = $('.gtrack', host).clientWidth, h = 34, mx = Math.max(...hist), cur = (Math.min(st2.tCur, tMax) - tMin) / (tMax - tMin) * w;
    hs.attr('width', w).attr('height', h).selectAll('*').remove();
    hist.forEach((c, i) => { const bh = c ? Math.max(2, c / mx * h) : 0; hs.append('rect').attr('x', i * w / bins).attr('y', h - bh).attr('width', Math.max(1, w / bins - 1)).attr('height', bh).attr('fill', i * w / bins <= cur ? '#5F6B7C' : '#DCE0E5'); });
    hs.append('line').attr('x1', cur).attr('x2', cur).attr('y1', 0).attr('y2', h).attr('stroke', '#2D72D2').attr('stroke-width', 2);
  }
  const fmtT = ms => kst(new Date(ms).toISOString().slice(0, 19)).slice(0, 16).replace('T', ' ');
  function setT(ms) { st2.tCur = ms; range.value = Math.round((ms - tMin) / (tMax - tMin) * 1000); dateEl.textContent = ms >= tMax ? '전체 기간' : fmtT(ms); drawHist(); labelText(); paint(); }
  range.addEventListener('input', () => { stop(); setT(tMin + (tMax - tMin) * range.value / 1000); if (st2.sel) panelItem(st2.sel); });
  const edgeOf = new Map();
  const reindex = () => { edgeOf.clear(); edges.forEach(E => (E.objs || E.item.objs).forEach(o => edgeOf.set(E.prof.id + '|' + o.id, E))); };
  let raf = 0, last = 0; const DUR = 24000, win = (tMax - tMin) / 60;
  function frame(now) {
    if (!st2.playing) return;
    const dt = last ? Math.min(100, now - last) : 16; last = now;
    const t = Math.min(tMax, st2.tCur + (tMax - tMin) * dt / DUR); setT(t); pulses(t);
    if (t >= tMax) { stop(); gP.selectAll('*').remove(); return; }
    raf = requestAnimationFrame(frame);
  }
  function pulses(t) {
    const pts = [], els = new Map(); gE.selectAll('path').each(function (d) { els.set(d, this); });
    for (let i = allEvs.length - 1; i >= 0 && pts.length < 120; i--) {
      const e = allEvs[i]; if (e.ms > t) continue; if (e.ms < t - win) break;
      const E = edgeOf.get(e.p.id + '|' + e.r.peer.toLowerCase()); if (!E) continue;
      const el3 = els.get(E); if (!el3) continue;
      const len = el3.getTotalLength(), f = Math.min(1, (t - e.ms) / win);
      const startsAtWallet = E.a.prof === e.p && !E.a.obj;
      const pt = el3.getPointAtLength(len * (e.r.out === startsAtWallet ? f : 1 - f));
      pts.push({ k: e.r.h + E.id, x: pt.x, y: pt.y, c: st2.hl && e.p.ruleOf.get(e.r.h)?.has(st2.hl) ? RCOL[st2.hl] : '#2D72D2' });
    }
    gP.selectAll('circle').data(pts, d => d.k).join('circle').attr('r', 3.5).attr('cx', d => d.x).attr('cy', d => d.y).attr('fill', d => d.c).attr('stroke', '#fff').attr('stroke-width', 1.2);
  }
  function play() { if (st2.tCur >= tMax) setT(tMin); st2.playing = true; last = 0; playBtn.textContent = '❚❚'; playBtn.setAttribute('aria-label', '일시정지'); raf = requestAnimationFrame(frame); }
  function stop() { st2.playing = false; cancelAnimationFrame(raf); playBtn.textContent = '▶'; playBtn.setAttribute('aria-label', '재생'); }
  playBtn.addEventListener('click', () => st2.playing ? stop() : play());

  const layout = () => { focusP ? layoutFocus() : layoutGlobal(); reindex(); };
  layout(); render(false); setT(tMax); panelDefault(); fit();
  const onKey = e => { if (e.key === 'Escape' && wrap.classList.contains('full')) { wrap.classList.remove('full'); document.body.style.overflow = ''; drawHist(); fit(); } };
  addEventListener('keydown', onKey);
  curGraph = { destroy() { stop(); removeEventListener('keydown', onKey); document.body.style.overflow = ''; curGraph = null; } };
  return curGraph;
}
