/* Offline regression for the 실시간 판정 panel (#/screen/<주소> for an address outside the stored 300):
   the same renderer draws a live row, and the waiting / error / no-server states. fetch and timers are fakes. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const screen = read('screen_review.json');
const direct = read('direct_evidence.json');
const source = ['05-flow-graph.js', '67-screen.js', '69-evidence.js'].map(f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8')).join('\n');   // 05: 거래별 흐름 그래프
const flowsData = read('direct_flows.json');
const main = { innerHTML: '', textContent: '', addEventListener(ev, fn) { this.listener = fn; } };
let replies = [], requests = [], timers = [];
const ctx = { D: { screen, direct }, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
  short: s => s.slice(0, 6) + '…' + s.slice(-4), scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'),
  pct: v => Math.round(v * 100) + '%', identicon: () => '', icGrid: '', route: {}, location: { hash: '', protocol: 'https:' },
  $: () => main, $$: () => [],
  fetch: (url, opt) => { requests.push([url, opt && opt.method || 'GET', opt && opt.body]); const r = replies.shift(); return r instanceof Error ? Promise.reject(r) : Promise.resolve({ json: () => Promise.resolve(r) }); },
  setInterval: fn => { timers.push(fn); return timers.length; }, clearInterval: () => {} };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');
const tick = () => new Promise(r => setTimeout(r, 0));
const NEW = '0x' + '5a'.repeat(20);   // 300개에 없는 주소

(async () => {
  // 1. 실시간 결과를 저장된 행과 같은 함수로 그린다 (모양은 data-pipeline/test_live_screen.py 가 300개 행과 같음을 확인)
  const arb = screen.addresses.find(a => a.group === 'arbitrage_episode' && direct.addresses[a.address].episodes.length);
  const row = { ...arb, address: NEW };
  const ep = direct.addresses[arb.address].episodes[0];
  const live = { direct: direct.addresses[arb.address], tokens: { [ep.cycle.start_token]: { symbol: 'LIVETOK', decimals: 6 } },
    meta: { to_block: 53300000, to_block_hex: '0x' + (53300000).toString(16), to_block_time: '2026-11-12T08:00:01Z', computed_at: '2026-11-12T17:03:04+09:00',
      n_per_target: 50, seconds: { total: 83.2 }, requests: { total: 123 }, versions: { criteria: screen.meta.criteria_version, verifier: 'direct-evidence-v1' },
      code_sha256: { ...screen.meta.system_code_sha256, 'data-pipeline/direct_evidence.py': direct.meta.verifier_code_sha256 } } };
  ctx.row = row; ctx.live = live;
  run('renderScreenAddr(row, live)');
  let t = text();
  for (const s of ['실시간 판정 (저장된 300개와 같은 코드로 지금 계산)', '실시간으로 계산한 결과', '기준 블록 #53,300,000', '2026-11-12 08:00:01 UTC',
    '계산 시각 2026-11-12 17:03:04+09:00 KST', '걸린 시간 83.2초', 'Alchemy 요청 123건', '단계의 뜻은 저장된 300개 주소와 같습니다',
    `SHA-256 일치`, '검증기 최근 거래 최대 50건', '거래 근거', `이 주소의 최근 거래 ${live.direct.transactions}건을 검사했습니다 (주소당 최대 50건)`,
    '실시간 계산', row.label]) assert(t.includes(s), s);
  assert(!t.includes('저장된 검사 결과 조회'));
  assert(!t.includes('주의'));
  assert(main.innerHTML.includes(`tx:${ep.tx}`));
  assert(main.innerHTML.includes('LIVETOK'));             // 실시간 결과의 토큰 기호
  assert(!main.innerHTML.includes('#/live/'));            // 운영에서 막힌 LLM 분석 화면으로 보내지 않는다
  assert(!main.innerHTML.includes('data-fg-src'));       // 흐름 자료가 없는 결과(예전 계산)는 그래프 자리 없음
  // 흐름 그래프: 결과의 flows(live_screen.py)를 그 주소 자리에 두고 다시 받지 않는다. 검증 거래마다 펼치면 그래프
  ctx.live2 = { ...live, flows: { tokens: {}, rows: flowsData.addresses[arb.address].rows, hidden: 0 } };
  run('renderScreenAddr(row, live2)');
  assert.equal((main.innerHTML.match(new RegExp(`data-fg-src="flows/a/${NEW}.json"`, 'g')) || []).length, live.direct.episodes.length);
  const asked = requests.length, got = await run(`fgLoad('flows/a/${NEW}.json')`);
  assert.equal(got.rows.length, flowsData.addresses[arb.address].rows.length);
  assert.equal(requests.length, asked);
  // 저장된 300개 행은 그대로: 실시간 표시 없음
  ctx.a0 = arb;
  run('renderScreenAddr(a0)');
  t = text();
  assert(t.includes('저장된 검사 결과 조회 (새 분석 아님)') && !t.includes('실시간으로 계산한 결과'));
  // 300개 이후 판정 코드가 바뀌었으면 경고
  live.meta.code_sha256 = { ...live.meta.code_sha256, 'data-pipeline/screen_scoring.py': '0'.repeat(64) };
  run('renderScreenAddr(row, live)');
  assert(text().includes('주의 · 300개 결과를 만든 뒤 판정 코드가 바뀌었습니다 (data-pipeline/screen_scoring.py)'));

  // 2. 서버 API 가 없으면 실패 대신 안내 (파일로 연 정적 빌드, 예전 서버, 연결 실패)
  ctx.location.hash = `#/screen/${NEW}`;
  ctx.location.protocol = 'file:';
  run(`renderScreenLive('${NEW}')`);
  assert(text().includes('실시간 판정 서버에 연결할 수 없습니다') && text().includes('site-server/server.py'));
  assert.equal(requests.length, 0);
  ctx.location.protocol = 'https:';
  for (const r of [{ error: 'not found' }, new Error('offline')]) {
    replies = [r];
    run(`renderScreenLive('${NEW}')`); await tick(); await tick();
    assert(text().includes('실시간 판정 서버에 연결할 수 없습니다'), String(r));
  }

  // 3. 처음 보는 주소: 시작 버튼과 오늘 남은 횟수
  requests = []; replies = [{ status: 'none', quota: { used: 3, limit: 200 } }];
  run(`renderScreenLive('${NEW}')`); await tick(); await tick();
  assert.deepEqual(requests[0].slice(0, 2), [`/api/screen/${NEW}`, 'GET']);
  t = text();
  assert(t.includes('실시간 판정 시작') && t.includes('오늘 남은 횟수 197') && t.includes('보통 1~3분'));
  // 시작 -> 작업 -> 진행 단계 -> 완료하면 같은 화면으로 그린다
  timers = []; replies = [{ job: '11111111-2222-3333-4444-555555555555' }];
  main.listener(); await tick(); await tick();
  assert.deepEqual(JSON.parse(requests[1][2]), { address: NEW });
  assert.equal(requests[1][1], 'POST');
  assert.equal(timers.length, 1);
  replies = [{ status: 'running', step: '검증기 실행 (30/50)' }];
  timers[0](); await tick(); await tick();
  assert.equal(main.textContent, '검증기 실행 (30/50)');
  replies = [{ status: 'done', result: { screen_row: row, ...live } }];
  timers[0](); await tick(); await tick();
  assert(text().includes('실시간으로 계산한 결과') && text().includes(row.label));

  // 4. 오류: 컨트랙트 주소는 다시 시도 버튼 없이 이유만, 작업 오류는 다시 시도
  replies = [{ status: 'none', quota: { used: 0, limit: 200 } }];
  run(`renderScreenLive('${NEW}')`); await tick(); await tick();
  replies = [{ status: 'error', contract: true, error: '컨트랙트 주소입니다. 실시간 판정은 EOA(개인 지갑·봇 지갑 주소)만 지원합니다' }];
  main.listener(); await tick(); await tick();
  t = text();
  assert(t.includes('컨트랙트 주소입니다') && !main.innerHTML.includes('srl-retry'));
  assert.equal(main.textContent, '판정 실패');
  run(`srLiveError('${NEW}', 'Alchemy 요청 한도를 넘었습니다. 잠시 뒤 다시 시도해 주세요', true)`);
  assert(text().includes('Alchemy 요청 한도를 넘었습니다') && main.innerHTML.includes('srl-retry'));
  // 한도를 다 쓴 날은 시작 버튼이 꺼진다
  replies = [{ status: 'none', quota: { used: 200, limit: 200 } }];
  run(`renderScreenLive('${NEW}')`); await tick(); await tick();
  assert(text().includes('오늘 남은 횟수 0') && main.innerHTML.includes('id="srl-start" disabled'));
  // 오늘 이미 계산한 주소는 바로 결과
  replies = [{ status: 'done', result: { screen_row: row, ...live }, cached: true }];
  run(`renderScreenLive('${NEW}')`); await tick(); await tick();
  assert(text().includes('오늘 계산해 둔 결과'));
  console.log('test_live_screen.js ok');
})().catch(e => { console.error(e); process.exit(1); });
