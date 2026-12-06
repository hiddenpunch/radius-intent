/* ── 검토 · 라벨 남기기 (#/review, mockup-data/review_items.json + review_suggestions.json) ──
   검토자가 거래를 하나씩 보고 docs/LABEL_GUIDE.md(label-guide-v2) 기준으로 라벨을 남긴다.
   거래 화면 맨 위 카드에 프로그램의 제안(검증기 v3 상태·근거 7개·사유·순이익, review_suggestions.json)과 근거 그래프, 바로 아래 라벨 입력을 둔다.
   원문 표(스왑 순서·토큰 이동 등)는 그 아래 접어 둔다. 라벨은 미리 고르지 않는다.
   그래서 이 라벨은 독립(블라인드) 판정이 아니라 제안을 보고 사람이 확인한 것이다. 묶음·모델 점수는 자료에 없다.
   근거 이름·사유 문구는 69-evidence.js(DE_GATE_*, deReason)를 그대로 쓴다.
   저장: 서버(POST /api/review, 검토 토큰 필요)뿐이다. 브라우저 저장소(localStorage)는 입력 중인 값과 '저장 완료' 표시를 보관한다.
   토큰은 메모리에만 두고 저장하지 않는다. */
const RV = D.review;
const RV_SG = (D.reviewSuggestions && D.reviewSuggestions.items) || {};
// 검증기 상태 → [화면 이름, 그에 해당하는 라벨 값]. 보류는 프로그램이 판단을 미룬 것이라 '판단 불가'로 옮긴다.
const RV_SG_STATUS = { arbitrage_validated: ['통과', 'arbitrage'], not_arbitrage: ['해당 없음', 'not_arbitrage'], hold: ['보류', 'unclear'],
  liquidation: ['청산', 'liquidation'], lp_redemption: ['유동성 회수', 'lp_redemption'] };
const RV_SG_TEXT = { arbitrage_validated: '근거 7개를 모두 확인했습니다.', not_arbitrage: '근거 중 분명히 아닌 것이 있습니다.',
  liquidation: '청산 이벤트가 있습니다.', lp_redemption: '출발 토큰이 유동성 회수로 돌아옵니다.' };
// 근거 칩 안의 짧은 상태 글자 (긴 문구는 DE_GATE_ST, 칩의 툴팁에 있다)
const RV_CHIP = { met: '충족', pending: '대기', not_met: '미충족', alternative_observed: '대안 정황' };
const RV_STORE = 'radius-review-v1';
const RV_LABEL = {
  arbitrage: ['아비트라지', '기준 문서의 네 조건을 모두 확인했다'],
  not_arbitrage: ['아비트라지 아님', '네 조건 중 하나가 분명히 아니다'],
  liquidation: ['청산', '청산 이벤트(LiquidationCall·Liquidate 등)가 있다'],
  lp_redemption: ['유동성 회수', '시작 토큰이 스왑이 아니라 유동성 회수로 돌아온다'],
  unclear: ['판단 불가', '원문만으로 판단할 수 없다. 이유를 메모에 쓴다'],
};
const RV_KIND = { uniswap_v2: 'Uniswap V2 계열', aerodrome_v2: 'Aerodrome V2', v3_compatible: 'V3 계열', pancake_v3: 'Pancake V3', uniswap_v4: 'Uniswap V4', balancer_v3: 'Balancer V3', algebra: 'Algebra 계열', altbc: 'ALTBC 풀', metric_omm: 'Metric 풀', pool_swap: '풀 스왑 기록', prop_amm: 'Prop AMM 풀', generic_market: '그 밖의 시장 (전송으로 확인)' };
const RV_NOTE_MAX = 500, RV_NAME_MAX = 40;
let rvToken = '';           // 검토 토큰: 메모리에만
let rvServer = null;        // /api/review/status 응답 (없으면 null)

// 원시 수량 → 소수 문자열 (자릿수를 모르면 원시 단위). 정확한 값을 보여야 라벨을 붙일 수 있어 자르지 않는다.
function rvUnits(raw, dec) {
  const t = String(raw), neg = t.startsWith('-'), s = neg ? t.slice(1) : t;
  if (dec == null) return `${t} <span class="muted">원시 단위</span>`;
  const p = s.padStart(dec + 1, '0'), i = p.slice(0, p.length - dec), f = dec ? p.slice(p.length - dec).replace(/0+$/, '') : '';
  return (neg ? '-' : '') + i.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (f ? '.' + f : '');
}
const rvTokMeta = a => (RV && RV.tokens[a]) || {};
const rvTok = a => { const m = rvTokMeta(a); return a.includes('…') ? `<span class="mono">${esc(a)}</span>` : `<a href="${scanAddr(a)}" target="_blank" rel="noopener" title="${esc(a)}">${esc(m.symbol || short(a))}</a>`; };
const rvAmt = (raw, tok) => `${rvUnits(raw, rvTokMeta(tok).decimals)} ${rvTok(tok)}`;
// 주소: 가린 주소(비공개)는 글자만, 나머지는 탐색기 링크. 보낸 EOA·호출 컨트랙트는 이름을 붙인다.
function rvAddr(a, it) {
  if (!a) return '<span class="muted">없음</span>';
  const who = it && a === it.sender ? ' <span class="flag k">보낸 EOA</span>' : it && a === it.to ? ' <span class="flag k">호출 컨트랙트</span>' : '';
  if (a === '0x0000000000000000000000000000000000000000') return `<span class="mono">0x0</span> <span class="muted">(발행·소각)</span>${who}`;
  return (a.includes('…') ? `<span class="mono" title="비공개 주소라 가렸습니다">${esc(a)}</span>` : `<a class="mono" href="${scanAddr(a)}" target="_blank" rel="noopener" title="${esc(a)}">${short(a)}</a>`) + who;
}
const rvEth = wei => `${rvUnits(wei, 18)} ETH`;

/* ── 프로그램의 제안과 근거 그래프 (review_suggestions.json) ── */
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
// 보류·해당 없음의 이유를 한 줄로: 근거 사유는 상태별로 모아 세고(미충족·대안 정황은 이름까지), 나머지 사유는 그대로 쓴다
function rvWhy(sg, quiet) {
  const by = {}, other = [];
  sg.reasons.forEach(r => { const m = /^(\w+):(\w+)$/.exec(r); if (m && DE_GATE_NAME[m[1]] && DE_GATE_ST[m[2]]) (by[m[2]] = by[m[2]] || []).push(DE_GATE_NAME[m[1]]); else if (!(quiet && r === 'undecoded_swaps_or_events')) other.push(deReason(r)); });   // 아래 '그 밖의 기록' 이 같은 말을 하면 뺀다
  return [...other, ...['not_met', 'alternative_observed'].filter(k => by[k]).map(k => `${by[k].join(', ')} ${DE_GATE_ST[k][0]}`),
    ...(by.pending ? [`확인하지 못한 근거 ${by.pending.length}개`] : [])].map(esc).join(' · ');
}
// 그래프 아래 '그 밖의 기록': 토큰 이동·스왑이 아닌 로그를 '이름 — 확인한 사실' 한 줄로. 머리에 종류별 개수 칩(0 이면 칩 없음).
// 풀지 못한 것·장부 밖 이동만 펼쳐 보이고, 나머지(금액 일치·유동성·대출·보상·무관)는 '나머지 N줄 보기' 안에 접는다.
const RV_NK = [['unknown', '풀지 못함', 'r'], ['offledger', '장부 밖 이동', 'o'], ['matched', '금액 일치', '', '뜻은 모르지만 같은 금액의 토큰 이동이 이 거래에 있음'],
  ['liquidity', '유동성', ''], ['lending', '대출·보상', ''], ['flash', '플래시', ''], ['liquidation', '청산', ''], ['memo|frame', '무관', '']];
function rvNotesHtml(it) {
  const ns = it.notes || []; if (!ns.length) return '';
  const sum = a => a.reduce((x, n) => x + n.count, 0), of = k => ns.filter(n => k.split('|').includes(n.kind));
  const open = ns.filter(n => n.kind === 'unknown' || n.kind === 'offledger'), rest = RV_NK.filter(k => k[0] !== 'unknown' && k[0] !== 'offledger').flatMap(k => of(k[0]));
  const row = n => `<div class="rv-note" style="padding:3px 0;font-size:13px;line-height:1.5;overflow-wrap:anywhere">${(n.texts.length ? n.texts : [n.name || '']).map(esc).join(' ')}${n.count > 1 ? `<span class="muted rv-cnt" style="white-space:nowrap"> ×${nf(n.count)}</span>` : ''}</div>`;
  const chips = RV_NK.map(k => [k, sum(of(k[0]))]).filter(x => x[1]).map(([k, c]) => `<span class="flag ${k[2]}" style="font-size:12px;padding:2px 8px"${k[3] ? ` title="${k[3]}"` : ''}>${k[1]} ${nf(c)}</span>`).join('');
  return `<div id="rv-notes" style="margin-top:12px;padding-top:10px;border-top:1px solid var(--line)"><div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px"><b style="font-size:13px">그 밖의 기록 ${nf(sum(ns))}줄</b>${chips}</div>${open.map(row).join('')}${rest.length ? `<details style="margin-top:4px"><summary class="muted" style="font-size:12.5px;cursor:pointer">나머지 ${nf(sum(rest))}줄 보기</summary>${rest.map(row).join('')}</details>` : ''}</div>`;
}
// 프로그램의 제안 + 근거 그래프 (카드 하나): 제안과 핵심 한 줄, 근거 7개 칩(설명은 툴팁), 그래프. 라벨을 미리 고르지는 않는다.
function rvSuggestHtml(it) {
  const sg = RV_SG[it.tx];
  if (!sg) return `<section class="pn" style="margin-top:16px" id="rv-suggest" aria-label="프로그램의 제안"><div class="pn-b"><p class="note" style="margin:0">이 거래의 제안 자료가 없습니다. 원문으로 판단해 주세요.</p></div></section>`;
  const [nm, lab] = RV_SG_STATUS[sg.status] || [sg.status, null], c = sg.cycle, m = sg.money;
  // 근거 칩: 모두 충족이면 하나로, 아니면 충족 안 된 근거만 칩으로 두고 충족한 것은 '충족 N개'로 묶는다 (이름은 title)
  const chip = (cls, t, label) => `<span class="flag ${cls}" style="font-size:12px;padding:3px 9px" title="${t}">${label}</span>`, met = sg.gates.filter(g => g.status === 'met'), metCls = (DE_GATE_ST.met || ['', ''])[1];
  const metTitle = met.map(g => DE_GATE_NAME[g.id] || esc(g.id)).join(', ');
  const gname = g => DE_GATE_NAME[g.id] || esc(g.id), pend = sg.gates.filter(g => g.status === 'pending'), packed = pend.length >= 3;   // 확인 못 한 근거 3개 이상은 한 칩으로
  const chips = met.length === sg.gates.length ? chip(metCls, metTitle, `근거 ${met.length}개 모두 충족`)
    : sg.gates.filter(g => g.status !== 'met' && !(packed && g.status === 'pending')).map(g => { const st = DE_GATE_ST[g.status] || [esc(g.status), ''];
      return chip(st[1], `${st[0]} · ${esc(DE_GATE_TEXT[g.id] || '')}`, `${gname(g)} · ${RV_CHIP[g.status] || st[0]}`); }).join('')
      + (packed ? chip(DE_GATE_ST.pending[1], pend.map(gname).join(', '), `확인 못 한 근거 ${pend.length}개`) : '')
      + (met.length ? chip(metCls, metTitle, `충족 ${met.length}개`) : '');
  const sum = c && m && m.net_raw != null ? ''   // 순이익은 그래프의 점선 요약 상자에 있다
    : sg.reasons.length ? `<span title="${esc(sg.reasons.map(deReason).join(' · '))}"><b>${sg.status === 'not_arbitrage' ? '해당 없음인 이유' : '이유'}</b>: ${rvWhy(sg, (it.notes || []).length > 0) || '아래 그 밖의 기록 참고'}</span>`
    : esc(RV_SG_TEXT[sg.status] || '');
  const hold = sg.status === 'hold';   // 보류(판단 불가)는 제안을 내지 않는다: 제목만 '제안 없음', 이유·근거 칩 줄 없음
  return `<section class="pn" style="margin-top:16px" id="rv-suggest" aria-label="프로그램의 제안"><div class="pn-b" style="padding-top:14px">
    <div style="display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 12px"><b style="font-size:17px">${hold ? '제안 없음' : `제안: ${lab && RV_LABEL[lab] ? esc(RV_LABEL[lab][0]) : esc(nm)}`}</b>${hold ? '<span class="muted" style="font-size:12.5px">프로그램이 판단하지 못한 거래입니다</span>' : `<span style="font-size:13.5px;color:var(--ink2)">${sum}</span>`}${it.status ? '' : '<b style="color:var(--risk);border:1px solid var(--risk);border-radius:6px;padding:1px 8px;font-size:13px" id="rv-failed">실패한 거래</b>'}</div>
    ${hold ? '<div style="height:10px"></div>' : `<div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:8px 0 10px" aria-label="근거 7개"><span class="muted" style="font-size:12px">근거</span>${chips}</div>`}
    <div id="rv-graph">${it.swaps.length ? rvGraphHtml(it, sg) : rvMoveGraphHtml(it)}</div>${rvNotesHtml(it)}</div></section>`;
}

/* 브라우저 저장소 {name, drafts: {tx: 입력 중인 폼 값}, done: {tx: 서버에 저장한 기록}}. 읽지 못하면 빈 값 */
function rvLoad() {
  try { const s = JSON.parse(localStorage.getItem(RV_STORE) || '{}'); return { name: s.name || '', drafts: s.drafts || {}, done: s.done || {} }; }
  catch (e) { return { name: '', drafts: {}, done: {} }; }
}
function rvKeep(s, quiet) { try { localStorage.setItem(RV_STORE, JSON.stringify(s)); } catch (e) { if (!quiet) toast('브라우저에 초안을 저장하지 못했습니다'); } }
const rvBadText = t => /[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]/.test(t) || (typeof t.isWellFormed === 'function' && !t.isWellFormed());

// 입력 검사 (서버 review_labels.validate 와 같은 규칙). 통과하면 null, 아니면 오류 문구
function rvCheck(f) {
  if (!RV_LABEL[f.label]) return '라벨을 하나 고르세요.';
  if (f.label === 'unclear' && !String(f.note || '').trim()) return '판단 불가는 이유를 메모에 적어 주세요.';
  if (String(f.note || '').length > RV_NOTE_MAX) return `메모는 ${RV_NOTE_MAX}자 이하로 적어 주세요.`;
  if (rvBadText(String(f.note || ''))) return '메모에 쓸 수 없는 글자(제어 문자 등)가 있습니다.';
  const n = String(f.labeler || '').trim();
  if (!n || n.length > RV_NAME_MAX || /[\x00-\x1f\x7f]/.test(n) || rvBadText(n)) return `검토자 이름을 1~${RV_NAME_MAX}자로 적어 주세요.`;
  return null;
}
function rvBody(it, f) {
  return { id: it.id, tx_hash: it.tx, label: f.label, liquidation: f.liquidation ? 1 : 0, flash_loan: f.flash_loan ? 1 : 0,
    note: String(f.note || '').trim(), labeler: String(f.labeler).trim(), guide_version: RV.guide_version };
}
// 저장한 뒤: 내 라벨과 저장 경로를 보여 준다 (프로그램의 제안은 위쪽에 그대로 있다)
// me: 지금 검토자 이름 (주면, 저장한 사람이 다를 때 첫 칸 이름을 '저장한 라벨 (이름)'으로)
function rvSavedHtml(it, rec, me) {
  const who = me !== undefined && rec.labeler && rec.labeler !== me ? `저장한 라벨 (${esc(rec.labeler)})` : '내 라벨';
  return `<section class="pn" style="margin-top:16px" id="rv-saved"><div class="pn-h"><h3>저장한 라벨</h3><p>고칠 수 없습니다</p></div><div class="pn-b">
    <table class="rules"><tr style="cursor:default"><td style="width:120px" class="nm">${who}</td><td><b>${esc(RV_LABEL[rec.label][0])}</b> <span class="muted mono">${esc(rec.label)}</span>${rec.flash_loan ? ' · 플래시론' : ''}${rec.liquidation ? ' · 청산 표시' : ''}</td></tr></table>
    <p class="note">서버에 저장됨 (${esc(rec.reviewed_at)}).</p></div></section>`;
}

// 거래 해석 (판정 없음): 한 줄 요약, 그 밖은 접어 둔다 (나머지 요약 항목 · 스왑 순서 · 토큰 이동 · 이벤트 · 보낸 쪽 순변화)
function rvTxHtml(it) {
  const ev = it.events, kv = rows => `<table class="rules">${rows.map(([k, v]) => `<tr style="cursor:default"><td style="width:150px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>`;
  const names = l => l.length ? Object.entries(l.reduce((m, x) => (m[x] = (m[x] || 0) + 1, m), {})).map(([n, c]) => `${esc(n)}${c > 1 ? ` ×${c}` : ''}`).join(', ') : '<span class="muted">없음</span>';
  const swaps = it.swaps.length ? `<div class="xscroll"><table class="tbl" style="font-size:12.5px"><thead><tr><th>순서</th><th>로그</th><th>시장</th><th>넣은 것</th><th></th><th>받은 것</th></tr></thead><tbody>${it.swaps.map((s, i) =>
      `<tr><td class="num">${i + 1}</td><td class="num">#${s.i}</td><td>${rvAddr(s.market)}<div class="muted" style="font-size:11px">${esc(RV_KIND[s.kind] || s.kind)}</div></td><td>${rvAmt(s.raw_in, s.token_in)}</td><td>→</td><td>${rvAmt(s.raw_out, s.token_out)}</td></tr>`).join('')}</tbody></table></div>`
    : '<p class="note" style="margin:0">해석한 스왑이 없습니다.</p>';
  const undecoded = it.undecoded_swaps.length ? `<p class="note">해석하지 못한 스왑 로그 ${it.undecoded_swaps.map(u => `#${u.i} (${esc(RV_KIND[u.kind] || u.kind)})`).join(', ')} · Basescan 에서 직접 확인하세요.</p>` : '';
  const transfers = it.transfers.length ? `<div class="xscroll"><table class="tbl" style="font-size:12.5px"><thead><tr><th>로그</th><th>토큰</th><th>보낸 곳</th><th></th><th>받은 곳</th><th style="text-align:right">수량</th></tr></thead><tbody>${it.transfers.map(t =>
      `<tr><td class="num">#${t.i}</td><td>${rvTok(t.token)}</td><td>${rvAddr(t.sender, it)}</td><td>→</td><td>${rvAddr(t.recipient, it)}</td><td class="num" style="text-align:right">${rvUnits(t.raw, rvTokMeta(t.token).decimals)}</td></tr>`).join('')}</tbody></table></div>`
    : '<p class="note" style="margin:0">토큰 이동(Transfer 로그)이 없습니다.</p>';
  const net = it.sender_net.length ? it.sender_net.map(n => `<div>${rvAmt(n.raw, n.token)}</div>`).join('') : '<span class="muted">변화 없음</span>';
  const l2 = BigInt(it.gas.l2_wei), l1 = BigInt(it.gas.l1_wei);
  const sec = (title, body) => `<div style="margin-top:12px"><div style="font-size:13px;font-weight:600;color:var(--ink2);margin-bottom:6px">${title}</div>${body}</div>`;
  const t = esc(it.time.replace('T', ' ').replace('Z', ''));
  return `<details class="rules-d" id="rv-tx" aria-label="거래 원문" style="margin:12px 4px 0"><summary>자세히 보기 (스왑 ${nf(it.swaps.length)}건 · 토큰 이동 ${nf(it.transfers.length)}건)</summary>
    ${sec('거래 요약', kv([
      ['실행 결과', it.status ? '성공 (status 1)' : '<b>실패 (status 0)</b> · 기준 문서 2번: 실패 거래는 아비트라지 아님'],
      ['거래', `<span class="mono" style="word-break:break-all">${esc(it.tx)}</span><div class="muted" style="font-size:12px">${esc(it.id)}</div>`],
      ['블록 · 시각', `#${nf(it.block)} (거래 순번 ${it.tx_index}) · ${t} UTC`],
      ['보낸 EOA', rvAddr(it.sender)], ['호출 컨트랙트', rvAddr(it.to)],
      ['함께 보낸 ETH', rvEth(it.value_wei)], ['호출 함수', `<span class="mono">${esc(it.method)}</span>`],
      ['가스비', `${rvEth(it.gas.total_wei)}<div class="muted" style="font-size:12px">L2 실행비 ${rvEth(l2)} + L1 데이터비 ${rvEth(l1)}</div>`]]))}
    ${sec(`스왑 순서 ${nf(it.swaps.length)}건${it.undecoded_swaps.length ? ` · 해석하지 못한 로그 ${nf(it.undecoded_swaps.length)}건` : ''}`, swaps + undecoded)}
    ${sec(`토큰 이동 ${nf(it.transfers.length)}건`, `${transfers}<p class="note">네이티브 ETH 이동은 로그에 남지 않아 이 표에 없습니다. Basescan 의 Internal Transactions 에서 확인하세요.</p>`)}
    ${sec('이벤트와 보낸 쪽 순변화', `${kv([
      ['청산 이벤트', names(ev.liquidation)], ['플래시론 이벤트', names(ev.flash)], ['유동성 추가·회수', names(ev.liquidity)],
      ['대출·보상 이벤트', names(ev.lending)], ['이름 모르는 이벤트', `${nf(ev.unidentified)}건`], ['NFT 등 기타 전송', `${nf(ev.non_erc20_transfer)}건`],
      ['보낸 EOA + 호출 컨트랙트의 토큰 순변화', net]])}
    <p class="note">순변화는 Transfer 로그만 더한 값입니다. 네이티브 ETH, 가스비, 그 거래에서만 쓰인 다른 실행 주소는 들어 있지 않습니다. 시작 토큰이 ETH·WETH 가 아니면 가스비와 비교할 때 Basescan 에서 가격을 확인하세요.</p>`)}</details>`;
}

// 서버 저장이 가능한 상태: 서버가 켜져 있고(enabled), 열린 모드이거나 토큰이 있다
const rvCanServer = () => !!(rvServer && rvServer.enabled && (rvServer.open || rvToken));
// 라벨 입력 (제안 카드 바로 아래): 한 줄에 라벨 3개, 접힌 '다른 라벨', 검토자 이름, 저장. 메모는 판단 불가이거나 '메모 추가'를 눌렀을 때만 보인다
function rvFormHtml(it, f) {
  const inp = 'padding:6px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px';
  const pill = (k, big) => { const [nm, d] = RV_LABEL[k]; return `<label class="rv-pill${big ? ' big' : ''}" title="${esc(d)} (${k})"><input type="radio" name="rv-label" value="${k}"${f.label === k ? ' checked' : ''} style="margin:0"><b>${nm}</b></label>`; };
  const main = ['arbitrage', 'not_arbitrage', 'unclear'], more = Object.keys(RV_LABEL).filter(k => !main.includes(k));
  const noteOpen = f.label === 'unclear' || !!String(f.note || '').trim();
  return `<section class="pn" style="margin-top:12px" id="rv-form"><div class="pn-b" style="padding:10px 18px 12px">
    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px">
      <div class="rv-pills" role="radiogroup" aria-label="라벨">${main.map(k => pill(k, true)).join('')}</div>
      <details id="rv-more"${more.includes(f.label) ? ' open' : ''}><summary class="muted" style="font-size:12.5px;cursor:pointer">다른 라벨</summary><div style="display:flex;flex-wrap:wrap;gap:6px 8px;margin-top:6px">${more.map(k => pill(k, false)).join('')}</div></details>
      <button type="button" id="rv-note-add" class="muted" style="background:none;border:0;padding:0;font:inherit;font-size:12.5px;text-decoration:underline;cursor:pointer"${noteOpen ? ' hidden' : ''}>메모 추가</button>
      <div class="rv-save"><label class="rv-who"><span class="rv-whol">검토자 이름</span> <input id="rv-name" placeholder="이름" maxlength="${RV_NAME_MAX}" value="${esc(f.labeler || '')}" style="width:150px;${inp}"></label>
        <button class="btn" id="rv-send">저장</button></div></div>
    <div id="rv-note-wrap"${noteOpen ? '' : ' hidden'}><input id="rv-note" maxlength="${RV_NOTE_MAX}" value="${esc(f.note || '')}" placeholder="메모 (판단 불가는 이유 필수, ${RV_NOTE_MAX}자 이하)" aria-label="메모" style="box-sizing:border-box;width:100%;margin-top:8px;${inp}"></div>
    <div style="display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 12px;margin-top:6px;font-size:12px"><span class="muted">저장하면 고칠 수 없습니다</span><span id="rv-msg" class="note" role="status" style="margin:0"></span></div>
    <div style="display:flex;flex-wrap:wrap;align-items:flex-start;gap:4px 20px;margin-top:6px;font-size:12.5px">
    <details><summary class="muted" style="cursor:pointer">판단 순서와 아비트라지의 네 조건</summary>
      <div class="muted" style="font-size:12px;margin-top:6px">기준 <span class="mono">docs/LABEL_GUIDE.md</span> · ${esc(RV.guide_version)}</div>
      <ol style="margin:6px 0 0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7"><li>실패 거래면 아비트라지 아님</li><li>청산 이벤트가 있으면 청산</li><li>출발 토큰이 돌아오지 않으면 아비트라지 아님, 유동성 회수로 돌아오면 유동성 회수</li><li>보낸 쪽 순증가가 가스비보다 크면 아비트라지</li><li>확신이 없으면 판단 불가 (추측으로 아비트라지를 붙이지 않음)</li></ol>
      <div class="muted" style="font-size:12px;margin-top:8px">아비트라지의 네 조건</div><ol style="margin:4px 0 0;padding-left:18px;font-size:13px;line-height:1.7">
      <li>거래가 성공했다 (status 1).</li><li>같은 토큰에서 출발해 같은 토큰으로 돌아오는 스왑 경로가 있고, 서로 다른 풀을 2개 이상 지난다.</li>
      <li>보낸 쪽(보낸 EOA, 호출된 컨트랙트, 그 거래에서만 쓰인 실행 주소)이 출발 토큰을 더 많이 돌려받았고, 다른 토큰은 남지 않았다. 차익을 같은 거래 안에서 다른 주소로 옮긴 것은 보낸 쪽이 받은 것으로 본다. 차익이 어디로 갔는지는 따지지 않는다.</li>
      <li>그 순증가가 가스비(L2 실행비 + L1 데이터비)보다 크다. 출발 토큰이 ETH·WETH 가 아니면 같은 블록 직전 가격으로 ETH 로 환산한다.</li></ol>
      <p class="note">플래시론은 자금을 빌린 것일 뿐입니다. 수수료까지 갚았으면 판정에 영향을 주지 않습니다.</p></details></div></div></section>`;
}

// 보는 순서: 프로그램의 제안이 아비트라지인 건을 먼저, 나머지는 선택(시간이 남으면)
const rvFirst = it => (RV_SG[it.tx] || {}).status === 'arbitrage_validated';
// 못 푼 기록이 남은 판단 불가(items[].excluded)는 검토 대상에서 뺀다: 번호·목록·이전/다음·진행 수에 들어가지 않는다
const RV_VIS = RV.items.filter(it => !it.excluded), RV_EXCL = RV.items.length - RV_VIS.length;
const rvOrder = () => [...RV_VIS.filter(rvFirst), ...RV_VIS.filter(it => !rvFirst(it))];
// 번호(R01…)는 이 순서대로 다시 붙인다 (이전엔 무작위 순서). id(RV###)와 tx 는 그대로라 저장된 라벨·완료 표시와 묶인 값은 변하지 않는다
rvOrder().forEach((it, i) => { it.n = `R${String(i + 1).padStart(2, '0')}`; });
/* 서버에 저장된 기록 (GET /api/review/saved): {tx: {label, flash_loan, liquidation, labeler, reviewed_at}}. 못 받으면 null (이 브라우저 기록만 쓴다) */
let rvSaved = null, rvSavedAsked = false;
const rvSrvRec = it => (rvSaved && rvSaved[it.tx]) || null;
const rvIsSaved = (it, s) => !!(rvSrvRec(it) || s.done[it.tx]);
function rvState(it, s) { const r = rvSrvRec(it); return r ? `저장됨 · ${r.labeler}` : s.done[it.tx] ? '서버에 저장' : s.drafts[it.tx] ? '입력 중' : '미작성'; }
// 화면을 연 뒤 한 번만 받는다. 실패·403 이면 조용히 넘어간다. 늦게 오면 지금 화면을 갱신한다
function rvSavedProbe() {
  if (rvSavedAsked || location.protocol === 'file:' || typeof fetch === 'undefined') return;
  rvSavedAsked = true;
  fetch('/api/review/saved').then(r => r.status === 200 ? r.json() : null).then(j => {
    if (!j || !j.items || typeof j.items !== 'object') return;
    rvSaved = { ...j.items, ...(rvSaved || {}) };
    if (renderReview.away) return;   // 그사이 샌드위치 묶음(77-review-sandwich.js)으로 옮겼으면 다시 그리지 않는다
    const n = renderReview.cur, it = n && RV_VIS.find(x => x.n === n), s = rvLoad();
    if (!it) { const w = $('#rv-who'); if (w && typeof w.value === 'string' && w.value.trim() !== s.name) { s.name = w.value.trim(); rvKeep(s); } return renderReview(null); }
    if (rvSrvRec(it) && !s.done[it.tx]) return renderReview(n);   // 입력 폼이 있던 건: 서버에 저장된 경우에만 다시 그린다
    const t = $('#rv-state'); if (t) t.textContent = rvState(it, s);
  }).catch(() => {});
}

function rvItemHtml(it, s) {
  const ord = rvOrder(), i = ord.indexOf(it), prev = ord[i - 1], next = ord[i + 1], rec = s.done[it.tx], srv = rvSrvRec(it);
  const head = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px">${icTx}</span><div><h1>${esc(it.n)}</h1><div class="sub"><a href="${scanTx(it.tx)}" target="_blank" rel="noopener">Basescan 에서 열기 ↗</a></div></div></div>
    <div style="display:flex;gap:8px;align-items:center"><span class="tag pending" id="rv-state">${esc(rvState(it, s))}</span>${prev ? `<a class="btn ghost" href="#/review/${prev.n}">← ${prev.n}</a>` : ''}${next ? `<a class="btn ghost" href="#/review/${next.n}">${next.n} →</a>` : ''}<a class="btn ghost" href="#/review">목록</a></div></div>`;
  return head + rvSuggestHtml(it) + (rec ? rvSavedHtml(it, rec) : srv ? rvSavedHtml(it, srv, s.name) : rvFormHtml(it, s.drafts[it.tx] || { labeler: s.name })) + rvChatHtml(it) + rvTxHtml(it);
}

/* ── AI에게 물어보기 (GET /api/review/chat/status, POST /api/review/chat) ──
   서버가 켜 둔 경우(enabled)에만 라벨 카드 아래에 접어 둔다. 서버는 이 건의 자기 쪽 자료만 보낸다.
   대화는 메모리에만 두고 다른 건으로 넘어가면 비운다. 답은 글자로만 넣는다(esc). 암호는 없고 남용은 서버의 횟수 제한으로 막는다. */
let rvChat = null;                                   // /api/review/chat/status 응답 (모르면 null)
let rvChatLog = { id: null, turns: [], open: false }, rvChatAsked = false;
const RV_CHAT_Q_MAX = 1000, RV_CHAT_TURNS = 6;
const rvChatTurn = t => `<div class="rv-chat-q" style="margin-top:12px;font-size:14px;font-weight:600;white-space:pre-wrap;overflow-wrap:anywhere">${esc(t.q)}</div><div class="rv-chat-a" style="margin-top:4px;font-size:14px;line-height:1.6;white-space:pre-wrap;overflow-wrap:anywhere">${esc(t.a)}</div>`;
function rvChatHtml(it) {
  if (!rvChat || !rvChat.enabled) return '';
  if (rvChatLog.id !== it.id) rvChatLog = { id: it.id, turns: [], open: false };
  const inp = 'box-sizing:border-box;display:block;width:100%;margin-top:8px;padding:8px 10px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:16px';
  return `<details class="rules-d" id="rv-chat" style="margin:12px 4px 0"${rvChatLog.open ? ' open' : ''}><summary>AI에게 물어보기</summary>
    <p class="muted" style="margin:6px 0 0;font-size:12px">이 거래의 자료만 보고 답합니다. 틀릴 수 있어 참고용입니다.</p>
    <div id="rv-chat-log">${rvChatLog.turns.map(rvChatTurn).join('')}</div>
    <textarea id="rv-chat-q" rows="2" maxlength="${RV_CHAT_Q_MAX}" placeholder="질문" aria-label="질문" style="${inp};resize:vertical"></textarea>
    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px;margin-top:8px"><button type="button" class="btn" id="rv-chat-send">보내기</button><span id="rv-chat-msg" class="note" role="status" style="margin:0"></span></div></details>`;
}
function rvChatBind(it) {
  if (!rvChat || !rvChat.enabled) return;
  const d = $('#rv-chat');
  d.addEventListener('toggle', () => { rvChatLog.open = !!d.open; });
  $('#rv-chat-send').addEventListener('click', () => rvChatSend(it));
}
// 쓸 수 있는지 페이지를 연 뒤 처음 거래 화면에서 한 번만 묻는다. 켜져 있으면 지금 화면의 '자세히 보기' 위에 끼워 넣는다
function rvChatProbe(it, n) {
  if (rvChatAsked || rvChat || location.protocol === 'file:' || typeof fetch === 'undefined') return;
  rvChatAsked = true;
  fetch('/api/review/chat/status').then(r => r.json()).then(j => {
    if (!j || !('enabled' in j) || rvChat) return;
    rvChat = j;
    const tx = $('#rv-tx');
    if (j.enabled && renderReview.cur === n && tx && tx.insertAdjacentHTML) { tx.insertAdjacentHTML('beforebegin', rvChatHtml(it)); rvChatBind(it); }
  }).catch(() => {});
}
function rvChatSend(it) {
  const log = rvChatLog, q = String($('#rv-chat-q').value || '').trim();
  if (!q) { $('#rv-chat-msg').textContent = '질문을 적어 주세요.'; return; }
  if (q.length > RV_CHAT_Q_MAX) { $('#rv-chat-msg').textContent = `질문은 ${nf(RV_CHAT_Q_MAX)}자 이하로 적어 주세요.`; return; }
  $('#rv-chat-send').disabled = true; $('#rv-chat-msg').textContent = '답하는 중…';
  // 화면을 다시 그렸을 수 있어 응답 때 요소를 다시 찾는다. 다른 건으로 넘어갔으면(log 가 바뀜) 버린다
  const done = (text, ok) => { if (rvChatLog !== log) return; $('#rv-chat-send').disabled = false; $('#rv-chat-msg').textContent = text; if (ok) { $('#rv-chat-log').innerHTML = log.turns.map(rvChatTurn).join(''); $('#rv-chat-q').value = ''; } };
  fetch('/api/review/chat', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id: it.id, question: q, history: log.turns.slice(-RV_CHAT_TURNS) }) })
    .then(r => r.json().then(j => [r.status, j]))
    .then(([code, j]) => {
      if (code === 200 && j && typeof j.answer === 'string') {
        log.turns.push({ q, a: j.answer });
        return done('', true);
      }
      done(`${(j && j.error) || '답을 받지 못했습니다'} (HTTP ${code})`, false);
    })
    .catch(() => done('서버에 연결하지 못했습니다', false));
}

// 서버 저장 상태 한 줄 (글자만)
function rvServerText(srv) {
  return location.protocol === 'file:' ? '파일로 연 화면이라 서버 저장을 쓸 수 없습니다.'
    : !srv ? '서버 상태를 확인하는 중이거나 서버가 없습니다.'
    : srv.open ? `서버 저장 켜짐 (토큰 없이) · 오늘(UTC) ${nf(srv.used)}/${nf(srv.limit)}건 · 기준 ${srv.guide_version}`
    : srv.enabled ? `서버 저장 켜짐 · 오늘(UTC) ${nf(srv.used)}/${nf(srv.limit)}건 · 기준 ${srv.guide_version}`
    : '이 서버는 검토 라벨 저장이 꺼져 있습니다(토큰 미설정).';
}
// 묶음 탭 (샌드위치 자료 D.reviewSandwich 가 있을 때만): 아비트라지 / 샌드위치. cur 는 지금 경로('review' 또는 'review/sandwich')
const rvTabsHtml = cur => D.reviewSandwich ? `<div class="filters" style="margin:16px 0 0"><div class="grp" role="tablist" aria-label="검토 묶음">${[['review', `아비트라지 ${nf(RV_VIS.length)}건`], ['review/sandwich', `샌드위치 ${nf(D.reviewSandwich.items.length)}건`]].map(([h, t]) => `<button type="button" role="tab" data-tab="#/${h}"${h === cur ? ' class="on" aria-selected="true"' : ''}>${t}</button>`).join('')}</div></div>` : '';
// 사용 순서 1번: 열린 모드(토큰 없이 저장)이면 이름만
const rvStep1 = srv => srv && srv.open ? '이름을 적습니다.' : '이름을 적고, 받은 검토 토큰이 있으면 넣습니다 (토큰은 창을 닫으면 지워집니다).';
function rvListHtml(s) {
  const done = RV_VIS.filter(it => rvIsSaved(it, s)).length;
  return `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>검토 · 라벨 남기기</h1><div class="sub">${esc(RV.sampling.population)}에서 고른 거래 ${nf(RV_VIS.length)}건 · 거래마다 프로그램의 제안을 보여 주고, 사람이 원문으로 확인합니다</div></div></div><div><span class="tag pending">${nf(done)}/${nf(RV_VIS.length)} 저장</span></div></div>${rvTabsHtml('review')}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>사용 순서</h3><p>한 건에 5~10분</p></div><div class="pn-b"><ol style="margin:0;padding-left:18px;font-size:13.5px;line-height:1.7">
    <li id="rv-step1">${rvStep1(rvServer)}</li>
    <li>거래를 열어 맨 위의 <b>프로그램의 제안</b>과 그래프를 보고, 필요하면 아래 접힌 표와 Basescan 원문으로 확인합니다.</li>
    <li>라벨 하나를 골라 <b>저장</b>합니다. 미리 골라 둔 라벨은 없으니, 제안과 다르게 보이면 다르게 붙입니다. 저장한 라벨은 고치지 않습니다(기준 ${esc(RV.guide_version)}).</li>
    </ol>
    <div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:12px;font-size:12.5px;color:var(--ink3)"><label>검토자 이름<input id="rv-who" maxlength="${RV_NAME_MAX}" value="${esc(s.name)}" style="display:block;width:200px;margin-top:4px;padding:7px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px"></label>
      <label id="rv-token-label"${rvServer && rvServer.open ? ' hidden' : ''}>검토 토큰 (저장하지 않음)<input id="rv-token" type="password" autocomplete="off" value="${esc(rvToken)}" style="display:block;width:240px;margin-top:4px;padding:7px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px"></label></div>
    <p class="note" id="rv-order">먼저 볼 것 ${nf(RV_VIS.filter(rvFirst).length)}건 (R01~R${String(RV_VIS.filter(rvFirst).length).padStart(2, '0')}) / 선택 ${nf(RV_VIS.filter(it => !rvFirst(it)).length)}건 (R${String(RV_VIS.filter(rvFirst).length + 1).padStart(2, '0')}~R${String(RV_VIS.length).padStart(2, '0')}, 시간이 남으면)</p>${RV_EXCL ? `<p class="note" id="rv-excluded">제외 ${nf(RV_EXCL)}건 — 못 푼 기록이 있어 판단할 수 없음</p>` : ''}
    <p class="note" id="rv-server">${esc(rvServerText(rvServer))}</p>
    </div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>거래 ${nf(RV_VIS.length)}건</h3><p>묶음 안의 순서는 무작위입니다</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>번호</th><th>거래</th><th style="text-align:right">블록</th><th>상태</th></tr></thead><tbody>${[[RV_VIS.filter(rvFirst), '먼저 볼 것'], [RV_VIS.filter(it => !rvFirst(it)), '선택 (시간이 남으면)']].map(([l, nm], k) => `<tr><td colspan="4" style="background:var(--bg2,#F6F7F9);font-size:12.5px"><b>${nm}</b> ${nf(l.length)}건</td></tr>`
    + l.map(it => `<tr class="row" data-href="#/review/${it.n}"><td><b>${esc(it.n)}</b></td><td class="mono">${short(it.tx)}</td><td class="num" style="text-align:right">${nf(it.block)}</td><td>${esc(rvState(it, s))}</td></tr>`).join('')).join('')}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0">고른 방법: ${esc(RV.sampling.population)}에서 ${esc(RV.sampling.rule)} (시드 ${RV.seed}). 브라우저에는 입력 중인 값과 저장 완료 표시만 남습니다.</p></div></section>`;
}

// 청산·플래시론 열은 사람이 고르지 않고 거래 기록의 이벤트에서 채운다
function rvForm(it) {
  const pick = $('input[name="rv-label"]:checked');
  return { label: pick ? pick.value : '', liquidation: it.events.liquidation.length > 0, flash_loan: it.events.flash.length > 0, note: $('#rv-note').value, labeler: $('#rv-name').value };
}
// 저장한 뒤 갈 곳: 다음 미작성 건, 없으면 다음 번호, 마지막이면 목록
function rvNextHash(it) {
  const s = rvLoad(), ord = rvOrder(), i = ord.indexOf(it), nx = ord.slice(i + 1).find(x => !rvIsSaved(x, s)) || ord[i + 1];
  return nx ? `/review/${nx.n}` : '/review';
}
// 서버 저장에 성공하면: 기록을 이 브라우저의 done(저장 완료 표시)으로 옮기고 다음 건으로 간다
function rvFinish(it, rec) {
  const s = rvLoad();
  s.done[it.tx] = rec; delete s.drafts[it.tx]; s.name = rec.labeler;
  rvKeep(s);
  rvSaved = rvSaved || {};
  rvSaved[it.tx] = { label: rec.label, flash_loan: rec.flash_loan, liquidation: rec.liquidation, labeler: rec.labeler, reviewed_at: rec.reviewed_at };
  location.hash = rvNextHash(it);
}
// 서버 저장이 안 되는 환경(서버 없음, file://, 꺼짐, 토큰 없음)에서는 저장하지 않고 한 줄만 보여 준다
function rvSend(it) {
  const msg = $('#rv-msg');
  if (!rvCanServer()) { msg.textContent = '지금은 저장할 수 없습니다'; return; }
  const f = rvForm(it), err = rvCheck(f);
  if (err) { msg.textContent = err; return; }
  const body = rvBody(it, f);
  msg.textContent = '저장하는 중…';
  fetch('/api/review', { method: 'POST', headers: { 'Content-Type': 'application/json', ...(rvToken ? { 'X-Review-Token': rvToken } : {}) }, body: JSON.stringify(body) })
    .then(r => r.json().then(j => [r.status, j]))
    .then(([code, j]) => {
      if (code === 201 && j.ok) return rvFinish(it, { ...body, reviewed_at: j.reviewed_at, record_id: j.record_id, channel: 'server' });
      msg.textContent = `${(j && j.error) || '저장하지 못했습니다'} (HTTP ${code})`;
    })
    .catch(() => { msg.textContent = '서버에 연결하지 못했습니다'; });
}

function renderReview(n) {
  const it = n && RV_VIS.find(x => x.n === n), s = rvLoad();
  renderReview.cur = n; renderReview.away = false;
  document.title = (it ? `${it.n} 검토` : '검토 · 라벨 남기기') + ' · Intent';
  $('#main').innerHTML = it ? rvItemHtml(it, s) : rvListHtml(s);
  rvSavedProbe();
  if (!it) {
    $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
    $$('#main [data-tab]').forEach(b => b.addEventListener('click', () => { location.hash = b.dataset.tab.slice(1); }));
    $('#rv-who').addEventListener('change', e => { const t = rvLoad(); t.name = e.target.value.trim(); rvKeep(t); });
    $('#rv-token').addEventListener('input', e => { rvToken = e.target.value.trim(); });
    if (location.protocol !== 'file:' && typeof fetch !== 'undefined')
      fetch('/api/review/status').then(r => r.json()).then(j => { if (j && 'enabled' in j) { rvServer = j; const e = $('#rv-server'), l = $('#rv-token-label'), t = $('#rv-step1'); if (e) e.textContent = rvServerText(j); if (l) l.hidden = !!j.open; if (t) t.textContent = rvStep1(j); } }).catch(() => {});
    return;
  }
  rvChatBind(it);
  if (s.done[it.tx] || rvSrvRec(it)) return rvChatProbe(it, n);
  // 입력할 때마다 초안을 조용히 저장한다: 창 크기가 바뀌거나 글꼴이 늦게 와서 화면을 다시 그려도 값이 남는다
  const auto = () => { const t = rvLoad(); t.drafts[it.tx] = rvForm(it); rvKeep(t, true); };
  // 메모 칸: 판단 불가이거나 '메모 추가'를 눌렀거나 적어 둔 글이 있으면 보인다
  let noteOpen = false;
  const sync = () => { const f = rvForm(it), show = noteOpen || f.label === 'unclear' || !!f.note.trim(); $('#rv-note-wrap').hidden = !show; $('#rv-note-add').hidden = show; };
  $('#rv-form').addEventListener('input', auto);
  $('#rv-form').addEventListener('change', () => { auto(); sync(); });
  $('#rv-note-add').addEventListener('click', () => { noteOpen = true; sync(); const e = $('#rv-note'); if (e.focus) e.focus(); });
  $('#rv-send').addEventListener('click', () => rvSend(it));
  // 서버 상태를 모르면(목록을 거치지 않고 열었을 때) 확인해 둔다 (저장 단추를 눌렀을 때 쓴다)
  if (!rvServer && location.protocol !== 'file:' && typeof fetch !== 'undefined')
    fetch('/api/review/status').then(r => r.json()).then(j => { if (j && 'enabled' in j && !rvServer) rvServer = j; }).catch(() => {});
  rvChatProbe(it, n);
}
