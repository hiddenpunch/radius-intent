/* Offline regression for #/evidence (69-evidence.js): pure functions and render with the actual direct_evidence.json. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const direct = read('direct_evidence.json');
const screen = read('screen_review.json');
const source = fs.readFileSync(path.join(__dirname, 'app/js/67-screen.js'), 'utf8') + fs.readFileSync(path.join(__dirname, 'app/js/69-evidence.js'), 'utf8');
const main = { innerHTML: '', addEventListener() {} };
function context(D) {
  const ctx = { D, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
    short: s => s.slice(0, 6) + '…' + s.slice(-4), scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'),
    pct: v => Math.round(v * 100) + '%', identicon: () => '', icGrid: '', route: {}, location: {}, $: () => main, $$: () => [] };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  return ctx;
}
const ctx = context({ screen, direct });
const run = s => vm.runInContext(s, ctx);
const plain = x => JSON.parse(JSON.stringify(x));  // vm 안에서 만든 객체는 프로토타입이 달라 deepEqual 전에 평탄화
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');

// 사유 코드는 쉬운 말로, 모르는 코드는 그대로
assert.equal(run("deReason('no_token_movement')"), '토큰 이동 없음');
assert.equal(run("deReason('net_profit:pending')"), '순수익: 확인 대기');
assert.equal(run("deReason('same_asset_quantity:not_met')"), '같은 자산·수량: 미충족');
assert.equal(run("deReason('something_new')"), 'something_new');
assert.equal(run("dePct(0.1234)"), '12.3%');
assert(run("dePct(null)").includes('미관측'));
// 7개 근거 설명은 데이터의 근거 목록과 1:1
assert.deepEqual(direct.gates, plain(Object.keys(run('DE_GATE_TEXT'))));
assert.deepEqual(direct.gates, plain(Object.keys(run('DE_GATE_NAME'))));
// 순환: 출발 토큰 → 스왑마다 받은 토큰
const ep = Object.values(direct.addresses).flatMap(a => a.episodes)[0];
ctx.ep = ep;
const toks = plain(run('deCycleTokens(ep)'));
assert.equal(toks.length, ep.cycle.legs.length + 1);
assert.equal(toks[0], ep.cycle.start_token);
assert.equal(toks.at(-1), ep.cycle.start_token);   // 닫힌 순환
// 순이익 표시: 소수 자릿수를 알면 단위와 함께, 모르면 원시 단위
ctx.m1 = JSON.parse(JSON.stringify(ep)); ctx.m1.money = { unit: 'USDC', decimals: 6, gain: '0.058276', gas: '0.018498', net: '0.039778', gas_eth: '0.000007892536' };
assert.deepEqual(plain(run('deMoney(m1)')), { gain: '0.058276 USDC', gas: '0.018498 USDC', net: '0.039778 USDC', gasEth: '0.000007892536 ETH' });
ctx.m1.money = { unit: 'X', decimals: null, gain: '58276', gas: null, net: '39778', gas_eth: null };
const mm = run('deMoney(m1)');
assert(mm.gain.includes('58276') && mm.gain.includes('원시 단위') && mm.gas.includes('미관측') && mm.gasEth.includes('미관측'));
// 결과 표 줄: 대상별 + 합계, 개수는 JSON 값 그대로
const rows = run("deRunRows(D.direct.runs.known_arb5, '알려진 5개')");
assert.equal(rows.length, 1 + direct.runs.known_arb5.targets.length);
assert(rows[0].includes(`>${direct.runs.known_arb5.transactions}<`) || rows[0].includes(Number(direct.runs.known_arb5.transactions).toLocaleString('ko-KR')));
for (const t of direct.runs.known_arb5.targets) assert(rows.some(r => r.includes(t.label.replace(/^(\w+):/, '$1 '))));
// 정답셋 평가: 없으면 '예비 라벨 작업 중', 있으면 값을 그대로
assert(run('deEvalHtml(undefined)').includes('예비 라벨 작업 중'));
assert(run('deEvalHtml(null)').includes('예비 라벨 작업 중'));
ctx.ev = { labels_source: '담당자 2인 라벨', n: 184, by_stratum: { S1: { n: 150 }, S2: { n: 34 } },
  confusion: { arbitrage: { validated: 40, hold: 5, not_arbitrage: 1 }, not_arbitrage: { validated: 2, hold: 30, not_arbitrage: 106 } },
  precision: 0.952, recall: 0.870, hold_rate: 0.2, ci: { precision: [0.84, 0.99] }, notes: '예비' };
const eh = run('deEvalHtml(ev)'), et = eh.replace(/<[^>]+>/g, '');
assert(et.includes('라벨 출처 담당자 2인 라벨') && et.includes('라벨 184건'));
assert(et.includes('정밀도95.2%') && et.includes('재현율87%') && et.includes('보류 비율20%'));
assert(et.includes('95% 구간 84% ~ 99%'));
assert(et.includes('arbitrage') && et.includes('106') && et.includes('S1') && et.includes('예비'));
assert(!eh.includes('undefined') && !eh.includes('NaN'));
ctx.ev2 = { labels_source: 'x', n: 0, by_stratum: {}, confusion: {}, precision: null, recall: null, hold_rate: null, ci: {}, notes: '' };
assert(!run('deEvalHtml(ev2)').includes('NaN') && run('deEvalHtml(ev2)').includes('미관측'));

// 페이지: 정답셋 없음 → 예비 라벨 작업 중, 7개 근거, 결과 표, 단계 변화 9개
run('renderEvidence()');
let t = text();
assert(t.includes('직접 근거 검증기'));
for (const g of direct.gates) assert(t.includes(run('DE_GATE_TEXT')[g]), g);
for (const s of ['아비트라지 검증', '청산', 'LP 회수', '보류', '비아비트라지']) assert(t.includes(s), s);
assert(t.includes('알려진 5개') && t.includes('대조군') && t.includes('무작위 300개'));
assert(t.includes('예비 라벨 작업 중'));
assert.equal((main.innerHTML.match(/data-href="#\/screen\/0x/g) || []).length, 9);
assert.equal(direct.stage_changes.length, 9);
assert(t.includes('단계가 바뀐 주소 9개'));
// 가린 주소만 보인다: 대조군·알려진 5개의 전체 주소(42자)는 화면에 없다
for (const run_ of Object.values(direct.runs)) for (const tg of run_.targets) assert(/0x[0-9a-f]{4}…[0-9a-f]{4}/.test(tg.label));
assert(!/0x[0-9a-f]{40}/.test(main.innerHTML.replace(/data-href="#\/screen\/0x[0-9a-f]{40}"/g, '')));
assert(!main.innerHTML.includes('undefined') && !main.innerHTML.includes('NaN'));
// 정답셋 평가 파일이 있으면 카드가 값을 보인다
const ctx2 = context({ screen, direct, answerEval: ctx.ev });
vm.runInContext('renderEvidence()', ctx2);
assert(text().includes('라벨 출처 담당자 2인 라벨') && !text().includes('예비 라벨 작업 중'));

// 주소 상세의 거래 근거: 검증된 거래가 있는 주소는 7개 근거, 없는 주소는 이유
const withEp = Object.entries(direct.addresses).find(([, a]) => a.episodes.length > 1);
ctx.sec = run(`deAddressSection('${withEp[0].toUpperCase().replace('0X', '0x')}')`);
assert(ctx.sec.includes(`tx:${withEp[1].episodes[0].tx}`));
assert.equal((ctx.sec.match(/class="flag k">충족/g) || []).length, 7 * withEp[1].episodes.length);
assert.equal((ctx.sec.match(/<details/g) || []).length, withEp[1].episodes.length);
assert(ctx.sec.includes(' open>') && (ctx.sec.match(/ open>/g) || []).length === 1);
// 일부만 충족한 에피소드는 미충족·확인 대기로 보인다
ctx.part = JSON.parse(JSON.stringify(withEp[1].episodes[0]));
ctx.part.gates[3].status = 'pending'; ctx.part.gates[4].status = 'not_met'; ctx.part.gates[6].status = 'alternative_observed';
const ph = run('deGatesHtml(part)');
assert(ph.includes('확인 대기') && ph.includes('미충족') && ph.includes('대안 정황 있음') && (ph.match(/>충족</g) || []).length === 4);
const none = Object.entries(direct.addresses).find(([, a]) => !a.episodes.length && a.counts.hold);
const nh = run(`deAddressSection('${none[0]}')`).replace(/<[^>]+>/g, '');
assert(nh.includes('아비트라지로 검증된 거래가 없습니다') && nh.includes(`보류 ${none[1].counts.hold}건의 주요 사유`));
assert.equal(run("deAddressSection('0x0000000000000000000000000000000000000000')"), '');
console.log('Evidence page, pure functions, address section and eval card passed');
