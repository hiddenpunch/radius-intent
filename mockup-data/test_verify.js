/* #/verify: 일치 판정 로직, 실제 데이터 대조 결과, 불일치 표시, 렌더 회귀 (오프라인). */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const verify = read('verify_expected.json');
const criteria = read('../data-pipeline/criteria_case_results.json');
const inputs = read('../data-pipeline/criteria_case_inputs.json');
const screen = read('screen_review.json');
const source = fs.readFileSync(path.join(__dirname, 'app/js/68-verify.js'), 'utf8');
const main = { innerHTML: '' };
const html = () => main.innerHTML, text = () => main.innerHTML.replace(/<[^>]+>/g, '');
function context(D) {
  const ctx = { D, document: { title: '', getElementById: () => null }, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
    short: s => s ? s.slice(0, 6) + '…' + s.slice(-4) : '', nf: v => Number(v).toLocaleString('ko-KR'), icGrid: '', $: () => main, setTimeout: () => {},
    CASES: D.criteria.cases.map((c, i) => ({ ...c, i })) };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  return ctx;
}
const D = { verify, criteria, screen, criteriaInputs: { transactions: inputs.transactions, transfers: inputs.transfers } };
const ctx = context(D);
const run = s => vm.runInContext(s, ctx);

// (iv) 일치 판정 로직
const m = (spec, e, v) => run(`vfMatch(${JSON.stringify(spec)}, ${JSON.stringify(e)}, ${v === undefined ? 'undefined' : JSON.stringify(v)})`);
assert.equal(m({ cmp: 'frac' }, '1/2', '2/4'), true);               // 같은 유리수, 다른 표기
assert.equal(m({ cmp: 'frac' }, '15203', 15203), true);
assert.equal(m({ cmp: 'frac' }, '0.35', '7/20'), true);
assert.equal(m({ cmp: 'frac' }, '26571/7601526571', '26571/7601526572'), false); // 분모 1 차이도 잡는다
const big = '3488238785458620561167728172118940176107666917473759/1900381642750000000000000000000000000000000000000000000';
assert.equal(m({ cmp: 'frac' }, big, big), true);
assert.equal(m({ cmp: 'frac' }, big, big.replace(/9\//, '8/')), false); // 부동소수로는 못 가르는 차이
assert.equal(m({ cmp: 'frac' }, null, null), true);
assert.equal(m({ cmp: 'frac' }, null, '0'), false);                  // 값 없음은 0 이 아니다
assert.equal(m({ cmp: 'frac' }, '0', null), false);
assert.equal(m({ cmp: 'frac' }, '1', undefined), false);              // 시스템 출력에 없음
assert.equal(m({ cmp: 'eq' }, null, undefined), false);
assert.equal(m({ cmp: 'tol', tol: 1e-9 }, 0.9244281018378733, 0.9244281018378735), true);
assert.equal(m({ cmp: 'tol', tol: 1e-9 }, 0.92, 0.921), false);
assert.equal(m({ cmp: 'tol', tol: 1e-9 }, 1, '1'), false);            // 문자열 숫자는 통과시키지 않는다
assert.equal(m({ cmp: 'set' }, ['b', 'a'], ['a', 'b']), true);
assert.equal(m({ cmp: 'set' }, ['a'], ['a', 'b']), false);
assert.equal(m({ cmp: 'eq' }, { x: 1, y: [1, 2] }, { y: [1, 2], x: 1 }), true);
assert.equal(m({ cmp: 'eq' }, 'hold', 'arbitrage_candidate'), false);
assert.equal(m({ cmp: 'eq' }, false, 0), false);
// 경로: 선택자, 다중 조건, 부분 문자열, 없는 값은 undefined, 두 개 이상 걸리면 undefined
const doc = { a: [{ k: 'x', n: 1, v: null, t: [[1, '0xabc']] }, { k: 'y', n: 1, v: 2 }] };
const g = p => run(`vfGet(${JSON.stringify(doc)}, ${JSON.stringify(p)})`);
assert.equal(g('/a/[k=x]/v'), null);
assert.equal(g('/a/[k=y,n=1]/v'), 2);
assert.equal(g('/a/[t*=0xabc]/k'), 'x');
assert.equal(g('/a/[n=1]/v'), undefined);
assert.equal(g('/a/[k=z]/v'), undefined);
assert.equal(g('/a/0/missing'), undefined);
assert.equal(g('/a/1/k'), 'y');
assert.equal(run(`vfSystem({ src: 'criteria', sum_paths: ['/x', '/y'] }, '')`), undefined);
run(`VF_SRC.tmp = { x: '1/3', y: '1/6', z: null }`);
assert.equal(run(`vfSystem({ src: 'tmp', sum_paths: ['/x', '/y'] }, '')`), '1/2');
assert.equal(run(`vfSystem({ src: 'tmp', sum_paths: ['/x', '/z'] }, '')`), undefined);

// 실제 데이터: 모든 경로가 시스템 출력에서 찾아지고, 지금은 전부 일치
const res = run('VF_RES');
for (const r of res) {
  if (r.status === 'excluded') { assert(r.c.reason.length > 10); continue; }
  for (const x of r.items) for (const f of x.fields) assert.notEqual(f.v, undefined, `${r.c.id} ${x.it.key} ${f.s.name}`);
}
const sum = run('vfSummary()');
assert.deepEqual({ ...sum }, { total: verify.checks.length, checked: verify.checks.length - 3, match: verify.checks.length - 3, mismatch: 0, excluded: 3 });
const byId = Object.fromEntries(res.map(r => [r.c.id, r]));
for (const id of ['a.pokt.candidate_a', 'a.pokt.candidate_b', 'a.pokt.no_double_link', 'b.pokt.pnl', 'c.thresholds', 'c.rest', 'd.hold.pokt', 'd.pending_addresses', 'e.pokt.buy_a', 'e.pokt.sell', 'e.pokt.buy_b'])
  assert.equal(byId[id].status, 'match', id);
assert.equal(byId['c.rest'].items.length, 290);
assert.equal(res.filter(r => /^c\.rep\./.test(r.c.id)).length, 10);
assert.equal(byId['d.pending_addresses'].items.length, screen.addresses.filter(a => a.group === 'pending_data').length);
const exp = id => byId[id].items[0].it.expected;
assert.equal(exp('a.pokt.candidate_a').interval, 16);
assert.equal(exp('a.pokt.candidate_b').interval, 148);
assert.equal(exp('a.pokt.candidate_a').selected, true);
assert.equal(exp('a.pokt.candidate_b').reason, 'alternative_selected');
assert.equal(exp('a.pokt.no_double_link').selected_count, 1);
assert.equal(exp('b.pokt.pnl').sum, exp('b.pokt.pnl').gross);
for (const r of res.filter(r => /^d\.hold\./.test(r.c.id))) {
  assert.equal(r.items[0].it.expected.status, 'hold');
  assert(r.items[0].it.expected.pending.length + r.items[0].it.expected.failed.length > 0, r.c.id); // 보류 사유가 비어 있지 않다
}

// 렌더: 요약·표·안내 문구, undefined/NaN 없음
run('renderVerify()');
let t = text();
assert(t.includes(`검사 ${sum.checked}개 중 ${sum.match}개 일치`));
for (const h of ['기능', '사례', '기대값 (별도 계산)', '시스템 출력', '일치', '계산 방법']) assert(t.includes(h), h);
assert(t.includes('이 검증은 구현이 규칙대로 동작하는지 확인하는 것이며, 실제 차익거래 전략이 맞는지(정답)는 담당자 라벨 확보 후 따로 평가합니다.'));
assert(t.includes('원본 미보유'));
assert(!html().includes('undefined') && !html().includes('NaN'));
assert.equal((html().match(/<tr id="vf-/g) || []).length, verify.checks.length);
assert(html().includes(`href="#/criteria/${criteria.cases.findIndex(c => c.kind === 'cross_chain_seed')}"`));
// 사례·주소로 좁히기
const pokt = criteria.cases.find(c => c.kind === 'cross_chain_seed').case_id;
run(`renderVerify(${JSON.stringify(pokt)})`);
assert(text().includes('관련 검사'));
assert.equal((html().match(/<tr id="vf-/g) || []).length, res.filter(r => r.c.refs.includes(pokt)).length);
const one = byId['c.rest'].items[5].it.key;
run(`renderVerify(${JSON.stringify(one)})`);
assert(html().includes(`주소 <span class="mono">${one}</span>`));

// 불일치는 숨기지 않는다: 시스템 출력 하나를 바꾸면 불일치로 세고 차이를 보여준다
const broken = JSON.parse(JSON.stringify(D));
const victim = broken.screen.addresses.find(a => a.address === one);
victim.group = victim.group === 'insufficient' ? 'automation_suspect' : 'insufficient';
broken.criteria.cases.find(c => c.kind === 'cross_chain_seed').metrics.time_pnl = '1/1000000';
const bctx = context(broken);
const bsum = vm.runInContext('vfSummary()', bctx);
assert(bsum.mismatch >= 2, JSON.stringify(bsum));
assert.equal(vm.runInContext(`VF_RES.find(r => r.c.id === 'b.pokt.pnl').status`, bctx), 'mismatch'); // 성분 합도 총손익과 어긋남
assert.equal(vm.runInContext(`VF_RES.find(r => r.c.id === 'b.pokt.pnl').items[0].fields.find(f => f.s.name === 'sum').ok`, bctx), false);
assert.equal(vm.runInContext(`VF_RES.find(r => r.c.id === 'c.rest').okItems`, bctx), 289);
vm.runInContext('renderVerify()', bctx);
t = text();
assert(t.includes('불일치'));
assert(t.includes('차이 1건'));
assert(t.includes('단계: 기대'));
assert(t.includes('시간 경과 성분 (ETH): 기대'));
assert(!html().includes('undefined') && !html().includes('NaN'));
// 시스템 출력이 아예 없으면 '시스템 출력에 없음'으로 불일치
const gone = JSON.parse(JSON.stringify(D));
delete gone.criteria.cases.find(c => c.kind === 'cross_chain_seed').observations.candidate_selection;
const gctx = context(gone);
assert.equal(vm.runInContext(`VF_RES.find(r => r.c.id === 'a.pokt.candidate_a').status`, gctx), 'mismatch');
vm.runInContext('renderVerify()', gctx);
assert(main.innerHTML.includes('시스템 출력에 없음'));
console.log(`Verify logic, ${sum.checked} matched checks (${sum.excluded} excluded), filters and mismatch rendering passed`);
