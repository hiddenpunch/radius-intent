/* Offline regression for the shared flow graph (05-flow-graph.js) on #/evidence and #/screen/<addr> (69-evidence.js, 67-screen.js):
   the same graph as #/review for the same transaction, collapsed rows that draw when opened, the evidence list's tabs and pages,
   with direct_flows.json (export_direct_flows.py) and a fake fetch. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const flows = read('direct_flows.json'), direct = read('direct_evidence.json'), screen = read('screen_review.json');
const review = read('review_items.json'), sugg = read('review_suggestions.json').items;
const source = ['05-flow-graph.js', '67-screen.js', '69-evidence.js'].map(f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8')).join('\n');

// 화면 구조 흉내: id 로 찾는 요소, details 안의 .fg-slot / .fg-items
const els = {};
const node = (extra = {}) => ({ innerHTML: '', hidden: false, textContent: '', dataset: {}, q: {}, listeners: {}, classList: { toggle() {} },
  setAttribute() {}, addEventListener(ev, fn) { this.listeners[ev] = fn; }, insertAdjacentHTML(_, h) { this.innerHTML += h; }, ...extra });
const $ = (s, r) => r ? r.q[s] || null : (els[s] || (els[s] = node()));
// 실제 파일 경로 -> 자료: 주소별(flows/a/<주소>.json)과 상태별 쪽(flows/ev/<상태>-<쪽>.json), build_mockup.write_flows 와 같은 나눔
const PAGE = 40, LISTS = ['arbitrage_validated', 'hold', 'not_arbitrage'], files = {}, lists = {};
for (const [a, x] of Object.entries(flows.addresses)) files[`flows/a/${a}.json`] = { tokens: flows.tokens, rows: x.rows, hidden: x.hidden };
for (const st of LISTS) {
  const rows = Object.entries(flows.addresses).flatMap(([a, x]) => x.rows.filter(r => r.verdict === st && r.f).map(r => ({ ...r, a })))
    .sort((p, q) => q.block - p.block || (p.tx < q.tx ? -1 : 1));
  const n = Math.ceil(rows.length / PAGE);
  for (let k = 0; k < n; k++) files[`flows/ev/${st}-${k}.json`] = { tokens: flows.tokens, rows: rows.slice(k * PAGE, (k + 1) * PAGE) };
  lists[st] = { n: rows.length, pages: n };
}
const fetched = [];
const ctx = {
  D: { screen, direct, flows: { page: PAGE, lists, counts: flows.meta.counts } }, document: {},
  esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), short: s => s.slice(0, 6) + '…' + s.slice(-4),
  scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'), pct: v => Math.round(v * 100) + '%',
  identicon: () => '', icGrid: '', route: {}, location: {}, $, $$: () => [],
  fetch: p => { fetched.push(p); return files[p] ? Promise.resolve({ ok: true, json: () => Promise.resolve(JSON.parse(JSON.stringify(files[p]))) }) : Promise.resolve({ ok: false, status: 404 }); },
};
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const tick = () => new Promise(r => setTimeout(r, 0));
const strip = h => h.replace(/rv-arrow-g\d+-/g, 'rv-arrow-');

(async () => {
  const rowOf = tx => Object.values(flows.addresses).flatMap(x => x.rows).find(r => r.tx === tx);
  // 1. 검토 화면과 같은 그래프: 같은 거래면 rvGraphHtml/rvMoveGraphHtml 에 검토 자료를 넣은 것과 글자 하나까지 같다 (화살촉 id 만 다름)
  run(`fgAddTokens(${JSON.stringify(review.tokens)}); fgAddTokens(${JSON.stringify(flows.tokens)})`);
  let same = 0;
  for (const it of review.items) {
    const r = rowOf(it.tx);
    if (!r) continue;
    ctx.it = it; ctx.sg = sugg[it.tx]; ctx.r = r;
    assert.equal(r.verdict, sugg[it.tx].status, it.n);
    const want = run('it.swaps.length ? rvGraphHtml(it, sg) : rvMoveGraphHtml(it)');
    if (!r.f) { assert(!it.swaps.length && !it.transfers.length && !(it.offledger || []).length && !it.undecoded_swaps.length, it.n); continue; }
    assert.equal(strip(run('fgGraph(r)')), want, it.n);
    same++;
  }
  assert(same >= 110, `same graph for ${same} review items`);

  // 2. 화살촉 id 는 그래프마다 다르다 (접힌 그래프의 표식을 가리키지 않게)
  const val = Object.values(flows.addresses).flatMap(x => x.rows).find(r => r.verdict === 'arbitrage_validated');
  ctx.v = val;
  const g1 = run('fgGraph(v)'), g2 = run('fgGraph(v)');
  const ids = h => [...h.matchAll(/<marker id="([^"]+)"/g)].map(m => m[1]);
  assert.equal(ids(g1).length, 3);
  assert(!ids(g1).some(i => ids(g2).includes(i)));
  const refs = [...g1.matchAll(/url\(#([^)]+)\)/g)].map(m => m[1]);
  assert(refs.length && refs.every(i => ids(g1).includes(i)));
  assert(g1.includes('돌아온 출발 토큰') && g1.includes('가스 뺀 순이익'));   // 통과: 순환 다리와 돈 상자
  assert.equal(run('fgGraph({ f: null })'), '<p class="note" style="margin:0">스왑·토큰 이동 없음</p>');

  // 3. 한 줄: 통과는 가스 뺀 순이익, 그 밖은 첫 사유. 그릴 것이 없으면 펼칠 그래프 자리가 없다
  const A1 = '0x' + '1'.repeat(40), vr = run(`deFlowRow({ ...v, a: '${A1}' }, 'flows/x.json', true)`);
  assert(vr.includes('data-fg-src="flows/x.json"') && vr.includes(`data-fg-tx="${val.tx}"`) && vr.includes('class="fg-slot"'));
  assert(/가스 뺀 순이익 \+/.test(vr) && vr.includes(`#/screen/${A1}`) && vr.includes('0x1111…1111'));
  const empty = Object.values(flows.addresses).flatMap(x => x.rows).find(r => !r.f);
  ctx.e = empty;
  const er = run(`deFlowRow(e, 'flows/x.json', false)`);
  assert(!er.includes('data-fg-src') && er.includes('그릴 것 없음') && er.includes('비아비트라지'));
  const hold = Object.values(flows.addresses).flatMap(x => x.rows).find(r => r.verdict === 'hold' && r.reasons.length);
  ctx.h = hold;
  assert(run(`deFlowRow(h, 'p', false)`).includes(run(`esc(deReason(h.reasons[0]))`)));

  // 4. 주소 화면: 검증 거래마다 그래프 자리, 보류·비아비트라지는 접힌 목록. 자료가 없으면(fg=false) 예전 그대로
  const [addr, ax] = Object.entries(direct.addresses).find(([a, x]) => x.episodes.length >= 2 && x.counts.hold && !flows.addresses[a].hidden);
  const sec = run(`deAddressSection('${addr}')`);
  assert.equal((sec.match(new RegExp(`data-fg-src="flows/a/${addr}.json"`, 'g')) || []).length, ax.episodes.length);
  assert(sec.includes(`data-fg-list="flows/a/${addr}.json"`) && sec.includes(`보류 ${ax.counts.hold.toLocaleString('ko-KR')}건`));
  const old = run(`deAddressSection('${addr}', undefined, undefined, false)`);
  assert(!old.includes('data-fg') && !old.includes('fg-slot'));

  // 5. 펼치면 그 주소 자료를 한 번 불러 그린다. 목록도 펼칠 때 만든다. 없는 거래는 비공개 안내
  const slot = node(), det = node({ open: true, dataset: { fgSrc: `flows/a/${addr}.json`, fgTx: ax.episodes[0].tx }, q: { '.fg-slot': slot } });
  ctx.det = det; run('deFlowFill(det)'); await tick(); await tick();
  assert(slot.innerHTML.includes('<svg') && slot.innerHTML.includes('돌아온 출발 토큰'));
  run('deFlowFill(det)'); await tick();
  assert.equal(fetched.filter(p => p === `flows/a/${addr}.json`).length, 1);   // 다시 펼쳐도 새로 그리거나 받지 않는다
  const box = node(), list = node({ open: true, dataset: { fgList: `flows/a/${addr}.json` }, q: { '.fg-items': box } });
  ctx.list = list; run('deFlowFill(list)'); await tick(); await tick();
  const others = flows.addresses[addr].rows.filter(r => r.verdict !== 'arbitrage_validated').length;
  assert.equal((box.innerHTML.match(/<details class="rules-d fg-row"/g) || []).length, others);
  const gone = node(), det2 = node({ open: true, dataset: { fgSrc: `flows/a/${addr}.json`, fgTx: '0x' + '0'.repeat(64) }, q: { '.fg-slot': gone } });
  ctx.det2 = det2; run('deFlowFill(det2)'); await tick(); await tick();
  assert(gone.innerHTML.includes('비공개 주소가 낀 거래'));
  const miss = node(), det3 = node({ open: true, dataset: { fgSrc: 'flows/a/0xnone.json', fgTx: val.tx }, q: { '.fg-slot': miss } });
  ctx.det3 = det3; run('deFlowFill(det3)'); await tick(); await tick(); await tick();
  assert(miss.innerHTML.includes('불러오지 못했습니다') && !miss.dataset.done);   // 실패하면 다음에 다시 시도
  const shut = node(), det4 = node({ open: false, dataset: { fgSrc: `flows/a/${addr}.json`, fgTx: val.tx }, q: { '.fg-slot': shut } });
  ctx.det4 = det4; run('deFlowFill(det4)'); assert.equal(shut.innerHTML, '');

  // 6. #/evidence: 상태 탭(그릴 것이 있는 거래 수)과 쪽 단위로 이어 붙이는 목록
  run('renderEvidence()');
  const html = $('#main').innerHTML;
  for (const st of LISTS) assert(html.includes(`data-fl="${st}"`) && html.includes(`${run(`DE_STATUS.${st}`)} ${lists[st].n.toLocaleString('ko-KR')}</button>`), st);
  const c = flows.meta.counts;
  assert(html.includes(`비아비트라지 ${c.not_arbitrage.empty.toLocaleString('ko-KR')}건`) && html.includes(`비공개 주소가 낀 거래 ${(c.arbitrage_validated.hidden + c.hold.hidden + c.not_arbitrage.hidden).toLocaleString('ko-KR')}건`));
  await tick(); await tick();
  const listEl = $('#de-fl-list'), more = $('#de-fl-more');
  assert.equal((listEl.innerHTML.match(/<details/g) || []).length, Math.min(PAGE, lists.arbitrage_validated.n));
  assert(listEl.innerHTML.includes('flows/ev/arbitrage_validated-0.json') && listEl.innerHTML.includes('#/screen/0x'));
  assert.equal(more.hidden, lists.arbitrage_validated.pages <= 1);
  more.listeners.click(); await tick(); await tick();
  assert.equal((listEl.innerHTML.match(/<details/g) || []).length, Math.min(2 * PAGE, lists.arbitrage_validated.n));
  assert(more.textContent.includes(`/ ${lists.arbitrage_validated.n.toLocaleString('ko-KR')}`));
  assert(!/undefined|NaN/.test(listEl.innerHTML.replace(/<[^>]+>/g, '')));
  console.log('test_flows.js ok');
})().catch(e => { console.error(e); process.exit(1); });
