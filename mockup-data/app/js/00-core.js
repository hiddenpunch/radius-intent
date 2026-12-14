
/* ── helpers ── */
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
const short = a => a ? a.slice(0, 6) + '…' + a.slice(-4) : '';
const nf = (v, d = 0) => Number(v).toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d });
const amt = v => v >= 1000 ? nf(v, 0) : v >= 1 ? nf(v, 2) : v >= 0.001 ? Number(v).toLocaleString('ko-KR', { maximumFractionDigits: 4 }) : v > 0 ? Number(v.toPrecision(2)).toFixed(Math.max(0, -Math.floor(Math.log10(v)) + 1)).replace(/0+$/, '') : '0';
const dur = s => s < 90 ? `${Math.round(s)}초` : s < 5400 ? `${+(s / 60).toFixed(1)}분` : s < 172800 ? `${+(s / 3600).toFixed(1)}시간` : `${+(s / 86400).toFixed(1)}일`;
const mmss = s => { s = Math.round(s); const m = Math.floor(s / 60), r = s % 60; return m ? `${m}분 ${r}초` : `${r}초`; };
const pct = v => Math.round(v * 100) + '%';
const kst = t => new Date(new Date(t + 'Z').getTime() + 9 * 3600e3).toISOString();
const tms = r => new Date(r.t + 'Z').getTime();
const scanTx = h => `https://basescan.org/tx/${h}`, scanAddr = a => `https://basescan.org/address/${a}`;
const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
const SVGNS = 'http://www.w3.org/2000/svg';
const el = (tag, attrs = {}, parent) => { const n = document.createElementNS(SVGNS, tag); for (const k in attrs) n.setAttribute(k, attrs[k]); if (parent) parent.appendChild(n); return n; };
const WD = ['일', '월', '화', '수', '목', '금', '토'];
const icTx = '<svg viewBox="0 0 24 24" width="60%" height="60%" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 8h13l-3.5-3.5M20 16H7l3.5 3.5"/></svg>';
const icGrid = '<svg viewBox="0 0 24 24" width="60%" height="60%" fill="none" stroke="currentColor" stroke-width="2"><rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 10h16M4 15h16M10 4v16"/></svg>';
const icSearch = '<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>';

function identicon(addr, size = 32) {
  const h = addr.toLowerCase().slice(2), hue = parseInt(h.slice(0, 4), 16) % 360;
  let cells = '';
  for (let y = 0; y < 5; y++) for (let x = 0; x < 3; x++) {
    if (parseInt(h[4 + y * 3 + x], 16) % 2) { cells += `<rect x="${x}" y="${y}" width="1" height="1"/>`; if (x < 2) cells += `<rect x="${4 - x}" y="${y}" width="1" height="1"/>`; }
  }
  return `<svg class="idi" viewBox="-1 -1 7 7" width="${size}" height="${size}" style="background:hsl(${hue} 55% 94%)" aria-hidden="true"><g fill="hsl(${hue} 50% 42%)">${cells}</g></svg>`;
}

const NAMES = { 'AugustusV6':'Paraswap', 'MetaAggregationRouterV2':'KyberSwap', 'AggregationRouterV6':'1inch', 'SpokePoolPeriphery':'Across 브리지', 'UniversalRouter':'Uniswap', 'RelayDepository':'Relay 브리지', 'RelayApprovalProxyV3':'Relay 브리지', 'USD Coin':'USDC 컨트랙트', 'Router':'Aerodrome 라우터', 'OdosRouterV2':'Odos', 'LZMultiCall':'LayerZero', 'TokenMessenger':'Circle CCTP', 'MessageTransmitter':'Circle CCTP', 'GasZipV2':'GasZip 브리지', 'UniswapV2Router02':'Uniswap V2 라우터' };
const ADDR_NAMES = {
  '0x3304e22ddaa22bcdc5fca2269b418046ae7b566a':'바이낸스 핫월렛(라벨)', '0x6c49e1ecfbe1ab0184ddf5f2200b58827293940f':'Wormhole 브리지',
  '0xbcf1d8f8e1b11a85c99d780fc2ed2a42eda7a047':'예시 지갑', '0x27f82210689e5edbdb66344daba90dbe82366598':'거래소 중계 지갑',
  '0x27f85a583c8088e96df72111fd23dcc154e00598':'위장 주소',
  '0xf70da97812cb96acdf810712aa562db8dfa3dbef':'Relay 솔버(라벨)', '0xd1a551420ec2205caf27df1af358b30f6beb3240':'보조 지갑',
  '0x628ca62ada2762d37716309e8f40f301e5b5d9f1':'봇 2호', '0x03cb514f1a17a8de8a39be36c9317618c6448b56':'Gate.io 입금 주소', '0x764a726d9ced0433a8d7643335919deb03a9a935':'POKT 토큰' };
const peerName = (a, nm) => ADDR_NAMES[(a || '').toLowerCase()] || NAMES[nm] || (nm && !/Proxy$/.test(nm) ? nm : '') || short(a);
const METHOD_KO = { transfer: '전송', approve: '승인', bridge: '브리지', deposit: '입금', withdraw: '출금', mint: '발행', claim: '수령', multicall: '묶음 호출', execute: '실행', call: '호출' };

/* ── data ── */
D.profiles.forEach(p => {
  p.rows = p.events.map(([t, out, m, wei, peer, pn, tok, ok, h, pc]) => { const k = kst(t); return { t, k, day: k.slice(0, 10), time: k.slice(11, 19), out: !!out, m, wei: BigInt(wei), peer, pn, tok, ok: !!ok, h, pc: !!pc }; }).sort((a, b) => a.t < b.t ? -1 : 1);
  p.R = detectRules(p.rows);
  if (p.override) p.R.verdict = p.override;
  p.hrs = new Array(24).fill(0); p.rows.forEach(r => { if (r.out) p.hrs[+r.k.slice(11, 13)]++; });
  p.bridgeOut = p.rows.filter(r => r.out && isBridge(r.m, r.pn)).length;
  p.days = new Set(p.rows.map(r => r.day)).size;
  p.ruleOf = new Map();
  for (const k of ['cycle', 'roundtrip', 'fixed', 'relay', 'lookalike']) for (const r of p.R[k].members) { if (!p.ruleOf.has(r.h)) p.ruleOf.set(r.h, new Set()); p.ruleOf.get(r.h).add(k); }
  p.byH = new Map(p.rows.map(r => [r.h, r]));
});
const P = Object.fromEntries(D.profiles.map(p => [p.id, p]));
P.bot.origin = 'Radius 측이 준 예시 주소';
const T = D.tx;
const Lg = i => T.legs.find(l => l.log_index === i);
const poktOut = Lg(284).amt;
[[271, '풀 A · WETH/POKT'], [275, '풀 B · WETH/USDC'], [278, '풀 C · USDC/POKT'], [281, '풀 D · Uniswap V3']].forEach(([i, nm]) => { ADDR_NAMES[Lg(i).from.toLowerCase()] = nm; });
const byAddr = a => D.profiles.find(p => p.addr.toLowerCase() === (a || '').toLowerCase());
const exCycle = P.bot.R.cycle.cycles.findIndex(c => c.members.some(m => m.h === T.hash));

const RULES = {
  cycle:     { nm: '입금→매수→반출 사이클', sh: '사이클', th: '30분 안에 입금→매수→브리지, 3회 이상', val: R => `${R.cycle.n}회` },
  roundtrip: { nm: '왕복 스왑', sh: '왕복', th: '스왑 30회+ · 매수/매도 균형 35%+ · 전환 50%+', val: R => R.roundtrip.buys + R.roundtrip.sells ? `매수 ${R.roundtrip.buys} · 매도 ${R.roundtrip.sells} · 전환 ${pct(R.roundtrip.switchRate)}` : '스왑 없음' },
  fixed:     { nm: '같은 금액 반복', sh: '같은 금액', th: '같은 금액 5회+ · 금액 있는 발신의 40%+', val: R => R.fixed.wei ? `${amt(Number(R.fixed.wei) / 1e18)} ETH × ${R.fixed.n} (${pct(R.fixed.share)})` : '–' },
  relay:     { nm: '받아서 넘기기', sh: '넘기기', th: '받고 72시간 안에 다른 곳으로, 3회+ · 보내는 곳 3곳 이하', val: R => `${R.relay.n}회 · 보내는 곳 ${R.relay.peers}곳` },
  lookalike: { nm: '위장 주소 접촉', sh: '위장 접촉', th: '진짜 상대와 앞 4·끝 3자리가 같은 주소가 보낸 거래', val: R => R.lookalike.n ? `${R.lookalike.n}건 · 주소 ${R.lookalike.from.length}개` : '없음' },
  allday:    { nm: '24시간 가동', sh: '24시간', th: '시간대 균등도 0.9+ · 7일+ · 발신 50+', val: R => `균등도 ${R.allday.even.toFixed(2)} · ${nf(R.allday.spanD, 0)}일` },
};
const RK = Object.keys(RULES);
const verdictTag = (p, sm) => `<span class="tag${sm ? ' sm' : ''}${p.override ? ' pending' : p.id === 'poison' ? ' risk' : p.id === 'human' ? ' human' : ''}">${p.id === 'poison' ? '⚠ ' : ''}${esc(p.R.verdict)}</span>`;

function action(r) {
  const got = r.tok.find(x => x[0] === '+'), sent = r.tok.find(x => x[0] === '-'), e = Number(r.wei) / 1e18;
  if (r.out) {
    if (isBridge(r.m, r.pn)) return `브리지 반출 ${sent ? amt(sent[2]) + ' ' + sent[1] : e ? amt(e) + ' ETH' : ''}`.trim();
    if (got && (e > 0 || sent)) return `${e > 0 ? amt(e) + ' ETH' : amt(sent[2]) + ' ' + sent[1]} → ${amt(got[2])} ${got[1]}`;
    if (sent && /swap|TokensForETH/i.test(r.m)) return `${amt(sent[2])} ${sent[1]} 매도`;
    if (/TokensForETH/i.test(r.m)) return '토큰 → ETH 매도';
    if (e > 0) return `${amt(e)} ETH 보냄`;
    if (sent) return `${amt(sent[2])} ${sent[1]} 보냄`;
    return METHOD_KO[r.m] || (/^0x/.test(r.m) ? '컨트랙트 호출' : r.m);
  }
  if (e > 0) return `${amt(e)} ETH 받음`;
  if (got) return `${amt(got[2])} ${got[1]} 받음`;
  return '금액 없는 수신';
}

/* ── tooltip ── */
const tip = document.createElement('div'); tip.className = 'tip'; tip.hidden = true; document.body.appendChild(tip);
document.addEventListener('pointermove', e => { const t = e.target.closest && e.target.closest('[data-tip]'); if (!t) { tip.hidden = true; return; } tip.textContent = t.dataset.tip; tip.hidden = false; const r = tip.getBoundingClientRect(); let L = e.clientX + 14, Tp = e.clientY + 16; if (L + r.width > innerWidth - 8) L = e.clientX - r.width - 14; if (Tp + r.height > innerHeight - 8) Tp = e.clientY - r.height - 14; tip.style.left = Math.max(8, L) + 'px'; tip.style.top = Math.max(8, Tp) + 'px'; });
addEventListener('scroll', () => { tip.hidden = true; }, { passive: true });
function toast(msg) { const t = document.createElement('div'); t.className = 'toast'; t.textContent = msg; document.body.appendChild(t); setTimeout(() => t.remove(), 1800); }

/* ── search ── */
const SAMPLES = [
  { kind: 'tx', href: `#/tx/${T.hash}`, t: '예시 거래', s: short(T.hash), d: `${amt(T.value_eth)} ETH → ${nf(poktOut)} POKT 스왑` },
  ...D.profiles.map(p => ({ kind: 'addr', id: p.id, href: `#/a/${p.id}`, t: p.name, s: short(p.addr), d: p.R.verdict })),
];
function mountSearch(host, big) {
  host.innerHTML = `${icSearch}<input type="search" placeholder="주소 또는 거래 해시 (0x…)" aria-label="주소 또는 거래 해시 검색" autocomplete="off" spellcheck="false"><div class="sug" hidden></div>`;
  const inp = $('input', host), sug = $('.sug', host);
  let idx = -1;
  const items = () => $$('button', sug);
  const open = (msg) => {
    const q = inp.value.trim().toLowerCase();
    const list = SAMPLES.filter(s => !q || s.s.toLowerCase().includes(q.slice(0, 6)) || (s.kind === 'addr' ? P[s.id].addr.toLowerCase() : T.hash).startsWith(q) || s.t.includes(inp.value.trim()));
    sug.innerHTML = (msg ? `<div class="msg">${msg}</div>` : '') + `<div class="h">분석해 둔 예시</div>` + (list.length ? list : SAMPLES).map(s => `<button type="button" data-href="${s.href}">${s.kind === 'tx' ? `<span class="dotic">${icTx}</span>` : identicon(P[s.id].addr, 32)}<span class="t"><b>${esc(s.t)}</b><span>${esc(s.d)} · <span class="mono">${esc(s.s)}</span></span></span></button>`).join('');
    sug.hidden = false; idx = -1;
    items().forEach(b => b.addEventListener('mousedown', e => { e.preventDefault(); go(b.dataset.href); }));
    $$('.msg a', sug).forEach(a => a.addEventListener('mousedown', e => e.preventDefault()));  // 링크를 누르는 동안 목록이 닫히지 않게
  };
  const go = href => { sug.hidden = true; inp.value = ''; inp.blur(); location.hash = href.slice(1); };
  inp.addEventListener('focus', () => open());
  inp.addEventListener('input', () => open());
  inp.addEventListener('blur', () => setTimeout(() => { sug.hidden = true; }, 120));
  inp.addEventListener('keydown', e => {
    const bs = items();
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); idx = (idx + (e.key === 'ArrowDown' ? 1 : -1) + bs.length) % bs.length; bs.forEach((b, i) => b.classList.toggle('on', i === idx)); }
    else if (e.key === 'Escape') { sug.hidden = true; inp.blur(); }
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (idx >= 0 && bs[idx]) return go(bs[idx].dataset.href);
      const q = inp.value.trim().toLowerCase();
      const p = D.profiles.find(p => p.addr.toLowerCase() === q);
      if (p) return go(`#/a/${p.id}`);
      if (q === T.hash.toLowerCase()) return go(`#/tx/${T.hash}`);
      if (/^0x[0-9a-f]{64}$/.test(q) && txLookup(q).p) return go(`#/tx/${q}`);
      if (criteriaByHash(q)) return go(`#/criteria/${criteriaByHash(q).i}`);
      if (typeof SR_BY !== 'undefined' && SR_BY.has(q)) return go(`#/screen/${SR_BY.get(q).address}`);
      if (/^0x[0-9a-f]{40}$/.test(q)) return go(`#/screen/${q}`);  // 300개에 없는 주소: 실시간 판정
      if (/^0x[0-9a-f]{64}$/.test(q)) open(`저장된 데이터에 없는 거래입니다. <a href="${scanTx(q)}" target="_blank" rel="noopener">BaseScan에서 보기 →</a>`);
      else open('0x로 시작하는 주소(42자) 또는 거래 해시(66자)를 넣어 주세요.');
    }
  });
}
mountSearch($('#top-search'));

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
  ${CASES.length ? `<h6>판정 기준 v2</h6><a href="#/criteria" class="${active === 'criteria' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>판정 사례 ${CASES.length}건</b><span>조건별 근거 · 나란히 비교</span></span></a>` : ''}
  ${SR ? `<h6>주소 검사</h6><a href="#/screen" class="${active === 'screen' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>주소 검사 결과 ${SR_ADDRS.length}개</b><span>저장된 결과 · 단계·점수</span></span></a>` : ''}
  ${typeof DE !== 'undefined' && DE ? `<a href="#/evidence" class="${active === 'evidence' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>직접 근거 검증기</b><span>거래 단위 7개 근거 · 결과</span></span></a>` : ''}
  ${typeof SW !== 'undefined' && SW ? `<a href="#/sandwich" class="${active === 'sandwich' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>샌드위치 탐지</b><span>Base · 이더리움 비교</span></span></a>` : ''}
  ${typeof MC !== 'undefined' && MC ? `<a href="#/model" class="${active === 'model' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>규칙 vs 학습 모델</b><span>같은 예비 라벨로 나란히 비교</span></span></a>` : ''}
  ${typeof OP_GRAPH !== 'undefined' && OP_GRAPH ? `<a href="#/operators" class="${active === 'operators' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>운영 주체 · 행동 패턴</b><span>확인·추정 관계 · 이상 주소</span></span></a>` : ''}
  ${typeof LQ !== 'undefined' && LQ ? `<a href="#/liquidation" class="${active === 'liquidation' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>청산 판정기</b><span>청산 거래 7개 근거 · 결과</span></span></a>` : ''}
  ${typeof VF !== 'undefined' && VF ? `<h6>검증</h6><a href="#/verify" class="${active === 'verify' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>검증 · 성공 기준</b><span>기대값 ↔ 시스템 출력 대조</span></span></a>` : ''}
  ${typeof CB !== 'undefined' && CB ? `<a href="#/calibration" class="${active === 'calibration' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>재현 검증 · 점수 보정</b><span>다시 계산한 검사 수 · 가중치 비교</span></span></a>` : ''}
  ${typeof RV !== 'undefined' && RV ? `<a href="#/review" class="${active === 'review' ? 'on' : ''}"><span class="dotic" style="background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><span class="t"><b>검토 · 라벨 남기기</b><span>거래 ${RV.n}건 · 프로그램 제안 표시</span></span></a>` : ''}
  <h6>거래</h6>${NOTABLE.map(x => `<a href="#/tx/${x.h}" class="${active === x.h ? 'on' : ''}"><span class="dotic">${icTx}</span><span class="t"><b>${esc(action(x.r))}</b><span class="mono">${short(x.h)}</span></span></a>`).join('')}
  <div class="foot">실제 Base 메인넷 데이터 (${D.measuredAt} 수집). 판정은 규칙 기반 시범이고, 라벨은 공개 정보로 추정한 것입니다. <a href="#/compare">주소 유형 비교 →</a></div>`;
}

