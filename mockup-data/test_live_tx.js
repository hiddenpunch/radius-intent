/* Offline regression for 실시간 거래 분석 (#/tx/<해시> for a transaction outside the stored data, 41-tx-live.js):
   start box, waiting, result (one-line conclusion, 4 numbers, flow graph, 7 gates, link to the sender), and the
   not-found / error / no-server states. fetch, timers and the DOM are fakes. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const screen = read('screen_review.json');
const direct = read('direct_evidence.json');
const flowsData = read('direct_flows.json');
const source = ['05-flow-graph.js', '41-tx-live.js', '67-screen.js', '69-evidence.js'].map(f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8')).join('\n');
const els = {};
const el = sel => els[sel] || (els[sel] = { innerHTML: '', textContent: '', dataset: {}, addEventListener(ev, fn) { this.listener = fn; } });
let replies = [], requests = [], timers = [];
const ctx = { D: { screen, direct }, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
  short: s => s.slice(0, 6) + '…' + s.slice(-4), scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'),
  pct: v => Math.round(v * 100) + '%', identicon: () => '', icGrid: '', icTx: '', toast: () => {}, route: {}, location: { hash: '', protocol: 'https:' },
  $: sel => el(sel), $$: () => [],
  fetch: (url, opt) => { requests.push([url, opt && opt.method || 'GET', opt && opt.body]); const r = replies.shift(); return r instanceof Error ? Promise.reject(r) : Promise.resolve({ json: () => Promise.resolve(r) }); },
  setInterval: fn => { timers.push(fn); return timers.length; }, clearInterval: () => {} };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const html = () => ['#main', '#tl', '#tl-graph'].map(s => el(s).innerHTML).join('\n');
const text = () => html().replace(/<[^>]+>/g, '');
const tick = () => new Promise(r => setTimeout(r, 0));
const H = '0x' + '7e'.repeat(32);   // 저장된 자료에 없는 거래

// 결과 모양은 data-pipeline/live_tx.py: episode 는 episode_row(direct_evidence.json 의 거래 한 건)와 같고, 흐름 줄은 direct_flows.json 의 줄과 같다
const [addr, entry] = Object.entries(direct.addresses).find(([a, x]) => x.episodes.length && flowsData.addresses[a] && flowsData.addresses[a].rows.some(r => r.tx === x.episodes[0].tx && r.f));
const ep = entry.episodes[0], row = flowsData.addresses[addr].rows.find(r => r.tx === ep.tx);
const tokens = { [ep.cycle.start_token]: { symbol: 'LIVETOK', decimals: ep.money.decimals ?? 18 } };
const result = (over = {}) => ({ found: true, final: true, status: ep.status,
  tx: { hash: H, block: 53300000, tx_index: 4, time: '2026-12-14T08:44:15Z', from: ep.eoa, to: ep.contract, success: true, value_eth: '0',
    gas_fee_wei: '697740899817', gas_fee_eth: '0.000000697741', token_transfers: 6, swaps: ep.cycle.legs.length, logs: 12 },
  episode: { ...ep, reasons: [] }, flows: { tokens, rows: [{ ...row, tx: H }], hidden: 0 }, tokens,
  meta: { computed_at: '2026-12-14T17:50:00+09:00', seconds: { total: 6.2 }, requests: { total: 16 }, versions: { verifier: 'direct-evidence-v3' } }, ...over });

(async () => {
  // 1. 통과한 거래: 결론 한 줄 · 숫자 4개 · 흐름 그래프 · 7개 근거 한 줄씩 · 보낸 주소 판정 링크 · 접힌 자세히
  replies = [{ status: 'done', result: result() }];
  run(`renderTxLive('${H}')`); await tick(); await tick();   // 머리 + 계산해 둔 결과
  let t = text();
  assert(t.includes(`아비트라지 검증 · 7개 근거 모두 충족 · 가스 뺀 순이익 ${ep.money.net} ${ep.money.unit}`), t.slice(0, 300));
  for (const s of [`순이익 (${ep.money.unit})`, '가스비 (ETH)0.0000006977', '토큰 이동', '실행', '성공', '흐름', '7개 근거', '보낸 주소', '판정하기 →',
    '자세히', '#53,300,000', '2026-12-14 08:44:15 UTC', 'Alchemy 요청 16건', 'data-pipeline/live_tx.py', '확정 라벨이 아닙니다']) assert(t.includes(s), s);
  assert.equal((html().match(/class="tl-g"/g) || []).length, 7);
  for (const g of ['실행 성공', '서로 다른 시장', '같은 자산·수량', '전체 자금 흐름', '순수익', '가격차 수익원', '대안 설명']) assert(t.includes(g), g);
  assert(el('#tl-graph').innerHTML.includes('class="rv-graph"'));          // 05-flow-graph.js 의 그래프 그대로
  assert(el('#tl-graph').innerHTML.includes('LIVETOK'));                   // 결과의 토큰 표로 이름을 붙인다
  assert(html().includes(`href="#/screen/${ep.eoa}"`));
  assert(el('#main').innerHTML.includes(`tx:${H}`) && el('#main').innerHTML.includes('id="tl-copy"'));
  assert.equal(el('#tl-tag').textContent, '아비트라지 검증');
  for (const w of ['정답', '정밀도', '정확도']) assert(!t.includes(w), w);
  assert(!html().includes('#/live/'));                                     // 운영에서 막힌 LLM 분석 화면으로 보내지 않는다

  // 2. 보류: 첫 사유를 쉬운 말로, 순이익은 '-'
  ctx.res = result({ status: 'hold', episode: { ...ep, status: 'hold', money: { ...ep.money, net: null, gain: null, gas: null }, reasons: ['undecoded_swaps_or_events', 'x'] },
    flows: { tokens, rows: [{ ...row, tx: H, verdict: 'hold', cycle: null, money: null }], hidden: 0 } });
  run(`tlShow('${H}', res, true)`);
  t = text();
  assert(t.includes('보류 · 해석하지 못한 스왑·이벤트가 있음 외 1') && t.includes('순이익-') && t.includes('계산해 둔 결과'), t.slice(0, 200));

  // 3. 없는 거래·확정 전: 이유 한 줄과 BaseScan, 확정 전은 다시 시도
  ctx.res = { found: false, final: false, status: 'not_found', message: '이 해시의 거래를 Base 에서 찾지 못했습니다', meta: {} };
  run(`tlShow('${H}', res, false)`);
  assert(text().includes('찾지 못했습니다') && html().includes(`tx:${H}`) && !html().includes('tl-retry'));
  assert.equal(el('#tl-tag').textContent, '찾지 못함');
  ctx.res = { ...ctx.res, status: 'not_final', message: '아직 확정 전(safe 블록 이후)인 거래입니다' };
  run(`tlShow('${H}', res, false)`);
  assert(html().includes('tl-retry') && el('#tl-tag').textContent === '확정 전');

  // 4. 서버 API 가 없으면 안내 (파일로 연 정적 빌드, 예전 서버, 연결 실패)
  ctx.location.hash = `#/tx/${H}`;
  ctx.location.protocol = 'file:'; requests = [];
  run(`renderTxLive('${H}')`);
  assert(text().includes('실시간 분석 서버에 연결할 수 없습니다'));
  assert.equal(requests.length, 0);
  ctx.location.protocol = 'https:';
  for (const r of [{ error: 'not found' }, new Error('offline')]) {
    replies = [r];
    run(`renderTxLive('${H}')`); await tick(); await tick();
    assert(text().includes('실시간 분석 서버에 연결할 수 없습니다'), String(r));
  }

  // 5. 처음 보는 거래: 시작 상자 -> 작업 -> 진행 단계 -> 결과
  requests = []; replies = [{ status: 'none', quota: { used: 3, limit: 200 } }];
  run(`renderTxLive('${H}')`); await tick(); await tick();
  assert.deepEqual(requests[0].slice(0, 2), [`/api/tx/${H}`, 'GET']);
  t = text();
  assert(t.includes('이 거래를 지금 분석합니다 · 보통 10~60초') && t.includes('분석 시작') && t.includes('오늘 남은 횟수 197 / 200'));
  timers = []; replies = [{ job: '11111111-2222-3333-4444-555555555555' }];
  el('#tl-start').listener(); await tick(); await tick();
  assert.deepEqual([requests[1][0], requests[1][1], JSON.parse(requests[1][2])], ['/api/tx', 'POST', { hash: H }]);
  assert.equal(timers.length, 1);
  replies = [{ status: 'running', step: '검증기 실행' }];
  timers[0](); await tick(); await tick();
  assert.equal(el('#tl-step').textContent, '검증기 실행');
  replies = [{ status: 'done', result: result() }];
  timers[0](); await tick(); await tick();
  assert(text().includes('7개 근거 모두 충족'));

  // 6. 계산해 둔 거래는 바로 결과, 한도를 다 쓴 날은 시작 버튼이 꺼진다, 오류는 이유 (한도는 다시 시도 없음)
  replies = [{ status: 'done', result: result(), cached: true }];
  run(`renderTxLive('${H}')`); await tick(); await tick();
  assert(text().includes('계산해 둔 결과'));
  replies = [{ status: 'none', quota: { used: 200, limit: 200 } }];
  run(`renderTxLive('${H}')`); await tick(); await tick();
  assert(text().includes('오늘 남은 횟수 0') && html().includes('id="tl-start" disabled'));
  replies = [{ status: 'none', quota: { used: 0, limit: 200 } }];
  run(`renderTxLive('${H}')`); await tick(); await tick();
  replies = [{ status: 'error', quota: true, error: '오늘(UTC) 새 거래 실시간 분석 200회를 모두 썼습니다' }];
  el('#tl-start').listener(); await tick(); await tick();
  assert(text().includes('200회를 모두 썼습니다') && !html().includes('tl-retry'));
  assert.equal(el('#tl-tag').textContent, '분석 실패');
  run(`tlError('${H}', 'Alchemy 응답이 없습니다', true)`);
  assert(text().includes('Alchemy 응답이 없습니다') && html().includes('tl-retry'));
  console.log('test_live_tx.js ok');
})().catch(e => { console.error(e); process.exit(1); });
