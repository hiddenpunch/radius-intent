/* ── 검토 · 정답 라벨 남기기 (#/review, mockup-data/review_items.json + review_suggestions.json) ──
   검토자가 거래를 하나씩 보고 docs/LABEL_GUIDE.md(label-guide-v2) 기준으로 라벨을 남긴다.
   거래 화면 위쪽에 프로그램의 제안(검증기 v2 상태·근거 7개·사유·순환)과 근거 그래프를 보여 준다. 라벨은 미리 고르지 않는다.
   그래서 이 라벨은 독립(블라인드) 판정이 아니라 제안을 보고 사람이 확인한 것이다. 묶음·모델 점수는 자료에 없다.
   근거 이름·사유 문구는 69-evidence.js(DE_GATE_*, deReason)를 그대로 쓴다.
   저장: 서버(POST /api/review, 검토 토큰 필요) 또는 CSV 내려받기. 브라우저 저장소(localStorage)는 초안 보관용이다.
   토큰은 메모리에만 두고 저장하지 않는다. */
const RV = D.review;
const RV_SG = (D.reviewSuggestions && D.reviewSuggestions.items) || {};
// 검증기 상태 → [화면 이름, 그에 해당하는 라벨 값]. 보류는 프로그램이 판단을 미룬 것이라 '판단 불가'로 옮긴다.
const RV_SG_STATUS = { arbitrage_validated: ['통과', 'arbitrage'], not_arbitrage: ['해당 없음', 'not_arbitrage'], hold: ['보류', 'unclear'],
  liquidation: ['청산', 'liquidation'], lp_redemption: ['유동성 회수', 'lp_redemption'] };
const RV_SG_TEXT = { arbitrage_validated: '근거 7개를 모두 확인했습니다.', not_arbitrage: '근거 중 분명히 아닌 것이 있습니다.',
  hold: '근거 중 확인하지 못한 것이 있어 판단을 미뤘습니다.', liquidation: '청산 이벤트가 있습니다.', lp_redemption: '출발 토큰이 유동성 회수로 돌아옵니다.' };
const RV_STORE = 'radius-review-v1';
const RV_LABEL = {
  arbitrage: ['아비트라지', '기준 문서의 네 조건을 모두 확인했다'],
  not_arbitrage: ['아비트라지 아님', '네 조건 중 하나가 분명히 아니다'],
  liquidation: ['청산', '청산 이벤트(LiquidationCall·Liquidate 등)가 있다'],
  lp_redemption: ['유동성 회수', '시작 토큰이 스왑이 아니라 유동성 회수로 돌아온다'],
  unclear: ['판단 불가', '원문만으로 판단할 수 없다. 이유를 메모에 쓴다'],
};
const RV_KIND = { uniswap_v2: 'Uniswap V2 계열', aerodrome_v2: 'Aerodrome V2', v3_compatible: 'V3 계열', pancake_v3: 'Pancake V3', uniswap_v4: 'Uniswap V4', balancer_v3: 'Balancer V3', generic_market: '그 밖의 시장 (전송으로 확인)' };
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
const RV_G = { NW: 116, NH: 34, GAP: 200, PAD: 14, END: 280, UW: 170 };
const RV_TONE = { hot: '#D9822B', plain: '#5F6B7C', dim: '#ABB3BF' };
// 근거 그래프 (SVG 글자열): 토큰이 네모, 스왑(시장)이 화살표. 통과면 순환 다리를 주황색으로 맨 위에 그리고 끝에 순증가·가스비를 붙인다.
// 순환에 들어가지 않은 스왑과 해석하지 못한 스왑 로그는 흐리게 그리되 빠뜨리지 않는다. 보류·해당 없음은 강조 없이 로그 순서로 그린다.
function rvGraphHtml(it, sg) {
  const { NW, NH, GAP, PAD, END, UW } = RV_G, cyc = sg && sg.cycle, money = sg && sg.money, und = it.undecoded_swaps;
  const inCyc = new Set(cyc ? cyc.legs.map(l => l.i) : []), rows = [];
  if (cyc) rows.push({ title: `프로그램이 순환으로 인정한 스왑 · 로그 #${cyc.legs.map(l => l.i).join(', #')}`, legs: cyc.legs, tone: 'hot' });
  rvChains(it.swaps.filter(s => !inCyc.has(s.i))).forEach((legs, k) => rows.push({ legs, tone: cyc ? 'dim' : 'plain',
    title: k ? '' : cyc ? '순환에 들어가지 않은 스왑 (흐리게)' : '해석한 스왑 · 로그 순서 (프로그램이 순환으로 인정한 스왑은 없음)' }));
  const empty = rows.length ? '' : '<p class="note" style="margin:0 0 8px"><b>그릴 스왑이 없음.</b> 이 거래에서 해석한 스왑이 없습니다. 토큰 이동은 아래 표와 Basescan 에서 확인하세요.</p>';
  if (!rows.length && !und.length) return empty;
  const txt = (x, y, s, a = '') => `<text x="${x}" y="${y}"${a}>${s}</text>`;
  const parts = []; let y = 0, W = 0;
  rows.forEach(r => {
    const col = RV_TONE[r.tone], hot = r.tone === 'hot', g = [];
    if (r.title) { parts.push(txt(PAD, y + 14, esc(r.title), ` font-size="12" font-weight="600" fill="${hot ? col : '#5F6B7C'}"`)); y += 22; }
    const cy = y + 32 + NH / 2, toks = [r.legs[0].token_in, ...r.legs.map(l => l.token_out)];
    toks.forEach((t, k) => {
      const x = PAD + k * (NW + GAP), ends = hot && (k === 0 || k === toks.length - 1);
      g.push(`<rect x="${x}" y="${cy - NH / 2}" width="${NW}" height="${NH}" rx="8" fill="${ends ? '#FDEBDD' : '#fff'}" stroke="${col}" stroke-width="${hot ? 2 : 1.2}"/>`
        + txt(x + NW / 2, cy + 4, `<title>${esc(t)}</title>${esc(rvClip(rvTokName(t), 14))}`, ' font-size="12.5" font-weight="600" text-anchor="middle" fill="#1C2127"'));
      if (ends) g.push(txt(x + NW / 2, cy + NH / 2 + 14, k ? '돌아온 출발 토큰' : '출발 토큰', ` font-size="10.5" text-anchor="middle" fill="${col}"`));
    });
    r.legs.forEach((l, k) => {
      const x1 = PAD + k * (NW + GAP) + NW, x2 = x1 + GAP, mx = (x1 + x2) / 2, di = rvTokMeta(l.token_in).decimals, dd = rvTokMeta(l.token_out).decimals;
      const amt = (w, raw, d, tok) => `<title>${w} ${esc(rvUnits(raw, d).replace(/<[^>]+>/g, ''))} ${esc(rvTokName(tok))}</title>${w} ${esc(rvShort(raw, d))} ${esc(rvClip(rvTokName(tok), 10))}`;
      g.push(`<line x1="${x1 + 4}" y1="${cy}" x2="${x2 - 6}" y2="${cy}" stroke="${col}" stroke-width="${hot ? 2.4 : 1.4}" marker-end="url(#rv-arrow-${r.tone})"/>`
        + txt(mx, cy - 22, esc((l.market.includes('…') ? l.market : short(l.market)) + (l.pool ? ` · 풀 ${short(l.pool)}` : '')), ' font-size="11.5" text-anchor="middle" fill="#1C2127"')
        + txt(mx, cy - 8, `로그 #${l.i} · ${esc(RV_KIND[l.kind] || l.kind)}`, ' font-size="10.5" text-anchor="middle" fill="#738091"')
        + txt(mx, cy + 20, amt('넣음', l.raw_in, di, l.token_in), ' font-size="11" text-anchor="middle" fill="#404854"')
        + txt(mx, cy + 34, amt('받음', l.raw_out, dd, l.token_out), ' font-size="11" text-anchor="middle" fill="#404854"'));
    });
    let w = PAD * 2 + toks.length * NW + (toks.length - 1) * GAP;
    if (hot && money) {
      const st = cyc.start_token, d = rvTokMeta(st).decimals, sym = esc(rvClip(rvTokName(st), 10)), v = raw => raw == null ? '모름' : `${esc(rvShort(raw, d))} ${sym}`;
      const x = w - PAD + 24, row = (yy, k, s) => txt(x + 10, yy, `<tspan fill="#738091">${k}</tspan> ${s}`, ' font-size="11.5" fill="#1C2127"');
      g.push(`<rect x="${x}" y="${cy - 30}" width="${END - 24}" height="60" rx="8" fill="#FFF8F1" stroke="${col}" stroke-dasharray="4 3"/>`
        + row(cy - 12, '출발 토큰 순증가', `<tspan font-weight="600">+${v(money.gain_raw)}</tspan>`)
        + row(cy + 4, '가스비', `${esc(rvShort(it.gas.total_wei, 18))} ETH (≈ ${v(money.gas_raw)})`)
        + row(cy + 20, '가스 뺀 순이익', `<tspan font-weight="600">${v(money.net_raw)}</tspan>`));
      w += END;
    }
    parts.push(`<g${r.tone === 'dim' ? ' opacity="0.55"' : ''}>${g.join('')}</g>`);
    W = Math.max(W, w); y = cy + 46;
  });
  if (und.length) {
    parts.push(`<g opacity="0.7">${txt(PAD, y + 14, '해석하지 못한 스왑 로그 (흐리게) · Basescan 에서 확인', ' font-size="12" font-weight="600" fill="#5F6B7C"')}${und.map((u, k) => {
      const x = PAD + k * (UW + 12);
      return `<rect x="${x}" y="${y + 24}" width="${UW}" height="28" rx="8" fill="#fff" stroke="${RV_TONE.dim}" stroke-dasharray="4 3"/>` + txt(x + UW / 2, y + 42, `로그 #${u.i} · ${esc(rvClip(RV_KIND[u.kind] || u.kind, 16))}`, ' font-size="11.5" text-anchor="middle" fill="#5F6B7C"');
    }).join('')}</g>`);
    W = Math.max(W, PAD * 2 + und.length * (UW + 12)); y += 62;
  }
  const marks = Object.entries(RV_TONE).map(([k, c]) => `<marker id="rv-arrow-${k}" viewBox="0 -5 10 10" refX="9" refY="0" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,-4.5L9,0L0,4.5" fill="${c}"/></marker>`).join('');
  return `${empty}<div class="xscroll"><svg class="rv-graph" width="${W}" height="${y}" viewBox="0 0 ${W} ${y}" role="img" aria-label="근거 그래프" style="display:block;max-width:none;font-family:inherit"><defs>${marks}</defs>${parts.join('')}</svg></div>
    <p class="note">토큰이 네모, 스왑(시장)이 화살표입니다. 화살표 위는 시장 주소와 종류, 아래는 넣은 양과 받은 양입니다(짧게 줄인 값이고, 자세한 값은 아래 표에 있습니다). ${cyc ? '주황색은 프로그램이 순환으로 인정한 스왑이고, 흐린 것은 순환에 들어가지 않은 스왑입니다.' : '프로그램이 순환으로 인정한 스왑이 없어 강조하지 않았습니다.'}</p>`;
}
// 프로그램의 제안: 검증기 v2 상태와 그 라벨 값, 근거 7개, 보류·해당 없음 이유, 통과면 순환 경로와 돈. 라벨을 미리 고르지는 않는다.
function rvSuggestHtml(it) {
  const sg = RV_SG[it.tx];
  if (!sg) return `<section class="pn" style="margin-top:16px" id="rv-suggest"><div class="pn-h"><h3>프로그램의 제안</h3></div><div class="pn-b"><p class="note" style="margin:0">이 거래의 제안 자료가 없습니다. 원문으로 판단해 주세요.</p></div></section>`;
  const [nm, lab] = RV_SG_STATUS[sg.status] || [sg.status, null];
  const gates = `<table class="rules">${sg.gates.map(g => { const st = DE_GATE_ST[g.status] || [esc(g.status), ''];
    return `<tr style="cursor:default"><td style="width:104px"><span class="flag ${st[1]}">${st[0]}</span></td><td><span class="nm">${DE_GATE_NAME[g.id] || esc(g.id)}</span> <span class="muted" style="font-size:12px">${DE_GATE_TEXT[g.id] || ''}</span></td></tr>`; }).join('')}</table>`;
  const why = sg.reasons.length ? `<p style="margin:8px 0 0;font-size:13.5px"><b>${sg.status === 'hold' ? '보류한 이유' : sg.status === 'not_arbitrage' ? '해당 없음인 이유' : '이유'}</b> · ${sg.reasons.map(r => esc(deReason(r))).join(' · ')}</p>` : '';
  const c = sg.cycle, m = sg.money;
  const detail = c ? `<table class="rules" style="margin-top:8px">${[
      ['순환 경로', [c.start_token, ...c.legs.map(l => l.token_out)].map(rvTok).join(' → ')],
      ['거친 시장', c.legs.map(l => rvAddr(l.market) + (l.pool ? ` <span class="mono muted" title="${esc(l.pool)}">풀 ${short(l.pool)}</span>` : '')).join(' → ')],
      ...(m ? [['출발 토큰 순증가', m.gain_raw == null ? '모름' : rvAmt(m.gain_raw, c.start_token)],
        ['가스비', `${rvEth(it.gas.total_wei)}${m.gas_raw == null ? '' : ` <span class="muted">(출발 토큰으로 ≈ ${rvAmt(m.gas_raw, c.start_token)})</span>`}`],
        ['가스 뺀 순이익', m.net_raw == null ? '모름' : `<b>${rvAmt(m.net_raw, c.start_token)}</b>`]] : [])]
    .map(([k, v]) => `<tr style="cursor:default"><td style="width:130px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>` : '';
  return `<section class="pn" style="margin-top:16px" id="rv-suggest"><div class="pn-h"><h3>프로그램의 제안</h3><p>직접 근거 검증기 v2 가 낸 판단 · 맞는지 원문으로 확인하세요</p></div><div class="pn-b">
    <p style="margin:0 0 6px;font-size:15px"><b>제안: ${lab && RV_LABEL[lab] ? esc(RV_LABEL[lab][0]) : esc(nm)}</b> <span class="tag pending">검증기 상태: ${esc(nm)}</span></p>
    <p class="note" style="margin:0 0 10px">${RV_SG_TEXT[sg.status] || ''}${sg.status === 'hold' ? ' 라벨 값으로 옮기면 판단 불가에 해당합니다.' : ''} 아래 라벨은 미리 골라 두지 않았습니다. Basescan 원문으로 확인하고, 다르게 보이면 다르게 붙이세요.</p>
    <div class="muted" style="font-size:12px;margin:0 0 4px">근거 7개 · 왼쪽은 프로그램이 확인한 상태, 오른쪽은 그 근거가 뜻하는 것</div>${gates}${why}${detail}</div></section>
  <section class="pn" style="margin-top:16px" id="rv-graph"><div class="pn-h"><h3>근거 그래프</h3><p>제안의 근거가 된 스왑 · 해석한 Swap 이벤트 ${nf(it.swaps.length)}건${c ? ` · 순환 다리 ${nf(c.legs.length)}개` : ''}</p></div><div class="pn-b">${rvGraphHtml(it, sg)}</div></section>`;
}

/* 초안 저장소 {name, drafts: {tx: 폼 값}, done: {tx: 기록}, exported: {tx: 내려받은 기록의 reviewed_at}}. 읽지 못하면 빈 값 */
function rvLoad() {
  try { const s = JSON.parse(localStorage.getItem(RV_STORE) || '{}'); return { name: s.name || '', drafts: s.drafts || {}, done: s.done || {}, exported: s.exported || {} }; }
  catch (e) { return { name: '', drafts: {}, done: {}, exported: {} }; }
}
function rvKeep(s, quiet) { try { localStorage.setItem(RV_STORE, JSON.stringify(s)); } catch (e) { if (!quiet) toast('브라우저에 초안을 저장하지 못했습니다'); } }
// CSV 용으로 확정했지만 아직 내려받지 않은 기록 수 (이 브라우저에만 있다)
const rvUnsent = s => RV.items.filter(it => s.done[it.tx] && s.done[it.tx].channel === 'browser' && s.exported[it.tx] !== s.done[it.tx].reviewed_at).length;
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
// 확정한 기록 → CSV (열은 review_items.json 의 columns = data-pipeline/review_labels.COLUMNS).
// =, +, -, @ 로 시작하는 셀은 엑셀이 수식으로 읽지 않게 ' 를 붙인다 (review_labels.read_csv 가 뗀다)
function rvCsv(records) {
  const cell = v => { let s = String(v ?? ''); if (/^[=+\-@]/.test(s)) s = "'" + s; return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s; };
  return [RV.columns.join(','), ...records.map(r => RV.columns.map(c => cell(r[c])).join(','))].join('\n') + '\n';
}
function rvDownload() {
  const s = rvLoad(), recs = RV.items.map(it => s.done[it.tx]).filter(Boolean);
  if (!recs.length) return toast('저장한 라벨이 없습니다');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([rvCsv(recs)], { type: 'text/csv;charset=utf-8' }));
  a.download = `review_labels_${new Date().toISOString().slice(0, 10)}.csv`;
  document.body.appendChild(a); a.click(); a.remove();
  recs.forEach(r => { s.exported[r.tx_hash] = r.reviewed_at; });   // 내려받은 기록 표시 (남은 건수 안내용)
  rvKeep(s);
  route.keepScroll = true; route();
}

// 저장한 뒤: 내 라벨과 저장 경로를 보여 준다 (프로그램의 제안은 위쪽에 그대로 있다)
function rvSavedHtml(it, rec, unsent = 0) {
  return `<section class="pn" style="margin-top:16px" id="rv-saved"><div class="pn-h"><h3>저장한 라벨</h3><p>고칠 수 없습니다</p></div><div class="pn-b">
    <table class="rules"><tr style="cursor:default"><td style="width:120px" class="nm">내 라벨</td><td><b>${esc(RV_LABEL[rec.label][0])}</b> <span class="muted mono">${esc(rec.label)}</span>${rec.flash_loan ? ' · 플래시론' : ''}${rec.liquidation ? ' · 청산 표시' : ''}</td></tr></table>
    <p class="note">저장 경로: ${rec.channel === 'server' ? `서버에 저장됨 (${esc(rec.reviewed_at)})` : '서버에 보내지 않음. 이 브라우저에만 있으니 CSV 로 내려받아 전달해 주세요'}.</p>
    ${rec.channel === 'browser' ? `<p style="margin:8px 0 0"><button class="btn ghost" id="rv-csv">CSV 내려받기 (내려받지 않은 기록 ${nf(unsent)}건)</button></p>` : ''}</div></section>`;
}

// 거래 해석 (판정 없음): 요약 · 스왑 순서 · 토큰 이동 · 이벤트 · 보낸 쪽 순변화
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
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>거래 요약</h3><p>거래 영수증·블록 원문에서 읽은 값</p></div><div class="pn-b">${kv([
      ['실행 결과', it.status ? '성공 (status 1)' : '<b>실패 (status 0)</b> · 기준 문서 2번: 실패 거래는 아비트라지 아님'],
      ['블록 · 시각', `#${nf(it.block)} (거래 순번 ${it.tx_index}) · ${esc(it.time.replace('T', ' ').replace('Z', ''))} UTC`],
      ['보낸 EOA', rvAddr(it.sender)], ['호출 컨트랙트', rvAddr(it.to)],
      ['함께 보낸 ETH', rvEth(it.value_wei)], ['호출 함수', `<span class="mono">${esc(it.method)}</span>`],
      ['가스비', `${rvEth(it.gas.total_wei)}<div class="muted" style="font-size:12px">L2 실행비 ${rvEth(l2)} + L1 데이터비 ${rvEth(l1)}</div>`]])}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>스왑 순서</h3><p>로그 순서 · 해석한 Swap 이벤트 ${nf(it.swaps.length)}건</p></div><div class="pn-b">${swaps}${undecoded}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>토큰 이동</h3><p>Transfer 로그 ${nf(it.transfers.length)}건 · 로그 순서</p></div><div class="pn-b">${transfers}
    <p class="note">네이티브 ETH 이동은 로그에 남지 않아 이 표에 없습니다. Basescan 의 Internal Transactions 에서 확인하세요.</p></div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>이벤트와 보낸 쪽 순변화</h3><p>판정이 아니라 원문에서 센 값</p></div><div class="pn-b">${kv([
      ['청산 이벤트', names(ev.liquidation)], ['플래시론 이벤트', names(ev.flash)], ['유동성 추가·회수', names(ev.liquidity)],
      ['대출·보상 이벤트', names(ev.lending)], ['이름 모르는 이벤트', `${nf(ev.unidentified)}건`], ['NFT 등 기타 전송', `${nf(ev.non_erc20_transfer)}건`],
      ['보낸 EOA + 호출 컨트랙트의 토큰 순변화', net]])}
    <p class="note">순변화는 Transfer 로그만 더한 값입니다. 네이티브 ETH, 가스비, 그 거래에서만 쓰인 다른 실행 주소는 들어 있지 않습니다. 시작 토큰이 ETH·WETH 가 아니면 가스비와 비교할 때 Basescan 에서 가격을 확인하세요.</p></div></section>`;
}

function rvFormHtml(it, f) {
  return `<section class="pn" style="margin-top:16px" id="rv-form"><div class="pn-h"><h3>라벨 남기기</h3><p>라벨 작성 기준 <span class="mono">docs/LABEL_GUIDE.md</span> · ${esc(RV.guide_version)}</p></div><div class="pn-b">
    <details class="rules-d" style="margin:0 0 10px"><summary>아비트라지의 네 조건</summary><ol style="margin:6px 0 0;padding-left:18px;font-size:13px;line-height:1.7">
      <li>거래가 성공했다 (status 1).</li><li>같은 토큰에서 출발해 같은 토큰으로 돌아오는 스왑 경로가 있고, 서로 다른 풀을 2개 이상 지난다.</li>
      <li>보낸 쪽(보낸 EOA, 호출된 컨트랙트, 그 거래에서만 쓰인 실행 주소)이 출발 토큰을 더 많이 돌려받았고, 다른 토큰은 남지 않았다.</li>
      <li>그 순증가가 가스비(L2 실행비 + L1 데이터비)보다 크다. 출발 토큰이 ETH·WETH 가 아니면 같은 블록 직전 가격으로 ETH 로 환산한다.</li></ol>
      <p class="note">플래시론은 자금을 빌린 것일 뿐입니다. 수수료까지 갚았으면 판정에 영향을 주지 않습니다.</p></details>
    <ol style="margin:0 0 12px;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7"><li>실패 거래면 아비트라지 아님</li><li>청산 이벤트가 있으면 청산</li><li>출발 토큰이 돌아오지 않으면 아비트라지 아님, 유동성 회수로 돌아오면 유동성 회수</li><li>보낸 쪽 순증가가 가스비보다 크면 아비트라지</li><li>확신이 없으면 판단 불가 (추측으로 아비트라지를 붙이지 않음)</li></ol>
    <div role="radiogroup" aria-label="라벨">${Object.entries(RV_LABEL).map(([k, [nm, d]]) => `<label style="display:flex;gap:8px;align-items:baseline;padding:5px 0;font-size:13.5px;cursor:pointer"><input type="radio" name="rv-label" value="${k}"${f.label === k ? ' checked' : ''}><span><b>${nm}</b> <span class="mono muted" style="font-size:11px">${k}</span><br><span class="muted" style="font-size:12px">${d}</span></span></label>`).join('')}</div>
    <div style="display:flex;gap:18px;margin:10px 0;font-size:13.5px"><label><input type="checkbox" id="rv-liq"${f.liquidation ? ' checked' : ''}> 청산 이벤트 있음</label><label><input type="checkbox" id="rv-flash"${f.flash_loan ? ' checked' : ''}> 플래시론 있음</label></div>
    <label style="display:block;font-size:12.5px;color:var(--ink3)">메모 (판단 불가는 이유 필수, ${RV_NOTE_MAX}자 이하)<textarea id="rv-note" maxlength="${RV_NOTE_MAX}" rows="3" style="display:block;width:100%;margin-top:4px;padding:8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px">${esc(f.note || '')}</textarea></label>
    <label style="display:block;font-size:12.5px;color:var(--ink3);margin-top:8px">검토자 이름<input id="rv-name" maxlength="${RV_NAME_MAX}" value="${esc(f.labeler || '')}" style="display:block;width:240px;margin-top:4px;padding:7px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px"></label>
    <p id="rv-msg" class="note" role="status"></p>
    <p style="margin:12px 0 0;display:flex;flex-wrap:wrap;gap:8px"><button class="btn" id="rv-send">서버에 저장</button><button class="btn ghost" id="rv-local">CSV 용으로 확정 (서버 없이)</button><button class="btn ghost" id="rv-draft">초안만 저장</button></p>
    <p class="note">저장하면 이 거래의 라벨은 고칠 수 없습니다. 서버에 저장하려면 목록 화면에서 검토 토큰을 넣으세요.</p></div></section>`;
}

function rvState(it, s) { return s.done[it.tx] ? (s.done[it.tx].channel === 'server' ? '서버에 저장' : 'CSV 용 확정') : s.drafts[it.tx] ? '초안' : '미작성'; }

function rvItemHtml(it, s) {
  const i = RV.items.indexOf(it), prev = RV.items[i - 1], next = RV.items[i + 1], rec = s.done[it.tx];
  const head = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px">${icTx}</span><div><h1>${esc(it.n)} · ${esc(it.id)}</h1><div class="sub"><span class="mono">${short(it.tx)}</span> · <a href="${scanTx(it.tx)}" target="_blank" rel="noopener">Basescan 에서 열기 ↗</a></div></div></div>
    <div style="display:flex;gap:8px;align-items:center"><span class="tag pending">${esc(rvState(it, s))}</span>${prev ? `<a class="btn ghost" href="#/review/${prev.n}">← ${prev.n}</a>` : ''}${next ? `<a class="btn ghost" href="#/review/${next.n}">${next.n} →</a>` : ''}<a class="btn ghost" href="#/review">목록</a></div></div>`;
  return head + rvSuggestHtml(it) + rvTxHtml(it) + (rec ?rvSavedHtml(it, rec, rvUnsent(s)) : rvFormHtml(it, s.drafts[it.tx] || { labeler: s.name }));
}

// 서버 저장 상태 한 줄 (글자만)
function rvServerText(srv) {
  return location.protocol === 'file:' ? '파일로 연 화면이라 서버 저장을 쓸 수 없습니다. CSV 로 내려받아 주세요.'
    : !srv ? '서버 상태를 확인하는 중이거나 서버가 없습니다. 서버가 없으면 CSV 로 내려받아 주세요.'
    : srv.open ? `서버 저장 켜짐 (토큰 없이) · 오늘(UTC) ${nf(srv.used)}/${nf(srv.limit)}건 · 기준 ${srv.guide_version}`
    : srv.enabled ? `서버 저장 켜짐 · 오늘(UTC) ${nf(srv.used)}/${nf(srv.limit)}건 · 기준 ${srv.guide_version}`
    : '이 서버는 검토 라벨 저장이 꺼져 있습니다(토큰 미설정). CSV 로 내려받아 주세요.';
}
function rvListHtml(s) {
  const done = RV.items.filter(it => s.done[it.tx]).length, unsent = rvUnsent(s);
  return `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>검토 · 정답 라벨 남기기</h1><div class="sub">${esc(RV.sampling.population)}에서 고른 거래 ${nf(RV.n)}건 · 거래마다 프로그램의 제안을 보여 주고, 사람이 원문으로 확인합니다</div></div></div><div><span class="tag pending">${nf(done)}/${nf(RV.n)} 저장</span></div></div>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>사용 순서</h3><p>한 건에 5~10분</p></div><div class="pn-b"><ol style="margin:0;padding-left:18px;font-size:13.5px;line-height:1.8">
    <li>아래에 이름을 적고, 받은 검토 토큰이 있으면 넣습니다 (토큰은 이 창을 닫으면 지워집니다).</li>
    <li>거래를 하나 엽니다. 맨 위의 <b>프로그램의 제안</b>과 <b>근거 그래프</b>를 먼저 보고, 거래 요약 → 스왑 순서 → 토큰 이동 → 이벤트와 Basescan 원문으로 그 제안이 맞는지 확인합니다.</li>
    <li>라벨 작성 기준의 순서대로 라벨 하나를 고르고, 청산·플래시론 표시와 메모를 남깁니다. 라벨은 미리 골라 두지 않았습니다. 제안과 다르게 보이면 다르게 붙입니다.</li>
    <li><b>서버에 저장</b>을 누릅니다. 서버가 안 되면 <b>CSV 용으로 확정</b>을 누르고, 끝난 뒤 <b>CSV 내려받기</b>로 받은 파일을 전달합니다.</li>
    <li>이 라벨은 제안을 보고 사람이 확인한 것으로 남습니다(기준 ${esc(RV.guide_version)}). 저장한 라벨은 고치지 않습니다.</li></ol>
    <div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:12px;font-size:12.5px;color:var(--ink3)"><label>검토자 이름<input id="rv-who" maxlength="${RV_NAME_MAX}" value="${esc(s.name)}" style="display:block;width:200px;margin-top:4px;padding:7px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px"></label>
      <label id="rv-token-label"${rvServer && rvServer.open ? ' hidden' : ''}>검토 토큰 (저장하지 않음)<input id="rv-token" type="password" autocomplete="off" value="${esc(rvToken)}" style="display:block;width:240px;margin-top:4px;padding:7px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px"></label></div>
    <p class="note" id="rv-server">${esc(rvServerText(rvServer))}</p>
    <p style="margin:10px 0 0"><button class="btn ghost" id="rv-csv">CSV 내려받기 (${nf(done)}건)</button></p>
    ${unsent ? `<p class="note" id="rv-unsent"><b>내려받지 않은 기록 ${nf(unsent)}건</b>이 이 브라우저에만 있습니다. 시크릿 창을 닫거나 브라우저 저장소를 지우면 사라지니 CSV 로 내려받아 두세요.</p>` : ''}</div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>거래 ${nf(RV.n)}건</h3><p>순서는 무작위입니다</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>번호</th><th>거래</th><th style="text-align:right">블록</th><th>상태</th></tr></thead><tbody>${RV.items.map(it =>
    `<tr class="row" data-href="#/review/${it.n}"><td><b>${esc(it.n)}</b></td><td class="mono">${short(it.tx)}</td><td class="num" style="text-align:right">${nf(it.block)}</td><td>${esc(rvState(it, s))}</td></tr>`).join('')}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0">고른 방법: ${esc(RV.sampling.population)}에서 ${esc(RV.sampling.rule)} (시드 ${RV.seed}). 브라우저에는 초안과 확정 기록만 남습니다.</p></div></section>`;
}

function rvForm() {
  const pick = $('input[name="rv-label"]:checked');
  return { label: pick ? pick.value : '', liquidation: $('#rv-liq').checked, flash_loan: $('#rv-flash').checked, note: $('#rv-note').value, labeler: $('#rv-name').value };
}
// 확정: 기록을 초안 저장소의 done 으로 옮기고 다시 그린다 (내 라벨이 보인다)
function rvFinish(it, rec) {
  const s = rvLoad();
  s.done[it.tx] = rec; delete s.drafts[it.tx]; s.name = rec.labeler;
  rvKeep(s);
  if (rec.channel === 'browser') toast(`이 브라우저에만 저장했습니다. CSV 로 내려받아 주세요 (내려받지 않은 기록 ${rvUnsent(s)}건)`);
  route.keepScroll = true; route();
}
function rvSend(it, local) {
  const f = rvForm(), err = rvCheck(f), msg = $('#rv-msg');
  if (err) { msg.textContent = err; return; }
  const body = rvBody(it, f);
  if (local) return rvFinish(it, { ...body, reviewed_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z'), record_id: '', channel: 'browser' });
  if (!rvToken && rvServer && !rvServer.open) { msg.textContent = '검토 토큰이 없습니다. 목록 화면에서 토큰을 넣거나, CSV 용으로 확정해 주세요.'; return; }
  msg.textContent = '저장하는 중…';
  fetch('/api/review', { method: 'POST', headers: { 'Content-Type': 'application/json', ...(rvToken ? { 'X-Review-Token': rvToken } : {}) }, body: JSON.stringify(body) })
    .then(r => r.json().then(j => [r.status, j]))
    .then(([code, j]) => {
      if (code === 201 && j.ok) return rvFinish(it, { ...body, reviewed_at: j.reviewed_at, record_id: j.record_id, channel: 'server' });
      msg.textContent = `${(j && j.error) || '저장하지 못했습니다'} (HTTP ${code}). 서버 대신 'CSV 용으로 확정'을 쓸 수 있습니다.`;
    })
    .catch(() => { msg.textContent = '서버에 연결하지 못했습니다. \'CSV 용으로 확정\'을 눌러 주세요.'; });
}

function renderReview(n) {
  const it = n && RV.items.find(x => x.n === n), s = rvLoad();
  document.title = (it ? `${it.n} 검토` : '검토 · 정답 라벨') + ' · Intent';
  $('#main').innerHTML = it ? rvItemHtml(it, s) : rvListHtml(s);
  if (!it) {
    $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
    $('#rv-who').addEventListener('change', e => { const t = rvLoad(); t.name = e.target.value.trim(); rvKeep(t); });
    $('#rv-token').addEventListener('input', e => { rvToken = e.target.value.trim(); });
    $('#rv-csv').addEventListener('click', rvDownload);
    if (location.protocol !== 'file:' && typeof fetch !== 'undefined')
      fetch('/api/review/status').then(r => r.json()).then(j => { if (j && 'enabled' in j) { rvServer = j; const e = $('#rv-server'), l = $('#rv-token-label'); if (e) e.textContent = rvServerText(j); if (l) l.hidden = !!j.open; } }).catch(() => {});
    return;
  }
  if (s.done[it.tx]) { if (s.done[it.tx].channel === 'browser') $('#rv-csv').addEventListener('click', rvDownload); return; }
  // 입력할 때마다 초안을 조용히 저장한다: 창 크기가 바뀌거나 글꼴이 늦게 와서 화면을 다시 그려도 값이 남는다
  const auto = () => { const t = rvLoad(); t.drafts[it.tx] = rvForm(); rvKeep(t, true); };
  $('#rv-form').addEventListener('input', auto);
  $('#rv-form').addEventListener('change', auto);
  $('#rv-send').addEventListener('click', () => rvSend(it, false));
  $('#rv-local').addEventListener('click', () => rvSend(it, true));
  $('#rv-draft').addEventListener('click', () => { const t = rvLoad(); t.drafts[it.tx] = rvForm(); rvKeep(t); toast('초안을 이 브라우저에 저장했습니다'); });
}
