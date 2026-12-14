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
const ansEval = read('answer_set_eval.json');
ctx.ev = ansEval;
const eh = run('deEvalHtml(ev)'), et = eh.replace(/<[^>]+>/g, '');
assert(et.includes('예비 라벨, 사람 확인 전') && et.includes('사람 라벨 아님') && et.includes(`예비 라벨 표본 ${ansEval.n}건`));
assert(et.includes('예비 라벨 일치(통과 중)') && et.includes('예비 라벨도 아비트라지인 비율') && et.includes('성능이 아니라 AI 라벨과의 일치') && et.includes('150/150 · 100%') && et.includes('95% 구간 97.5% ~ 100%'));
assert(et.includes('46/71 · 64.8%') && et.includes('보류 비율48.4%') && et.includes('예비 라벨과 일치') && et.includes('95/95'));
assert(et.includes('S1') && et.includes('S2') && et.includes('검증기 보류'));
// 혼동표: S1 아비트라지 행은 검증 46 · 보류 24 · 아님 0, 아비트라지 아님 행은 보류 38 · 아님 41 (lp_redemption 라벨 포함)
const row = (name) => (eh.match(new RegExp(`<tr><td>[^<]*</td><td>${name}</td>(?:<td class="num"[^>]*>[^<]*</td>){3}</tr>`, 'g')) || []).map(r => r.replace(/<[^>]+>/g, ' ').trim().split(/\s+/).slice(-3).join(' '));
assert.deepEqual(row('아비트라지'), ['46 24 0', '0 1 0']);
assert.deepEqual(row('아비트라지 아님'), ['0 38 41', '0 25 8']);
// 보류 이유는 쉬운 한국어, 코드명은 보이지 않는다
assert(et.includes('해석하지 못한 풀 유형(Balancer V3, 공개 시장 등) 2건') && !/undecoded_|v4_hooked|native_eth_/.test(eh));
assert(et.includes('19개이고') && et.includes('2개는 검증된 거래가 하나도 없어') && et.includes('25개는 하한'));
assert(!eh.includes('undefined') && !eh.includes('NaN') && !/0x[0-9a-f]{40}/.test(eh));
ctx.ev2 = { labels_source: 'x', n: 0, by_stratum: {}, confusion: {}, precision: null, recall: null, hold_rate: null, ci: {}, notes: '' };
assert(!run('deEvalHtml(ev2)').includes('NaN') && run('deEvalHtml(ev2)').includes('미관측'));

// 페이지: 정답셋 없음 → 예비 라벨 작업 중, 7개 근거, 결과 표, 단계 변화 33개(v6 → v10), v9(검증기 v2) → v10(검증기 v3) 에서 바뀐 8개
run('renderEvidence()');
let t = text();
assert(t.includes('직접 근거 검증기'));
assert(t.includes(`고정 종료 블록 #${Number(direct.meta.to_block).toLocaleString('ko-KR')}`));  // 10진 정수 블록을 16진으로 읽지 않는다
for (const g of direct.gates) assert(t.includes(run('DE_GATE_TEXT')[g]), g);
for (const s of ['아비트라지 검증', '청산', 'LP 회수', '보류', '비아비트라지']) assert(t.includes(s), s);
assert(t.includes('알려진 5개') && t.includes('대조군') && t.includes('무작위 300개'));
assert(t.includes('예비 라벨 작업 중'));
assert.equal(direct.stage_changes.length, 33);
assert.equal(direct.version_changes.length, 8);
assert.equal((main.innerHTML.match(/data-href="#\/screen\/0x/g) || []).length, 33 + 8);
assert(t.includes('단계가 바뀐 주소 33개') && t.includes('지금(v10, 검증기 v3)') && t.includes('v9 → v10 에서 단계가 바뀐 주소 8개'));
// v2 → v3 절: 규칙 이름, 실행 표(이전 → 지금). v1 → v2 절: 규칙 이름 (정답셋 평가가 있으면 (a)/(b), 블라인드 2차)
assert(t.includes('검증기 v2 → v3') && t.includes('aerodrome_pool_fee') && t.includes('no_cycle_non_market_events') && t.includes('보류 v2 → v3'));
assert(t.includes('521 → 639') && t.includes('4,633 → 2,063') && t.includes('8,097 → 10,549') && t.includes('315 → 142'));
assert(t.includes('검증기 v1 → v2') && t.includes('eth_weth_one_asset') && t.includes('shared_helper_not_subject'));
assert(t.includes('검증기 v2 판단의 대조') && t.includes('예비 라벨 표본으로는 검증기 v3 를 아직 다시 재지 않았습니다'));
assert(!t.includes('라벨 있는 전체'));  // 정답셋 평가가 없으면 (a)/(b) 표도 없다
// 가린 주소만 보인다: 대조군·알려진 5개의 전체 주소(42자)는 화면에 없다
for (const run_ of Object.values(direct.runs)) for (const tg of run_.targets) assert(/0x[0-9a-f]{4}…[0-9a-f]{4}/.test(tg.label));
assert(!/0x[0-9a-f]{40}/.test(main.innerHTML.replace(/data-href="#\/screen\/0x[0-9a-f]{40}"/g, '')));
assert(!main.innerHTML.includes('undefined') && !main.innerHTML.includes('NaN'));
// 정답셋 평가 파일이 있으면 카드가 값을 보인다
const ctx2 = context({ screen, direct, answerEval: ansEval });
vm.runInContext('renderEvidence()', ctx2);
assert(text().includes('독립 판정 에이전트 라벨') && text().includes('예비 라벨, 사람 확인 전') && !text().includes('예비 라벨 작업 중'));
assert(text().includes('v2 · (a) 라벨 있는 전체') && text().includes('35/56 · 62.5%') && text().includes('46/71 · 64.8%'));
assert(text().includes('146/150 · 97.3%') && text().includes('1회차(147/150 · 98%)') && text().includes('그 3건은 지금 보류'));

// 주소 상세의 거래 근거: 검증된 거래가 있는 주소는 7개 근거, 없는 주소는 이유
const withEp = Object.entries(direct.addresses).find(([, a]) => a.episodes.length > 1);
ctx.sec = run(`deAddressSection('${withEp[0].toUpperCase().replace('0X', '0x')}')`);
assert(ctx.sec.includes(`tx:${withEp[1].episodes[0].tx}`));
assert.equal((ctx.sec.match(/class="flag k">충족/g) || []).length, 7 * withEp[1].episodes.length);
assert.equal((ctx.sec.match(/<details/g) || []).length, withEp[1].episodes.length);
assert(ctx.sec.includes(' open>') && (ctx.sec.match(/ open>/g) || []).length === 1);
// 처음 3건만 보이고 나머지는 숨긴 묶음 + '더 보기 (n건)' 버튼
if (withEp[1].episodes.length > 3) assert(ctx.sec.includes('<div hidden>') && ctx.sec.includes(`더 보기 (${withEp[1].episodes.length - 3}건)`));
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
