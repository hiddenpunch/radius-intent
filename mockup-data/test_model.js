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
assert.deepEqual(Object.keys(model.subsets.answer_set.methods).sort(), [...run('MC_METHOD_ORDER')].sort());
for (const k of Object.keys(model.subsets)) assert(run('MC_SUBSET_ORDER').includes(k));
for (const k of Object.keys(model.subsets.answer_set.pairs)) assert(run(`MC_PAIR['${k}']`));

// 화면: JSON 숫자를 그대로, 정직성 문구 포함, 전체 주소·해시 없음
run('renderModel()');
const html = main.innerHTML, text = html.replace(/<[^>]+>/g, '');
const a = model.subsets.answer_set.methods;
assert(text.includes('규칙 vs 학습 모델') && text.includes('예비 라벨, 사람 확인 전'));
assert(text.includes(`${a.v2.precision.k}/${a.v2.precision.n}`) && text.includes(`${a.v2.recall.k}/${a.v2.recall.n}`));
assert(text.includes(`${a.gbdt.precision.k}/${a.gbdt.precision.n}`) && text.includes(`${a.gbdt.recall.k}/${a.gbdt.recall.n}`));
assert(text.includes('특징 중요도') && text.includes('거래별 근거를 보여 주지 못하고'));
assert(text.includes(model.gbdt_implementation) && text.includes(model.logit_implementation));
assert(text.includes(`규칙과 모델이 갈린 거래 ${model.disagreements.length}건`));
for (const [cause, n] of Object.entries(model.disagreement_causes)) assert(text.includes(cause.replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`)) || text.includes(cause), cause);
assert.equal((html.match(/<details/g) || []).length, Object.keys(model.disagreement_causes).length);
assert(!/0x[0-9a-fA-F]{40}/.test(html));
assert(!/0x[0-9a-fA-F]{64}/.test(html));
for (const d of model.disagreements) assert(html.includes(d.tx));
console.log('test_model.js ok');
