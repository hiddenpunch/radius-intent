/* ── 흐름 그래프 (공통): 검토 화면(76-review.js)에서 다듬은 거래 그래프를 다른 화면도 그대로 쓴다 ──
   rvGraphHtml(it, sg): 스왑 그래프 (통과면 순환 다리 강조), rvMoveGraphHtml(it): 스왑이 없을 때 토큰 이동 그래프.
   it 은 review_items.json 의 항목 모양(swaps·undecoded_swaps·sender_net·gas·transfers·offledger·sender·to), sg 는 {cycle, money}.
   토큰 기호·자릿수는 검토 자료(RV.tokens)를 먼저 보고, 없으면 다른 화면이 fgAddTokens 로 넣은 표(FG_TOK)를 본다. */
const FG_TOK = {};
// 화면별 토큰 표를 더한다. 이미 자릿수까지 아는 토큰은 덮지 않는다
function fgAddTokens(t) { for (const [a, m] of Object.entries(t || {})) if (!FG_TOK[a] || FG_TOK[a].decimals == null) FG_TOK[a] = m || {}; }
const RV_KIND = { uniswap_v2: 'Uniswap V2 계열', aerodrome_v2: 'Aerodrome V2', v3_compatible: 'V3 계열', pancake_v3: 'Pancake V3', uniswap_v4: 'Uniswap V4', balancer_v3: 'Balancer V3', algebra: 'Algebra 계열', altbc: 'ALTBC 풀', metric_omm: 'Metric 풀', pool_swap: '풀 스왑 기록', prop_amm: 'Prop AMM 풀', generic_market: '그 밖의 시장 (전송으로 확인)' };
// 원시 수량 → 소수 문자열 (자릿수를 모르면 원시 단위). 정확한 값을 보여야 라벨을 붙일 수 있어 자르지 않는다.
function rvUnits(raw, dec) {
  const t = String(raw), neg = t.startsWith('-'), s = neg ? t.slice(1) : t;
  if (dec == null) return `${t} <span class="muted">원시 단위</span>`;
  const p = s.padStart(dec + 1, '0'), i = p.slice(0, p.length - dec), f = dec ? p.slice(p.length - dec).replace(/0+$/, '') : '';
  return (neg ? '-' : '') + i.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (f ? '.' + f : '');
}
const rvTokMeta = a => (typeof RV !== 'undefined' && RV && RV.tokens[a]) || FG_TOK[a] || {};
// 그래프용 짧은 수량: 유효숫자 약 6자리 (정확한 값은 표와 <title> 에 있다). 자릿수를 모르면 원시 단위.
function rvShort(raw, dec) {
  const t = String(raw);
  if (dec == null) return `${t.length > 12 ? t.slice(0, 10) + '…' : t} (원시 단위)`;
  const [ip, fp = ''] = rvUnits(t, dec).split('.'), lead = ip.replace(/\D/g, '').replace(/^0+/, '').length;
  const f = fp.slice(0, lead ? Math.max(0, 6 - lead) : fp.match(/^0*/)[0].length + 4).replace(/0+$/, '');
  return ip + (f ? '.' + f : '');
}
const rvTokName = a => a.includes('…') ? a : (rvTokMeta(a).symbol || short(a));
const rvClip = (s, n) => s.length > n ? s.slice(0, n - 1) + '…' : s;
// 로그 순서로 이어지는 스왑끼리 한 줄: 앞 스왑이 받은 토큰을 다음 스왑이 넣으면 잇는다
function rvChains(swaps) {
  const rows = [];
  for (const s of swaps) { const r = rows[rows.length - 1]; if (r && r[r.length - 1].token_out === s.token_in) r.push(s); else rows.push([s]); }
  return rows;
}
const RV_G = { NW: 84, NH: 28, GAP: 160, PAD: 12, SEP: 16, UW: 150, PER: 3 };
const RV_TONE = { hot: '#D9822B', plain: '#5F6B7C', dim: '#ABB3BF' };
// 그래프를 그릴 수 있는 폭(px): 본문 폭 - 본문 여백 - 카드 여백. 모르면(테스트 등) 1440 화면 기준 값
function rvGraphWidth() {
  const cw = ($('#main') || {}).clientWidth, vw = typeof innerWidth === 'number' ? innerWidth : cw;
  return cw ? cw - 2 * Math.min(32, Math.max(16, vw * 0.03)) - 38 : 1075;
}
// 점선 요약 상자의 합계: 출발 토큰·보낸 쪽의 다른 토큰 증감·가스비(ETH=WETH)를 출발 토큰 한 단위로 합친다.
// 환산 비율은 이 거래 안의 스왑(넣음↔받음)만 쓴다: 토큰을 노드로 한 그래프에서 출발 토큰까지 가장 짧은 경로, 같은 쌍이 여러 번이면 첫 스왑. 경로가 없는 항목이 있으면 null.
const RV_WETH = '0x4200000000000000000000000000000000000006';
function rvTotal(it, start, d, others) {
  const un = (raw, dec) => Number(raw) / 10 ** dec, adj = {}, seen = new Set();
  for (const w of it.swaps) {
    const di = rvTokMeta(w.token_in).decimals, dd = rvTokMeta(w.token_out).decimals, key = [w.token_in, w.token_out].sort().join('|');
    if (di == null || dd == null || seen.has(key) || BigInt(w.raw_in) === 0n || BigInt(w.raw_out) === 0n) continue;
    seen.add(key); const f = un(w.raw_out, dd) / un(w.raw_in, di);
    (adj[w.token_in] = adj[w.token_in] || []).push([w.token_out, f]); (adj[w.token_out] = adj[w.token_out] || []).push([w.token_in, 1 / f]);
  }
  const rate = from => {   // from 1단위 = ? 출발 토큰 (가장 짧은 경로, 너비 우선)
    if (from === start) return 1;
    const seenT = new Set([from]); let q = [[from, 1]];
    while (q.length) { const nx = []; for (const [t, r] of q) for (const [u, f] of adj[t] || []) { if (seenT.has(u)) continue; if (u === start) return r * f; seenT.add(u); nx.push([u, r * f]); } q = nx; }
    return null;
  };
  const sd = rvTokMeta(start).decimals, wk = start === RV_WETH || start === '0x0000000000000000000000000000000000000000' ? 1 : rate(RV_WETH);
  const parts = [[un(d.toString(), sd), 1], ...others.map(n => { const dc = rvTokMeta(n.token).decimals; return dc == null ? [0, null] : [un(n.raw, dc), rate(n.token)]; }), [-un(it.gas.total_wei, 18), wk]];
  if (sd == null || parts.some(p => p[1] === null)) return null;
  const x = parts.reduce((a, [v, r]) => a + v * r, 0), a = Math.abs(x);
  if (!isFinite(x)) return null;
  if (a === 0) return { text: '0', verdict: null };
  const dec = Math.min(18, Math.max(0, 2 - Math.floor(Math.log10(a)))), t = a.toFixed(dec).replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '').replace(/^\d+/, i => i.replace(/\B(?=(\d{3})+$)/g, ','));
  return { text: `${x < 0 ? '−' : '+'}${t}`, verdict: x < 0 ? ['손해', '--risk'] : ['이득', '--ok'] };
}
// 근거 그래프 (SVG 글자열): 토큰이 네모, 스왑(시장)이 화살표. 통과면 순환 다리를 주황색으로 맨 위에 그리고 끝에 순증가·가스비 상자를 붙인다.
// 순환에 들어가지 않은 스왑과 해석하지 못한 스왑 로그는 흐리게 그리되 빠뜨리지 않는다. 보류·해당 없음은 강조 없이 로그 순서로 그린다.
// 가로 스크롤 대신 줄바꿈: 이어지는 스왑은 한 줄에 화살표 PER개까지(좁으면 더 적게), 짧은 묶음은 폭이 남으면 같은 줄에 나란히 둔다.
function rvGraphHtml(it, sg) {
  const { NW, NH, GAP, PAD, SEP, UW } = RV_G, cyc = sg && sg.cycle, money = sg && sg.money, und = it.undecoded_swaps;
  const avail = rvGraphWidth(), per = Math.max(1, Math.min(RV_G.PER, Math.floor((avail - 2 * PAD - NW) / (NW + GAP))));
  const cut = legs => { const out = []; for (let k = 0; k < legs.length; k += per) out.push(legs.slice(k, k + per)); return out; };
  const inCyc = new Set(cyc ? cyc.legs.map(l => l.i) : []), rest = rvChains(it.swaps.filter(s => !inCyc.has(s.i)));
  const empty = cyc || rest.length ? '' : '<p class="note" style="margin:0 0 8px"><b>그릴 스왑이 없음.</b> 해석한 스왑이 없습니다. 토큰 이동은 아래 접힌 표와 Basescan 에서 확인하세요.</p>';
  if (empty && !und.length) return empty;
  const txt = (x, y, s, a = '') => `<text x="${x}" y="${y}"${a}>${s}</text>`, cw = n => (n + 1) * NW + n * GAP;
  const parts = []; let y = 0, W = 0;
  // 점선 상자 (돈 요약): rows = [[이름, 값, 굵게]]. 폭은 글자 폭 어림 (11px)
  const dbox = rows => Math.ceil(Math.max(...rows.map(([k, s]) => [...`${k} ${s}`].reduce((a, ch) => a + (ch.charCodeAt(0) > 0x1100 ? 11 : 6.4), 0)))) + 22;
  const dtxt = (rows, x, top, stroke, fill) => `<rect x="${x}" y="${top}" width="${dbox(rows)}" height="${6 + 15 * rows.length + 1}" rx="7" fill="${fill}" stroke="${stroke}" stroke-dasharray="4 3"/>`
    + rows.map(([k, s, b, vd], j) => { const cut = vd ? s.lastIndexOf(' · ') : -1, body = cut < 0 ? s : s.slice(0, cut);   // vd: [글자, 색 변수] 이면 마지막 ' · 글자' 만 그 색으로
      return txt(x + 10, top + 16 + 15 * j, `<tspan fill="#738091">${k}</tspan> ${b ? `<tspan font-weight="600">${esc(body)}</tspan>` : esc(body)}${cut < 0 ? '' : `<tspan font-weight="600"> · </tspan><tspan font-weight="600" style="fill:var(${vd[1]})">${esc(vd[0])}</tspan>`}`, ' font-size="11" fill="#1C2127"'); }).join('');
  // 묶음 하나(이어지는 스왑 1~PER개)를 (x0, cy) 에 그린다. first/last: 순환의 출발·돌아온 토큰 표시
  const chunk = (legs, x0, cy, tone, first, last) => {
    const col = RV_TONE[tone], hot = tone === 'hot', toks = [legs[0].token_in, ...legs.map(l => l.token_out)], g = [];
    toks.forEach((t, k) => {
      const x = x0 + k * (NW + GAP), end = hot && ((first && k === 0) || (last && k === toks.length - 1));
      g.push(`<rect x="${x}" y="${cy - NH / 2}" width="${NW}" height="${NH}" rx="7" fill="${end ? '#FDEBDD' : '#fff'}" stroke="${col}" stroke-width="${hot ? 2 : 1.2}"/>`
        + txt(x + NW / 2, cy + 4, `<title>${esc(t)}</title>${esc(rvClip(rvTokName(t), 11))}`, ' font-size="12" font-weight="600" text-anchor="middle" fill="#1C2127"'));
      if (end) g.push(txt(x + NW / 2, cy + NH / 2 + 12, k ? '돌아온 출발 토큰' : '출발 토큰', ` font-size="10" text-anchor="middle" fill="${col}"`));
    });
    legs.forEach((l, k) => {
      const x1 = x0 + k * (NW + GAP) + NW, x2 = x1 + GAP, mx = (x1 + x2) / 2, di = rvTokMeta(l.token_in).decimals, dd = rvTokMeta(l.token_out).decimals;
      const full = (raw, d, tok) => `${esc(rvUnits(raw, d).replace(/<[^>]+>/g, ''))} ${esc(rvTokName(tok))}`;
      g.push(`<rect x="${x1}" y="${cy - 10}" width="${GAP}" height="20" fill="transparent"><title>${esc((l.market.includes('…') ? l.market : short(l.market)) + (l.pool ? ` · 풀 ${short(l.pool)}` : '') + ` · 로그 #${l.i} · ${RV_KIND[l.kind] || l.kind}`)}</title></rect><line x1="${x1 + 4}" y1="${cy}" x2="${x2 - 6}" y2="${cy}" stroke="${col}" stroke-width="${hot ? 2.4 : 1.4}" marker-end="url(#rv-arrow-${tone})"/>`
        + txt(mx, cy + 16, `<title>넣음 ${full(l.raw_in, di, l.token_in)} · 받음 ${full(l.raw_out, dd, l.token_out)}</title>${esc(rvShort(l.raw_in, di))} → ${esc(rvShort(l.raw_out, dd))}`, ' font-size="10.5" text-anchor="middle" fill="#404854"'));
    });
    return g.join('');
  };
  if (cyc) {   // 순환: 묶음마다 한 줄, 돈 상자는 마지막 줄 끝(폭이 모자라면 다음 줄)
    const g = [], cs = cut(cyc.legs);
    let w = 0;
    cs.forEach((legs, k) => { const cy = y + 16; g.push(chunk(legs, PAD, cy, 'hot', k === 0, k === cs.length - 1)); w = PAD + cw(legs.length); W = Math.max(W, w + PAD); y = cy + (k === 0 || k === cs.length - 1 ? 30 : 24); });
    if (money) {
      const st = cyc.start_token, d = rvTokMeta(st).decimals, sym = rvClip(rvTokName(st), 10), v = raw => raw == null ? '모름' : `${rvShort(raw, d)} ${sym}`;
      const rows = [['번 것', `+${v(money.gain_raw)}`, 1], ['가스비', `${rvShort(it.gas.total_wei, 18)} ETH (≈ ${v(money.gas_raw)})`, 0], ['가스 뺀 순이익', v(money.net_raw), 1]];
      const bw = dbox(rows);
      const side = w + 20 + bw + PAD <= avail, x = side ? w + 20 : PAD, top = side ? y - 52 : y + 2;
      g.push(dtxt(rows, x, top, RV_TONE.hot, '#FFF8F1'));
      W = Math.max(W, x + bw + PAD);
      if (!side) y += 58;
    }
    parts.push(`<g>${g.join('')}</g>`);
    if (rest.length) y += 6;
  }
  if (rest.length) {   // 그 밖의 스왑: 묶음을 폭이 남는 만큼 한 줄에 나란히
    const tone = cyc ? 'dim' : 'plain', g = [];
    let x = PAD, cy = y + 16;
    rest.flatMap(cut).forEach(legs => {
      if (x > PAD && x + cw(legs.length) + PAD > avail) { x = PAD; cy += 46; }
      g.push(chunk(legs, x, cy, tone, false, false)); x += cw(legs.length) + SEP; W = Math.max(W, x - SEP + PAD);
    });
    parts.push(`<g${tone === 'dim' ? ' opacity="0.55"' : ''}>${g.join('')}</g>`);
    y = cy + 24;
    // 순환이 아니어도 스왑이 한 줄로 이어져 출발·도착 토큰이 같으면, 같은 자리에 차이와 가스비만 회색 상자로 (판정 말은 쓰지 않는다)
    const sw = it.swaps;
    if (!cyc && rest.length === 1 && sw[0].token_in === sw[sw.length - 1].token_out) {
      const d = BigInt(sw[sw.length - 1].raw_out) - BigInt(sw[0].raw_in), dec = rvTokMeta(sw[0].token_in).decimals, sym = rvClip(rvTokName(sw[0].token_in), 10);
      // 보낸 쪽의 다른 토큰 증감(출발 토큰은 위 줄과 헷갈리니 뺀다): 최대 3줄, 넘으면 `외 N개`
      const oth = it.sender_net.filter(n => n.token !== sw[0].token_in && BigInt(n.raw) !== 0n);
      const orows = oth.slice(0, 3).map(n => { const v = BigInt(n.raw); return [v > 0n ? '남은 것' : '더 넣은 것', `${v > 0n ? '+' : '−'}${rvShort((v < 0n ? -v : v).toString(), rvTokMeta(n.token).decimals)} ${rvClip(rvTokName(n.token), 10)}`, 0]; });
      if (oth.length > 3) orows.push(['', `외 ${oth.length - 3}개`, 0]);
      const tot = rvTotal(it, sw[0].token_in, d, oth);
      const totRow = tot === null ? ['', '합칠 수 없음 — 이 거래 안에 환산할 가격이 없음', 0] : ['합치면', `약 ${tot.text} ${sym}${tot.verdict ? ` · ${tot.verdict[0]}` : ''}`, 1, tot.verdict];
      const rows = [[d < 0n ? '잃은 것' : '번 것', d === 0n ? `0 ${sym}` : `${d > 0n ? '+' : '−'}${rvShort((d < 0n ? -d : d).toString(), dec)} ${sym}`, 1], ...orows, ['가스비', `${rvShort(it.gas.total_wei, 18)} ETH`, 0], totRow];
      const bw = dbox(rows), right = x - SEP, side = right + 20 + bw + PAD <= avail, bx = side ? right + 20 : PAD, top = side ? cy - 22 : cy + 32;
      parts.push(`<g>${dtxt(rows, bx, top, RV_TONE.dim, '#F6F7F9')}</g>`);
      W = Math.max(W, bx + bw + PAD); y = side ? Math.max(cy + 30, top + 6 + 15 * rows.length + 9) : top + 6 + 15 * rows.length + 12;
    }
  }
  if (und.length) {
    const fit = Math.max(1, Math.floor((avail - 2 * PAD + 10) / (UW + 10)));
    parts.push(`<g opacity="0.7">${txt(PAD, y + 13, '해석하지 못한 스왑 로그 · Basescan 에서 확인', ' font-size="11" font-weight="600" fill="#5F6B7C"')}${und.map((u, k) => {
      const x = PAD + (k % fit) * (UW + 10), yy = y + 20 + Math.floor(k / fit) * 30;
      return `<rect x="${x}" y="${yy}" width="${UW}" height="24" rx="7" fill="#fff" stroke="${RV_TONE.dim}" stroke-dasharray="4 3"/>` + txt(x + UW / 2, yy + 16, `로그 #${u.i} · ${esc(rvClip(RV_KIND[u.kind] || u.kind, 16))}`, ' font-size="11" text-anchor="middle" fill="#5F6B7C"');
    }).join('')}</g>`);
    W = Math.max(W, PAD * 2 + Math.min(und.length, fit) * (UW + 10) - 10); y += 20 + Math.ceil(und.length / fit) * 30;
  }
  const marks = Object.entries(RV_TONE).map(([k, c]) => `<marker id="rv-arrow-${k}" viewBox="0 -5 10 10" refX="9" refY="0" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,-4.5L9,0L0,4.5" fill="${c}"/></marker>`).join('');
  return `${empty}<svg class="rv-graph" width="${W}" height="${y}" viewBox="0 0 ${W} ${y}" role="img" aria-label="근거 그래프" style="display:block;width:100%;max-width:${W}px;height:auto;font-family:inherit"><defs>${marks}</defs>${parts.join('')}</svg>`;
}

// 스왑이 없는 거래: 주소가 알약(옅은 회색, 한 줄 '역할 줄인 주소'), 토큰 이동이 화살표(위에 토큰·양). 보낸 쪽(보낸 사람·호출된 컨트랙트)이 낸 것·받은 것만 6개까지.
// 폭이 모자라면 줄여 그리지 않고 알약 / 아래 화살표 / 알약 으로 세로로 쌓는다.
const RV_T = { PW: 190, TGAP: 130, MAXT: 6 };
function rvMoveGraphHtml(it) {
  const { NH, PAD, SEP } = RV_G, { PW, TGAP, MAXT } = RV_T, avail = rvGraphWidth(), tone = 'plain', ZERO = '0x0000000000000000000000000000000000000000';
  // 보낸 쪽이 낀 이동을 먼저, 자리가 남으면 나머지 이동도 그린다 (대납 거래는 보낸 사람이 이동에 끼지 않는다)
  const all = it.transfers, near = t => [t.sender, t.recipient].some(a => a === it.sender || a === it.to);
  const rel = [...all.filter(near), ...all.filter(t => !near(t))].slice(0, MAXT), rest = all.length - rel.length, off = it.offledger || [];
  const head = `<p style="margin:0 0 8px;font-size:13.5px">${all.length ? `스왑 없음 · 토큰 이동 ${nf(all.length)}번` : off.length ? '스왑 없음' : '스왑·토큰 이동 없음'}${off.length ? `${all.length ? ' · ' : ' · '}장부 밖 이동 ${nf(off.length)}번` : ''}</p>`;
  const more = rest ? `<p class="note" style="margin:6px 0 0">그 밖의 이동 ${nf(rest)}건</p>` : '';
  // 선: 보통 이동은 실선, Transfer 로그 밖의 이동(장부 밖)은 점선. 장부 밖 이동의 토큰은 token, 없으면 id 를 줄여 쓴다
  const offName = o => o.standard === 'ETH' ? 'ETH' : o.standard === 'ERC-721' && o.id ? `NFT #${o.id}` : o.token ? rvTokName(o.token) : o.id ? `#${String(o.id).slice(0, 6)}…` : o.standard;
  const edges = [...rel.map(t => ({ a: t.sender, b: t.recipient, dash: false, label: `${rvTokName(t.token)} ${rvShort(t.raw, rvTokMeta(t.token).decimals)}`,
      tip: `로그 #${t.i} · ${rvUnits(t.raw, rvTokMeta(t.token).decimals).replace(/<[^>]+>/g, '')} ${rvTokName(t.token)}` })),
    ...off.map(o => ({ a: o.sender, b: o.recipient, dash: true, label: o.standard === 'ERC-721' ? rvClip(offName(o), 16) : `${rvClip(offName(o), 12)} ${o.decimals == null ? rvClip(String(o.raw), 10) : rvShort(o.raw, o.decimals)}`,
      tip: `장부 밖 이동 · ${o.standard} · 로그 #${o.i} · ${o.decimals == null ? o.raw : rvUnits(o.raw, o.decimals).replace(/<[^>]+>/g, '')} ${o.standard === 'ETH' ? 'ETH' : o.token ? rvTokName(o.token) : o.id ? `(id ${String(o.id).slice(0, 12)}…)` : ''}` }))];
  if (!edges.length) return head + more;
  const txt = (x, y, t, a = '') => `<text x="${x}" y="${y}"${a}>${t}</text>`;
  const role = a => a === it.sender ? '보낸 사람' : a === it.to ? '호출된 컨트랙트' : '주소', sh = a => a.includes('…') ? a : short(a);
  // 0x0 주소는 쉬운 말로: 보낸 쪽이면 '새로 생김', 받는 쪽이면 '사라짐'
  const pill = (x, cy, a, side) => `<g><title>${esc(a)}</title><rect x="${x}" y="${cy - NH / 2}" width="${PW}" height="${NH}" rx="${NH / 2}" fill="#F3F4F6" stroke="#ABB3BF" stroke-width="1.2"/>${txt(x + PW / 2, cy + 4, a === ZERO ? (side === 's' ? '새로 생김' : '사라짐') : `${esc(role(a))} <tspan font-family="ui-monospace,Menlo,monospace" font-weight="400">${esc(sh(a))}</tspan>`, ' font-size="12" font-weight="600" text-anchor="middle" fill="#1C2127"')}</g>`;
  const arrow = (x1, y1, x2, y2, e, label) => `<g><title>${esc(e.tip)}</title><rect x="${Math.min(x1, x2) - 10}" y="${Math.min(y1, y2) - 10}" width="${Math.abs(x2 - x1) + 20}" height="${Math.abs(y2 - y1) + 20}" fill="transparent"/><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${RV_TONE[tone]}" stroke-width="1.4"${e.dash ? ' stroke-dasharray="5 4"' : ''} marker-end="url(#rv-arrow-${tone})"/>${label}</g>`;
  const g = []; let W = 0, y = 0;
  if (avail < 2 * PW + TGAP + 2 * PAD) {   // 세로
    const AH = 34, X = PAD + PW / 2;
    edges.forEach(e => { g.push(pill(PAD, y + 14, e.a, 's'), arrow(X, y + 29, X, y + 28 + AH - 3, e, txt(X + 10, y + 28 + AH / 2 + 4, esc(e.label), ' font-size="12" fill="#404854"')), pill(PAD, y + 28 + AH + 14, e.b, 'r')); y += 56 + AH + 10; });
    W = 2 * PAD + PW; y -= 10;
  } else {   // 가로: 폭이 남으면 두 개를 한 줄에
    const tw = 2 * PW + TGAP; let x = PAD, cy = 16;
    edges.forEach(e => { if (x > PAD && x + tw + PAD > avail) { x = PAD; cy += 52; } const x1 = x + PW, x2 = x1 + TGAP;
      g.push(pill(x, cy, e.a, 's'), pill(x2, cy, e.b, 'r'), arrow(x1 + 4, cy, x2 - 6, cy, e, txt((x1 + x2) / 2, cy - 8, esc(e.label), ' font-size="11" text-anchor="middle" fill="#404854"'))); x += tw + SEP; W = Math.max(W, x - SEP + PAD); });
    y = cy + 28;
  }
  const marks = Object.entries(RV_TONE).map(([k, c]) => `<marker id="rv-arrow-${k}" viewBox="0 -5 10 10" refX="9" refY="0" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,-4.5L9,0L0,4.5" fill="${c}"/></marker>`).join('');
  return `${head}<svg class="rv-graph" width="${W}" height="${y}" viewBox="0 0 ${W} ${y}" role="img" aria-label="토큰 이동 그래프" style="display:block;width:100%;max-width:${W}px;height:auto;font-family:inherit;overflow:visible"><defs>${marks}</defs><g>${g.join('')}</g></svg>${more}`;
}

/* ── 다른 화면에서 쓰기: 거래 한 줄(export_direct_flows.py 의 row: verdict·reasons·cycle·money·f)과 자료 파일(site/flows/) ── */
let fgN = 0;
// 한 화면에 그래프가 여럿이면 화살촉 표식 id 가 겹쳐, 접힌 그래프의 표식을 가리키면 화살촉이 안 보인다. 그래프마다 id 를 바꾼다
const fgUniq = h => { const k = ++fgN; return h.replace(/rv-arrow-/g, `rv-arrow-g${k}-`); };
// 줄 하나 → 검토 화면과 같은 그래프 (스왑이 있으면 스왑 그래프, 없으면 토큰 이동 그래프). 통과면 순환 다리와 돈 상자
function fgGraph(r) {
  if (!r.f) return '<p class="note" style="margin:0">스왑·토큰 이동 없음</p>';
  const it = { transfers: [], offledger: [], sender_net: [], undecoded_swaps: [], ...r.f };
  return fgUniq(it.swaps.length ? rvGraphHtml(it, { cycle: r.cycle, money: r.money }) : rvMoveGraphHtml(it));
}
const FG_CACHE = new Map();
// 자료 파일을 한 번만 불러오고 토큰 표를 FG_TOK 에 더한다. 실패하면 다음에 다시 시도한다
function fgLoad(path) {
  if (!FG_CACHE.has(path)) FG_CACHE.set(path, fetch(path).then(r => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
    .then(d => { fgAddTokens(d.tokens); return d; }).catch(e => { FG_CACHE.delete(path); throw e; }));
  return FG_CACHE.get(path);
}
// 이미 가진 자료(실시간 판정 결과)를 같은 자리에 둔다
function fgPut(path, d) { fgAddTokens(d.tokens); FG_CACHE.set(path, Promise.resolve(d)); }
const fgAddrPath = a => `flows/a/${String(a).toLowerCase()}.json`;
const FG_FAIL = '<p class="note" style="margin:0">그래프 자료를 불러오지 못했습니다. 서버로 연 사이트에서 보입니다.</p>';
