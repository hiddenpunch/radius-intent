/* Offline regression for #/model (73-model.js): helpers and render with the actual model_compare.json. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const model = JSON.parse(fs.readFileSync(path.join(__dirname, 'model_compare.json'), 'utf8'));
const source = fs.readFileSync(path.join(__dirname, 'app/js/73-model.js'), 'utf8');
const main = { innerHTML: '', addEventListener() {} };
const ctx = { D: { model }, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
  nf: v => Number(v).toLocaleString('ko-KR'), icGrid: '', $: () => main, $$: () => [] };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);

// 비율·구간 표시
assert.equal(run('mcPct(0.8734)'), '87.3%');
assert.equal(run('mcPct(null)'), '-');
assert.equal(run('mcCi([0.9229, 1])'), '92.3% ~ 100%');
assert.equal(run('mcCi(null)'), '-');
assert(run('mcRatio({k: 46, n: 46, value: 1, ci: [0.9229, 1]})').startsWith('46/46 · 100%'));
assert(run('mcRatio({k: 0, n: 0, value: null, ci: null})').includes('-'));

// 방법·부분집합 이름이 데이터의 키와 1:1
for (const k of Object.keys(model.subsets.answer_set.methods)) assert(run('MC_METHOD_ORDER').includes(k), k);
for (const k of Object.keys(model.subsets)) assert(run('MC_SUBSET_ORDER').includes(k));
for (const k of Object.keys(model.subsets.answer_set.pairs)) assert(run(`MC_PAIR['${k}']`));

// 화면: JSON 숫자를 그대로, 정직성 문구 포함, 전체 주소·해시 없음
run('renderModel()');
const html = main.innerHTML, text = html.replace(/<[^>]+>/g, '');
const a = model.subsets.answer_set.methods;
assert(text.includes('규칙 vs 학습 모델') && text.includes('예비 라벨, 사람 확인 전'));
assert(text.includes('예비 비교') && text.includes('AI 가 붙인 예비 라벨로 학습하고 채점한 예비 비교') && text.includes('성능을 주장하지 않습니다'));
assert(text.includes(`${a.v2.precision.k}/${a.v2.precision.n}`) && text.includes(`${a.v2.recall.k}/${a.v2.recall.n}`));
assert(text.includes(`${a.gbdt.precision.k}/${a.gbdt.precision.n}`) && text.includes(`${a.gbdt.recall.k}/${a.gbdt.recall.n}`));
assert(text.includes('특징 중요도') && text.includes('거래별 근거를 보여 주지 못하고'));
assert(text.includes(model.gbdt_implementation) && text.includes(model.logit_implementation));
assert(text.includes(`규칙과 모델이 갈린 거래 ${model.disagreements.length}건`));
// 한 줄 요약은 데이터의 판정 문구를 그대로 쓴다 (손으로 쓴 결론 없음)
const pv = model.subsets.answer_set.pairs.gbdt_vs_v2.verdict;
assert(text.includes(`예비 라벨 아비트라지 중 찾은 비율: ${pv.recall}`) && text.includes(`예비 라벨 일치(통과 중): ${pv.precision}`) && text.includes(`F1: ${pv.f1}`));
assert(text.includes(`규칙 ${a.v2.fp}건, 모델 ${a.gbdt.fp}건`));
if (model.gbdt_alt_implementation) assert(text.includes(model.gbdt_alt_implementation) && text.includes('GBDT 다른 구현'));
// 판정 실행 3개 모두 표시 이름이 있고, 1회차 뒤 규칙을 고친 사실이 한계에 있다
for (const d of model.disagreements) assert(run(`MC_RUN['${d.run}']`), d.run);
assert(text.includes('2차 1회차') && text.includes('F-08'));
for (const [cause, n] of Object.entries(model.disagreement_causes)) assert(text.includes(cause.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`)) || text.includes(cause), cause);
assert.equal((html.match(/<details/g) || []).length, Object.keys(model.disagreement_causes).length);
assert(!/0x[0-9a-fA-F]{40}/.test(html));
assert(!/0x[0-9a-fA-F]{64}/.test(html));
for (const d of model.disagreements) assert(html.includes(d.tx));
// F1 차이는 퍼센트포인트로 적고 부호를 붙인다 (+12% 가 아니라 +12%p)
assert.equal(run('mcPp(0.12)'), '+12%p');
assert.equal(run('mcPp(-0.013)'), '-1.3%p');
assert(text.includes('F1 차이 +') && text.includes('%p, 짝지은 부트스트랩'));
console.log('test_model.js ok');
