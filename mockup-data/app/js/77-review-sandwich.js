/* ── 검토 · 샌드위치 묶음 (#/review/sandwich, #/review/sandwich/S01, mockup-data/review_sandwich.json) ──
   판정기 sandwich-v4 의 이더리움 후보와, 같은 시간의 뒤 거래만 있는 건(앞 거래 없음, 판정기 제안은 아님)을 섞어
   docs/LABEL_GUIDE_SANDWICH.md(sandwich-guide-v1) 기준으로 라벨한다. 뒤 거래만 있는 건은 legs 에 front 가 없고 closure·between·profit 이 null.
   Base 후보는 지금 자료에 없다(조각 추정에 달려 원문으로 판단할 수 없음). Base 줄·문구는 Base 건이 있을 때만 보인다.
   사람은 모양과 순서만 본다: 같은 풀에서 앞에서 사고, 다른 쪽이 같은 방향으로 거래하고, 같은 공격자가 뒤에서 되팔고, 끼어들 수 있던 순서인가.
   공격자의 손익은 참고로만 보인다. 아비트라지 묶음(76-review.js)의 화면 요소(제안 카드·근거 칩·SVG 상자와 화살표·라벨 pill·이름·저장·AI 질문)를
   그대로 쓰고, 저장은 같은 서버 API(POST /api/review, set: "sandwich")에 한다. 서버 저장 상태는 GET /api/review/saved 의 sandwich(검토 번호 키).
   브라우저 저장소는 따로(radius-review-sandwich-v1): 입력 중인 값과 저장 완료 표시만. 토큰은 76-review.js 의 rvToken(메모리)을 같이 쓴다. */
const RS = D.reviewSandwich || null;
const RS_STORE = 'radius-review-sandwich-v1';
const RS_CHAIN = { eth: ['이더리움', 'Etherscan', 'https://etherscan.io'], base: ['Base', 'Basescan', 'https://basescan.org'] };
const rsScan = (chain, kind, v) => `${RS_CHAIN[chain][2]}/${kind}/${v}`;
// 판정기 상태 → 제안 이름. 손해인 샌드위치·손익 계산 못 한 샌드위치도 모양은 맞다는 뜻. 보류는 제안을 내지 않는다
const RS_STATUS = { sandwich_validated: '샌드위치', sandwich_unprofitable: '샌드위치 + 공격자 손해', sandwich_profit_unknown: '샌드위치 (손익 계산 못 함)', hold: '제안 없음', not_sandwich: '샌드위치 아님' };
const RS_LABEL = { sandwich: ['샌드위치', '네 가지(모양과 순서)를 모두 확인했다'], not_sandwich: ['샌드위치 아님', '네 가지 중 하나가 분명히 아니다'], unclear: ['판단 불가', '원문만으로 판단할 수 없다. 이유를 메모에 쓴다'] };
// 근거 8개: [이름, 무엇을 보는지]. 손익 근거 둘은 라벨 기준이 아니다
const RS_GATE = {
  closed_round_trip: ['앞에서 산 만큼 되팖', '뒤 거래가 앞에서 산 양을 거의 그대로(차이 10% 안) 되팔았는가'],
  victim_same_direction: ['피해자가 같은 방향', '앞과 뒤 사이에 다른 쪽이 앞과 같은 방향으로 거래했는가'],
  attacker_identity: ['앞·뒤가 같은 공격자', '앞과 뒤를 같은 EOA, 또는 공개 라우터가 아닌 같은 컨트랙트가 보냈는가'],
  victim_distinct: ['피해자가 공격자와 별개', '피해자 거래가 공격자와 돈을 주고받거나 공격자 컨트랙트를 부르지 않았는가'],
  swap_decoding: ['스왑 해석 확인', '공격자의 토큰 이동 합계가 스왑으로 계산한 값과 같은가 (손익 계산용)'],
  same_token_gain: ['같은 토큰 순증가', '뒤에서 받은 양이 앞에서 낸 양보다 많은가 (손익, 라벨 기준 아님)'],
  profit_after_gas: ['가스 뺀 이익', '순증가에서 가스비와 밖으로 보낸 ETH 를 빼도 남는가 (손익, 라벨 기준 아님)'],
  ordering_feasible: ['끼어들 수 있는 순서', '이더리움: 앞·피해자·뒤가 붙어 있는가. Base: 앞이 모든 피해자보다 이른 조각이 아닌가'],
};
const RS_MAXV = 3;           // 순서 그림에 그리는 피해자 수 (나머지는 한 줄로 묶고, 표는 '자세히 보기'에 모두 있다)
let rsSaved = null, rsSavedAsked = false;

// 토큰 표: 항목에 tokens 가 있으면 그것(#/sandwich 의 후보), 없으면 검토 자료의 체인별 표
const rsTok = (it, a) => (it.tokens || (RS && RS.tokens[it.chain]) || {})[a] || {};
// 토큰 이름: 기호, 없으면 줄인 주소(가린 주소·'token0' 같은 자리 표시는 그대로)
const rsTokName = (it, a) => rsTok(it, a).symbol || (/^0x[0-9a-f]{40}$/.test(a) ? short(a) : a);
const rsAmt = (it, raw, a) => `${rvUnits(raw, rsTok(it, a).decimals)} ${esc(rsTokName(it, a))}`;
const rsSigned = (raw, dec) => { const v = BigInt(raw); return `${v < 0n ? '−' : v > 0n ? '+' : ''}${rvShort((v < 0n ? -v : v).toString(), dec)}`; };
function rsAddr(it, a) {
  if (!a) return '<span class="muted">없음</span>';
  return a.includes('…') ? `<span class="mono" title="비공개 주소라 가렸습니다">${esc(a)}</span>` : `<a class="mono" href="${rsScan(it.chain, 'address', a)}" target="_blank" rel="noopener" title="${esc(a)}">${short(a)}</a>`;
}
const rsTxLink = (it, h, t) => `<a href="${rsScan(it.chain, 'tx', h)}" target="_blank" rel="noopener">${t}</a>`;
const rsVictims = it => it.legs.filter(l => l.role === 'victim');
const rsFront = it => it.legs.find(l => l.role === 'front');   // 뒤 거래만 있는 건은 없음
const rsChains = () => ['eth', 'base'].filter(ch => (RS.sampling.by_chain || {})[ch]);
const RS_NO_FRONT = '피해자 앞에 같은 공격자의 거래가 없음';
const rsSame = (it, l) => l.token_in === it.legs[0].token_in && l.token_out === it.legs[0].token_out;

/* ── 순서 그림: 블록 안 순서대로 앞 → 피해자 → 뒤. 거래 하나가 한 줄(낸 토큰 상자 → 받은 토큰 상자, 화살표 아래 수량).
   공격자 줄은 주황(76-review.js 순환 다리와 같은 색), 피해자는 회색. 줄 사이에 그 사이 다른 거래 수 ── */
function rsSeqHtml(it) {
  const { NW, NH, GAP, PAD } = RV_G, W = 2 * PAD + 2 * NW + GAP, fb = it.flashblocks, legs = it.legs, vic = rsVictims(it);
  const front = rsFront(it), back = legs[legs.length - 1], shown = vic.slice(0, RS_MAXV), hidden = vic.length - shown.length;
  const txt = (x, y, s, a = '') => `<text x="${x}" y="${y}"${a}>${s}</text>`, g = [];
  let y = 0, k = 0;
  const row = l => {
    const hot = l.role !== 'victim', tone = hot ? 'hot' : 'plain', col = RV_TONE[tone], cy = y + 18 + NH / 2, x2 = PAD + NW + GAP;
    k += l.role === 'victim';
    const name = l.role === 'front' ? '앞 거래 · 공격자' : l.role === 'back' ? '뒤 거래 · 공격자' : `피해자 ${k}${front ? ` · ${rsSame(it, l) ? '같은 방향' : '다른 방향'}` : ''}`;
    const seg = fb ? ` · 조각 ${l.role === 'front' ? fb.front : l.role === 'back' ? fb.back : fb.victims[k - 1]}` : '';
    const di = rsTok(it, l.token_in).decimals, dd = rsTok(it, l.token_out).decimals;
    const full = (raw, d, t) => `${esc(rvUnits(raw, d).replace(/<[^>]+>/g, ''))} ${esc(rsTokName(it, t))}`;
    const box = (x, t) => `<rect x="${x}" y="${cy - NH / 2}" width="${NW}" height="${NH}" rx="7" fill="#fff" stroke="${col}" stroke-width="${hot ? 2 : 1.2}"/>`
      + txt(x + NW / 2, cy + 4, `<title>${esc(t)}</title>${esc(rvClip(rsTokName(it, t), 11))}`, ' font-size="12" font-weight="600" text-anchor="middle" fill="#1C2127"');
    g.push(txt(PAD, y + 11, `${esc(name)}<tspan fill="#738091" font-weight="400"> · 순번 ${l.tx_index}${seg}</tspan>`, ` font-size="11.5" font-weight="600" fill="${hot ? col : '#404854'}"`)
      + `<a href="${rsScan(it.chain, 'tx', l.tx)}" target="_blank" rel="noopener">${txt(W - PAD, y + 11, '원문 ↗', ' font-size="11.5" text-anchor="end" fill="#2D72D2"')}</a>`
      + box(PAD, l.token_in) + box(x2, l.token_out)
      + `<line x1="${PAD + NW + 4}" y1="${cy}" x2="${x2 - 6}" y2="${cy}" stroke="${col}" stroke-width="${hot ? 2.4 : 1.4}" marker-end="url(#rv-arrow-${tone})"/>`
      + txt(PAD + NW + GAP / 2, cy + 16, `<title>넣음 ${full(l.raw_in, di, l.token_in)} · 받음 ${full(l.raw_out, dd, l.token_out)}</title>${esc(rvShort(l.raw_in, di))} → ${esc(rvShort(l.raw_out, dd))}`, ' font-size="10.5" text-anchor="middle" fill="#404854"'));
    y = cy + NH / 2 + 4;
  };
  // 줄 사이: 왼쪽 상자 아래 점선과 한 줄 설명
  const gap = t => { const x = PAD + NW / 2; g.push(`<line x1="${x}" y1="${y + 1}" x2="${x}" y2="${y + 17}" stroke="${RV_TONE.dim}" stroke-dasharray="3 3"/>` + txt(x + 10, y + 13, esc(t), ' font-size="11" fill="#5F6B7C"')); y += 20; };
  const between = (a, b) => b.tx_index - a.tx_index - 1;
  const gapText = n => n ? `사이 다른 거래 ${nf(n)}건` : '바로 다음 거래';
  // 앞 거래가 없는 건: 앞 거래 자리에 점선 상자와 한 줄 설명
  const none = () => {
    g.push(txt(PAD, y + 11, '앞 거래 없음', ' font-size="11.5" font-weight="600" fill="#738091"')
      + `<rect x="${PAD}" y="${y + 18}" width="${W - 2 * PAD}" height="${NH}" rx="7" fill="#F6F7F9" stroke="${RV_TONE.dim}" stroke-dasharray="4 3"/>`
      + txt(W / 2, y + 18 + NH / 2 + 4, esc(RS_NO_FRONT), ' font-size="12" text-anchor="middle" fill="#5F6B7C"'));
    y += 18 + NH + 12;
  };
  if (front) row(front); else none();
  shown.forEach((v, i) => { if (i || front) gap(gapText(between(i ? shown[i - 1] : front, v))); row(v); });
  if (hidden) {
    const last = shown[shown.length - 1], rest = vic.slice(RS_MAXV), same = rest.filter(l => rsSame(it, l)).length;
    gap(`피해자 ${nf(hidden)}건 더 (같은 방향 ${nf(same)}건)${between(last, back) - hidden ? ` · 그 밖 다른 거래 ${nf(between(last, back) - hidden)}건` : ''}`);
  } else gap(gapText(between(shown[shown.length - 1] || front, back)));
  row(back);
  const marks = Object.entries(RV_TONE).map(([kk, c]) => `<marker id="rv-arrow-${kk}" viewBox="0 -5 10 10" refX="9" refY="0" markerWidth="8" markerHeight="8" markerUnits="userSpaceOnUse" orient="auto"><path d="M0,-4.5L9,0L0,4.5" fill="${c}"/></marker>`).join('');
  return `<svg class="rv-graph" id="rs-seq" width="${W}" height="${y + 4}" viewBox="0 0 ${W} ${y + 4}" role="img" aria-label="블록 안 순서" style="display:block;width:100%;max-width:${W}px;height:auto;font-family:inherit"><defs>${marks}</defs>${g.join('')}</svg>`;
}
// 앞에서 산 양과 뒤에서 되판 양의 차이 (%). 0.01% 이하는 정확히 되판 것(이더리움 전문 봇의 모양)으로 참고만 한다
function rsClosureText(it) {
  const d = Math.abs(Number(it.closure) - 1) * 100;
  return d <= 0.01 ? `${d === 0 ? '0%' : '0.01% 이하'} (정확히 되팖)` : `${Number(d.toPrecision(2))}%`;
}
// 그림 위 한 눈 요약: 같은 풀, 사이 거래 수, 되판 양 차이(참고), (Base) 추정 Flashblock 조각
function rsFactsHtml(it) {
  const f = it.legs[0], b = it.between, fb = it.flashblocks, vs = rsVictims(it), front = rsFront(it), back = it.legs[it.legs.length - 1];
  const after = back.tx_index - vs[vs.length - 1].tx_index - 1;
  const lines = [`<b>같은 풀</b> ${esc(rsTokName(it, f.token_in))} / ${esc(rsTokName(it, f.token_out))} · ${esc(RV_KIND[it.kind] || it.kind)}${front ? ` · 공격자는 앞·뒤 ${it.detected_by === 'eoa' ? '같은 보낸 주소' : '같은 호출 컨트랙트'}` : ''}`,
    b ? `앞과 뒤 사이 거래 ${nf(b.transactions)}건 (피해자 ${nf(b.victims)} · 그 밖 ${nf(b.others)})`
      : `앞 거래 없음 (${RS_NO_FRONT}) · 뒤 거래는 피해자 ${after ? `${nf(after)}건 뒤` : '바로 다음 거래'}`];
  if (it.closure != null) lines.push(`<span id="rs-closure">앞에서 산 양과 되판 양 차이: ${rsClosureText(it)} <span class="muted" style="font-size:12px">· 참고 (라벨 기준 아님)</span></span>`);
  if (fb) {
    const sameSeg = fb.victims.filter(v => v === fb.front).length;
    const why = sameSeg ? `피해자 ${nf(vs.length)}건 중 ${nf(sameSeg)}건이 앞과 같은 조각` : `앞이 모든 피해자보다 이른 조각 (피해자를 볼 수 없던 때)`;
    lines.push(`추정 Flashblock 조각: ${why}${fb.block > 10 ? ` · 블록 조각 ${nf(fb.block)}개 (10개 초과, 경계를 믿기 어려움)` : ''}`);
  }
  return `<div id="rs-facts" style="margin:0 0 10px;font-size:13px;line-height:1.6;color:var(--ink2)">${lines.map(l => `<div>${l}</div>`).join('')}</div>`;
}
// 손익 (참고, 라벨 기준 아님): 76-review.js 의 점선 요약 상자와 같은 모양.
// 풀에 ETH 가 없어 시작 토큰을 ETH 로 환산한 건(p.eth)은 가스 뺀 값을 ETH 로 보인다 (환산 근거는 마우스를 올리면)
function rsProfitHtml(it) {
  if (!it.profit) return '';   // 뒤 거래만 있는 건: 손익 없음
  const p = it.profit, t = p.token, dec = t ? rsTok(it, t).decimals : null, sym = t ? esc(rsTokName(it, t)) : '', e = p.eth;
  const v = raw => raw == null ? '<span class="muted">환산 못 함</span>' : `${rsSigned(raw, dec)} ${sym}`;
  const ve = wei => `${rsSigned(wei, 18)} ETH <span class="muted" title="${esc(e.basis)}">(ETH 로 환산)</span>`;
  const rows = t ? [['같은 토큰 순증가', v(p.gain_raw)], ['가스비', `${rvShort(p.gas_wei, 18)} ETH`], ['가스 뺀 값', p.net_raw == null && e ? ve(e.net_wei) : v(p.net_raw)]]
    : [['같은 토큰 순증가', `${esc(p.gain_raw)} <span class="muted">원시 단위 (토큰 확인 못 함)</span>`]];
  if (t && p.payout_wei && BigInt(p.payout_wei) > 0n && p.net_after_payout_raw != null) rows.push(['밖으로 보낸 ETH 까지 뺀 값', v(p.net_after_payout_raw)]);
  else if (t && p.payout_wei && BigInt(p.payout_wei) > 0n && e && e.net_after_payout_wei != null) rows.push(['밖으로 보낸 ETH 까지 뺀 값', ve(e.net_after_payout_wei)]);
  return `<div id="rs-profit" style="margin-top:10px;padding:6px 10px;border:1px dashed ${RV_TONE.dim};border-radius:7px;background:#F6F7F9;font-size:12px;line-height:1.7"><div class="muted">공격자 손익 · 참고 (라벨 기준 아님)</div>${rows.map(([k, s]) => `<div><span style="color:#738091">${k}</span> <b>${s}</b></div>`).join('')}</div>`;
}
// 근거 표 (접힘, 후보는 8개): 이름, 상태, 무엇을 보는지, 판정기 원문. 앞 거래가 없는 건은 되팖 근거 하나만
function rsGatesHtml(it) {
  const gs = it.suggestion.gates, rest = rsFront(it) ? '' : '<div class="muted" style="font-size:12px;margin-top:6px">앞 거래가 없어 나머지 근거는 따지지 않았습니다</div>';
  return `<details id="rs-gates" style="margin-top:10px"><summary class="muted" style="font-size:12.5px;cursor:pointer">근거 ${nf(gs.length)}개 보기</summary><table class="rules" style="margin-top:6px">${gs.map(g => {
    const st = DE_GATE_ST[g.status] || [g.status, ''], [nm, what] = RS_GATE[g.id] || [g.id, ''];
    return `<tr style="cursor:default"><td class="nm" style="width:120px;padding-right:10px">${esc(nm)}</td><td><span class="flag ${st[1]}" style="font-size:12px;padding:1px 8px">${esc(st[0])}</span> <span style="font-size:12.5px">${esc(what)}</span><div class="muted mono" style="font-size:11px;overflow-wrap:anywhere">${esc(g.detail)}</div></td></tr>`;
  }).join('')}</table>${rest}</details>`;
}
// 판정기의 제안 + 순서 그림 (카드 하나, 76-review.js rvSuggestHtml 과 같은 틀). 라벨을 미리 고르지는 않는다
function rsSuggestHtml(it) {
  const sg = it.suggestion, hold = sg.status === 'hold', name = RS_STATUS[sg.status] || sg.status;
  const chip = (cls, t, label) => `<span class="flag ${cls}" style="font-size:12px;padding:3px 9px" title="${esc(t)}">${esc(label)}</span>`;
  const gname = g => (RS_GATE[g.id] || [g.id])[0], met = sg.gates.filter(g => g.status === 'met'), pend = sg.gates.filter(g => g.status === 'pending'), packed = pend.length >= 3;
  const chips = met.length === sg.gates.length ? chip(DE_GATE_ST.met[1], met.map(gname).join(', '), `근거 ${met.length}개 모두 충족`)
    : sg.gates.filter(g => g.status !== 'met' && !(packed && g.status === 'pending')).map(g => { const st = DE_GATE_ST[g.status] || [g.status, '']; return chip(st[1], `${st[0]} · ${(RS_GATE[g.id] || ['', ''])[1]}`, `${gname(g)} · ${RV_CHIP[g.status] || st[0]}`); }).join('')
      + (packed ? chip(DE_GATE_ST.pending[1], pend.map(gname).join(', '), `확인 못 한 근거 ${pend.length}개`) : '')
      + (met.length ? chip(DE_GATE_ST.met[1], met.map(gname).join(', '), `충족 ${met.length}개`) : '');
  const notMet = sg.gates.filter(g => g.status === 'not_met').map(gname);
  const sum = sg.status === 'not_sandwich' ? (rsFront(it) ? `<b>이유</b>: ${esc(notMet.join(', '))} 미충족` : `<b>이유</b>: ${esc(RS_NO_FRONT)}`) : sg.status === 'sandwich_unprofitable' ? '모양은 맞고, 공격자가 손해를 봤습니다'
    : sg.status === 'sandwich_profit_unknown' ? '모양은 맞고, 공격자 손익은 계산하지 못했습니다' : '';
  return `<section class="pn" style="margin-top:16px" id="rv-suggest" aria-label="판정기의 제안"><div class="pn-b" style="padding-top:14px">
    <div style="display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 12px"><b style="font-size:17px">${hold ? '제안 없음' : `제안: ${esc(name)}`}</b>${hold ? '<span class="muted" style="font-size:12.5px">판정기가 판단하지 못한 후보입니다</span>' : sum ? `<span style="font-size:13.5px;color:var(--ink2)">${sum}</span>` : ''}</div>
    ${hold ? '<div style="height:10px"></div>' : `<div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin:8px 0 10px" aria-label="근거 ${nf(sg.gates.length)}개"><span class="muted" style="font-size:12px">근거</span>${chips}</div>`}
    ${rsFactsHtml(it)}<div id="rv-graph">${rsSeqHtml(it)}</div>${rsProfitHtml(it)}${rsGatesHtml(it)}</div></section>`;
}

/* ── 라벨 입력·저장 (76-review.js 와 같은 폼 모양, 같은 서버 API) ── */
function rsLoad() {
  try { const s = JSON.parse(localStorage.getItem(RS_STORE) || '{}'); return { name: s.name || rvLoad().name || '', drafts: s.drafts || {}, done: s.done || {} }; }
  catch (e) { return { name: rvLoad().name || '', drafts: {}, done: {} }; }
}
function rsKeep(s, quiet) { try { localStorage.setItem(RS_STORE, JSON.stringify(s)); } catch (e) { if (!quiet) toast('브라우저에 초안을 저장하지 못했습니다'); } }
// 입력 검사: 라벨 값만 샌드위치 것이고, 메모·이름 규칙은 아비트라지(rvCheck, 서버 review_labels.validate)와 같다
function rsCheck(f) {
  if (!RS_LABEL[f.label]) return '라벨을 하나 고르세요.';
  return rvCheck({ ...f, label: f.label === 'unclear' ? 'unclear' : 'arbitrage' });
}
function rsBody(it, f) {
  return { set: 'sandwich', id: it.id, tx_hash: it.legs[0].tx, label: f.label, liquidation: 0, flash_loan: 0,
    note: String(f.note || '').trim(), labeler: String(f.labeler).trim(), guide_version: RS.guide_version };
}
function rsFormHtml(it, f) {
  const inp = 'padding:6px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px';
  const pill = k => { const [nm, d] = RS_LABEL[k]; return `<label class="rv-pill big" title="${esc(d)} (${k})"><input type="radio" name="rv-label" value="${k}"${f.label === k ? ' checked' : ''} style="margin:0"><b>${nm}</b></label>`; };
  const noteOpen = f.label === 'unclear' || !!String(f.note || '').trim();
  return `<section class="pn" style="margin-top:12px" id="rv-form"><div class="pn-b" style="padding:10px 18px 12px">
    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px">
      <div class="rv-pills" role="radiogroup" aria-label="라벨">${Object.keys(RS_LABEL).map(pill).join('')}</div>
      <button type="button" id="rv-note-add" class="muted" style="background:none;border:0;padding:0;font:inherit;font-size:12.5px;text-decoration:underline;cursor:pointer"${noteOpen ? ' hidden' : ''}>메모 추가</button>
      <div class="rv-save"><label class="rv-who"><span class="rv-whol">검토자 이름</span> <input id="rv-name" placeholder="이름" maxlength="${RV_NAME_MAX}" value="${esc(f.labeler || '')}" style="width:150px;${inp}"></label>
        <button class="btn" id="rv-send">저장</button></div></div>
    <div id="rv-note-wrap"${noteOpen ? '' : ' hidden'}><input id="rv-note" maxlength="${RV_NOTE_MAX}" value="${esc(f.note || '')}" placeholder="메모 (판단 불가는 이유 필수, ${RV_NOTE_MAX}자 이하)" aria-label="메모" style="box-sizing:border-box;width:100%;margin-top:8px;${inp}"></div>
    <div style="display:flex;flex-wrap:wrap;align-items:baseline;gap:2px 12px;margin-top:6px;font-size:12px"><span class="muted">저장하면 고칠 수 없습니다</span><span id="rv-msg" class="note" role="status" style="margin:0"></span></div>
    <div style="margin-top:6px;font-size:12.5px"><details><summary class="muted" style="cursor:pointer">샌드위치의 네 가지와 판단 순서</summary>
      <div class="muted" style="font-size:12px;margin-top:6px">기준 <span class="mono">docs/LABEL_GUIDE_SANDWICH.md</span> · ${esc(RS.guide_version)}</div>
      <ol style="margin:6px 0 0;padding-left:18px;font-size:13px;line-height:1.7"><li>앞에서 산다: 공격자가 피해자보다 먼저, 같은 풀에서 X 를 내고 Y 를 받았다.</li><li>피해자가 같은 방향: 공격자가 아닌 쪽이 같은 풀에서 같은 방향으로 거래했다.</li>
      <li>뒤에서 되판다: 같은 공격자가 피해자 뒤에 앞에서 산 Y 를 거의 그대로 X 로 되팔았다.</li><li>끼어든 순서: 공격자가 피해자 거래를 보고 그 앞에 끼어들 수 있었던 순서다.</li></ol>
      <p class="note">공격자가 돈을 벌었는지는 기준이 아닙니다. 모양과 순서가 맞으면 손해여도 샌드위치입니다. 이더리움은 대기 거래가 공개돼 끼어들 수 있습니다.${rsChains().includes('base') ? ' Base 는 대기 거래가 보이지 않아 끼어들기 어렵고, 앞 거래가 모든 피해자보다 이른 조각(Flashblock)에 있으면 피해자를 볼 수 없던 때입니다.' : ''} 확신이 없으면 판단 불가로 두고 이유를 씁니다.</p></details></div></div></section>`;
}
function rsSavedHtml(it, rec, me) {
  const who = me !== undefined && rec.labeler && rec.labeler !== me ? `저장한 라벨 (${esc(rec.labeler)})` : '내 라벨';
  return `<section class="pn" style="margin-top:16px" id="rv-saved"><div class="pn-h"><h3>저장한 라벨</h3><p>고칠 수 없습니다</p></div><div class="pn-b">
    <table class="rules"><tr style="cursor:default"><td style="width:120px" class="nm">${who}</td><td><b>${esc((RS_LABEL[rec.label] || [rec.label])[0])}</b> <span class="muted mono">${esc(rec.label)}</span></td></tr></table>
    <p class="note">서버에 저장됨 (${esc(rec.reviewed_at)}).</p></div></section>`;
}
// 자세히 보기 (접힘): 후보 요약과 거래 표(주소·순번·원문 링크)
function rsTxHtml(it) {
  const kv = rows => `<table class="rules">${rows.map(([k, v]) => `<tr style="cursor:default"><td style="width:130px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>`;
  const sec = (title, body) => `<div style="margin-top:12px"><div style="font-size:13px;font-weight:600;color:var(--ink2);margin-bottom:6px">${title}</div>${body}</div>`;
  let k = 0;
  const role = l => l.role === 'victim' ? `피해자 ${++k}` : `${l.role === 'front' ? '앞' : '뒤'} 거래`;
  const rows = it.legs.map(l => `<tr><td>${role(l)}</td><td class="num">${nf(l.tx_index)}</td><td>${rsTxLink(it, l.tx, `<span class="mono">${short(l.tx)}</span>`)}</td><td>${rsAddr(it, l.eoa)}</td><td>${rsAddr(it, l.contract)}</td><td>${rsAmt(it, l.raw_in, l.token_in)}</td><td>${rsAmt(it, l.raw_out, l.token_out)}</td></tr>`).join('');
  return `<details class="rules-d" id="rv-tx" aria-label="후보 원문" style="margin:12px 4px 0"><summary>자세히 보기 (거래 ${nf(it.legs.length)}건 · 주소)</summary>
    ${sec('후보 요약', kv([['체인 · 블록', `${RS_CHAIN[it.chain][0]} · <a href="${rsScan(it.chain, 'block', it.block)}" target="_blank" rel="noopener">#${nf(it.block)}</a>`],
      ['풀', `${rsAddr(it, it.market)} <span class="muted" style="font-size:12px">${esc(RV_KIND[it.kind] || it.kind)}</span>${it.pool ? `<div class="mono muted" style="font-size:11px;word-break:break-all">풀 id ${esc(it.pool)}</div>` : ''}`],
      ...(it.closure != null ? [['되판 비율', `<span class="mono">${esc(it.closure.slice(0, 12))}</span> <span class="muted" style="font-size:12px">뒤에서 판 양 / 앞에서 산 양</span>`]] : [['앞 거래', `<span class="muted">${esc(RS_NO_FRONT)}</span>`]]),
      ['검토 번호', `${esc(it.id)} <span class="muted mono" style="font-size:11px">${esc(it.case)}</span>`]]))}
    ${sec(`거래 ${nf(it.legs.length)}건 (블록 안 순서)`, `<div class="xscroll"><table class="tbl" style="font-size:12.5px"><thead><tr><th>역할</th><th>순번</th><th>거래</th><th>보낸 EOA</th><th>호출 컨트랙트</th><th>낸 것</th><th>받은 것</th></tr></thead><tbody>${rows}</tbody></table></div>`)}</details>`;
}

const rsSrvRec = it => { const r = rsSaved && rsSaved[it.id]; return r && r.tx_hash === it.legs[0].tx ? r : null; };
const rsIsSaved = (it, s) => !!(rsSrvRec(it) || s.done[it.id]);
function rsState(it, s) { const r = rsSrvRec(it); return r ? `저장됨 · ${r.labeler}` : s.done[it.id] ? '서버에 저장' : s.drafts[it.id] ? '입력 중' : '미작성'; }
const rsHere = () => /^#\/review\/sandwich(\/|$)/.test(location.hash || '');
// 화면을 연 뒤 한 번만 받는다 (76-review.js rvSavedProbe 와 같은 규칙). 늦게 왔고 아직 이 묶음을 보고 있으면 지금 화면을 갱신한다
function rsSavedProbe() {
  if (rsSavedAsked || location.protocol === 'file:' || typeof fetch === 'undefined') return;
  rsSavedAsked = true;
  fetch('/api/review/saved').then(r => r.status === 200 ? r.json() : null).then(j => {
    if (!j || !j.sandwich || typeof j.sandwich !== 'object') return;
    rsSaved = { ...j.sandwich, ...(rsSaved || {}) };
    if (!rsHere()) return;
    const n = renderReviewSandwich.cur, it = n && RS.items.find(x => x.n === n), s = rsLoad();
    if (!it) { const w = $('#rv-who'); if (w && typeof w.value === 'string' && w.value.trim() !== s.name) { s.name = w.value.trim(); rsKeep(s); } return renderReviewSandwich(null); }
    if (rsSrvRec(it) && !s.done[it.id]) return renderReviewSandwich(n);
    const t = $('#rv-state'); if (t) t.textContent = rsState(it, s);
  }).catch(() => {});
}
function rsChatProbe(it, n) {
  if (rvChatAsked || rvChat || location.protocol === 'file:' || typeof fetch === 'undefined') return;
  rvChatAsked = true;
  fetch('/api/review/chat/status').then(r => r.json()).then(j => {
    if (!j || !('enabled' in j) || rvChat) return;
    rvChat = j;
    const tx = $('#rv-tx');
    if (j.enabled && renderReviewSandwich.cur === n && rsHere() && tx && tx.insertAdjacentHTML) { tx.insertAdjacentHTML('beforebegin', rvChatHtml(it)); rvChatBind(it); }
  }).catch(() => {});
}

function rsItemHtml(it, s) {
  const i = RS.items.indexOf(it), prev = RS.items[i - 1], next = RS.items[i + 1], rec = s.done[it.id], srv = rsSrvRec(it);
  const head = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px">${icTx}</span><div><h1>${esc(it.n)}</h1><div class="sub"><a href="${rsScan(it.chain, 'block', it.block)}" target="_blank" rel="noopener">${RS_CHAIN[it.chain][0]} · 블록 ${nf(it.block)} ↗</a></div></div></div>
    <div style="display:flex;gap:8px;align-items:center"><span class="tag pending" id="rv-state">${esc(rsState(it, s))}</span>${prev ? `<a class="btn ghost" href="#/review/sandwich/${prev.n}">← ${prev.n}</a>` : ''}${next ? `<a class="btn ghost" href="#/review/sandwich/${next.n}">${next.n} →</a>` : ''}<a class="btn ghost" href="#/review/sandwich">목록</a></div></div>`;
  return head + rsSuggestHtml(it) + (rec ? rsSavedHtml(it, rec) : srv ? rsSavedHtml(it, srv, s.name) : rsFormHtml(it, s.drafts[it.id] || { labeler: s.name })) + rvChatHtml(it) + rsTxHtml(it);
}
function rsListHtml(s) {
  const done = RS.items.filter(it => rsIsSaved(it, s)).length, by = RS.sampling.by_chain, chains = rsChains();
  const where = chains.length === 1 ? `${RS_CHAIN[chains[0]][0]}만` : chains.map(ch => `${RS_CHAIN[ch][0]} ${nf(by[ch])}`).join(' · ');
  const inp = 'display:block;margin-top:4px;padding:7px 8px;border:1px solid var(--line);border-radius:8px;font:inherit;font-size:13px';
  return `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>검토 · 라벨 남기기</h1><div class="sub">샌드위치 검토 ${nf(RS.n)}건 (${where}) · 건마다 판정기의 제안을 보여 주고, 사람이 원문으로 모양과 순서를 확인합니다</div></div></div><div><span class="tag pending">${nf(done)}/${nf(RS.n)} 저장</span></div></div>${rvTabsHtml('review/sandwich')}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>사용 순서</h3><p>모양과 순서만 봅니다</p></div><div class="pn-b"><ol style="margin:0;padding-left:18px;font-size:13.5px;line-height:1.7">
    <li id="rv-step1">${rvStep1(rvServer)}</li>
    <li>건을 열어 맨 위의 <b>판정기의 제안</b>과 순서 그림(앞 거래 → 피해자 → 뒤 거래)을 보고, 필요하면 원문(${chains.map(ch => `${RS_CHAIN[ch][0]} ${RS_CHAIN[ch][1]}`).join(', ')})으로 확인합니다. 판정기가 샌드위치가 아니라고 본 건도 섞여 있습니다.</li>
    <li>라벨 하나를 골라 <b>저장</b>합니다. 모양과 순서만 봅니다. 공격자가 손해를 봤어도 모양이 맞으면 샌드위치입니다. 저장한 라벨은 고치지 않습니다(기준 ${esc(RS.guide_version)}).</li></ol>
    <div style="display:flex;flex-wrap:wrap;gap:12px;margin-top:12px;font-size:12.5px;color:var(--ink3)"><label>검토자 이름<input id="rv-who" maxlength="${RV_NAME_MAX}" value="${esc(s.name)}" style="width:200px;${inp}"></label>
      <label id="rv-token-label"${rvServer && rvServer.open ? ' hidden' : ''}>검토 토큰 (저장하지 않음)<input id="rv-token" type="password" autocomplete="off" value="${esc(rvToken)}" style="width:240px;${inp}"></label></div>
    <p class="note" id="rv-server">${esc(rvServerText(rvServer))}</p></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>${nf(RS.n)}건</h3><p>${chains.length > 1 ? '체인·블록 순' : '블록 순'}</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>번호</th><th style="text-align:right">블록</th><th style="text-align:right">피해자</th><th>상태</th></tr></thead><tbody>${chains.map(ch => {
      const l = RS.items.filter(it => it.chain === ch);
      return `<tr><td colspan="4" style="background:var(--bg2,#F6F7F9);font-size:12.5px"><b>${RS_CHAIN[ch][0]}</b> ${nf(l.length)}건</td></tr>`
        + l.map(it => `<tr class="row" data-href="#/review/sandwich/${it.n}"><td><b>${esc(it.n)}</b></td><td class="num" style="text-align:right">${nf(it.block)}</td><td class="num" style="text-align:right">${nf(rsVictims(it).length)}</td><td>${esc(rsState(it, s))}</td></tr>`).join('');
    }).join('')}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0">고른 방법: ${esc(RS.sampling.rule)}. 브라우저에는 입력 중인 값과 저장 완료 표시만 남습니다.</p></div></section>`;
}

function rsForm(it) {
  const pick = $('input[name="rv-label"]:checked');
  return { label: pick ? pick.value : '', note: $('#rv-note').value, labeler: $('#rv-name').value };
}
function rsNextHash(it) {
  const s = rsLoad(), i = RS.items.indexOf(it), nx = RS.items.slice(i + 1).find(x => !rsIsSaved(x, s)) || RS.items[i + 1];
  return nx ? `/review/sandwich/${nx.n}` : '/review/sandwich';
}
function rsFinish(it, rec) {
  const s = rsLoad();
  s.done[it.id] = rec; delete s.drafts[it.id]; s.name = rec.labeler;
  rsKeep(s);
  rsSaved = rsSaved || {};
  rsSaved[it.id] = { tx_hash: rec.tx_hash, label: rec.label, labeler: rec.labeler, reviewed_at: rec.reviewed_at };
  location.hash = rsNextHash(it);
}
function rsSend(it) {
  const msg = $('#rv-msg');
  if (!rvCanServer()) { msg.textContent = '지금은 저장할 수 없습니다'; return; }
  const f = rsForm(it), err = rsCheck(f);
  if (err) { msg.textContent = err; return; }
  const body = rsBody(it, f);
  msg.textContent = '저장하는 중…';
  fetch('/api/review', { method: 'POST', headers: { 'Content-Type': 'application/json', ...(rvToken ? { 'X-Review-Token': rvToken } : {}) }, body: JSON.stringify(body) })
    .then(r => r.json().then(j => [r.status, j]))
    .then(([code, j]) => {
      if (code === 201 && j.ok) return rsFinish(it, { ...body, reviewed_at: j.reviewed_at, record_id: j.record_id, channel: 'server' });
      msg.textContent = `${(j && j.error) || '저장하지 못했습니다'} (HTTP ${code})`;
    })
    .catch(() => { msg.textContent = '서버에 연결하지 못했습니다'; });
}

function renderReviewSandwich(n) {
  const it = n && RS.items.find(x => x.n === n), s = rsLoad();
  renderReviewSandwich.cur = n;
  renderReview.cur = undefined; renderReview.away = true;   // 아비트라지 쪽의 늦은 응답이 이 화면을 덮지 않게 (76-review.js)
  document.title = (it ? `${it.n} 샌드위치 검토` : '샌드위치 검토 · 라벨 남기기') + ' · Intent';
  $('#main').innerHTML = it ? rsItemHtml(it, s) : rsListHtml(s);
  rsSavedProbe();
  if (!it) {
    $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
    $$('#main [data-tab]').forEach(b => b.addEventListener('click', () => { location.hash = b.dataset.tab.slice(1); }));
    $('#rv-who').addEventListener('change', e => { const t = rsLoad(); t.name = e.target.value.trim(); rsKeep(t); });
    $('#rv-token').addEventListener('input', e => { rvToken = e.target.value.trim(); });
    if (location.protocol !== 'file:' && typeof fetch !== 'undefined')
      fetch('/api/review/status').then(r => r.json()).then(j => { if (j && 'enabled' in j) { rvServer = j; const e = $('#rv-server'), l = $('#rv-token-label'), t = $('#rv-step1'); if (e) e.textContent = rvServerText(j); if (l) l.hidden = !!j.open; if (t) t.textContent = rvStep1(j); } }).catch(() => {});
    return;
  }
  rvChatBind(it);
  if (s.done[it.id] || rsSrvRec(it)) return rsChatProbe(it, n);
  const auto = () => { const t = rsLoad(); t.drafts[it.id] = rsForm(it); rsKeep(t, true); };
  let noteOpen = false;
  const sync = () => { const f = rsForm(it), show = noteOpen || f.label === 'unclear' || !!f.note.trim(); $('#rv-note-wrap').hidden = !show; $('#rv-note-add').hidden = show; };
  $('#rv-form').addEventListener('input', auto);
  $('#rv-form').addEventListener('change', () => { auto(); sync(); });
  $('#rv-note-add').addEventListener('click', () => { noteOpen = true; sync(); const e = $('#rv-note'); if (e.focus) e.focus(); });
  $('#rv-send').addEventListener('click', () => rsSend(it));
  if (!rvServer && location.protocol !== 'file:' && typeof fetch !== 'undefined')
    fetch('/api/review/status').then(r => r.json()).then(j => { if (j && 'enabled' in j && !rvServer) rvServer = j; }).catch(() => {});
  rsChatProbe(it, n);
}
