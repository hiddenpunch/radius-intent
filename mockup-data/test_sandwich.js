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
// 사례의 언랩: 밖으로 나간 ETH 와 가스·지급 뺀 손익을 보여 주고, 해석 확인을 "가졌다"로 쓰지 않는다
const c1 = R.eth_1h.case;
for (const s of ['밖으로 나간 ETH', '가스·지급 뺀 손익', `${c1.payout_eth} ETH`, `${c1.net_after_payout} WETH`, 'ETH 로 풀었고', '추정', '스왑 해석 확인']) assert(flow.includes(s), s);
assert(!flow.includes('전송 로그 대조'));
// 앞 거래가 피해자보다 싼 수수료로 앞에 섰다: 번들 설명
assert(flow.includes('묶음(번들)') && flow.includes(`${c1.steps[0].gas_gwei} gwei`));
ctx.cNo = Object.assign({}, c1, { payout_eth: null, net_after_payout: null, steps: c1.steps.map(s => Object.assign({}, s, { gas_gwei: null })) });
const noPay = run('swFlowHtml(cNo, "eth")');
assert(noPay.includes('잴 수 없음') && noPay.includes('계산하지 않았습니다') && !noPay.includes('번들'));
ctx.cZero = Object.assign({}, c1, { payout_eth: '0' });
assert(run('swFlowHtml(cZero, "eth")').includes('가스 말고 나간 ETH 가 없습니다'));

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
// Base 블록당 Wilson 구간, 백런은 "모양", 이더리움 설명은 번들·직접 지급, 시간대 차이
assert(t.includes(`블록당 95% 구간 ${run('swPct(D.sandwich.runs.base_1h.per_block.ci[0])')} ~ ${run('swPct(D.sandwich.runs.base_1h.per_block.ci[1])')}`));
assert(t.includes('Base 백런 모양') && t.includes('겹치는 시간은 40분'));
assert(t.includes('뒤 거래에 붙인 높은 수수료') && t.includes(`잴 수 있었던 ${sandwich.runs.eth_1h.payout_measured}건 중 ${sandwich.runs.eth_1h.payout_positive}건`)
  && !t.includes('따로 ETH 를 주어') && !t.includes('더 높은 수수료로 앞에 끼어들'));
assert(t.includes(`${R.eth_1h.front_cheaper_than_victims.toLocaleString('ko-KR')}건은 앞 거래의 수수료 단가가 피해자보다 낮았습니다`));
// Base 의 규칙에 걸린 건: 단정하지 않는다
assert(t.includes('보기 어렵습니다') && !t.includes('끼어든 것일 수 없습니다') && t.includes('예측했을 가능성'));
// 검증 거래 블록에서 걸린 샌드위치는 검증 거래가 아님을 설명한다
for (const hit of R.random300_validated.hits) assert(t.includes(`블록 ${hit.block.toLocaleString('ko-KR')}, 앞·뒤 사이 거래 ${hit.index_gap.toLocaleString('ko-KR')}개`));
assert(t.includes(`1 ± 0.001 안)의 왕복이 ${R.random300_validated.loose_near.toLocaleString('ko-KR')}건`));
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
