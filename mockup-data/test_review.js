/* Offline regression for #/review (76-review.js): review_items.json stays free of verifier status, layer and model score;
   the item screen shows the program's suggestion (review_suggestions.json: status, 7 gates, reasons, cycle) and the evidence graph
   without pre-selecting a label; input checks, server / no-server paths with a fake fetch and localStorage. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const review = JSON.parse(fs.readFileSync(path.join(__dirname, 'review_items.json'), 'utf8'));
const orig = JSON.parse(JSON.stringify(review));   // 76-review.js 가 읽으면서 번호(n)를 화면 순서로 다시 붙인다 (같은 객체). 옛 번호는 여기서 본다
const byOld = n => review.items.find(x => x.id === orig.items.find(o => o.n === n).id);
const suggestions = JSON.parse(fs.readFileSync(path.join(__dirname, 'review_suggestions.json'), 'utf8'));
// 건수는 자료에서 센다 (제안이 바뀌어도 단언이 깨지지 않게): 먼저 볼 것(아비트라지 제안) NF 건, 선택 NR 건, 제안 상태별 건수
const NF = review.items.filter(x => suggestions.items[x.tx].status === 'arbitrage_validated').length, NR = review.items.filter(x => !x.excluded).length - NF, SC = {};
review.items.filter(x => !x.excluded).forEach(x => { const st = suggestions.items[x.tx].status; SC[st] = (SC[st] || 0) + 1; });
const NN = n => `R${String(n).padStart(2, '0')}`;
const evidence = fs.readFileSync(path.join(__dirname, 'app/js/69-evidence.js'), 'utf8');   // DE_GATE_*, deReason 재사용
const graph = fs.readFileSync(path.join(__dirname, 'app/js/05-flow-graph.js'), 'utf8');   // rvGraphHtml·rvMoveGraphHtml (공통 그래프)
const source = fs.readFileSync(path.join(__dirname, 'app/js/76-review.js'), 'utf8');

const els = {};
const elem = id => els[id] || (els[id] = { id, value: '', checked: false, textContent: '', innerHTML: '', listeners: {}, addEventListener(ev, fn) { this.listeners[ev] = fn; } });
const main = elem('#main');
let store = {}, replies = [], requests = [], routed = 0, toasts = [], savedReqs = 0, savedReply = new Error('no server');   // /api/review/saved 는 따로 센다(replies 를 쓰지 않음)
const ctx = {
  D: { review, reviewSuggestions: suggestions }, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), short: s => s.slice(0, 6) + '…' + s.slice(-4),
  scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'), icTx: '', icGrid: '',
  toast: m => toasts.push(m), route: Object.assign(() => { routed++; }, { keepScroll: false }), location: { protocol: 'https:', hash: '' },
  localStorage: { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } },
  document: { title: '' }, $: s => elem(s), $$: () => [],
  fetch: (url, opt) => { if (url === '/api/review/saved') { savedReqs++; return savedReply instanceof Error ? Promise.reject(savedReply) : Promise.resolve({ status: savedReply[0], json: () => Promise.resolve(savedReply[1]) }); }
    requests.push([url, opt]); const r = replies.shift() ?? new Error('no server'); return r instanceof Error ? Promise.reject(r) : Promise.resolve({ status: r[0], json: () => Promise.resolve(r[1]) }); },
};
vm.createContext(ctx);
vm.runInContext(graph, ctx);
vm.runInContext(evidence, ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const text = h => h.replace(/<[^>]+>/g, '');
const tick = () => new Promise(r => setTimeout(r, 0));

(async () => {
  // 수량: 자르지 않은 소수, 자릿수 모르면 원시 단위
  assert.equal(run("rvUnits('1500000', 6)"), '1.5');
  assert.equal(run("rvUnits('1234567', 0)"), '1,234,567');
  assert.equal(run("rvUnits('5', 18)"), '0.000000000000000005');
  assert.equal(run("rvUnits('-1234500', 3)"), '-1,234.5');
  assert(run("rvUnits('77', null)").includes('원시 단위'));

  // 입력 검사: 서버(review_labels.validate)와 같은 규칙
  assert.equal(run("rvCheck({label: '', labeler: 'a'})"), '라벨을 하나 고르세요.');
  assert(run("rvCheck({label: 'unclear', note: '  ', labeler: 'a'})").includes('이유'));
  assert(run("rvCheck({label: 'arbitrage', note: 'x'.repeat(501), labeler: 'a'})").includes('500자'));
  assert(run("rvCheck({label: 'arbitrage', labeler: ' '})").includes('이름'));
  assert(run("rvCheck({label: 'arbitrage', labeler: 'x'.repeat(41)})").includes('이름'));
  assert.equal(run("rvCheck({label: 'lp_redemption', labeler: '정'})"), null);
  assert(run("rvCheck({label: 'arbitrage', note: 'a\\x01b', labeler: '정'})").includes('쓸 수 없는 글자'));
  assert(run("rvCheck({label: 'arbitrage', note: '짝 없는 \\ud800', labeler: '정'})").includes('쓸 수 없는 글자'));
  assert(run("rvCheck({label: 'arbitrage', labeler: '정\\t아'})").includes('이름'));   // 서버도 탭을 받지 않는다
  assert.equal(run("rvCheck({label: 'arbitrage', note: '첫 줄\\n둘째\\t칸', labeler: '정'})"), null);
  assert.deepEqual(Object.keys(run('RV_LABEL')), review.labels);

  // 제외: 제안이 보류(hold)이고 notes 에 풀지 못함(unknown) 줄이나 자체 기록으로 바꾼(self_log) 줄이 있는 건은 표시만 하고(excluded) 목록·번호·진행 수에서 뺀다. 자료의 항목은 그대로 118건
  const ALL = review.items, NX = ALL.filter(x => suggestions.items[x.tx].status === 'hold' && x.notes.some(g => g.kind === 'unknown' || g.self_log)).length;
  assert.deepEqual(ALL.filter(x => x.excluded).map(x => x.id).sort(), ALL.filter(x => suggestions.items[x.tx].status === 'hold' && x.notes.some(g => g.kind === 'unknown' || g.self_log)).map(x => x.id).sort());
  assert(NX > 0 && ALL.every(x => !x.excluded || x.excluded === true) && ALL.filter(x => !x.excluded).every(x => !('excluded' in x)));
  assert.equal(run('RV_VIS.length'), ALL.length - NX);
  review.items = ALL.filter(x => !x.excluded); const origV = orig.items.filter(x => !x.excluded);   // 이하 화면에 보이는 건만
  // 실제 자료 118건: review_items.json 에는 검증기 판단·층·모델 점수·예비 라벨이 없다 (제안은 review_suggestions.json 에만)
  assert.equal(ALL.length, 121);   // 기존 118건 + 추가 층(새로 통과한 거래)에서 새로 더한 3건
  assert.equal(review.n, ALL.length);
  assert.deepEqual(ALL.slice(0, 118).map(x => x.id).sort(), Array.from({ length: 118 }, (_, i) => `RV${String(i + 1).padStart(3, '0')}`));   // 기존 118건의 id 는 그대로
  assert.deepEqual(ALL.slice(118).map(x => x.id), ['RV119', 'RV120', 'RV121']);
  assert(ALL.slice(118).every(x => suggestions.items[x.tx].status === 'arbitrage_validated' && !x.excluded));   // 새 항목은 아비트라지 제안: 먼저 볼 것 묶음
  const keys = new Set(), walk = v => { if (Array.isArray(v)) v.forEach(walk); else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) { keys.add(k); if (k !== 'tokens') walk(x); } };
  walk(review);
  for (const bad of ['reveal', 'preliminary', 'layer', 'stratum', 'strata', 'verifier', 'model_rank', 'model_score', 'score', 'rank', 'group'])
    assert(!keys.has(bad), `review_items.json has key ${bad}`);
  const rawText = JSON.stringify(review);
  for (const bad of ['arbitrage_validated', 'hold_top', 'hold_random', '"hold"']) assert(!rawText.includes(bad), `review_items.json contains ${bad}`);
  assert.deepEqual([...new Set(review.items.map(it => Object.keys(it).join()))].length, 1);
  // 번호는 화면 순서: 제안이 아비트라지인 NF 건이 R01~R(NF), 나머지가 그 뒤. 묶음 안의 상대 순서는 옛 번호 순서 그대로, id·tx 는 그대로
  const isFirst = x => suggestions.items[x.tx].status === 'arbitrage_validated', wantOrd = [...origV.filter(isFirst), ...origV.filter(x => !isFirst(x))];
  assert.deepEqual(review.items.slice().sort((a, b) => a.n.slice(1) - b.n.slice(1)).map(x => x.id), wantOrd.map(x => x.id));
  assert.deepEqual(review.items.slice().sort((a, b) => a.n.slice(1) - b.n.slice(1)).map(x => x.n), Array.from({ length: review.items.length }, (_, i) => `R${String(i + 1).padStart(2, '0')}`));
  assert.deepEqual(review.items.map(x => [x.id, x.tx]), origV.map(x => [x.id, x.tx]));
  assert.deepEqual(ALL.map(x => [x.id, x.tx]), orig.items.map(x => [x.id, x.tx]));   // 118건의 id·tx 는 그대로
  assert.equal(orig.items[0].n, 'R01'); assert.equal(review.items[0].n, 'R01');   // 현재 R01 은 R01 로 남는다
  assert(review.items.filter(isFirst).every(x => +x.n.slice(1) <= NF) && review.items.filter(x => !isFirst(x)).every(x => +x.n.slice(1) > NF));
  assert(review.items.every(it => /^RV\d{3}$/.test(it.id)));
  const empty = { name: '정', drafts: {}, done: {} };
  ctx.empty = empty;
  // 제안 자료: 모든 건, 층·모델 값·송신 주소 키 없음
  assert.deepEqual(Object.keys(suggestions.items).sort(), ALL.map(it => it.tx).sort());
  const sgKeys = new Set(), sgWalk = v => { if (Array.isArray(v)) v.forEach(sgWalk); else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) { sgKeys.add(k); sgWalk(x); } };
  sgWalk(suggestions);
  for (const bad of ['layer', 'stratum', 'model_rank', 'model_score', 'score', 'rank', 'group', 'sender', 'eoa', 'contract']) assert(!sgKeys.has(bad), `review_suggestions.json has key ${bad}`);
  const want = { arbitrage_validated: '제안: 아비트라지', not_arbitrage: '제안: 아비트라지 아님', hold: '제안 없음' };   // 보류는 제안을 내지 않는다
  // 보는 순서(아비트라지 제안 건 먼저)에서 저장한 건의 다음 미작성 건
  const ordN = [...review.items.filter(x => suggestions.items[x.tx].status === 'arbitrage_validated'), ...review.items.filter(x => suggestions.items[x.tx].status !== 'arbitrage_validated')].map(x => x.n);
  const nextN = (n, done) => { const i = ordN.indexOf(n); return ordN.slice(i + 1).find(x => !done.includes(x)) || ordN[i + 1] || null; };
  assert.deepEqual([ordN.slice(0, NF).every(n => suggestions.items[review.items.find(x => x.n === n).tx].status === 'arbitrage_validated'), ordN.length], [true, review.items.length]);
  assert.deepEqual(JSON.parse(JSON.stringify(run('rvOrder().map(x => x.n)'))), ordN);
  const seen = {};
  for (const [i, it] of review.items.entries()) {
    ctx.it = it;
    const h = run('rvItemHtml(it, empty)'), sg = suggestions.items[it.tx];
    assert(h.includes('id="rv-form"') && !h.includes('rv-saved'), it.n);
    for (const s of ['예비 라벨', '원문 재판정', '독립 판정 에이전트', '정답셋', '정밀도', '정확도', '#/evidence', '#/verify', '#/tx/'])
      assert(!h.includes(s), `${it.n} shows ${s}`);
    // 한 카드(제안 + 그래프) → 라벨 입력 → 접힌 원문 순서. 상태를 라벨 값으로 옮긴 말, 근거 7개 칩, 이유. 라벨은 미리 고르지 않는다
    const at = id => h.indexOf(`id="${id}"`), top = h.slice(at('rv-suggest'), at('rv-form'));
    assert(at('rv-suggest') > 0 && at('rv-suggest') < at('rv-graph') && at('rv-graph') < at('rv-form') && at('rv-form') < at('rv-tx'), `${it.n} order: suggestion, graph, form, transaction`);
    assert(h.indexOf('거래 요약') > at('rv-tx'), `${it.n} summary is not below the form`);
    assert(text(top).includes(want[sg.status]), `${it.n} ${sg.status}`);
    // 그 밖의 기록: notes 가 없으면 블록 없음. 있으면 그래프 바로 아래·라벨 입력 위. 머리에 종류별 칩, 풀지 못함·장부 밖 이동만 펼치고 나머지는 '나머지 N줄 보기' 안에
    assert.equal(h.includes('id="rv-notes"'), it.notes.length > 0, `${it.n} notes block`);
    if (it.notes.length) {
      const nb = h.slice(h.indexOf('<div id="rv-notes"'), at('rv-form')), nbv = text(nb), tot = k => it.notes.filter(n => k.includes(n.kind)).reduce((a, n) => a + n.count, 0);
      const open = it.notes.filter(n => n.kind === 'unknown' || n.kind === 'offledger'), rest = it.notes.filter(n => !open.includes(n)), openPart = nb.includes('<details') ? nb.slice(0, nb.indexOf('<details')) : nb;
      assert(at('rv-graph') < at('rv-notes') && at('rv-notes') < at('rv-form') && nbv.startsWith(`그 밖의 기록 ${tot(['memo', 'frame', 'offledger', 'liquidity', 'lending', 'flash', 'liquidation', 'matched', 'unknown'])}줄`), `${it.n} notes position`);
      const chip = { unknown: '풀지 못함', offledger: '장부 밖 이동', matched: '금액 일치', liquidity: '유동성', lending: '대출·보상', flash: '플래시', liquidation: '청산' };
      for (const [k, t] of Object.entries(chip)) assert.equal(nb.includes(`>${t} ${tot([k])}</span>`), tot([k]) > 0, `${it.n} chip ${k}`);   // 0 이면 칩 없음
      assert.equal(nb.includes(`>무관 ${tot(['memo', 'frame'])}</span>`), tot(['memo', 'frame']) > 0, `${it.n} chip 무관`);
      assert.equal(nb.includes('title="뜻은 모르지만 같은 금액의 토큰 이동이 이 거래에 있음"'), tot(['matched']) > 0, `${it.n} matched tooltip`);
      assert.equal(/class="flag r"/.test(openPart), tot(['unknown']) > 0, `${it.n} red chip`);
      assert(open.every(n => n.texts.every(t => openPart.includes(ctx.esc(t)))), `${it.n} open lines`);
      assert(rest.every(n => !openPart.includes(ctx.esc(n.texts[0] || n.name))), `${it.n} rest not open`);
      assert.equal((nb.match(/<details/g) || []).length, rest.length ? 1 : 0, `${it.n} details`);
      if (rest.length) {
        const dt = nb.slice(nb.indexOf('<details'));
        assert(dt.includes(`나머지 ${tot(['matched', 'liquidity', 'lending', 'flash', 'liquidation', 'memo', 'frame'])}줄 보기</summary>`) && !dt.includes(' open'), `${it.n} rest summary`);
        assert(rest.every(n => n.texts.every(t => dt.includes(ctx.esc(t)))), `${it.n} rest texts inside`);
      }
      for (const n of it.notes) assert.equal(nb.includes(`×${n.count}</span>`) || n.count === 1, true, `${it.n} ×N`);
      assert(!/Transfer|ERC-6909|topic|0x[0-9a-f]{8}\b|0x0000…0000/.test(nbv.replace(/Transfer \(ERC-[0-9]+\)/g, '')), `${it.n} no jargon in notes`);
      assert(!/overflow-x/.test(nb), `${it.n} notes wrap`);
    }

    assert(!top.includes('정답'), `${it.n} suggestion says 정답`);
    if (sg.status === 'hold') {   // 보류: 제목 '제안 없음' 과 회색 한 줄만. '제안:'·이유·근거 칩 줄은 없고, 실패 표시·그래프·그 밖의 기록은 그대로
      assert(top.includes('<b style="font-size:17px">제안 없음</b>') && text(top).includes('프로그램이 판단하지 못한 거래입니다'), `${it.n} no suggestion`);
      assert(!text(top).includes('제안:') && !text(top).includes('보류한 이유') && !top.includes('aria-label="근거 7개"') && !text(top).includes('확인 못 한 근거') && !text(top).includes('충족'), `${it.n} hold shows no reason or chips`);
      assert(top.includes('id="rv-graph"') && top.includes('id="rv-failed"') === !it.status, `${it.n} hold graph and failed mark`);
    } else {
    // 근거 칩: 7개 모두 충족이면 하나, 아니면 충족 안 된 근거만 칩으로 + '충족 N개' 하나 (충족한 근거 이름은 title)
    const nameOf = id => run(`DE_GATE_NAME[${JSON.stringify(id)}]`), metG = sg.gates.filter(gt => gt.status === 'met'), unmet = sg.gates.filter(gt => gt.status !== 'met');
    assert.equal(sg.gates.length, 7);
    // 확인 못 한(대기) 근거가 3개 이상이면 '확인 못 한 근거 N개' 한 칩, 미충족·대안 정황은 항상 개별 칩
    const pendG = unmet.filter(gt => gt.status === 'pending'), packed = pendG.length >= 3, single = unmet.filter(gt => !(packed && gt.status === 'pending'));
    const topNoNotes = top.includes('id="rv-notes"') ? top.slice(0, top.indexOf('id="rv-notes"')) : top;   // 칩 수는 '그 밖의 기록' 앞까지
    assert.equal((topNoNotes.match(/<span class="flag /g) || []).length, unmet.length ? single.length + (packed ? 1 : 0) + (metG.length ? 1 : 0) : 1, `${it.n} chip count`);
    if (!unmet.length) assert(text(top).includes('근거 7개 모두 충족'), it.n);
    else if (metG.length) assert(text(top).includes(`충족 ${metG.length}개`), it.n);
    assert.equal(text(top).includes(`확인 못 한 근거 ${pendG.length}개`), packed, `${it.n} packed pending`);
    single.forEach(gt => assert(top.includes(`>${nameOf(gt.id)} · `), `${it.n} chip ${gt.id}`));
    if (packed) pendG.forEach(gt => assert(top.includes(nameOf(gt.id)) && !top.includes(`>${nameOf(gt.id)} · `), `${it.n} packed name ${gt.id}`));
    metG.forEach(gt => assert(top.includes(nameOf(gt.id)), `${it.n} met gate ${gt.id} in title`));
    }
    // 폼: 체크박스 없음, 큰 라벨 3개 + 접힌 '다른 라벨' 2개, 메모는 숨김, 저장 단추는 항상 '저장' 하나
    const fm = h.slice(at('rv-form'), h.lastIndexOf('<details', at('rv-tx')));
    assert(!fm.includes('type="checkbox"') && !fm.includes('rv-liq') && !fm.includes('rv-flash') && !fm.includes('청산 이벤트 있음') && !fm.includes('플래시론 있음'), `${it.n} checkbox`);
    assert.deepEqual([...fm.matchAll(/name="rv-label" value="(\w+)"/g)].map(m => m[1]), ['arbitrage', 'not_arbitrage', 'unclear', 'liquidation', 'lp_redemption']);
    assert(/<details id="rv-more">.*value="liquidation".*value="lp_redemption"/s.test(fm) && !/<details id="rv-more">.*value="unclear"/s.test(fm.slice(0, fm.indexOf('value="unclear"') + 1)));
    assert(fm.includes('id="rv-note-wrap" hidden') && fm.includes('id="rv-note-add" class="muted"') && !/id="rv-note-add"[^>]*hidden/.test(fm), `${it.n} memo hidden`);
    assert(!fm.includes('<textarea') && fm.includes('<input id="rv-note"'));
    assert(fm.includes('<button class="btn" id="rv-send">저장</button>') && !/rv-local|rv-draft|rv-other|CSV|초안|다른 저장 방법|서버에 저장|토큰을 넣은 뒤/.test(fm), `${it.n} one save button`);
    for (const s of ['검증기 상태:', '직접 근거 검증기 v2 가 낸 판단', '근거 7개 · 왼쪽은', '미리 골라 두지 않았습니다']) assert(!top.includes(s), `${it.n} still shows ${s}`);
    assert(!/<details[^>]* open/.test(h), `${it.n} opens a fold`);
    if (sg.cycle && sg.money && sg.money.net_raw != null) assert(text(top).includes('가스 뺀 순이익'), it.n);
    assert(!h.includes(' checked'), `${it.n} pre-selects a label`);
    if (sg.reasons.length && sg.status !== 'hold') assert(text(top).includes('해당 없음인 이유'), it.n);   // 통과는 이유 줄이 없다(요약 상자)
    // 근거 그래프 (스왑이 있으면 원본 그대로): 순환 다리는 주황색으로 강조, 순환 밖 스왑·해석 못 한 스왑은 흐리게, 요약 상자와 범례 한 줄.
    // 스왑이 없으면 토큰 이동 그래프(알약 + 화살표)
    const g = h.slice(at('rv-graph'), at('rv-form'));
    if (it.swaps.length) {
      const legs = sg.cycle ? sg.cycle.legs.length + it.swaps.filter(s => !sg.cycle.legs.some(l => l.i === s.i)).length : it.swaps.length;
      assert.equal((g.match(/<line /g) || []).length, legs, `${it.n} graph edges`);
      assert.equal((g.match(/marker-end="url\(#rv-arrow-hot\)"/g) || []).length, sg.cycle ? sg.cycle.legs.length : 0, `${it.n} highlighted legs`);
      assert.equal((g.match(/stroke-dasharray="4 3"\/><text[^>]*>로그 #/g) || []).length, it.undecoded_swaps.length, `${it.n} undecoded`);
      if (sg.cycle) assert(!/더 넣은 것|남은 것/.test(text(g)), it.n + ' hot box unchanged');
      if (sg.cycle) assert(text(g).includes('번 것') && !text(g).includes('출발 토큰 순증가') && text(g).includes('가스비') && text(g).includes('가스 뺀 순이익'), it.n);
      else assert(!g.includes('rv-arrow-hot)') && !text(g).includes('순증가'), it.n);
      // 순환이 아니어도 스왑이 한 줄로 이어지고 출발·도착 토큰이 같으면 차이·가스비 두 줄 회색 상자 (순이익·아비트라지 말은 없다)
      const gz = text(g.replace(/<title>[^<]*<\/title>/g, '')), sw = it.swaps, same = !sg.cycle && sw.every((x, k) => !k || sw[k - 1].token_out === x.token_in) && sw[0].token_in === sw[sw.length - 1].token_out;
      assert.equal(!sg.cycle && /(번 것|잃은 것)/.test(gz), same, `${it.n} diff box`);
      if (same) {
        const d = BigInt(sw[sw.length - 1].raw_out) - BigInt(sw[0].raw_in), sign = d > 0n ? '\\+' : d < 0n ? '−' : '';
        assert(new RegExp(`${d < 0n ? '잃은 것' : '번 것'} ${d === 0n ? '0' : sign + '[\\d.,]+'} \\S+((더 넣은 것|남은 것) [+−][\\d.,]+ \\S+)*(외 \\d+개)?가스비 [\\d.,]+ ETH(합치면 (약 [+−][\\d.,]+|0) \\S+( · (손해|이득))?|\\s?합칠 수 없음 — 이 거래 안에 환산할 가격이 없음)`).test(gz) && g.includes('fill="#F6F7F9"') && !g.includes('fill="#FFF8F1"'), `${it.n} diff box rows`);
      }
      if (!sg.cycle) assert(!gz.includes('순이익') && !gz.includes('순증가') && !/아비트라지/.test(gz), `${it.n} no verdict words`);
      const gv = text(g.replace(/<title>[^<]*<\/title>/g, ''));   // 눈에 보이는 글 (툴팁 제외)
      assert(!g.includes('그릴 스왑이 없음') && !gv.includes('주황 =') && !gv.includes('강조하지 않음') && !gv.includes('접힌 표') && (it.undecoded_swaps.length > 0 || !/로그 #\d+ ·/.test(gv)), `${it.n} no legend, no market/log text above arrows`);
      assert(g.includes('<title>') && (g.match(/<rect [^>]*fill="transparent"><title>[^<]*로그 #\d+ · /g) || []).length === legs, `${it.n} arrow tooltips`);
      assert(!text(g).includes('번 교환') && !text(g).includes('읽지 못한 기록') && !text(g).includes('로 시작해') && !g.includes('rx="14"'), `${it.n} no conclusion line`);
    } else {
      const tn = it.transfers.length, near = t => [t.sender, t.recipient].some(a => a === it.sender || a === it.to), gt = text(g.replace(/<title>[^<]*<\/title>/g, ''));
      assert.equal((g.match(/<line /g) || []).length, Math.min(6, tn) + it.offledger.length, `${it.n} move edges`);
      const nof = it.offledger.length, gs = text(g.slice(0, g.includes('<div id="rv-notes"') ? g.indexOf('<div id="rv-notes"') : g.length).replace(/<title>[^<]*<\/title>/g, ''));   // 그래프 부분의 글만
      assert(gt.includes(it.transfers.length ? `스왑 없음 · 토큰 이동 ${it.transfers.length}번` : nof ? '스왑 없음' : '스왑·토큰 이동 없음') && gt.includes(nof ? `장부 밖 이동 ${nof}번` : '스왑') && !gt.includes('둥근 칸') && !gt.includes('읽지 못한'), `${it.n} move line`);
      // 장부 밖 이동은 같은 그래프의 점선 화살표 (그 밖의 선은 실선), 0x0 주소는 '새로 생김'·'사라짐'
      assert.equal((g.match(/stroke-dasharray="5 4"/g) || []).length, nof, `${it.n} dashed offledger arrows`);
      const ln = [...[...it.transfers.filter(near), ...it.transfers.filter(t => !near(t))].slice(0, 6), ...it.offledger];   // 보낸 쪽이 낀 이동 먼저, 나머지도 그린다 (대납 거래)
      assert.equal(ln.filter(o => /^0x0+$/.test(o.sender)).length, (gs.match(/새로 생김/g) || []).length, `${it.n} 새로 생김`);
      assert.equal(ln.filter(o => /^0x0+$/.test(o.recipient)).length, (gs.match(/사라짐/g) || []).length, `${it.n} 사라짐`);
      assert(!/0x0000/.test(gs), `${it.n} no raw zero address`);
      assert.equal((g.match(/rx="14"/g) || []).length, 2 * (Math.min(6, tn) + nof), `${it.n} pills`);
    }
    seen[sg.status] = (seen[sg.status] || 0) + 1;
    assert(!/href="#\/(?!review)/.test(h), `${it.n} links to another screen`);
    assert(h.includes(`tx:${it.tx}`) && h.includes('Basescan 에서 열기'));
    assert(h.includes('L2 실행비') && h.includes('L1 데이터비'));
    assert.equal((h.match(/<tr><td class="num">\d+<\/td><td class="num">#/g) || []).length, it.swaps.length);   // 스왑 순서 행
    assert.equal((h.match(/<tr><td class="num">#\d+<\/td>/g) || []).length, it.transfers.length);             // 토큰 이동 행
    // 거래 요약 카드: 접힌 <details> 하나, 펼치면 네 묶음이 순서대로
    const txh = h.slice(h.lastIndexOf('<details', at('rv-tx')));
    assert(txh.startsWith('<details class="rules-d" id="rv-tx"') && !txh.includes('class="pn"') && !h.slice(0, at('rv-tx')).includes('거래 요약') && !h.slice(0, at('rv-tx')).includes('블록 #'), `${it.n} summary line moved into the fold`);
    assert(['보낸 EOA', '호출 컨트랙트', it.tx, it.id, '가스비'].every(x => txh.includes(x)), `${it.n} fold has sender, contract, hash, id, gas`);
    const hd = h.slice(0, at('rv-suggest')), hs = h.slice(at('rv-suggest'), at('rv-graph'));
    assert(!hd.includes('· RV') && !hd.includes(ctx.short(it.tx)) && hd.includes(`<h1>${it.n}</h1>`) && hd.includes('Basescan 에서 열기'), `${it.n} short header`);
    assert(!hs.includes('가스 뺀 순이익') && !hs.includes('맞는지 Basescan') && !hs.includes('실패한 거래'), `${it.n} no duplicate head text`);
    assert(!h.includes('기준 <span class="mono">docs/LABEL_GUIDE.md</span>') || fm.indexOf('판단 순서') < fm.indexOf('docs/LABEL_GUIDE.md'), `${it.n} guide line only inside the fold`);
    assert.equal((txh.match(/<details/g) || []).length, 1, `${it.n} one fold`);
    assert(txh.includes(`<summary>자세히 보기 (스왑 ${it.swaps.length}건 · 토큰 이동 ${it.transfers.length}건)</summary>`), `${it.n} fold summary`);
    const heads = ['거래 요약', `스왑 순서 ${it.swaps.length}건`, `토큰 이동 ${it.transfers.length}건`, '이벤트와 보낸 쪽 순변화'].map(x => txh.indexOf(`margin-bottom:6px">${x}`));
    assert(heads.every(x => x > 0) && heads.every((x, k) => !k || x > heads[k - 1]), `${it.n} fold order`);
    // 폼 카드: 다른 저장 방법과 판단 순서는 같은 줄의 작은 <details> 두 개
    assert(/<div[^>]*>\s*<details><summary[^>]*>판단 순서/s.test(fm) && !fm.includes('class="rules-d"'), `${it.n} inline folds`);
    assert(!h.includes('undefined') && !h.includes('NaN'), it.n);
    assert(h.includes('value="정"'));   // 목록에서 적은 이름이 폼에 들어간다
    const ordIds = [...review.items.filter(x => suggestions.items[x.tx].status === 'arbitrage_validated'), ...review.items.filter(x => suggestions.items[x.tx].status !== 'arbitrage_validated')].map(x => x.n), oi = ordIds.indexOf(it.n);
    assert.equal(h.includes(`href="#/review/${ordIds[oi + 1]}"`), oi + 1 < ordIds.length, `${it.n} next`);   // 이전·다음은 보는 순서를 따른다
    assert.equal(h.includes(`href="#/review/${ordIds[oi - 1]}"`), oi > 0, `${it.n} prev`);
  }
  assert.deepEqual(seen, SC);
  // V4 다리: 시장 주소(PoolManager)와 풀 id 를 함께 적는다 (같은 PoolManager 의 다른 풀이 구별된다)
  const v4 = review.items.find(it => (suggestions.items[it.tx].cycle || { legs: [] }).legs.some(l => l.pool));
  ctx.it = v4;
  const v4pool = suggestions.items[v4.tx].cycle.legs.find(l => l.pool).pool, v4h = run('rvItemHtml(it, empty)');
  assert(v4h.includes(`풀 ${ctx.short(v4pool)}`) && !v4h.includes(`addr:${v4pool}`));
  // 제안 자료가 없는 거래도 화면이 깨지지 않는다
  ctx.noSg = { ...review.items[0], tx: '0x' + '0'.repeat(64) };
  assert(text(run('rvItemHtml(noSg, empty)')).includes('이 거래의 제안 자료가 없습니다'));
  // 스왑이 없는 거래 (R02: 토큰 이동 1건): 주소는 완전히 둥근 회색 알약(한 줄, 주소는 mono), 화살표 위에 토큰과 양
  const gtxt = h => text(h.replace(/<title>[^<]*<\/title>/g, ''));
  const r02 = byOld('R02'), r02h = run('rvMoveGraphHtml(' + JSON.stringify(r02) + ')');
  assert(gtxt(r02h).startsWith('스왑 없음 · 토큰 이동 1번') && !gtxt(r02h).includes('둥근 칸') && !gtxt(r02h).includes('읽지 못한') && text(r02h).includes('USDC 9.913'));
  assert(r02h.includes('rx="14" fill="#F3F4F6" stroke="#ABB3BF"') && r02h.includes('<tspan font-family="ui-monospace') && !/<rect[^>]*rx="7"/.test(r02h));
  assert.equal((r02h.match(/<text /g) || []).length, 3);   // 알약 두 개(한 줄씩) + 화살표 위 토큰·양
  assert(/호출된 컨트랙트 0x2f59…b102/.test(gtxt(r02h)) && /주소 0x6a2b…f898/.test(gtxt(r02h)));
  // 보낸 사람 이름표, 보낸 쪽과 무관한 이동은 '그 밖의 이동 N건' 한 줄, 화살표는 6개까지, 이동 0건이면 한 줄
  const tr = (a, b, i) => ({ i, token: r02.transfers[0].token, sender: a, recipient: b, raw: '1000000' }), O = '0x' + 'a'.repeat(40);
  ctx.nsw = { ...r02, transfers: [tr(r02.sender, r02.to, 1), tr(O, O.replace(/a/g, 'b'), 2), ...Array.from({ length: 8 }, (_, k) => tr(r02.to, O, 3 + k))] };
  const nh = run('rvMoveGraphHtml(nsw)'), nt = gtxt(nh);
  assert.equal((nh.match(/<line /g) || []).length, 6);
  assert(nt.includes('스왑 없음 · 토큰 이동 10번') && nt.includes('보낸 사람') && nt.includes('호출된 컨트랙트') && nt.includes('그 밖의 이동 4건'));   // 무관 1 + 6개 넘는 3
  assert.equal(gtxt(run('rvMoveGraphHtml({ ...nsw, transfers: [] })')), '스왑·토큰 이동 없음');
  // 가짜 거래: 스왑 0건 + 해석 못 한 로그 1건 -> 원본의 rvGraphHtml 은 '그릴 스왑이 없음'과 흐린 로그 상자
  ctx.bare = { ...review.items[0], tx: '0x' + '1'.repeat(64), swaps: [], undecoded_swaps: [{ i: 7, kind: 'uniswap_v4' }] };
  const bh = run("rvGraphHtml(bare, { status: 'hold', reasons: ['undecoded_swaps_or_events'], cycle: null, money: null })");
  assert(bh.includes('그릴 스왑이 없음') && bh.includes('로그 #7 · Uniswap V4') && bh.includes('opacity="0.7"'));
  assert.equal(run("rvGraphHtml({ ...bare, undecoded_swaps: [] }, null)").includes('<svg'), false);
  // 줄바꿈: 1440 화면 폭(그래프 1075px)에서는 어떤 거래도 그래프가 폭을 넘지 않고 가로 스크롤 틀이 없다. 좁은 화면(390)은 한 줄에 화살표 1개
  const svgW = gh => +(/<svg[^>]* width="([\d.]+)"/.exec(gh) || [0, 0])[1], lineYs = gh => new Set((gh.match(/<line [^>]*y1="([\d.]+)"/g) || []).map(x => x.match(/y1="([\d.]+)"/)[1])).size;
  for (const it of review.items) {
    ctx.it = it;
    const gh = run('rvGraphHtml(it, RV_SG[it.tx])'), sg = suggestions.items[it.tx];
    assert(svgW(gh) <= 1075 && !gh.includes('xscroll'), `${it.n} graph overflows`);
    if (sg.cycle) assert(lineYs(gh.slice(0, gh.indexOf('</g>'))) === Math.ceil(sg.cycle.legs.length / 3), `${it.n} cycle rows`);
  }
  const many = review.items.reduce((a, b) => b.swaps.length > a.swaps.length ? b : a);
  ctx.it = many;
  assert(lineYs(run('rvGraphHtml(it, RV_SG[it.tx])')) < many.swaps.length, 'short chains share a row');
  main.clientWidth = 390; ctx.innerWidth = 390;
  for (const it of [many, review.items.find(x => (suggestions.items[x.tx].cycle || { legs: [] }).legs.length >= 3)]) {
    ctx.it = it;
    const gh = run('rvGraphHtml(it, RV_SG[it.tx])');
    assert.equal(lineYs(gh), (gh.match(/<line /g) || []).length, `${it.n} narrow: one arrow per row`);
    assert(svgW(gh) <= 360, `${it.n} narrow width`);
  }
  // 그 밖의 기록: 풀지 못함은 펼쳐서(빨강), 장부 밖 이동은 주황, 나머지는 '나머지 N줄 보기' 안에. notes 가 없으면 블록이 없다
  const pageOf = id => { ctx.it = review.items.find(x => x.id === id); return run('rvItemHtml(it, empty)'); };
  const memoOnly = review.items.find(x => x.notes.length && x.notes.every(n => n.kind === 'memo' || n.kind === 'frame')), unk = review.items.find(x => x.notes.some(n => n.kind === 'unknown')), noNotes = review.items.find(x => !x.notes.length);
  assert(memoOnly && unk && noNotes);
  const hm = pageOf(memoOnly.id), hu = pageOf(unk.id), hn = pageOf(noNotes.id);
  assert(!hn.includes('id="rv-notes"') && !hn.includes('그 밖의 기록'));
  assert(!hm.includes('풀지 못함') && /<details style="margin-top:4px"><summary[^>]*>나머지 \d+줄 보기<\/summary>/.test(hm) && !hm.slice(hm.indexOf('<div id="rv-notes"'), hm.indexOf('<details')).includes('class="rv-note"'));
  const bu = hu.slice(hu.indexOf('<div id="rv-notes"'), hu.indexOf('id="rv-form"'));
  assert(bu.includes('class="flag r"') && text(bu).includes('풀지 못함'));
  const h60 = pageOf('RV060');
  assert(h60.includes('지급 기록 — USDC 9.91304 을 0x6a2b…f898 에 보냄 (토큰 이동과 같은 금액)') && /나머지 \d+줄 보기/.test(h60));
  const h96 = pageOf('RV096'), n96 = h96.slice(h96.indexOf('<div id="rv-notes"'), h96.indexOf('id="rv-form"'));   // 금액 일치는 접힌 곳에, 이름만 알면 '무엇인지 확인 못 함'
  assert(n96.indexOf('Minted — 토큰 이동과 같은 금액') > n96.indexOf('<details') && n96.includes('>금액 일치 '));
  const h39 = pageOf('RV039'), n39 = h39.slice(h39.indexOf('<div id="rv-notes"'), h39.indexOf('id="rv-form"'));   // 제안이 아비트라지라 제외되지 않은 건의 풀지 못함 줄은 그대로 펼쳐 보인다
  assert(n39.includes('이름 없는 기록 — 무엇인지 확인 못 함') && !n39.includes('<details') && n39.includes('>풀지 못함 2<'));
  const hog = pageOf('RV009'), gog = hog.slice(hog.indexOf('id="rv-graph"'), hog.indexOf('<div id="rv-notes"'));   // 스왑 없는 건: 장부 밖 이동 2건이 점선 화살표
  assert((gog.match(/stroke-dasharray="5 4"/g) || []).length === 2 && text(gog).includes('새로 생김') && text(gog).includes('장부 밖 이동 2번') && text(gog).includes('ETH 0.000125') && hog.includes('class="flag o"'));
  const hsw = pageOf('RV001');   // 스왑 그래프는 구조 그대로: 점선 화살표 없이 블록의 줄로만
  assert(!hsw.slice(hsw.indexOf('id="rv-graph"'), hsw.indexOf('<div id="rv-notes"')).includes('stroke-dasharray="5 4"') && hsw.includes('class="flag o"'));
  // 같은 말을 두 번 하지 않는다: 그 밖의 기록이 있으면 제안 줄에서 '해석하지 못한 스왑·이벤트' 이유를 뺀다
  review.items.filter(x => x.notes.length && suggestions.items[x.tx].reasons.includes('undecoded_swaps_or_events')).forEach(x => { const ph = pageOf(x.id); assert(!text(ph.slice(0, ph.indexOf('<div id="rv-notes"'))).includes('해석하지 못한 스왑·이벤트가 있음') && (suggestions.items[x.tx].status === 'hold' ? !text(ph).includes('보류한 이유') : true), x.id); });
  // 새로 읽히는 스왑 종류 이름이 화면에 날것으로 나오지 않는다
  const newKinds = ['altbc', 'algebra', 'metric_omm', 'pool_swap', 'prop_amm'], withNew = review.items.filter(x => x.swaps.some(w => newKinds.includes(w.kind)));
  assert(withNew.length > 0);
  withNew.forEach(x => { const t = text(pageOf(x.id)); newKinds.forEach(k => assert(!t.includes(k), `${x.id} shows raw kind ${k}`)); });
  // 차이 상자: R06 은 +0.00001911 (raw 로 계산), 줄면 −, 같으면 0, 토큰이 다르거나 이어지지 않으면 없음
  const r06 = byOld('R06')
  assert(/번 것 \+0\.00001911 WETH더 넣은 것 −0\.08585 msUSD가스비 0\.000009086 ETH/.test(gtxt(run('(it => rvGraphHtml(it, RV_SG[it.tx]))(' + JSON.stringify(r06) + ')'))));
  // 다른 토큰 줄: 보낸 쪽 sender_net 의 출발 토큰이 아닌 0 아닌 항목을 한 줄씩 (RV089: msUSD −0.0859), 없으면 줄 없음, 출발 토큰 항목은 줄로 만들지 않는다
  const r89 = it0 => it0.id === 'RV089', rv89 = review.items.find(r89);
  const ot = x => x.sender_net.filter(n => n.token !== x.swaps[0].token_in && BigInt(n.raw) !== 0n).length;
  const g89 = gtxt(run('(it => rvGraphHtml(it, RV_SG[it.tx]))(' + JSON.stringify(rv89) + ')'));
  assert(/(번 것|잃은 것) [+−][\d.,]+ \S+더 넣은 것 −0\.08585 msUSD가스비 [\d.,]+ ETH/.test(g89), g89);
  assert.equal((g89.match(/더 넣은 것|남은 것/g) || []).length, 1);
  const fl2 = (x, net) => { ctx.f2 = { ...x, sender_net: net }; return gtxt(run('rvGraphHtml(f2, RV_SG[f2.tx])')); };
  assert(!/더 넣은 것|남은 것/.test(fl2(rv89, rv89.sender_net.filter(n => n.token === rv89.swaps[0].token_in))));
  const t0 = rv89.swaps[0].token_in, mk = (k, raw) => ({ token: '0x' + String(k).padStart(40, '0'), raw });
  assert.equal((fl2(rv89, [{ token: t0, raw: '5' }, mk(1, '7')]).match(/더 넣은 것|남은 것/g) || []).length, 1);
  const g5 = fl2(rv89, [mk(1, '-5'), mk(2, '7'), mk(3, '9'), mk(4, '1'), mk(5, '2')]);
  assert.equal((g5.match(/더 넣은 것|남은 것/g) || []).length, 3); assert(g5.includes('외 2개'));
  const flip = (f) => { const sw = r06.swaps.map((x, k, a) => k === a.length - 1 ? f(x) : x); ctx.fl = { ...r06, swaps: sw }; return gtxt(run('rvGraphHtml(fl, RV_SG[fl.tx])')); };
  assert(/잃은 것 −0\.0000\d+ WETH/.test(flip(x => ({ ...x, raw_out: String(BigInt(r06.swaps[0].raw_in) - 5n * 10n ** 12n) }))));
  assert(/번 것 0 WETH/.test(flip(x => ({ ...x, raw_out: r06.swaps[0].raw_in }))));
  assert(!/번 것|잃은 것/.test(flip(x => ({ ...x, token_out: r06.swaps[1].token_out }))));
  assert(!/번 것|잃은 것/.test(gtxt(run('rvGraphHtml({ ...fl, swaps: fl.swaps.slice(0, 2) }, RV_SG[fl.tx])'))));
  // 점선 상자 합계: 출발 토큰 한 단위로 합친 값과 손해·이득, 환산할 가격이 없으면 '합칠 수 없음'. 이 거래 안의 스왑 비율만 쓴다 (순이익 상자가 있는 건은 줄 이름만 바뀌고 합계 줄이 없다)
  const unit = (raw, tok) => Number(raw) / 10 ** run(`rvTokMeta(${JSON.stringify(tok)}).decimals`);
  const valueOf = (x, start) => {   // 테스트용 독립 계산: 스왑을 차례로 훑으며 값을 아는 토큰에서 모르는 토큰으로 번져 나간다 (같은 쌍은 첫 스왑)
    const val = { [start]: 1 }, seenP = new Set(), sw = x.swaps.filter(w => { const k = [w.token_in, w.token_out].sort().join('|'); if (seenP.has(k)) return false; seenP.add(k); return true; });
    for (let layer = [start]; layer.length;) {   // 한 걸음(스왑 한 번)씩 번져 나간다: 가장 짧은 경로로 환산
      const next = [];
      for (const w of sw) { const a = unit(w.raw_in, w.token_in), b = unit(w.raw_out, w.token_out);
        if (layer.includes(w.token_in) && val[w.token_out] === undefined) { val[w.token_out] = val[w.token_in] * a / b; next.push(w.token_out); }
        else if (layer.includes(w.token_out) && val[w.token_in] === undefined) { val[w.token_in] = val[w.token_out] * b / a; next.push(w.token_in); } }
      layer = next;
    }
    return val;
  };
  const WETH = '0x4200000000000000000000000000000000000006', boxOf = x => { ctx.bx = x; return gtxt(run('rvGraphHtml(bx, RV_SG[bx.tx])')); };
  let nTot = 0, nNone = 0, nNet = 0, maxRel = 0;
  for (const x of review.items.filter(y => y.swaps.length)) {
    const sg = suggestions.items[x.tx], t = boxOf(x), sw = x.swaps, grey = !sg.cycle && sw.every((w, k) => !k || sw[k - 1].token_out === w.token_in) && sw[0].token_in === sw[sw.length - 1].token_out;
    const hasTot = t.includes('합치면'), hasNone = t.includes('합칠 수 없음');
    if (sg.cycle && sg.money && sg.money.net_raw != null) { assert(!hasTot && !hasNone && t.includes('가스 뺀 순이익') && t.includes('번 것'), `${x.n} net box keeps its own net line`); nNet++; continue; }
    if (!grey) { assert(!hasTot && !hasNone, `${x.n} no box, no total`); continue; }
    assert.equal(hasTot + hasNone, 1, `${x.n} exactly one of total / 합칠 수 없음`);
    const start = sw[0].token_in, val = valueOf(x, start), tokVal = k => k === start ? 1 : val[k];
    const wv = start === WETH ? 1 : val[WETH], oth = x.sender_net.filter(n => n.token !== start && BigInt(n.raw) !== 0n);
    const dec = run(`rvTokMeta(${JSON.stringify(start)}).decimals`), parts = [[Number(BigInt(sw[sw.length - 1].raw_out) - BigInt(sw[0].raw_in)) / 10 ** dec, 1], ...oth.map(n => [unit(n.raw, n.token), tokVal(n.token)]), [-Number(x.gas.total_wei) / 1e18, wv]];
    const ok = parts.every(([v, r]) => r !== undefined && isFinite(v));
    assert.equal(hasTot, ok, `${x.n} total iff every item converts`);
    if (ok) {
      nTot++;
      const want = parts.reduce((a, [v, r]) => a + v * r, 0), m = /합치면 약? ?([+−])?([\d.,]+)/.exec(t.replace(/\s+/g, ' ')), got = Number(m[2].replace(/,/g, '')) * (m[1] === '−' ? -1 : 1);
      assert(Math.abs(got - want) <= Math.abs(want) * 0.01 + 1e-12, `${x.n} total ${got} vs ${want}`);   // 3~4 자리 표시라 1% 안
      maxRel = Math.max(maxRel, want === 0 ? 0 : Math.abs(got - want) / Math.abs(want));
      assert.equal(/ · 손해/.test(t), want < 0, `${x.n} verdict`); assert.equal(/ · 이득/.test(t), want > 0, `${x.n} verdict`);
    } else nNone++;
  }
  const t89 = boxOf(rv89);
  assert(t89.includes('번 것') && t89.includes('더 넣은 것') && t89.includes('합치면') && t89.includes('손해') && !t89.includes('출발 토큰 차이') && !t89.includes('다른 토큰'));
  // 좁은 폭의 토큰 이동 그래프: 알약 / 아래 화살표 옆에 토큰·양 / 알약, 12px 이상, 줄여 그리지 않는다
  const r02n = run('rvMoveGraphHtml(' + JSON.stringify(r02) + ')');
  const pys = [...r02n.matchAll(/<rect x="[\d.]+" y="([\d.]+)" width="190" height="28" rx="14"/g)].map(m => +m[1]);
  assert.equal(pys.length, 2); assert(pys[1] > pys[0] + 28, 'second pill is below the first');
  assert(svgW(r02n) <= 320 && (r02n.match(/font-size="(\d+(\.\d+)?)"/g) || []).every(f => +f.match(/"([\d.]+)"/)[1] >= 12), 'narrow move graph: not shrunk, text >= 12px');
  assert(gtxt(r02n).includes('USDC 9.91304') && (r02n.match(/<line /g) || []).length === 1 && r02n.includes('<line x1="107" y1="29" x2="107"'));

  delete main.clientWidth; delete ctx.innerWidth;
  // 폼: 라벨 pill 3개는 한 줄 flex 줄(.rv-pills), 이름·저장은 같은 줄(.rv-save), 제안 카드의 안내는 좁은 폭에서 숨기는 클래스
  ctx.it = review.items[0];
  const fh = run('rvItemHtml(it, empty)');
  assert(fh.includes('class="rv-pills"') && (fh.match(/class="rv-pill big"/g) || []).length === 3 && fh.includes('class="rv-save"') && !fh.includes('rv-hint') && !fh.includes('라벨 남기기</b>') && !fh.includes('맞는지 Basescan'));
  const fail = run('rvItemHtml({ ...it, status: 0 }, empty)');
  assert(fail.slice(fail.indexOf('id="rv-suggest"'), fail.indexOf('id="rv-graph"')).includes('실패한 거래') && !fh.includes('실패한 거래'));
  const css = fs.readFileSync(path.join(__dirname, 'app/styles.css'), 'utf8'), narrowCss = css.slice(css.indexOf('@media (max-width: 560px)'));
  assert(/\.rv-page \.side \{ display:none; \}/.test(narrowCss) && narrowCss.includes('.rv-pills .rv-pill.big { flex:1 1 0;') && narrowCss.includes('height:44px') && narrowCss.includes('.rv-save { margin-left:0; width:100%; flex-wrap:nowrap; }'));
  assert(!/\.rv-page[^{]*\{[^}]*\}/.test(css.slice(0, css.indexOf('@media (max-width: 560px)'))));   // 메뉴 띠 숨김은 좁은 폭에만
  assert(fs.readFileSync(path.join(__dirname, 'app/js/10-router.js'), 'utf8').includes("classList.toggle('rv-page', parts[0] === 'review')"));
  // 짧은 수량: 유효숫자 약 6자리
  assert.equal(run("rvShort('1000000000000000000', 18)"), '1');
  assert.equal(run("rvShort('182241474294415234020212290', 18)"), '182,241,474');
  assert.equal(run("rvShort('2738218102098432', 18)"), '0.002738');
  assert.equal(run("rvShort('103454015', 6)"), '103.454');
  assert(run("rvShort('77', null)").includes('원시 단위'));
  assert.deepEqual(JSON.parse(JSON.stringify(run("rvChains([{token_in:'a',token_out:'b'},{token_in:'b',token_out:'c'},{token_in:'x',token_out:'a'}]).map(r => r.length)"))), [2, 1]);
  // 가린(비공개) 주소는 링크 없이 글자만
  const masked = review.items.find(it => it.to && it.to.includes('…'));
  if (masked) { ctx.it = masked; const h = run('rvItemHtml(it, empty)'); assert(h.includes(`title="비공개 주소라 가렸습니다">${masked.to}`) && !h.includes(`addr:${masked.to}`)); }

  // 저장한 뒤에는 내 라벨이 보이고 폼은 없다 (제안은 위쪽에 그대로)
  const it0 = review.items[0];
  ctx.it = it0;
  ctx.doneStore = { name: '정', drafts: {}, done: { [it0.tx]: { label: 'arbitrage', liquidation: 0, flash_loan: 1, channel: 'server', reviewed_at: '2026-11-14T01:02:03Z' } } };
  const after = run('rvItemHtml(it, doneStore)');
  assert(after.includes('rv-saved') && !after.includes('id="rv-form"') && after.includes('id="rv-suggest"'));
  const at = text(after);
  assert(!text(after.slice(after.indexOf('id="rv-saved"'))).includes('검증기') && !at.includes('예비 라벨'));
  assert(at.includes('내 라벨아비트라지') && at.includes('서버에 저장됨 (2026-11-14T01:02:03Z)') && at.includes('플래시론'));

  // 목록 화면: 보이는 건 수만큼 행(제외 건은 없다), 상태, 서버 없음 안내 (정답셋·층·검증기 문구 없음)
  run('renderReview(null)');
  const lt = text(main.innerHTML);
  assert.equal((main.innerHTML.match(/data-href="#\/review\/R\d+"/g) || []).length, review.items.length);
  assert(lt.includes(`0/${review.items.length} 저장`) && lt.includes(`제외 ${NX}건 — 못 푼 기록이 있어 판단할 수 없음`) && review.items.length === ALL.length - NX && ALL.filter(x => x.excluded).every(x => !lt.includes(x.tx.slice(0, 6) + '…')) && lt.includes('13,251건') && !lt.includes('정답셋') && !lt.includes('검증기 결과') && lt.includes('사용 순서') && !lt.includes('CSV') && !main.innerHTML.includes('rv-csv') && !main.innerHTML.includes('rv-unsent') && lt.includes(`시드 ${review.seed}`));
  assert(!lt.includes('아비트라지 검증') && !lt.includes('비아비트라지') && !main.innerHTML.includes('rv-saved'));  // 거래별 판단 값은 없다
  // 목록: 아비트라지 제안 건 NF 건이 먼저, 나머지는 '선택' 묶음. 번호·주소는 그대로
  const rowsN = [...main.innerHTML.matchAll(/data-href="#\/review\/(R\d+)"/g)].map(m => m[1]);
  assert.deepEqual(rowsN, ordN);
  assert(lt.includes(`먼저 볼 것 ${NF}건 (R01~${NN(NF)}) / 선택 ${NR}건 (${NN(NF + 1)}~${NN(review.items.length)}, 시간이 남으면)`) && !lt.includes('건 번호는 그대로') && ordN.every((n, i) => n === `R${String(i + 1).padStart(2, '0')}`) && lt.includes(`선택 (시간이 남으면) ${NR}건`) && main.innerHTML.indexOf('먼저 볼 것</b>') < main.innerHTML.indexOf('data-href') && main.innerHTML.indexOf('선택 (시간이 남으면)</b>') > main.innerHTML.indexOf(`data-href="#/review/${ordN[NF - 1]}"`) && main.innerHTML.indexOf('선택 (시간이 남으면)</b>') < main.innerHTML.indexOf(`data-href="#/review/${ordN[NF]}"`));
  assert.equal(run(`rvNextHash(RV.items.find(x => x.n === '${ordN[ordN.length - 1]}'))`), '/review');   // 마지막이면 목록
  assert(lt.includes('검토 · 라벨 남기기') && !lt.includes('정답 라벨'));
  assert.equal(requests[0][0], '/api/review/status');   // 서버 상태 확인 (응답 없음 → 안내 그대로)
  requests = [];

  // 저장 흐름: 폼 값을 넣고 서버에 저장 (가짜 fetch). 청산·플래시론 열은 거래의 이벤트에서 자동으로 채운다
  const form = (label, note = '') => { els['input[name="rv-label"]:checked'] = label ? { value: label } : null; elem('#rv-note').value = note; elem('#rv-name').value = ' 정 '; elem('#rv-msg').textContent = ''; };
  ctx.$ = s => s in els ? els[s] : elem(s);
  const ev = it => ({ liquidation: it.events.liquidation.length ? 1 : 0, flash_loan: it.events.flash.length ? 1 : 0 });
  // 자료의 118건에는 청산·플래시론 이벤트가 없다 (모두 0). 이벤트가 있는 가짜 거래로 자동 채움을 확인한다
  assert(review.items.every(it => !ev(it).liquidation && !ev(it).flash_loan));
  ctx.it0 = it0; ctx.evIt = { ...it0, events: { ...it0.events, liquidation: ['LiquidationCall'], flash: ['FlashLoan'] } };
  els['input[name="rv-label"]:checked'] = { value: 'arbitrage' }; elem('#rv-note').value = ''; elem('#rv-name').value = '정';
  assert.deepEqual(JSON.parse(JSON.stringify(run('rvForm(evIt)'))), { label: 'arbitrage', liquidation: true, flash_loan: true, note: '', labeler: '정' });
  assert.deepEqual([run('rvBody(evIt, rvForm(evIt))').liquidation, run('rvBody(evIt, rvForm(evIt))').flash_loan], [1, 1]);
  assert.deepEqual([run('rvBody(it0, rvForm(it0))').liquidation, run('rvBody(it0, rvForm(it0))').flash_loan], [0, 0]);
  // 서버 상태를 모르면(파일·서버 없음)에도 단추는 '저장' 하나, 누르면 저장하지 않고 한 줄만. 이때 서버 상태를 한 번 물어본다
  run(`renderReview('${it0.n}')`);
  assert(main.innerHTML.includes('<button class="btn" id="rv-send">저장</button>') && !/rv-local|rv-draft|rv-other|CSV/.test(main.innerHTML));
  await tick();
  assert.equal(requests[0][0], '/api/review/status');
  requests = [];
  form('arbitrage');
  els['#rv-send'].listeners.click();
  assert.equal(els['#rv-msg'].textContent, '지금은 저장할 수 없습니다');
  assert(!requests.length && !JSON.parse(store['radius-review-v1'] || '{"done":{}}').done[it0.tx]);   // 요청도, 로컬 확정도 없다
  // 서버가 켜져 있어도 닫혀 있고 토큰이 없으면 같은 문구
  run('rvServer = { enabled: true, open: false }');
  run(`renderReview('${it0.n}')`);
  assert(main.innerHTML.includes('<button class="btn" id="rv-send">저장</button>'));
  ctx.it = it0;
  form('arbitrage');
  els['#rv-msg'].textContent = '';
  els['#rv-send'].listeners.click();
  assert.equal(els['#rv-msg'].textContent, '지금은 저장할 수 없습니다');
  assert(!requests.length);
  run("rvToken = 'tok'");
  run(`renderReview('${it0.n}')`);   // 토큰이 있으면 같은 '저장' 단추가 서버로 보낸다
  const fm0 = main.innerHTML;
  assert(fm0.includes('<button class="btn" id="rv-send">저장</button>') && !fm0.includes('서버에 저장'));
  assert(!/<details[^>]* open/.test(fm0));
  assert(!text(fm0).includes('토큰을 넣은 뒤') && text(fm0).includes('저장하면 고칠 수 없습니다'));
  replies.push([503, { error: '이 서버는 검토 라벨 저장이 꺼져 있습니다', disabled: true }]);
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  assert(els['#rv-msg'].textContent.includes('꺼져 있습니다') && els['#rv-msg'].textContent.includes('HTTP 503') && !els['#rv-msg'].textContent.includes('CSV'));
  assert(!JSON.parse(store['radius-review-v1'] || '{"done":{}}').done[it0.tx]);
  const [url, opt] = requests[0];
  assert.equal(url, '/api/review');
  assert.equal(opt.headers['X-Review-Token'], 'tok');
  assert.deepEqual(JSON.parse(opt.body), { id: it0.id, tx_hash: it0.tx, label: 'arbitrage', ...ev(it0), note: '', labeler: '정', guide_version: review.guide_version });
  replies.push([201, { ok: true, record_id: 'r-1', reviewed_at: '2026-11-14T00:00:00Z' }]);
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  let saved = JSON.parse(store['radius-review-v1']);
  assert.equal(saved.done[it0.tx].channel, 'server');
  assert.equal(saved.done[it0.tx].record_id, 'r-1');
  assert.equal(saved.name, '정');
  assert.equal(ctx.location.hash, `/review/${nextN(it0.n, [it0.n])}`);   // 저장하면 다음 미작성 건으로 간다
  assert(!JSON.stringify(saved).includes('tok'));        // 토큰은 브라우저 저장소에 남지 않는다
  // 저장한 거래는 다시 그리면 내 라벨만
  run(`renderReview('${it0.n}')`);
  assert(main.innerHTML.includes('rv-saved') && !main.innerHTML.includes('id="rv-form"'));

  // 연결 실패: 한 줄만, 저장 기록은 남지 않는다
  const it1 = review.items[1];
  run(`renderReview('${it1.n}')`);
  form('unclear', '로그를 다 못 읽음');
  replies.push(new Error('offline'));
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  assert(els['#rv-msg'].textContent === '서버에 연결하지 못했습니다' && !JSON.parse(store['radius-review-v1']).done[it1.tx]);
  // 입력 중인 값은 목록 상태가 '입력 중'
  const it2 = review.items[2];
  run(`renderReview('${it2.n}')`);
  form('not_arbitrage', '돌아오지 않음');
  els['#rv-form'].listeners.input();
  saved = JSON.parse(store['radius-review-v1']);
  assert.equal(saved.drafts[it2.tx].label, 'not_arbitrage');
  assert(!saved.done[it2.tx]);
  run('renderReview(null)');
  const lt2 = text(main.innerHTML);
  assert(lt2.includes(`1/${review.items.length} 저장`) && lt2.includes('저장됨 · 정') && lt2.includes('입력 중') && !lt2.includes('CSV'));
  // 입력하면 초안이 자동 저장되어, 다시 그려도(창 크기 변경·글꼴 로드) 값이 남는다
  const it3 = review.items[3];
  run(`renderReview('${it3.n}')`);
  form('lp_redemption', '적던 메모');
  els['#rv-form'].listeners.input();
  saved = JSON.parse(store['radius-review-v1']);
  assert.deepEqual([saved.drafts[it3.tx].label, saved.drafts[it3.tx].note], ['lp_redemption', '적던 메모']);
  run(`renderReview('${it3.n}')`);
  assert(main.innerHTML.includes('value="lp_redemption" checked') && main.innerHTML.includes('value="적던 메모"'));
  assert(main.innerHTML.includes('<details id="rv-more" open>') && main.innerHTML.includes('id="rv-note-wrap">'));   // 다른 라벨을 골랐고 메모가 있으니 펼쳐 둔다
  // 열린 모드(서버 REVIEW_OPEN): 토큰 칸이 숨겨지고, 토큰 없이도 저장 요청이 나간다 (헤더 없음)
  run("rvToken = ''");
  requests = [];
  replies.push([200, { enabled: true, open: true, used: 3, limit: 300, guide_version: review.guide_version }]);
  run('renderReview(null)');
  await tick(); await tick();
  assert(main.innerHTML.includes('id="rv-token-label"') && !main.innerHTML.includes('id="rv-token-label" hidden'));   // 상태 응답 전에는 그대로
  assert.equal(els['#rv-token-label'].hidden, true);
  assert(els['#rv-server'].textContent.includes('서버 저장 켜짐 (토큰 없이)') && els['#rv-server'].textContent.includes('3/300'));
  run('renderReview(null)');
  assert(main.innerHTML.includes('id="rv-token-label" hidden'));
  assert(text(main.innerHTML).includes('이름을 적습니다.') && !text(main.innerHTML).includes('검토 토큰이 있으면') && els['#rv-step1'].textContent === '이름을 적습니다.');   // 열린 모드: 토큰 칸 숨김, 1번 문구 줄임
  run('rvServer = null'); run('renderReview(null)');   // (아래에서 열린 모드로 되돌린다)
  assert(text(main.innerHTML).includes('받은 검토 토큰이 있으면 넣습니다') && !main.innerHTML.includes('id="rv-token-label" hidden'));   // 열린 모드가 아니면 지금처럼
  // 새 번호 주소: 첫 선택 건은 '선택' 묶음의 첫 건 (옛 번호 순서로 첫 건), 이전은 먼저 볼 것의 마지막
  run(`renderReview('${NN(NF + 1)}')`);
  const o60 = origV.find(x => !isFirst(x));
  assert(main.innerHTML.includes(`<h1>${NN(NF + 1)}</h1>`) && main.innerHTML.includes(`href="#/review/${NN(NF)}"`) && main.innerHTML.includes(`href="#/review/${NN(NF + 2)}"`) && run(`RV.items.find(x => x.n === '${NN(NF + 1)}').id`) === o60.id);
  run('rvServer = { enabled: true, open: true, used: 3, limit: 300, guide_version: RV.guide_version }');
  const it4 = review.items[4];
  run(`renderReview('${it4.n}')`);
  form('arbitrage');
  requests = [];
  replies.push([201, { ok: true, record_id: 'r-9', reviewed_at: '2026-11-14T00:00:00Z' }]);
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  assert.equal(requests.length, 1);
  assert.equal(requests[0][0], '/api/review');
  assert(!('X-Review-Token' in requests[0][1].headers));
  assert.equal(JSON.parse(store['radius-review-v1']).done[it4.tx].record_id, 'r-9');
  // 열린 모드로 확인된 상태에서는 토큰 없이도 '저장' 하나가 주 단추
  run(`renderReview('${review.items[5].n}')`);
  assert(main.innerHTML.includes('<button class="btn" id="rv-send">저장</button>') && !main.innerHTML.includes('검토 토큰') && !main.innerHTML.includes('토큰을 넣은 뒤'));
  // 메모 칸: 판단 불가를 고르면 나타나고, 다른 라벨이면 '메모 추가'로만 연다
  const memo = () => [els['#rv-note-wrap'].hidden, els['#rv-note-add'].hidden];
  form('arbitrage'); els['#rv-form'].listeners.change();
  assert.deepEqual(memo(), [true, false]);
  form('unclear'); els['#rv-form'].listeners.change();
  assert.deepEqual(memo(), [false, true]);
  form('not_arbitrage'); els['#rv-form'].listeners.change();
  assert.deepEqual(memo(), [true, false]);
  els['#rv-note-add'].listeners.click();
  assert.deepEqual(memo(), [false, true]);
  // 판단 불가인데 메모가 비면 저장하지 않는다 (서버와 같은 규칙)
  form('unclear'); ctx.it = review.items[5]; requests = [];
  run('rvSend(it, false)');
  assert(els['#rv-msg'].textContent.includes('이유') && !requests.length);
  // 판단 불가로 저장해 둔 초안은 다시 열면 메모 칸이 보인다
  const tmp = rvDraftHtml();
  function rvDraftHtml() { ctx.it = review.items[6]; ctx.dr = { name: '정', drafts: { [review.items[6].tx]: { label: 'unclear', note: '', labeler: '정' } }, done: {} }; return run('rvItemHtml(it, dr)'); }
  assert(tmp.includes('id="rv-note-wrap">') && tmp.includes('id="rv-note-add" class="muted" style="background:none;border:0;padding:0;font:inherit;font-size:12.5px;text-decoration:underline;cursor:pointer" hidden'));
  run('rvServer = null');
  // 망가진 저장소도 빈 값으로 읽는다
  store['radius-review-v1'] = '{not json';
  assert.deepEqual(JSON.parse(JSON.stringify(run('rvLoad()'))), { name: '', drafts: {}, done: {} });

  // AI에게 물어보기: 서버가 켜 둔 경우에만 라벨 카드 아래·'자세히 보기' 위에 접어 둔다. 답은 글자로만, 대화는 다른 건으로 가면 비운다
  store = {};
  const cA = review.items[7], cB = review.items[8];
  ctx.cA = cA;
  const pg = () => run('rvItemHtml(cA, rvLoad())');
  assert(run('rvChatAsked') && !pg().includes('rv-chat'));                 // 위에서 이미 한 번 물어봤고(응답 없음) 블록 없음
  run('rvChat = { enabled: false }');
  assert(!pg().includes('rv-chat') && !pg().includes('AI에게 물어보기'));     // 꺼져 있으면 아예 그리지 않는다
  run('rvChat = { enabled: true }');
  const ch = pg(), cat = id => ch.indexOf(`id="${id}"`);
  assert(cat('rv-form') > 0 && cat('rv-form') < cat('rv-chat') && cat('rv-chat') < cat('rv-tx'), 'chat between form and details');
  assert(ch.lastIndexOf('</section>', cat('rv-chat')) > cat('rv-form') && ch.slice(cat('rv-form'), cat('rv-chat')).includes('저장하면 고칠 수 없습니다'));   // 라벨 카드가 끝난 뒤
  const cb = ch.slice(ch.lastIndexOf('<details', cat('rv-chat')), ch.lastIndexOf('<details', cat('rv-tx')));
  assert(cb.startsWith('<details class="rules-d" id="rv-chat"') && !cb.includes(' open>') && text(cb).includes('AI에게 물어보기') && text(cb).includes('이 거래의 자료만 보고 답합니다. 틀릴 수 있어 참고용입니다.'));
  assert(!/password|암호|rv-chat-key/.test(cb) && cb.includes('id="rv-chat-q"') && cb.includes('<button type="button" class="btn" id="rv-chat-send">보내기</button>'));   // 암호 칸 없음
  assert((cb.match(/font-size:16px/g) || []).length === 1 && (cb.match(/width:100%/g) || []).length === 1 && (cb.match(/box-sizing:border-box/g) || []).length === 1);   // 휴대폰: 질문 칸 글자 16px, 폭 100%
  // 저장한 건도 같은 자리 (저장한 라벨 아래, 자세히 보기 위)
  ctx.dn = { name: '', drafts: {}, done: { [cA.tx]: { label: 'arbitrage', reviewed_at: 'x' } } };
  const sv = run('rvItemHtml(cA, dn)');
  assert(sv.indexOf('id="rv-saved"') < sv.indexOf('id="rv-chat"') && sv.indexOf('id="rv-chat"') < sv.indexOf('id="rv-tx"'));
  // 보내기: 암호 헤더 없이 이 건의 id·질문·이전 대화만. 보내는 동안 단추를 끄고 '답하는 중…'
  run(`renderReview('${cA.n}')`);
  requests = [];
  elem('#rv-chat-q').value = '  왜 손해인가요?  ';
  const evil = '<script>alert(1)</script><img src=x onerror=alert(2)>\n<a href="javascript:x">둘째 줄</a>';
  replies.push([200, { answer: evil }]);
  els['#rv-chat-send'].listeners.click();
  assert(els['#rv-chat-send'].disabled === true && els['#rv-chat-msg'].textContent === '답하는 중…');
  assert.equal(requests[0][0], '/api/review/chat');
  assert.deepEqual(JSON.parse(JSON.stringify(requests[0][1].headers)), { 'Content-Type': 'application/json' });
  assert.deepEqual(JSON.parse(requests[0][1].body), { id: cA.id, question: '왜 손해인가요?', history: [] });
  await tick(); await tick();
  const lg = els['#rv-chat-log'].innerHTML;
  assert(!/<script|<img|<a /.test(lg) && lg.includes(ctx.esc(evil)) && ctx.esc(evil).includes('\n'));   // 글자로만 (줄바꿈은 pre-wrap)
  assert(lg.includes('왜 손해인가요?') && lg.includes('white-space:pre-wrap'));
  assert(els['#rv-chat-send'].disabled === false && els['#rv-chat-msg'].textContent === '' && els['#rv-chat-q'].value === '');
  assert(!JSON.stringify(store).includes('왜 손해인가요?'));                 // 대화는 브라우저 저장소에 남지 않는다
  // 두 번째 질문: 앞 대화를 함께 보낸다
  elem('#rv-chat-q').value = '가스비는?';
  requests = [];
  replies.push([200, { answer: '둘째 답' }]);
  els['#rv-chat-send'].listeners.click();
  assert.deepEqual(JSON.parse(requests[0][1].body).history, [{ q: '왜 손해인가요?', a: evil }]);
  await tick(); await tick();
  assert(els['#rv-chat-log'].innerHTML.includes('둘째 답'));
  // 같은 건을 다시 그리면(창 크기 변경) 대화가 남고, 다른 건으로 가면 비운다
  run(`renderReview('${cA.n}')`);
  assert(main.innerHTML.includes('가스비는?') && main.innerHTML.includes('둘째 답'));
  run(`renderReview('${cB.n}')`);
  assert(main.innerHTML.includes('id="rv-chat"') && main.innerHTML.includes('id="rv-chat-q"') && !main.innerHTML.includes('가스비는?'));
  run(`renderReview('${cA.n}')`);
  assert(!main.innerHTML.includes('가스비는?'));
  // 오류: 한 줄 (분당 제한·하루 한도 429, 연결 실패, 빈 질문, 긴 질문). 실패한 질문은 대화에 넣지 않는다
  elem('#rv-chat-q').value = '질문';
  replies.push([429, { error: '질문이 너무 잦습니다. 1분에 5회까지입니다. 잠시 뒤 다시 보내 주세요', rate: true }]);
  els['#rv-chat-send'].listeners.click();
  await tick(); await tick();
  assert(els['#rv-chat-msg'].textContent === '질문이 너무 잦습니다. 1분에 5회까지입니다. 잠시 뒤 다시 보내 주세요 (HTTP 429)' && els['#rv-chat-send'].disabled === false);
  assert.equal(run('rvChatLog.turns.length'), 0);
  replies.push([429, { error: '오늘(UTC) AI 질문 500회를 모두 썼습니다. 내일 다시 시도해 주세요', quota: true }]);
  els['#rv-chat-send'].listeners.click();
  await tick(); await tick();
  assert(els['#rv-chat-msg'].textContent.includes('500회') && els['#rv-chat-msg'].textContent.includes('HTTP 429'));
  replies.push(new Error('offline'));
  els['#rv-chat-send'].listeners.click();
  await tick(); await tick();
  assert.equal(els['#rv-chat-msg'].textContent, '서버에 연결하지 못했습니다');
  requests = [];
  elem('#rv-chat-q').value = '   ';
  els['#rv-chat-send'].listeners.click();
  elem('#rv-chat-q').value = 'x'.repeat(1001);
  els['#rv-chat-send'].listeners.click();
  assert(!requests.length && els['#rv-chat-msg'].textContent.includes('1,000자'));
  // 응답 전에 다른 건으로 넘어가면 늦게 온 답은 버린다
  elem('#rv-chat-q').value = '늦은 질문';
  replies.push([200, { answer: '늦은 답' }]);
  els['#rv-chat-send'].listeners.click();
  run(`renderReview('${cB.n}')`);
  await tick(); await tick();
  assert(!els['#rv-chat-log'].innerHTML.includes('늦은 답') && !run('rvChatLog.turns.length'));
  // 처음 연 거래 화면에서 상태를 한 번 묻고, 켜져 있으면 '자세히 보기' 앞에 끼워 넣는다. 꺼져 있으면 아무것도 넣지 않는다
  for (const [st, want] of [[{ enabled: true }, true], [{ enabled: false }, false]]) {
    run('rvChat = null; rvChatAsked = false; rvServer = { enabled: true, open: true }');
    let put = null;
    els['#rv-tx'] = { insertAdjacentHTML: (pos, h) => { put = [pos, h]; } };
    requests = [];
    replies.push([200, st]);
    run(`renderReview('${cA.n}')`);
    assert(!main.innerHTML.includes('rv-chat'));
    await tick(); await tick();
    assert.deepEqual(requests.map(r => r[0]), ['/api/review/chat/status']);
    assert.equal(!!put, want);
    if (want) assert(put[0] === 'beforebegin' && put[1].startsWith('<details class="rules-d" id="rv-chat"'));
    run(`renderReview('${cA.n}')`);
    assert.equal(main.innerHTML.includes('id="rv-chat"'), want);
    assert.equal(requests.length, 1);                                       // 다시 묻지 않는다
    delete els['#rv-tx'];
  }
  run('rvChat = null; rvServer = null');
  console.log('Review chat: hidden when off, between label card and details when on, text-only answers, no key, cleared per item passed');
  // 서버 기록 기준 상태: 다른 기기에서 저장한 건은 '저장됨 · 이름', 다음 미작성 이동이 건너뛴다, 늦게 와도 화면을 갱신한다
  {
    store = {}; run('rvSaved = null; rvSavedAsked = false; rvServer = null; rvToken = ""');
    const ord = run('rvOrder()'), a0 = ord[0], a1 = ord[1], a2 = ord[2];
    const rec = (it, who, label = 'arbitrage') => ({ label, flash_loan: 0, liquidation: 0, labeler: who, reviewed_at: '2026-11-15T03:04:05Z' });
    savedReqs = 0; savedReply = [200, { items: { [a0.tx]: rec(a0, '김기덕'), [a1.tx]: rec(a1, '<b>이</b>', 'not_arbitrage') } }];
    run('renderReview(null)');
    assert.equal(savedReqs, 1);
    await tick(); await tick();
    const lt2 = main.innerHTML;
    assert(text(lt2).includes(`2/${review.items.length} 저장`) && lt2.includes('저장됨 · 김기덕') && !lt2.includes('<b>이</b>') && lt2.includes('저장됨 · &#60;b&#62;이&#60;/b&#62;'));
    assert.equal(run(`rvNextHash(RV.items.find(x => x.id === '${a0.id}'))`), `/review/${a2.n}`);   // 둘째도 서버 기록이라 건너뛴다
    run(`renderReview('${a2.n}')`); run(`renderReview(null)`);
    assert.equal(savedReqs, 1);                                         // 다시 받지 않는다
    // 상세: 로컬 done 없이 서버 기록이 있으면 폼 대신 저장한 라벨, 이름이 다르면 '저장한 라벨 (이름)'
    run(`renderReview('${a0.n}')`);
    let d = main.innerHTML;
    assert(d.includes('id="rv-saved"') && !d.includes('id="rv-form"') && text(d).includes('저장한 라벨 (김기덕)아비트라지') && !text(d).includes('내 라벨') && text(d).includes('서버에 저장됨 (2026-11-15T03:04:05Z).') && d.includes('저장됨 · 김기덕'));
    store['radius-review-v1'] = JSON.stringify({ name: '김기덕', drafts: {}, done: {} });
    run(`renderReview('${a0.n}')`);
    assert(text(main.innerHTML).includes('내 라벨아비트라지'));
    run(`renderReview('${a1.n}')`);
    assert(main.innerHTML.includes('저장한 라벨 (&#60;b&#62;이&#60;/b&#62;)') && !main.innerHTML.includes('<b>이</b>'));
    // 받지 못하면(403·오류) 지금처럼 로컬만
    for (const bad of [[403, { error: 'x' }], new Error('offline')]) {
      store = {}; run('rvSaved = null; rvSavedAsked = false'); savedReply = bad; savedReqs = 0;
      run('renderReview(null)'); await tick(); await tick();
      assert(savedReqs === 1 && text(main.innerHTML).includes(`0/${review.items.length} 저장`) && !main.innerHTML.includes('저장됨 ·') && run('rvSaved') === null);
    }
    // 상세를 먼저 열고 응답이 늦게 오면: 그 건이 서버에 저장됐으면 다시 그리고, 아니면 입력 폼은 그대로 두고 태그만 갱신
    for (const [it, saved] of [[a0, true], [a2, false]]) {
      store = {}; run('rvSaved = null; rvSavedAsked = false'); savedReply = [200, { items: { [a0.tx]: rec(a0, '김기덕') } }];
      run(`renderReview('${it.n}')`);
      const before = main.innerHTML;
      assert(before.includes('id="rv-form"'));                            // 응답 전에는 둘 다 폼
      els['#rv-state'] = { textContent: '' };
      await tick(); await tick();
      assert.equal(main.innerHTML.includes('id="rv-saved"'), saved);
      if (!saved) assert(main.innerHTML === before && els['#rv-state'].textContent === '미작성');
      delete els['#rv-state'];
    }
    // 저장 성공 직후에는 메모리에도 반영된다
    store = {}; run('rvSaved = null; rvSavedAsked = true; rvServer = { enabled: true, open: true }');
    ctx.itF = a2; els['input[name="rv-label"]:checked'] = { value: 'not_arbitrage' }; elem('#rv-note').value = ''; elem('#rv-name').value = '정';
    replies.push([201, { ok: true, record_id: 'r-7', reviewed_at: '2026-11-16T00:00:00Z' }]);
    run('rvSend(itF)'); await tick(); await tick();
    assert.deepEqual(JSON.parse(JSON.stringify(run('rvSaved')[a2.tx])), { label: 'not_arbitrage', flash_loan: 0, liquidation: 0, labeler: '정', reviewed_at: '2026-11-16T00:00:00Z' });
    assert.equal(run(`rvState(itF, rvLoad())`), '저장됨 · 정');
    run('rvSaved = null; rvSavedAsked = false; rvServer = null; rvToken = ""'); store = {}; savedReply = new Error('no server');
    console.log('Review server state: saved-by-other shown as 저장됨 · 이름, next skips it, late response, 403/offline fallback, esc passed');
  }
  console.log('Review page: data without verifier status, suggestion and evidence graph, single save button, server and no-server paths passed');
})().catch(e => { console.error(e); process.exit(1); });
