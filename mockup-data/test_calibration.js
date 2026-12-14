/* Offline regression for #/calibration (75-calibration.js): render with the actual calibration.json, values as stored. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const calib = JSON.parse(fs.readFileSync(path.join(__dirname, 'calibration.json'), 'utf8'));
const source = fs.readFileSync(path.join(__dirname, 'app/js/75-calibration.js'), 'utf8');
const main = { innerHTML: '' };
const ctx = { D: { calib }, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
  nf: (v, d = 0) => Number(v).toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d }), icGrid: '', $: () => main, $$: () => [] };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');

// 비율: 값이 없으면 '계산 안 됨', 있으면 소수 한 자리 %
assert(run('cbPct(null)').includes('계산 안 됨'));
assert.equal(run('cbPct(0.3333)'), '33.3%');
assert.equal(run("cbConfig({weights:{activity:1.5,concentration:0.5,alternating_trades:1},threshold:2})"), '활동 1.5 · 상대 집중 0.5 · 매매 교대 1 / 기준 2점');
// 지표 한 줄: TP·FP·TN·FN·보류를 그대로, 구간은 있을 때만
ctx.m = { tp: 2, fp: 0, tn: 1, fn: 8, abstain: 0, precision: 1, recall: 0.2, f1: 1 / 3, abstain_rate: 0, precision_ci: [0.3424, 1], recall_ci: null };
const row = run("cbMetricRow('x', m)").replace(/<[^>]+>/g, '|');
assert(row.includes('|2|') && row.includes('|8|') && row.includes('100%') && row.includes('95% 34.2~100%') && row.includes('33.3%'));

run('renderCalibration()');
const t = text(), r = calib.repro, c = calib.calibration;
// 검사 수와 허점 목록은 JSON 값 그대로
assert(t.includes(`검사 ${Number(r.total).toLocaleString('ko-KR')}개 중 ${Number(r.passed).toLocaleString('ko-KR')}개 통과`));
for (const h of r.holes) assert(t.includes(h.title.replace(/정답셋/g, '예비 라벨 표본')) && t.includes(`${h.passed}/${h.checks}`));
// 독립 재계산과 원래 함수 재실행을 나눠 적는다 (전체가 독립 재계산인 것처럼 쓰지 않음)
assert.equal(r.independent.checks + r.reused.checks, r.total);
assert.deepEqual(r.reused.categories, ['report']);
assert(t.includes(`이 중 ${Number(r.independent.checks).toLocaleString('ko-KR')}개`) && t.includes(`나머지 ${Number(r.reused.checks).toLocaleString('ko-KR')}개(보고서 검증기)는 원래 계산 함수를 다시 돌려`));
assert(t.includes('공통 구현 오류'));
// 시점 허점에는 실제 두 종료 블록과 허용 방향을 적는다
const snap = r.holes.find(h => h.id === 'snapshot');
assert(snap.note && t.includes(snap.note) && snap.note.includes(r.summary.time_points.direct_to_block.toLocaleString('en-US')));
assert(r.summary.time_points.direct_to_block <= r.summary.time_points.manifest_to_block);
assert.equal(r.holes.length, 8);
// 기존 결과 숫자 (다시 계산한 값)
assert(t.includes(`${r.summary.screen.arbitrage}개`) && t.includes(`${r.summary.direct.validated}건`));
assert(t.includes(`${r.summary.answer_set.v2.precision.join('/')} · ${r.summary.answer_set.v2.recall.join('/')}`));
// 보정: 결론과 이유, 사람 확인 라벨이 아니라는 문구
assert(t.includes(c.decision.apply ? '새 설정을 권합니다' : '현재 값을 유지합니다') && main.innerHTML.includes(ctx.esc(c.decision.reason)));
assert(t.includes('사람이 하나하나 확인한 라벨이 아니며'));
for (const s of c.sources) assert(main.innerHTML.includes(ctx.esc(s.name)));
// 라벨 주소는 모두 가려져 있다 (전체 42자 주소가 데이터와 화면 어디에도 없음)
assert(!/0x[0-9a-fA-F]{40}/.test(JSON.stringify(calib)));
assert(!/0x[0-9a-fA-F]{40}/.test(main.innerHTML));
for (const l of c.labels) assert(/^0x[0-9a-f]{4}…[0-9a-f]{4}$/.test(l.address));
// 단계 비교 표: 지금 값은 화면의 300개 결과와 같은 합
if (c.stages) {
  const sum = o => Object.values(o).reduce((a, b) => a + b, 0);
  assert.equal(sum(c.stages.current), 300);
  assert.equal(sum(c.stages.proposal), 300);
  assert.deepEqual(c.stages.current, c.stages.report_counts);
}
console.log('test_calibration.js ok');
