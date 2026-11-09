/* Offline render regression: actual criteria data, missing evidence, all case kinds. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const criteria = JSON.parse(fs.readFileSync(path.join(__dirname, '../data-pipeline/criteria_case_results.json'), 'utf8'));
const source = fs.readFileSync(path.join(__dirname, 'app/js/65-criteria.js'), 'utf8');
const main = { innerHTML: '', addEventListener() {} };
const ctx = { D: { criteria }, document: {}, esc: s => String(s), short: s => s.slice(0, 10),
  scanTx: s => s, scanAddr: s => s, nf: String, kst: String, icTx: '', icGrid: '',
  secHead: () => '', route: {}, location: {}, $: () => main };
vm.createContext(ctx);
vm.runInContext(source, ctx);
vm.runInContext('for (const c of CASES) renderCriteriaCase(c); renderCriteriaList();', ctx);
assert(!main.innerHTML.includes('undefined'));
assert(main.innerHTML.includes('수치 조건 충족 · 근거 검사 남음'));
assert(main.innerHTML.includes('2개 중 1개 선택'));
vm.runInContext("const pokt = CASES.find(c => c.kind === 'cross_chain_seed'); renderCriteriaCase(pokt);", ctx);
assert(main.innerHTML.includes('대안 설명 검토: 검증 대기'));
assert(!main.innerHTML.includes('같은 자산: 검증 대기'));
assert(main.innerHTML.includes('연결 후보 비교'));
assert(main.innerHTML.includes('프록시 구현 확인 시점'));
assert(main.innerHTML.includes('Ethereum #26061689'));
assert(main.innerHTML.includes('Base #51818564'));
assert(main.innerHTML.includes('현재 구현 또는 구간 전체의 무변경을 뜻하지 않음'));
assert(main.innerHTML.includes('0x0384e7a82b7a9cf1788a782fdccc775bfc8c8105'));
assert(main.innerHTML.includes('148초'));
assert(main.innerHTML.includes('16초'));
assert(main.innerHTML.includes('더 가까운 후보 선택'));
assert(main.innerHTML.includes('0xcff89e1daee8cd7c56f755cf3bc1388d6cf76a078053881e3c5341cb4c3bfc21'));
// POKT: A 선택 → B 탈락 → 대안 설명 검토가 남아 보류, 한 화면에서.
const flow = main.innerHTML.slice(main.innerHTML.indexOf('판정 흐름'), main.innerHTML.indexOf('class="kpis"'));
const A = flow.indexOf('후보 A · Ethereum 0xddaace7d'), Bi = flow.indexOf('후보 B · Ethereum 0x88e0332d');
assert(A >= 0 && Bi > A);
assert(flow.slice(A, Bi).includes('선택됨'));
assert(flow.slice(Bi).indexOf('다른 후보가 더 가까워 탈락') < flow.slice(Bi).indexOf('남은 근거: 대안 설명 검토'));
assert(flow.includes('후보 A 선택은 실제 차익거래 확정이 아닙니다'));
assert(flow.includes('대안 설명 검토: 근거 검증 대기'));
assert(flow.includes('샌드위치·청산·다른 전략 같은 대안 설명을 검토한다'));
assert(!flow.includes('같은 자산:'));
// 보류 사유 = 통과로 확인되지 않은 조건과 같다.
vm.runInContext(`for (const c of CASES) {
  const want = Object.entries(c.decision.checks).filter(([k]) => ['fail', 'pending'].includes(chkState(c, k))).map(([k]) => k).sort();
  if (JSON.stringify(holdReasons(c).map(r => r.k).sort()) !== JSON.stringify(want)) throw new Error('hold reasons ' + c.case_id);
  if (holdReasons(c).length && !nextSteps(c).length) throw new Error('next steps ' + c.case_id);
}`, ctx);
vm.runInContext("renderCriteriaCase(CASES.find(c => c.kind === 'multi_swap_comparison'));", ctx);
assert(main.innerHTML.includes('연결 수량 차이: 수치 조건 미충족'));
assert(main.innerHTML.includes('서로 다른 시장에서 반대 매매: 근거 조건 미충족'));
assert(!main.innerHTML.includes('가격차 성분 비중: 수치'));  // 왕복 매칭 0이면 해당 없음, 보류 사유 아님
vm.runInContext(`const linkCase = JSON.parse(JSON.stringify(pokt)); linkCase.hashes = pokt.hashes;
  linkCase.observations.candidate_selection.candidates.forEach(x => { x.selected = false; x.selection_reason = 'ambiguous'; });
  linkCase.decision.checks.candidate_link = { value: null, passed: null }; renderCriteriaCase(linkCase);`, ctx);
assert(main.innerHTML.includes('복수 후보 연결: 엇갈려서 보류'));
assert(main.innerHTML.includes('선택된 후보가 없습니다'));
assert(!main.innerHTML.includes('선택됨'));
vm.runInContext(`linkCase.observations.candidate_selection.candidates[0].selected = true;
  linkCase.observations.candidate_selection.candidates[1].selection_reason = 'alternative_selected';
  linkCase.decision.checks.candidate_link = { value: false, passed: false }; renderCriteriaCase(linkCase);`, ctx);
assert(main.innerHTML.includes('복수 후보 연결: 다른 후보가 더 가까워 탈락'));
assert(main.innerHTML.includes('후보 B 선택은 실제 차익거래 확정이 아닙니다'));
assert(main.innerHTML.includes('선택된 다른 후보 쪽 연결을 기준으로'));
vm.runInContext(`pokt.decision.checks.same_asset = { value: null, passed: null };
  pokt.observations.same_asset_verification.same_asset = null;
  renderCriteriaCase(pokt);`, ctx);
assert(main.innerHTML.includes('같은 자산: 검증 대기'));
vm.runInContext(`pokt.observations.same_asset_verification.proxy_history.status = 'pending';
  pokt.observations.same_asset_verification.proxy_history.runtime_equal_at_observed_blocks.adapter = false;
  renderCriteriaCase(pokt);`, ctx);
assert(main.innerHTML.includes('일부 조회 검증 대기'));
assert(main.innerHTML.includes('구현 코드 일치 미확인'));
vm.runInContext(`for (const [k, v] of evidenceChecks(pokt)) v.passed = true;
  pokt.decision.status = 'arbitrage_candidate'; renderCriteriaCase(pokt);`, ctx);
assert(!main.innerHTML.includes('수치 조건 충족 · 근거 검사 남음'));
// 연결 거래 표: 시각(UTC)·블록·원문 로그(로그 인덱스와 전송·스왑 수량). 입력 기록이 없으면 미관측.
const legsOf = h => h.slice(h.indexOf('연결한 거래와 역할'), h.indexOf('</table>', h.indexOf('연결한 거래와 역할')));
vm.runInContext('renderCriteriaCase(CASES[0])', ctx);
let legs = legsOf(main.innerHTML);
assert(legs.includes('<th>시각 (UTC)</th>') && legs.includes('<th>블록</th>'));
assert(legs.includes('내용 <span class="muted">미관측</span>'));   // 이 컨텍스트에는 증거 DB 기록이 없다
assert(legs.includes('<td class="num"><span class="muted">미관측</span></td>'));
const inputs = JSON.parse(fs.readFileSync(path.join(__dirname, '../data-pipeline/criteria_case_inputs.json'), 'utf8'));
const ctx2 = { ...ctx, D: { criteria: JSON.parse(JSON.stringify(criteria)), criteriaInputs: { transactions: inputs.transactions, transfers: inputs.transfers, swaps: inputs.swaps } }, nf: v => Number(v).toLocaleString('ko-KR') };
vm.createContext(ctx2);
vm.runInContext(source, ctx2);
vm.runInContext('CASES.forEach((c, i) => { renderCriteriaCase(c); globalThis["legs" + i] = $().innerHTML; })', ctx2);
criteria.cases.forEach((c, i) => {
  legs = legsOf(ctx2['legs' + i]);
  assert(!legs.includes('미관측'), c.case_id);
  for (const l of c.legs) {
    const t = inputs.transactions.find(x => x.chain_id === l.chain_id && x.hash === l.tx_hash);
    assert(legs.includes(`#${t.block_number.toLocaleString('ko-KR')}`), c.case_id);
    assert(legs.includes(`${new Date(l.time * 1000).toISOString().slice(0, 19).replace('T', ' ')} UTC`), c.case_id);
    for (const li of l.source_log_indices) assert(legs.includes(`로그 #${li} · `), `${c.case_id} ${li}`);
  }
});
const poktLegs = legsOf(ctx2['legs' + criteria.cases.findIndex(c => c.kind === 'cross_chain_seed')]);
assert(poktLegs.includes('로그 #1086 · Transfer'));
assert(legsOf(ctx2.legs0).includes('로그 #296 · Swap'));
assert(!ctx2.legs0.includes('undefined') && !ctx2.legs0.includes('NaN'));
console.log('Criteria list, all 7 details, comparison and pending/confirmed states passed');
