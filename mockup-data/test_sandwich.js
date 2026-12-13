/* Offline regression for #/sandwich (72-sandwich.js): pure helpers and render with the actual sandwich.json.
   The per-candidate order graph reuses 77-review-sandwich.js rsSeqHtml and 05-flow-graph.js (loaded too). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const sandwich = JSON.parse(fs.readFileSync(path.join(__dirname, 'sandwich.json'), 'utf8'));
const source = ['05-flow-graph.js', '72-sandwich.js', '77-review-sandwich.js'].map(f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8')).join('\n');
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
// 판정기 sandwich-v4 결과: 실행마다 상태 개수가 후보 수와 맞다
assert.equal(sandwich.meta.version, 'sandwich-v4');
for (const k of Object.keys(R)) assert.equal(Object.values(R[k].verifier.statuses).reduce((a, b) => a + b, 0), R[k].verifier.candidates, k);
const swCount = r => run(`swCount(D.sandwich.runs.${r})`);
// 양성 대조군: 이더리움은 샌드위치를 잡고, 사례 표는 후보 전부(상태 개수도 같음)
assert(swCount('eth_1h') > 0);
assert.equal(R.eth_1h.cases.length, R.eth_1h.verifier.candidates);
for (const [st, n] of Object.entries(R.eth_1h.verifier.statuses)) assert.equal(R.eth_1h.cases.filter(c => c.status === st).length, n, st);
assert(R.eth_1h.case && R.eth_1h.case.steps.length >= 3);
assert.deepEqual([R.eth_1h.case.steps[0].role, R.eth_1h.case.steps.at(-1).role], ['front', 'back']);
// Base 에는 사례(거래 해시)를 싣지 않는다
for (const k of ['base_1h', 'answer_set', 'random300_validated']) assert(!('cases' in R[k]), k);

// 사례 흐름: 3단계 이름, 손익 줄, Etherscan 링크
const flow = run('swFlowHtml(D.sandwich.runs.eth_1h.case, "eth")');
for (const s of ['앞서 사기', '피해자 거래', '뒤따라 팔기', '같은 토큰 순증가', '가스 뺀 손익', '되판 비율', '판정 <b>샌드위치</b>']) assert(flow.includes(s), s);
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
// KPI: 샌드위치 수는 판정기 상태(샌드위치 셋)의 합, Base 는 후보·아님·보류, 사람 검토는 개수만
const bs = R.base_1h.verifier.statuses, es = R.eth_1h.verifier.statuses, rv = sandwich.review;
assert(t.includes(`Base 1시간 샌드위치${swCount('base_1h')}후보 ${R.base_1h.verifier.candidates} · 아님 ${bs.not_sandwich} · 보류 ${bs.hold} (순서 확인 못 함)`));
assert(t.includes(`이더리움 1시간 샌드위치${swCount('eth_1h')}이익 ${es.sandwich_validated} · 손해 ${es.sandwich_unprofitable} · 손익 계산 못 함 ${es.sandwich_profit_unknown}`));
assert.equal(swCount('eth_1h'), es.sandwich_validated + es.sandwich_unprofitable + es.sandwich_profit_unknown);
assert(t.includes(`사람 검토${rv.labeled}건판정기와 같은 판단 ${rv.agree}건`));
assert(t.includes(`이더리움 후보 ${R.eth_1h.cases.length.toLocaleString('ko-KR')}건`));
assert(t.includes(`검증된 거래 ${R.random300_validated.validated_check.transactions.toLocaleString('ko-KR')}건`));
assert((html.match(/https:\/\/etherscan\.io\/tx\//g) || []).length >= 3 * R.eth_1h.cases.length);
for (const s of ['판정 규칙', '한계', '10% 안으로 같아야', '정확히 되팖', '0.01% 기준 묶음', '샌드위치 + 공격자 손해', '샌드위치 (손익 계산 못 함)']) assert(t.includes(s), s);
// 1 ± 0.0001 은 판정 기준이 아니고, Base 의 기준 민감도 줄은 없다. 검증기 v2 는 아비트라지 검증기만 가리킨다
assert(!t.includes('1 ± 0.0001') && !t.includes('민감할 수'));
assert(!/(?<!아비트라지 )검증기 v[23]/.test(t) && t.includes('아비트라지 검증기 v2'));
assert(t.includes('radius-data/sandwich/v4/*.json') && t.includes('판정기 sandwich-v4'));
// 사람 검토: 구성, 제안 × 라벨 표, 제안이 보였다는 말
assert(t.includes(`판정기 후보 ${rv.candidates}건과 뒤 거래만 있는 건(백런) ${rv.backruns}건`) && t.includes(`판단 불가 ${rv.unclear}건`));
assert.equal(rv.candidates + rv.backruns, rv.items);
for (const [st, row] of Object.entries(rv.crosstab)) assert(t.includes(`${run(`SW_STATUS.${st}`)}${row.sandwich}${row.not_sandwich}${row.unclear}`), st);
assert(t.includes('판정기의 제안이 보였습니다') && !t.includes('아직 안 봄'));
assert(run('swReviewHtml(null)').includes('싣지 않았습니다'));
ctx.rv1 = { items: 2, candidates: 1, backruns: 1, chains: { eth: 2 }, labeled: 1, agree: 1, unclear: 0, crosstab: { hold: { sandwich: 0, not_sandwich: 0, unclear: 0, unlabeled: 1 }, not_sandwich: { sandwich: 0, not_sandwich: 1, unclear: 0, unlabeled: 0 } } };
const rv1 = run('swReviewHtml(rv1)');
assert(rv1.includes('사람: 아직 안 봄') && rv1.includes('보류') && rv1.includes('이더리움 2건'));
// 후보 표: 상태 칸, 풀에 ETH 가 없던 건은 ETH 로 환산한 손익
for (const c of R.eth_1h.cases.filter(c => c.gain_eth)) assert(html.includes(`${c.gain_eth.net} ETH`), c.block);
assert(R.eth_1h.cases.some(c => c.gain_eth) && html.includes('(ETH 로 환산)'));
// 백런은 "모양", 이더리움 설명은 번들·직접 지급, 시간대 차이
assert(t.includes('Base 백런 모양') && t.includes('겹치는 시간은 40분'));
assert(t.includes('뒤 거래에 붙인 높은 수수료') && t.includes(`잴 수 있었던 ${sandwich.runs.eth_1h.payout_measured}건 중 ${sandwich.runs.eth_1h.payout_positive}건`)
  && !t.includes('따로 ETH 를 주어') && !t.includes('더 높은 수수료로 앞에 끼어들'));
assert(t.includes(`${R.eth_1h.front_cheaper_than_victims.toLocaleString('ko-KR')}건은 앞 거래의 수수료 단가가 피해자보다 낮았습니다`));
// Base 후보: 아님은 단정하지 않고, 보류는 순서를 확인하지 못했다고, 사람 검토에서 뺀 이유를 말한다
assert(t.includes('보기 어렵습니다') && !t.includes('끼어든 것일 수 없습니다') && t.includes('예측했을 가능성'));
assert(t.includes(`보류 ${bs.hold}건은 피해자가 앞 거래와 같은 조각`) && t.includes('Basescan 에는 보이지 않습니다') && t.includes('사람 검토에서 뺐고'));
// 검증 거래 블록: 후보의 상태와 샌드위치 수
const vs = R.random300_validated.verifier;
assert(t.includes(`샌드위치 후보는 ${vs.candidates}건(보류 ${vs.statuses.hold} · 아님 ${vs.statuses.not_sandwich})이고, 샌드위치로 본 것은 ${swCount('random300_validated')}건`));
// Base 후보는 상태·순서 간격·추정 조각으로 설명하고, 거래 해시는 싣지 않는다
assert.equal(R.base_1h.hits.length, R.base_1h.verifier.candidates);
for (const k of ['answer_set', 'base_1h', 'random300_validated']) for (const hit of R[k].hits) assert(!('tx' in hit) && !JSON.stringify(hit).includes('0x'), k);
for (const hit of R.base_1h.hits) assert(t.includes(`블록 ${hit.block.toLocaleString('ko-KR')}(${run(`SW_STATUS.${hit.status}`)}): 앞서 사기와 뒤따라 팔기 사이가 거래 ${hit.index_gap.toLocaleString('ko-KR')}개`));
assert(t.includes(`블록당 ${R.base_1h.segments_per_block.median.toLocaleString('ko-KR')}조각`));
ctx.b0 = Object.assign({}, R.base_1h, { hits: [] });
assert(!run('swBaseHitsHtml(b0, null)').includes('후보') && !run('swBaseHitsHtml(b0, null)').includes('Basescan'));
// 쉬운 말: 내부 코드명·미정의 값·전체 주소가 보이지 않는다 (64자 거래 해시는 허용)
assert(!/undefined|NaN|null|sandwich_front|backrun_adjacent|closed_round_trip|sandwich_validated|sandwich_unprofitable|profit_unknown|not_sandwich/.test(t));
assert(!/0x[0-9a-fA-F]{40}(?![0-9a-fA-F])/.test(html));
// 검증 거래 역할: 모르는 코드도 그대로 보이되 아는 코드는 한국어
assert(run("swValidatedHtml({blocks: 1, validated_check: {transactions: 2, roles: {backrun_arbitrage: 1, new_role: 1}}})").includes('백런 아비트라지'));
assert(run("swValidatedHtml({blocks: 1, validated_check: {transactions: 2, roles: {new_role: 1}}})").includes('new_role'));
assert(run('swValidatedHtml(undefined)').includes('확인하지 않았습니다'));
// 후보마다 순서 그래프 (접힘): 앞 → 피해자 → 뒤, 공격자 줄은 주황, 토큰은 기호, 그래프마다 화살촉 id 가 다르다
const eth = R.eth_1h, seqs = html.split('<details class="rules-d sw-seq"').slice(1);
assert.equal(seqs.length, eth.cases.length);
assert(t.includes(`이더리움 후보 ${eth.cases.length}건의 순서`));
seqs.forEach((g, i) => {
  const c = eth.cases[i];
  assert(g.includes('<svg') && g.includes('앞 거래 · 공격자') && g.includes('뒤 거래 · 공격자') && g.includes('피해자 1'), i);
  assert.equal((g.match(/>원문 ↗</g) || []).length, Math.min(c.legs.filter(l => l.role === 'victim').length, 3) + 2, i);
  assert(g.includes(`etherscan.io/tx/${c.legs[0].tx}`), i);
});
const ids = [...html.matchAll(/<marker id="([^"]+)"/g)].map(m => m[1]);
assert.equal(new Set(ids).size, ids.length);
const known = eth.cases.filter(c => c.legs.every(l => (eth.tokens[l.token_in] || {}).decimals != null && (eth.tokens[l.token_out] || {}).decimals != null));
assert(known.length >= 57);
assert(seqs[eth.cases.indexOf(known[0])].includes(`>${eth.tokens[known[0].legs[0].token_in].symbol}<`));
assert(!seqs[eth.cases.indexOf(known[0])].includes('원시 단위'));
console.log('test_sandwich.js ok');
