/* Offline regression for #/sandwich (72-sandwich.js): pure helpers and render with the actual sandwich.json. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const sandwich = JSON.parse(fs.readFileSync(path.join(__dirname, 'sandwich.json'), 'utf8'));
const source = fs.readFileSync(path.join(__dirname, 'app/js/72-sandwich.js'), 'utf8');
const main = { innerHTML: '' };
const ctx = { D: { sandwich }, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
  short: s => s.slice(0, 6) + '…' + s.slice(-4), scanTx: s => `https://basescan.org/tx/${s}`, nf: v => Number(v).toLocaleString('ko-KR'),
  icGrid: '', $: () => main, $$: () => [] };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');
const R = sandwich.runs;

// 비율·구간 표시
assert.equal(run('swPct(0.123456)'), '12.35%');
assert(run('swPct(null)').includes('미관측'));
assert.equal(run('swCi({ci: [0, 0.0016]})'), '95% 구간 0% ~ 0.16%');
assert.equal(run('swCi(null)'), '');
// 거래 링크: 이더리움은 Etherscan, Base 는 Basescan
const h = '0x' + 'ab'.repeat(32);
assert(run(`swTx('eth', '${h}')`).includes(`https://etherscan.io/tx/${h}`));
assert(run(`swTx('base', '${h}')`).includes(`https://basescan.org/tx/${h}`));
// 수량: 기호를 모르면 원시 단위, 값이 없으면 미관측
assert.equal(run("swAmt('1.5', 'WETH')"), '1.5 WETH');
assert(run("swAmt('15', null)").includes('원시 단위'));
assert(run('swAmt(null, "WETH")').includes('미관측'));

// 실행 4개가 모두 있고, 같은 코드로 만들었다
for (const k of ['answer_set', 'base_1h', 'eth_1h', 'random300_validated']) assert(R[k], k);
assert.equal(new Set(Object.values(sandwich.meta.inputs).map(i => i.code_sha256)).size, 1);
// 양성 대조군: 이더리움은 샌드위치를 잡고, 사례 표는 그 수와 같다
assert(R.eth_1h.sandwiches > 0);
assert.equal(R.eth_1h.cases.length, R.eth_1h.sandwiches);
assert(R.eth_1h.case && R.eth_1h.case.steps.length >= 3);
assert.deepEqual([R.eth_1h.case.steps[0].role, R.eth_1h.case.steps.at(-1).role], ['front', 'back']);
// Base 에는 사례(거래 해시)를 싣지 않는다
for (const k of ['base_1h', 'answer_set', 'random300_validated']) assert(!('cases' in R[k]), k);

// 사례 흐름: 3단계 이름, 손익 줄, Etherscan 링크
const flow = run('swFlowHtml(D.sandwich.runs.eth_1h.case, "eth")');
for (const s of ['앞서 사기', '피해자 거래', '뒤따라 팔기', '같은 토큰 순증가', '가스 뺀 손익', '되판 비율']) assert(flow.includes(s), s);
for (const s of R.eth_1h.case.steps) assert(flow.includes(`https://etherscan.io/tx/${s.tx}`));
assert(run('swFlowHtml(null, "eth")').includes('사례가 없습니다'));

// 페이지: 숫자는 JSON 값 그대로
run('renderSandwich()');
const t = text(), html = main.innerHTML;
assert(t.includes('샌드위치 탐지') && t.includes('저장된 결과 조회'));
assert(t.includes('왜 Base 에서는 0에 가까운가') && t.includes('비공개 멤풀') && t.includes('백런'));
assert(t.includes(`Base 1시간 샌드위치${R.base_1h.sandwiches.toLocaleString('ko-KR')}`));
assert(t.includes(`이더리움 1시간 샌드위치${R.eth_1h.sandwiches.toLocaleString('ko-KR')}`));
assert(t.includes(`블록 ${R.base_1h.blocks.toLocaleString('ko-KR')}개`));
assert(t.includes(`이더리움에서 잡은 샌드위치 ${R.eth_1h.cases.length.toLocaleString('ko-KR')}건`));
assert(t.includes(`검증된 거래 ${R.random300_validated.validated_check.transactions.toLocaleString('ko-KR')}건`));
assert((html.match(/https:\/\/etherscan\.io\/tx\//g) || []).length >= 3 * R.eth_1h.cases.length);
for (const s of ['판정 규칙', '한계', '1 ± 0.0001', '그중 연속 3건']) assert(t.includes(s), s);
// Base 에서 규칙에 걸린 건은 순서 간격과 추정 조각으로 설명하고, 거래 해시는 싣지 않는다
assert.equal(R.base_1h.hits.length, R.base_1h.sandwiches);
for (const hit of R.base_1h.hits) {
  assert(!('tx' in hit) && !JSON.stringify(hit).includes('0x'));
  assert(t.includes(`앞서 사기와 뒤따라 팔기 사이가 거래 ${hit.index_gap.toLocaleString('ko-KR')}개`));
}
assert(t.includes(`블록당 ${R.base_1h.segments_per_block.median.toLocaleString('ko-KR')}조각`));
ctx.b0 = Object.assign({}, R.base_1h, { hits: [] });
assert(!run('swBaseHitsHtml(b0, null)').includes('규칙에 걸린'));
// 쉬운 말: 내부 코드명·미정의 값·전체 주소가 보이지 않는다 (64자 거래 해시는 허용)
assert(!/undefined|NaN|sandwich_front|backrun_adjacent|closed_round_trip/.test(t));
assert(!/0x[0-9a-fA-F]{40}(?![0-9a-fA-F])/.test(html));
// 검증 거래 역할: 모르는 코드도 그대로 보이되 아는 코드는 한국어
assert(run("swValidatedHtml({blocks: 1, validated_check: {transactions: 2, roles: {backrun_arbitrage: 1, new_role: 1}}})").includes('백런 아비트라지'));
assert(run("swValidatedHtml({blocks: 1, validated_check: {transactions: 2, roles: {new_role: 1}}})").includes('new_role'));
assert(run('swValidatedHtml(undefined)').includes('확인하지 않았습니다'));
console.log('test_sandwich.js ok');
