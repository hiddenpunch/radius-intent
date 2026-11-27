/* Offline regression for #/review (76-review.js): review_items.json stays free of verifier status, layer and model score;
   the item screen shows the program's suggestion (review_suggestions.json: status, 7 gates, reasons, cycle) and the evidence graph
   without pre-selecting a label; CSV columns, input checks, server / no-server paths with a fake fetch and localStorage. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const review = JSON.parse(fs.readFileSync(path.join(__dirname, 'review_items.json'), 'utf8'));
const suggestions = JSON.parse(fs.readFileSync(path.join(__dirname, 'review_suggestions.json'), 'utf8'));
const evidence = fs.readFileSync(path.join(__dirname, 'app/js/69-evidence.js'), 'utf8');   // DE_GATE_*, deReason 재사용
const source = fs.readFileSync(path.join(__dirname, 'app/js/76-review.js'), 'utf8');

const els = {};
const elem = id => els[id] || (els[id] = { id, value: '', checked: false, textContent: '', innerHTML: '', listeners: {}, addEventListener(ev, fn) { this.listeners[ev] = fn; } });
const main = elem('#main');
let store = {}, replies = [], requests = [], routed = 0, toasts = [];
const ctx = {
  D: { review, reviewSuggestions: suggestions }, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), short: s => s.slice(0, 6) + '…' + s.slice(-4),
  scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'), icTx: '', icGrid: '',
  toast: m => toasts.push(m), route: Object.assign(() => { routed++; }, { keepScroll: false }), location: { protocol: 'https:', hash: '' },
  localStorage: { getItem: k => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } },
  document: { title: '' }, $: s => elem(s), $$: () => [],
  fetch: (url, opt) => { requests.push([url, opt]); const r = replies.shift() ?? new Error('no server'); return r instanceof Error ? Promise.reject(r) : Promise.resolve({ status: r[0], json: () => Promise.resolve(r[1]) }); },
};
vm.createContext(ctx);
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

  // CSV: 열은 review_items.json 의 columns (= review_labels.COLUMNS), 쉼표·따옴표·줄바꿈은 따옴표로 감싼다
  ctx.recs = [{ id: 'AS001', tx_hash: '0xab', label: 'unclear', liquidation: 0, flash_loan: 1, note: '쉼표, "따옴표"\n줄', labeler: '정', reviewed_at: 't', guide_version: 'g', record_id: '', channel: 'browser' }];
  const csv = run('rvCsv(recs)');
  assert.equal(csv.split('\n')[0], review.columns.join(','));
  assert(csv.includes('"쉼표, ""따옴표""\n줄"'));
  assert(csv.includes('AS001,0xab,unclear,0,1,'));
  assert(csv.endsWith(',t,g,,browser\n'));
  ctx.recs = [{ ...ctx.recs[0], note: '=1+2', labeler: '@정' }, { ...ctx.recs[0], note: '-\n"x"' }];
  const fx = run('rvCsv(recs)').split('\n');
  assert(fx[1].includes(",'=1+2,'@정,"));     // 엑셀 수식 방지 (review_labels.read_csv 가 뗀다)
  assert(fx[2].includes(',"\'-'));

  // 실제 자료 118건: review_items.json 에는 검증기 판단·층·모델 점수·예비 라벨이 없다 (제안은 review_suggestions.json 에만)
  assert.equal(review.items.length, 118);
  assert.equal(review.n, 118);
  const keys = new Set(), walk = v => { if (Array.isArray(v)) v.forEach(walk); else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) { keys.add(k); if (k !== 'tokens') walk(x); } };
  walk(review);
  for (const bad of ['reveal', 'preliminary', 'layer', 'stratum', 'strata', 'verifier', 'model_rank', 'model_score', 'score', 'rank', 'group'])
    assert(!keys.has(bad), `review_items.json has key ${bad}`);
  const rawText = JSON.stringify(review);
  for (const bad of ['arbitrage_validated', 'hold_top', 'hold_random', '"hold"']) assert(!rawText.includes(bad), `review_items.json contains ${bad}`);
  assert.deepEqual([...new Set(review.items.map(it => Object.keys(it).join()))].length, 1);
  assert.deepEqual(review.items.map(it => it.n), Array.from({ length: 118 }, (_, i) => `R${String(i + 1).padStart(2, '0')}`));
  assert(review.items.every(it => /^RV\d{3}$/.test(it.id)));
  const empty = { name: '정', drafts: {}, done: {} };
  ctx.empty = empty;
  // 제안 자료: 118건 모두, 층·모델 값·송신 주소 키 없음
  assert.deepEqual(Object.keys(suggestions.items).sort(), review.items.map(it => it.tx).sort());
  const sgKeys = new Set(), sgWalk = v => { if (Array.isArray(v)) v.forEach(sgWalk); else if (v && typeof v === 'object') for (const [k, x] of Object.entries(v)) { sgKeys.add(k); sgWalk(x); } };
  sgWalk(suggestions);
  for (const bad of ['layer', 'stratum', 'model_rank', 'model_score', 'score', 'rank', 'group', 'sender', 'eoa', 'contract']) assert(!sgKeys.has(bad), `review_suggestions.json has key ${bad}`);
  const want = { arbitrage_validated: '제안: 아비트라지', not_arbitrage: '제안: 아비트라지 아님', hold: '제안: 판단 불가' };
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
    assert(!top.includes('정답'), `${it.n} suggestion says 정답`);
    assert.equal((top.match(/<span class="flag /g) || []).length, 7);
    sg.gates.forEach(gt => assert(top.includes(`>${run(`DE_GATE_NAME[${JSON.stringify(gt.id)}]`)} · `), `${it.n} chip ${gt.id}`));   // 근거 7개 이름이 칩에 다 나온다
    for (const s of ['검증기 상태:', '직접 근거 검증기 v2 가 낸 판단', '근거 7개 · 왼쪽은', '미리 골라 두지 않았습니다']) assert(!top.includes(s), `${it.n} still shows ${s}`);
    assert(!/<details[^>]* open/.test(h), `${it.n} opens a fold`);
    if (sg.cycle && sg.money && sg.money.net_raw != null) assert(text(top).includes('가스 뺀 순이익'), it.n);
    assert(!h.includes(' checked'), `${it.n} pre-selects a label`);
    if (sg.reasons.length) assert(text(top).includes(sg.status === 'hold' ? '보류한 이유' : '해당 없음인 이유'), it.n);
    // 근거 그래프: 순환 다리는 주황색으로 강조, 순환 밖 스왑·해석 못 한 스왑은 흐리게, 스왑이 없으면 '그릴 스왑이 없음'
    const g = h.slice(at('rv-graph'), at('rv-form'));
    const legs = sg.cycle ? sg.cycle.legs.length + it.swaps.filter(s => !sg.cycle.legs.some(l => l.i === s.i)).length : it.swaps.length;
    assert.equal((g.match(/<line /g) || []).length, legs, `${it.n} graph edges`);
    assert.equal((g.match(/marker-end="url\(#rv-arrow-hot\)"/g) || []).length, sg.cycle ? sg.cycle.legs.length : 0, `${it.n} highlighted legs`);
    assert.equal((g.match(/stroke-dasharray="4 3"\/><text[^>]*>로그 #/g) || []).length, it.undecoded_swaps.length, `${it.n} undecoded`);
    if (sg.cycle) assert(text(g).includes('출발 토큰 순증가') && text(g).includes('가스비') && text(g).includes('가스 뺀 순이익'), it.n);
    else assert(!g.includes('rv-arrow-hot)') && !text(g).includes('순증가'), it.n);
    assert.equal(g.includes('그릴 스왑이 없음'), it.swaps.length === 0 && !sg.cycle, `${it.n} empty graph text`);
    seen[sg.status] = (seen[sg.status] || 0) + 1;
    assert(!/href="#\/(?!review)/.test(h), `${it.n} links to another screen`);
    assert(h.includes(`tx:${it.tx}`) && h.includes('Basescan 에서 열기'));
    assert(h.includes('L2 실행비') && h.includes('L1 데이터비'));
    assert.equal((h.match(/<tr><td class="num">\d+<\/td><td class="num">#/g) || []).length, it.swaps.length);   // 스왑 순서 행
    assert.equal((h.match(/<tr><td class="num">#\d+<\/td>/g) || []).length, it.transfers.length);             // 토큰 이동 행
    assert(h.includes(`<summary>스왑 순서 ${it.swaps.length}건 보기`) && h.includes(`<summary>토큰 이동 ${it.transfers.length}건 보기</summary>`), `${it.n} folds`);
    assert(!h.includes('undefined') && !h.includes('NaN'), it.n);
    assert(h.includes('value="정"'));   // 목록에서 적은 이름이 폼에 들어간다
    if (i === 0) assert(h.includes('#/review/R02') && !h.includes('#/review/R00'));
  }
  assert.deepEqual(seen, { arbitrage_validated: 59, not_arbitrage: 29, hold: 30 });
  // V4 다리: 시장 주소(PoolManager)와 풀 id 를 함께 적는다 (같은 PoolManager 의 다른 풀이 구별된다)
  const v4 = review.items.find(it => (suggestions.items[it.tx].cycle || { legs: [] }).legs.some(l => l.pool));
  ctx.it = v4;
  const v4pool = suggestions.items[v4.tx].cycle.legs.find(l => l.pool).pool, v4h = run('rvItemHtml(it, empty)');
  assert(v4h.includes(`풀 ${ctx.short(v4pool)}`) && !v4h.includes(`addr:${v4pool}`));
  // 제안 자료가 없는 거래도 화면이 깨지지 않는다
  ctx.noSg = { ...review.items[0], tx: '0x' + '0'.repeat(64) };
  assert(text(run('rvItemHtml(noSg, empty)')).includes('이 거래의 제안 자료가 없습니다'));
  // 가짜 거래: 스왑 0건 + 해석 못 한 로그 1건 -> '그릴 스왑이 없음'과 흐린 로그 상자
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
  delete main.clientWidth; delete ctx.innerWidth;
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

  // 목록 화면: 118행, 상태, 서버 없음 안내 (정답셋·층·검증기 문구 없음)
  run('renderReview(null)');
  const lt = text(main.innerHTML);
  assert.equal((main.innerHTML.match(/data-href="#\/review\/R\d+"/g) || []).length, 118);
  assert(lt.includes('0/118 저장') && lt.includes('13,251건') && !lt.includes('정답셋') && !lt.includes('검증기 결과') && lt.includes('사용 순서') && lt.includes('CSV 내려받기 (0건)') && lt.includes(`시드 ${review.seed}`));
  assert(!lt.includes('아비트라지 검증') && !lt.includes('비아비트라지') && !main.innerHTML.includes('rv-saved'));  // 거래별 판단 값은 없다
  assert.equal(requests[0][0], '/api/review/status');   // 서버 상태 확인 (응답 없음 → 안내 그대로)
  requests = [];

  // 저장 흐름: 폼 값을 넣고 서버에 저장 (가짜 fetch)
  const form = (label, note = '') => { els['input[name="rv-label"]:checked'] = label ? { value: label } : null; elem('#rv-liq').checked = false; elem('#rv-flash').checked = true; elem('#rv-note').value = note; elem('#rv-name').value = ' 정 '; elem('#rv-msg').textContent = ''; };
  ctx.$ = s => s in els ? els[s] : elem(s);
  run(`renderReview('${it0.n}')`);
  assert(main.innerHTML.includes('id="rv-form"'));
  form('');
  els['#rv-send'].listeners.click();
  assert.equal(els['#rv-msg'].textContent, '라벨을 하나 고르세요.');
  run('rvServer = { enabled: true, open: false }');   // 닫힌 서버로 확인된 상태 (상태를 모르면 보내 보고 서버 답을 보여 준다)
  form('arbitrage');
  els['#rv-send'].listeners.click();   // 토큰 없음
  assert(els['#rv-msg'].textContent.includes('검토 토큰이 없습니다') && !requests.length);
  run("rvToken = 'tok'");
  replies.push([503, { error: '이 서버는 검토 라벨 저장이 꺼져 있습니다', disabled: true }]);
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  assert(els['#rv-msg'].textContent.includes('꺼져 있습니다') && els['#rv-msg'].textContent.includes('HTTP 503'));
  assert(!JSON.parse(store['radius-review-v1'] || '{"done":{}}').done[it0.tx]);
  const [url, opt] = requests[0];
  assert.equal(url, '/api/review');
  assert.equal(opt.headers['X-Review-Token'], 'tok');
  assert.deepEqual(JSON.parse(opt.body), { id: it0.id, tx_hash: it0.tx, label: 'arbitrage', liquidation: 0, flash_loan: 1, note: '', labeler: '정', guide_version: review.guide_version });
  replies.push([201, { ok: true, record_id: 'r-1', reviewed_at: '2026-11-14T00:00:00Z' }]);
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  let saved = JSON.parse(store['radius-review-v1']);
  assert.equal(saved.done[it0.tx].channel, 'server');
  assert.equal(saved.done[it0.tx].record_id, 'r-1');
  assert.equal(saved.name, '정');
  assert(routed > 0);
  assert(!JSON.stringify(saved).includes('tok'));        // 토큰은 브라우저 저장소에 남지 않는다
  // 저장한 거래는 다시 그리면 내 라벨만
  run(`renderReview('${it0.n}')`);
  assert(main.innerHTML.includes('rv-saved') && !main.innerHTML.includes('id="rv-form"'));

  // 서버 없이: CSV 용으로 확정 → 내려받을 CSV 에 들어간다
  const it1 = review.items[1];
  run(`renderReview('${it1.n}')`);
  form('unclear', '로그를 다 못 읽음');
  replies.push(new Error('offline'));
  els['#rv-send'].listeners.click();
  await tick(); await tick();
  assert(els['#rv-msg'].textContent.includes('연결하지 못했습니다'));
  els['#rv-local'].listeners.click();
  saved = JSON.parse(store['radius-review-v1']);
  assert.equal(saved.done[it1.tx].channel, 'browser');
  assert.match(saved.done[it1.tx].reviewed_at, /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/);
  assert(toasts.some(t => t.includes('내려받지 않은 기록 1건')));
  // 확정 뒤 저장 화면에 내려받기 단추, 목록에 남은 건수 경고
  run(`renderReview('${it1.n}')`);
  assert(text(main.innerHTML).includes('CSV 내려받기 (내려받지 않은 기록 1건)'));
  run('renderReview(null)');
  assert(text(main.innerHTML).includes('내려받지 않은 기록 1건') && main.innerHTML.includes('id="rv-unsent"'));
  // 내려받으면 남은 건수가 0 이 된다 (내려받은 CSV 에는 두 기록 모두)
  let blobs = [], clicks = 0;
  ctx.Blob = function (parts) { blobs.push(parts.join('')); };
  ctx.URL = { createObjectURL: () => 'blob:x' };
  ctx.document.body = { appendChild() {} };
  ctx.document.createElement = () => ({ click() { clicks++; }, remove() {} });
  run('rvDownload()');
  assert.equal(clicks, 1);
  assert.equal(blobs[0].trim().split('\n').length, 3);
  assert.equal(run('rvUnsent(rvLoad())'), 0);
  run('renderReview(null)');
  assert(!main.innerHTML.includes('id="rv-unsent"'));
  ctx.both = [saved.done[it0.tx], saved.done[it1.tx]];
  const out = run('rvCsv(both)').trim().split('\n');
  assert.equal(out.length, 3);
  assert(out[2].startsWith(`${it1.id},${it1.tx},unclear,0,1,로그를 다 못 읽음,정,`) && out[2].endsWith(',browser'));
  // 초안: 확정 전 값만 저장, 목록 상태가 '초안'
  const it2 = review.items[2];
  run(`renderReview('${it2.n}')`);
  form('not_arbitrage', '돌아오지 않음');
  els['#rv-draft'].listeners.click();
  saved = JSON.parse(store['radius-review-v1']);
  assert.equal(saved.drafts[it2.tx].label, 'not_arbitrage');
  assert(!saved.done[it2.tx]);
  run('renderReview(null)');
  const lt2 = text(main.innerHTML);
  assert(lt2.includes('2/118 저장') && lt2.includes('서버에 저장') && lt2.includes('CSV 용 확정') && lt2.includes('초안'));
  // 입력하면 초안이 자동 저장되어, 다시 그려도(창 크기 변경·글꼴 로드) 값이 남는다
  const it3 = review.items[3];
  run(`renderReview('${it3.n}')`);
  form('lp_redemption', '적던 메모');
  els['#rv-form'].listeners.input();
  saved = JSON.parse(store['radius-review-v1']);
  assert.deepEqual([saved.drafts[it3.tx].label, saved.drafts[it3.tx].note], ['lp_redemption', '적던 메모']);
  run(`renderReview('${it3.n}')`);
  assert(main.innerHTML.includes('value="lp_redemption" checked') && main.innerHTML.includes('>적던 메모</textarea>'));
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
  run('rvServer = null');
  // 망가진 저장소도 빈 값으로 읽는다
  store['radius-review-v1'] = '{not json';
  assert.deepEqual(JSON.parse(JSON.stringify(run('rvLoad()'))), { name: '', drafts: {}, done: {}, exported: {} });
  console.log('Review page: data without verifier status, suggestion and evidence graph, CSV, server and no-server paths passed');
})().catch(e => { console.error(e); process.exit(1); });
