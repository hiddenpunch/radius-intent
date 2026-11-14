/* Offline regression for #/operators (74-operators.js): render with the actual operator_graph.json, patterns.json. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const operatorGraph = read('operator_graph.json');
const patterns = read('patterns.json');
const screen = read('screen_review.json');
const direct = read('direct_evidence.json');
const js = f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8');
const source = js('67-screen.js') + js('69-evidence.js') + js('74-operators.js');
const main = { innerHTML: '', addEventListener() {} };
function context(D) {
  const ctx = { D, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
    short: s => s.slice(0, 6) + '…' + s.slice(-4), scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: (v, d = 0) => Number(v).toLocaleString('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d }),
    pct: v => Math.round(v * 100) + '%', dur: s => `${Math.round(s)}초`, identicon: () => '', icGrid: '', route: {}, location: {}, $: () => main, $$: () => [] };
  vm.createContext(ctx);
  vm.runInContext(source, ctx);
  return ctx;
}
const ctx = context({ screen, direct, operatorGraph, patterns });
const run = s => vm.runInContext(s, ctx);
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');

// 공개 범위: 가린 주소는 링크 없이 그대로, 300개 주소는 주소 검사 결과로
assert.equal(run("opAddr('0x1234…abcd')").includes('href'), false);
const r300 = screen.addresses.find(a => patterns.addresses[a.address]).address;
assert(run(`opAddr('${r300}')`).includes(`#/screen/${r300}`));
assert(run("opTx('0x12345678…abcd')").includes('가림'));
// 근거 수준 표시는 확인/추정 두 가지
assert(run("opLevel('confirmed')").includes('확인'));
assert(run("opLevel('inferred')").includes('추정'));
// 지표 값 표시
assert.equal(run("opVal('out_hhi', 0.5)"), '0.50');
assert.equal(run("opVal('call_top_share', 0.5)"), '50%');
assert.equal(run("opVal('fan_out', 3)"), '3곳');
assert.equal(run("opVal('token_kinds', 3)"), '3종');
assert(run("opVal('path_reuse', null)").includes('값 없음'));

// 전체 화면
run('renderOperators()');
const t = text();
assert(t.includes('운영 주체 · 행동 패턴'));
assert(t.includes('같은 운영자라고 확정하지 않습니다'));
assert(t.includes(`운영 주체 후보 ${operatorGraph.clusters.length}개`));
const withheld = operatorGraph.withheld || { clusters: 0, inferred: {} };
const wInf = Object.values(withheld.inferred).reduce((s, n) => s + n, 0);
assert(t.includes(`추정 관계 ${operatorGraph.inferred.length + wInf}개`));
if (wInf) assert(t.includes(`${wInf}개는 공개 범위 때문에 목록에서 뺌`));
for (const c of operatorGraph.clusters) assert(t.includes(c.id));
// 기업 제공 봇 사례: 호출 수가 JSON 그대로, 주소는 가린 것만
const c = operatorGraph.case;
for (const r of c.callers.filter(r => r.group === 'known_arb5')) assert(t.includes(Number(r.calls).toLocaleString('ko-KR')));
assert(c.callers.every(r => /…/.test(r.id)) && /…/.test(c.contract));
assert(t.includes(c.contract));
assert(t.includes(c.cluster ? `운영 주체 후보 ${c.cluster}` : '확인 간선과 규칙으로는 묶이지 않았습니다'));
// 가린 사례 표: 시각은 날짜까지만, 자금원은 이름만 (가린 주소 되찾기 방지), 0 주소 제외 비중과 전체 송신 비중을 함께
assert(c.callers.every(r => r.funded_on == null || /^\d{4}-\d\d-\d\d$/.test(r.funded_on)));
assert(!/T\d\d:\d\d/.test(JSON.stringify(c)));
assert(c.callers.every(r => r.first_funder == null || /^자금원 \d+$/.test(r.first_funder) || c.callers.some(x => x.id === r.first_funder)));
assert(t.includes('0 주소로 보낸 송신을 뺀 비중') && t.includes('전체 송신 기준'));
// 점선 테두리(같은 컨트랙트 추정 묶음)는 묶음에 든 행 수만큼만
const sharedG = (c.inferred || []).find(g => g.kind === 'shared_contract' && !g.withheld);
if (sharedG) assert.equal(c.callers.filter(r => r.in_shared).length, sharedG.size);
assert(t.includes(`같은 컨트랙트를 주로 호출 (${c.callers.filter(r => r.in_shared).length}개)`));
for (const r of c.callers.filter(r => r.group === 'known_arb5' && r.share_all != null)) assert(t.includes(`${(r.share_all * 100).toFixed(1)}%`));
if (c.hour_baseline) assert(t.includes('하루 내내 도는 봇끼리는 이 지표로 잘 구분되지 않습니다'));
if ((c.inferred || []).some(g => g.withheld)) assert(t.includes('공개 범위 때문에 화면 데이터에 싣지 않았습니다'));
assert(t.includes(`수집 때 새 RPC 요청 ${Number(operatorGraph.meta.collection_requests).toLocaleString('ko-KR')}건`));
// 패턴 표: 상위 이상 주소와 이유, 기업 제공·대조군 줄
assert(t.includes(`이상 점수 상위 ${patterns.top.length}개`));
const top1 = patterns.addresses[patterns.top[0]];
assert(t.includes(top1.score.toFixed(2)));
for (const r of patterns.others) assert(t.includes(r.id));
// 가린 주소 행에는 관측 구간 시각이 없다
for (const [k, r] of Object.entries(patterns.addresses)) if (/…/.test(k)) assert.equal(r.window, null);
assert(patterns.others.every(r => r.window == null));
assert(t.includes('위험·불법·아비트라지 판정이 아닙니다'));

// 주소 상세 '행동 패턴' 구역
const sec = run(`opPatternSection('${r300}')`).replace(/<[^>]+>/g, '');
assert(sec.includes('행동 패턴') && sec.includes('이상 점수') && sec.includes('반복 경로') && sec.includes('자금 흐름 모양'));
assert(sec.includes(`${patterns.addresses[r300].rank}위`));
assert.equal(run("opPatternSection('0xabcdefabcdefabcdefabcdefabcdefabcdef0123')"), '');
// 대조군(300개 안이지만 가린 주소로 저장)도 상세에서 찾는다
const masked = Object.keys(patterns.addresses).find(k => /…/.test(k));
if (masked) {
  const full = screen.addresses.map(a => a.address).find(a => a.slice(0, 6) + '…' + a.slice(-4) === masked);
  assert(full && run(`opPatternSection('${full}')`).includes('행동 패턴'));
}
// 데이터가 없으면 구역 없음
const empty = context({ screen, direct, operatorGraph: null, patterns: null });
assert.equal(vm.runInContext(`opPatternSection('${r300}')`, empty), '');
console.log('test_operators.js: ok');
