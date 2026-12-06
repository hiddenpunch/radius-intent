/* Offline regression for #/review/sandwich (77-review-sandwich.js): list S01~S91 apart from the 116 arbitrage items,
   item screen (suggestion name, order picture front → victims → back, Etherscan/Basescan links, Flashblock line, profit as reference,
   folded gates), sandwich label values, save body (set: sandwich, own guide version), server-saved state by id, and that the
   arbitrage list keeps its numbers and is not redrawn over the sandwich page. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = f => JSON.parse(fs.readFileSync(path.join(__dirname, f), 'utf8'));
const review = read('review_items.json'), suggestions = read('review_suggestions.json'), sandwich = read('review_sandwich.json');
const src = f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8');

function context() {
  const els = {};
  const elem = id => els[id] || (els[id] = { id, value: '', checked: false, textContent: '', innerHTML: '', hidden: false, listeners: {}, addEventListener(ev, fn) { this.listeners[ev] = fn; } });
  const t = { els, elem, store: {}, replies: [], requests: [], savedReply: new Error('no server') };
  const ctx = {
    D: { review: JSON.parse(JSON.stringify(review)), reviewSuggestions: suggestions, reviewSandwich: sandwich },
    esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`), short: s => s.slice(0, 6) + '…' + s.slice(-4),
    scanTx: s => `https://basescan.org/tx/${s}`, scanAddr: s => `https://basescan.org/address/${s}`, nf: v => Number(v).toLocaleString('ko-KR'), icTx: '', icGrid: '',
    toast: () => {}, location: { protocol: 'https:', hash: '' }, document: { title: '' }, $: s => elem(s), $$: () => [],
    localStorage: { getItem: k => t.store[k] ?? null, setItem: (k, v) => { t.store[k] = String(v); } },
    fetch: (url, opt) => {
      if (url === '/api/review/saved') return t.savedReply instanceof Error ? Promise.reject(t.savedReply) : Promise.resolve({ status: t.savedReply[0], json: () => Promise.resolve(t.savedReply[1]) });
      t.requests.push([url, opt]); const r = t.replies.shift() ?? new Error('no server');
      return r instanceof Error ? Promise.reject(r) : Promise.resolve({ status: r[0], json: () => Promise.resolve(r[1]) });
    },
  };
  vm.createContext(ctx);
  for (const f of ['69-evidence.js', '76-review.js', '77-review-sandwich.js']) vm.runInContext(src(f), ctx);
  t.ctx = ctx; t.run = s => vm.runInContext(s, ctx); t.main = elem('#main');
  return t;
}
const text = h => h.replace(/<[^>]+>/g, '');
const tick = () => new Promise(r => setTimeout(r, 0));
const items = sandwich.items, byStatus = st => items.find(x => x.suggestion.status === st);

(async () => {
  const t = context(), { run, main } = t;
  t.ctx.location.hash = '#/review/sandwich';

  // 목록: 91건, 체인별 묶음, 탭(샌드위치가 선택됨), 아비트라지와 섞이지 않는다
  run('renderReviewSandwich(null)');
  const rows = [...main.innerHTML.matchAll(/data-href="#\/review\/sandwich\/(S\d+)"/g)].map(m => m[1]);
  assert.deepEqual(rows, items.map(x => x.n));
  assert.equal(rows.length, 91);
  assert(!/data-href="#\/review\/R\d+"/.test(main.innerHTML));
  const lt = text(main.innerHTML);
  assert(lt.includes('0/91 저장') && lt.includes('이더리움 53건') && lt.includes('Base 38건') && lt.includes('sandwich-guide-v1'));
  assert(main.innerHTML.includes('data-tab="#/review/sandwich" class="on"') && main.innerHTML.includes('data-tab="#/review"') && lt.includes('아비트라지 116건') && lt.includes('샌드위치 91건'));
  assert(main.innerHTML.indexOf('이더리움</b>') < main.innerHTML.indexOf('data-href') && main.innerHTML.indexOf('Base</b>') > main.innerHTML.indexOf('data-href="#/review/sandwich/S53"'));
  for (const w of ['정답', '정밀도', '정확도']) assert(!lt.includes(w), w);

  // 아비트라지 목록: 번호·건수 그대로, 탭만 더해진다
  run('renderReview(null)');
  const arb = [...main.innerHTML.matchAll(/data-href="#\/review\/(R\d+)"/g)].map(m => m[1]);
  assert.equal(arb.length, 116);
  assert.deepEqual([...arb].sort(), Array.from({ length: 116 }, (_, i) => `R${String(i + 1).padStart(2, '0')}`).sort());
  assert(main.innerHTML.includes('data-tab="#/review" class="on"') && text(main.innerHTML).includes('0/116 저장'));
  assert.equal(run("RV.items.filter(x => !x.excluded).map(x => x.id).join()"), review.items.filter(x => !x.excluded).map(x => x.id).join());

  // 이더리움 통과 건: 제안, 근거 칩, 순서 그림(앞 → 피해자 → 뒤), Etherscan 링크, 손익은 참고, 라벨은 미리 고르지 않는다
  const e = items.find(x => x.chain === 'eth' && x.suggestion.status === 'sandwich_validated');
  run(`renderReviewSandwich('${e.n}')`);
  let h = main.innerHTML, ht = text(h);
  assert(ht.includes('제안: 샌드위치') && ht.includes('근거 8개 모두 충족') && !ht.includes('공격자 손해'));
  const iF = h.indexOf('앞 거래 · 공격자'), iV = h.indexOf('피해자 1 · 같은 방향'), iB = h.indexOf('뒤 거래 · 공격자');
  assert(iF > 0 && iF < iV && iV < iB, 'order');
  for (const l of e.legs) assert(h.includes(`https://etherscan.io/tx/${l.tx}`), l.tx);
  assert(!h.includes('basescan.org') && h.includes(`https://etherscan.io/block/${e.block}`));
  assert(ht.includes('같은 풀') && ht.includes(`앞과 뒤 사이 거래 ${e.between.transactions}건`) && !ht.includes('Flashblock 조각:'));
  assert(ht.includes('공격자 손익 · 참고 (라벨 기준 아님)') && ht.includes('가스 뺀 값'));
  assert(h.includes('<details id="rs-gates"') && ht.includes('근거 8개 보기') && ht.includes('끼어들 수 있는 순서'));
  assert(h.includes('value="sandwich"') && h.includes('value="not_sandwich"') && h.includes('value="unclear"') && !h.includes('checked') && !h.includes('arbitrage"'));
  assert(h.indexOf('id="rv-suggest"') < h.indexOf('id="rv-form"') && h.indexOf('id="rv-form"') < h.indexOf('id="rv-tx"'));
  assert(h.includes('<details class="rules-d" id="rv-tx"'));   // 주소·순번 표는 접혀 있다
  // 되판 양 차이: 참고 한 줄 (라벨 기준 아님). 0.01% 이하는 '정확히 되팖'
  assert(Math.abs(Number(e.closure) - 1) <= 1e-4 && ht.includes('앞에서 산 양과 되판 양 차이: ') && ht.includes('(정확히 되팖) · 참고 (라벨 기준 아님)'));
  assert(ht.includes('차이 10% 안') && !ht.includes('1만분의 1'));

  // sandwich-v4: 되판 양이 1.8% 달라도 되팖 근거는 충족. 모양은 모두 충족이고 스왑 해석 확인만 판단 불가라 손익 계산 못 함 (S02, 이더리움)
  const s02 = items.find(x => x.n === 'S02');
  assert.equal(sandwich.verifier, 'sandwich-v4');
  assert.equal(s02.suggestion.gates.find(g => g.id === 'closed_round_trip').status, 'met');
  run(`renderReviewSandwich('S02')`);
  ht = text(main.innerHTML);
  assert(ht.includes('앞에서 산 양과 되판 양 차이: 1.8% · 참고 (라벨 기준 아님)') && !ht.includes('정확히 되팖') && ht.includes('제안: 샌드위치 (손익 계산 못 함)'));
  for (const w of ['정답', '정밀도', '정확도']) assert(!ht.includes(w), w);
  assert.equal(run(`rsClosureText({ closure: '1.0001' })`), '0.01% 이하 (정확히 되팖)');
  assert.equal(run(`rsClosureText({ closure: '1' })`), '0% (정확히 되팖)');
  assert.equal(run(`rsClosureText({ closure: '0.9' })`), '10%');
  assert.equal(run(`rsClosureText({ closure: '1.00011' })`), '0.011%');

  // 판정기 상태 이름: 손해인 샌드위치, 보류, 아님
  run(`renderReviewSandwich('${byStatus('sandwich_unprofitable').n}')`);
  assert(text(main.innerHTML).includes('제안: 샌드위치 + 공격자 손해') && text(main.innerHTML).includes('모양은 맞고'));
  run(`renderReviewSandwich('${byStatus('hold').n}')`);
  assert(text(main.innerHTML).includes('제안 없음') && text(main.innerHTML).includes('판정기가 판단하지 못한 후보입니다'));
  // 모양은 모두 충족, 손익 근거만 판단 불가: 샌드위치 (손익 계산 못 함). 보류(제안 없음)는 모양 근거가 판단 불가인 건만
  assert(sandwich.statuses.includes('sandwich_profit_unknown'));
  const pu = byStatus('sandwich_profit_unknown');
  run(`renderReviewSandwich('${pu.n}')`);
  ht = text(main.innerHTML);
  assert(ht.includes('제안: 샌드위치 (손익 계산 못 함)') && ht.includes('모양은 맞고, 공격자 손익은 계산하지 못했습니다') && !ht.includes('제안 없음'));
  const SHAPE = ['closed_round_trip', 'victim_same_direction', 'attacker_identity', 'victim_distinct', 'ordering_feasible'];
  for (const x of items) {
    const shapeMet = x.suggestion.gates.filter(g => SHAPE.includes(g.id)).every(g => g.status === 'met');
    if (x.suggestion.status === 'sandwich_profit_unknown') assert(shapeMet, x.n);
    if (x.suggestion.status === 'hold') assert(!shapeMet, x.n);
  }
  // 풀에 ETH 가 없는 건: 시작 토큰을 ETH 로 환산해 가스 뺀 값을 ETH 로 보인다 (환산 근거는 title)
  const pe = items.find(x => x.profit.eth && x.profit.net_raw == null);
  run(`renderReviewSandwich('${pe.n}')`);
  ht = text(main.innerHTML);
  assert(ht.includes('(ETH 로 환산)') && main.innerHTML.includes(`title="${t.ctx.esc(pe.profit.eth.basis)}"`), pe.n);
  run(`renderReviewSandwich('${byStatus('not_sandwich').n}')`);
  assert(text(main.innerHTML).includes('제안: 샌드위치 아님') && text(main.innerHTML).includes('이유'));

  // Base 건: Basescan 링크, 추정 Flashblock 조각, 피해자가 많으면 3건만 그리고 나머지는 한 줄
  const b = items.find(x => x.chain === 'base' && x.legs.length > 6);
  run(`renderReviewSandwich('${b.n}')`);
  h = main.innerHTML; ht = text(h);
  assert(h.includes(`https://basescan.org/tx/${b.legs[0].tx}`) && !h.includes('etherscan.io'));
  assert(ht.includes('추정 Flashblock 조각:') && h.includes('· 조각 '));
  assert(ht.includes(`피해자 ${b.legs.length - 2 - 3}건 더`) && !h.slice(0, h.indexOf('id="rv-tx"')).includes('피해자 4 ·'));
  for (const l of b.legs) assert(h.includes(l.tx), l.tx);   // 숨긴 피해자도 '자세히 보기' 표에는 있다
  const early = items.find(x => x.chain === 'base' && x.flashblocks.victims.every(v => v > x.flashblocks.front) && x.flashblocks.block <= 10);
  run(`renderReviewSandwich('${early.n}')`);
  assert(text(main.innerHTML).includes('앞이 모든 피해자보다 이른 조각'));

  // 비공개 주소는 가린 글자로만 (링크 없음)
  const masked = items.find(x => JSON.stringify(x.legs).includes('…'));
  run(`renderReviewSandwich('${masked.n}')`);
  assert(main.innerHTML.includes('title="비공개 주소라 가렸습니다"'));

  // 입력 검사: 샌드위치 라벨 값만
  assert.equal(run("rsCheck({label: '', labeler: 'a'})"), '라벨을 하나 고르세요.');
  assert.equal(run("rsCheck({label: 'arbitrage', labeler: 'a'})"), '라벨을 하나 고르세요.');
  assert(run("rsCheck({label: 'unclear', note: ' ', labeler: 'a'})").includes('이유'));
  assert(run("rsCheck({label: 'sandwich', labeler: ' '})").includes('이름'));
  assert.equal(run("rsCheck({label: 'not_sandwich', labeler: '정'})"), null);

  // 저장: 서버가 꺼져 있으면 보내지 않는다
  run(`renderReviewSandwich('${e.n}')`);
  t.elem('input[name="rv-label"]:checked').value = 'sandwich'; t.elem('#rv-note').value = ''; t.elem('#rv-name').value = '정';
  run(`rsSend(RS.items.find(x => x.n === '${e.n}'))`);
  assert.equal(t.elem('#rv-msg').textContent, '지금은 저장할 수 없습니다');
  const posts = () => t.requests.filter(([u]) => u === '/api/review');
  assert.equal(posts().length, 0);
  // 열린 서버: 본문에 묶음·검토 번호·앞 거래 해시·샌드위치 기준 판
  run("rvServer = { enabled: true, open: true, used: 0, limit: 300, guide_version: 'label-guide-v2' }");
  t.replies.push([201, { ok: true, record_id: 'r-1', reviewed_at: '2026-12-06T09:00:00Z' }]);
  run(`rsSend(RS.items.find(x => x.n === '${e.n}'))`);
  await tick(); await tick();
  assert.equal(posts().length, 1);
  const [, opt] = posts()[0], sent = JSON.parse(opt.body);
  assert.deepEqual(sent, { set: 'sandwich', id: e.id, tx_hash: e.legs[0].tx, label: 'sandwich', liquidation: 0, flash_loan: 0, note: '', labeler: '정', guide_version: 'sandwich-guide-v1' });
  const next = items[items.indexOf(e) + 1];
  assert.equal(t.ctx.location.hash, `/review/sandwich/${next.n}`);
  const st = JSON.parse(t.store['radius-review-sandwich-v1']);
  assert.equal(st.done[e.id].record_id, 'r-1');
  assert(!t.store['radius-review-v1'] || !Object.keys(JSON.parse(t.store['radius-review-v1']).done || {}).length);   // 아비트라지 저장소는 그대로
  t.ctx.location.hash = '#/review/sandwich';
  run(`renderReviewSandwich('${e.n}')`);
  assert(main.innerHTML.includes('id="rv-saved"') && text(main.innerHTML).includes('내 라벨샌드위치') && !main.innerHTML.includes('id="rv-form"'));

  // AI 질문: 켜져 있으면 같은 접힌 칸이 저장 칸 아래·자세히 보기 위에 (id 는 SW###)
  run('rvChat = { enabled: true }');
  run(`renderReviewSandwich('${byStatus('hold').n}')`);
  h = main.innerHTML;
  assert(h.indexOf('id="rv-form"') < h.indexOf('id="rv-chat"') && h.indexOf('id="rv-chat"') < h.indexOf('id="rv-tx"'));

  // 서버 저장 상태(GET /api/review/saved 의 sandwich): 검토 번호와 앞 거래 해시가 맞을 때만 '저장됨 · 이름'
  {
    const u = context(); u.ctx.location.hash = '#/review/sandwich';
    const [a0, a1] = items;
    u.savedReply = [200, { items: { [a0.legs[0].tx]: { label: 'arbitrage', labeler: 'ARBNAME', reviewed_at: 'x' } },
      sandwich: { [a0.id]: { tx_hash: a0.legs[0].tx, label: 'sandwich', labeler: '김', reviewed_at: '2026-12-06T01:02:03Z' },
        [a1.id]: { tx_hash: '0x' + '0'.repeat(64), label: 'not_sandwich', labeler: '다른 후보', reviewed_at: 'y' } } }];
    u.run('renderReviewSandwich(null)');
    await tick(); await tick();
    const l = text(u.main.innerHTML);
    assert(l.includes('저장됨 · 김') && !l.includes('다른 후보') && !l.includes('ARBNAME') && l.includes('1/91 저장'));
    u.run(`renderReviewSandwich('${a0.n}')`);
    assert(u.main.innerHTML.includes('id="rv-saved"') && text(u.main.innerHTML).includes('저장한 라벨 (김)샌드위치'));
  }

  // 아비트라지 목록을 연 직후 샌드위치로 옮기면, 늦게 온 아비트라지 저장 상태가 샌드위치 화면을 덮지 않는다
  {
    const u = context();
    u.savedReply = [200, { items: {}, sandwich: {} }];
    u.ctx.location.hash = '#/review';
    u.run('renderReview(null)');
    u.ctx.location.hash = '#/review/sandwich';
    u.run('rsSavedAsked = true');   // 샌드위치 쪽 응답은 이미 받았다고 두고, 아비트라지 쪽 응답만 늦게 온다
    u.run('renderReviewSandwich(null)');
    await tick(); await tick();
    assert(u.main.innerHTML.includes('data-href="#/review/sandwich/S01"') && !/data-href="#\/review\/R\d+"/.test(u.main.innerHTML));
  }

  console.log('test_review_sandwich.js ok');
})().catch(e => { console.error(e); process.exit(1); });
