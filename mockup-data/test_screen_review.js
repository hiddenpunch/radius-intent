/* Offline render regression for #/screen: actual screen_review.json, every address, missing values. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const screen = JSON.parse(fs.readFileSync(path.join(__dirname, 'screen_review.json'), 'utf8'));
const direct = JSON.parse(fs.readFileSync(path.join(__dirname, 'direct_evidence.json'), 'utf8'));
const source = fs.readFileSync(path.join(__dirname, 'app/js/67-screen.js'), 'utf8') + fs.readFileSync(path.join(__dirname, 'app/js/69-evidence.js'), 'utf8');
const main = { innerHTML: '', addEventListener() {} };
const ctx = { D: { screen, direct }, document: {}, esc: s => String(s ?? ''), short: s => s.slice(0, 10),
  scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'),
  pct: v => Math.round(v * 100) + '%', identicon: () => '', icGrid: '', route: {}, location: {},
  $: () => main, $$: () => [] };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');

// 분포 (v10-direct-v3, 검증기 v3): 121 / 85 / 61, 아비트라지 단계 33 (정황 강함 9 · 에피소드 24). v8-direct·v9(검증기 v2) 는 123 / 91 / 61 / 25, v7-direct(검증기 v1) 는 127 / 103 / 61 / 9, v6 은 132 / 107 / 61 / 0
const groups = {};
for (const a of screen.addresses) groups[a.group] = (groups[a.group] || 0) + 1;
assert.deepEqual(groups, { automation_suspect: 121, insufficient: 85, pending_data: 61, arbitrage_episode: 24, arbitrage_strong: 9 });
assert.deepEqual(screen.counts, groups);
vm.runInContext('renderScreenList()', ctx);
let t = text();
for (const [label, n] of [['전체', 300], ['자동화 의심', 121], ['근거 부족', 85], ['판정 보류', 61], ['아비트라지 단계', 33]]) assert(t.includes(`${label}${n}개`), label);
assert(t.includes('저장된 검사 결과 조회 · 새 분석 아님'));
assert(t.includes('직접 근거 검증기가 거래 단위로 확인한 주소입니다 (정황 강함 9 · 에피소드 근거 24)'));
assert(!t.includes('구조상 0'));
assert(t.includes('#' + ctx.nf(parseInt(screen.meta.collection.to_block, 16))));
assert.equal((main.innerHTML.match(/data-href="#\/screen\/0x/g) || []).length, 300 + 10);
assert(!main.innerHTML.includes('undefined') && !main.innerHTML.includes('NaN'));
// 대표 10건: 이전 단계 → 현재 단계, 현재 단계는 주소 목록 단계와 같다
assert.equal(screen.representatives.length, 10);
for (const r of screen.representatives) {
  const a = screen.addresses.find(x => x.address === r.address);
  assert.equal(a.group, r.current_group);
}
assert(t.includes('아비트라지봇(정황강함)→근거 부족'));
// 필터: 단계별 개수만 남는다
for (const [g, n] of [['automation_suspect', 121], ['insufficient', 85], ['pending_data', 61], ['arbitrage_strong', 9], ['arbitrage_episode', 24], ['rep', 10]]) {
  vm.runInContext(`renderScreenList('${g}')`, ctx);
  assert.equal((main.innerHTML.match(/data-href="#\/screen\/0x/g) || []).length, n + 10, g);
}
// 상세: 300개 전부 렌더, 화면 값이 JSON 값과 같은지
const NEXT = { automation_suspect: '점수 구성과 반복 거래를 확인하고, 실제 거래 근거(호출 컨트랙트의 거래)를 검토한다.',
  insufficient: '관측 기간·수집 범위와 근거 항목을 확인한다. 정상 주소로 단정하지 않는다.',
  pending_data: '표시된 보류 사유(예: 매도 후 ETH 수령 미관측)를 추가 확인한다.',
  arbitrage_episode: '아래 거래 근거의 검증된 거래를 BaseScan에서 확인한다. 봇인지는 아직 판단하지 않는다.',
  arbitrage_strong: '아래 거래 근거의 검증된 거래를 BaseScan에서 확인한다. 확정 라벨은 사람이 붙여야 한다.' };
const STEP = { arbitrage_strong: 1, arbitrage_episode: 1, pending_data: 2, automation_suspect: 3, insufficient: 4 };
ctx.list = screen.addresses;
screen.addresses.forEach((a, i) => {
  vm.runInContext(`renderScreenAddr(list[${i}])`, ctx);
  const h = main.innerHTML, s = text();
  assert(!h.includes('undefined') && !h.includes('NaN'), a.address);
  assert(h.includes(a.address));
  assert(h.includes(`<span class="tag">${ctx.esc(({ arbitrage_strong: '아비트라지 정황 강함', arbitrage_episode: '아비트라지 에피소드 근거' })[a.group] || '')}`) || !a.group.startsWith('arbitrage'), a.address);
  // 한 줄 결론은 단계 라벨로 시작하고, 점수 합계는 KPI 칸에 (예전 머리말 '라벨 · 점수 합계 N점'을 둘로 나눔)
  assert(h.includes(`<p class="sr-concl"><b>${a.label}</b> · `), a.address);
  assert(s.includes(`점수 합계${+a.score}점 / 기준 ${screen.score_threshold}점`), a.address);
  assert(s.includes(NEXT[a.group]), a.address);
  const c = a.components;
  for (const [nm, v] of [['활동', c.activity], ['집중', c.concentration], ['교대', c.alternating_trades]]) assert(s.includes(`${+v}점${nm}`), `${a.address} ${nm}`);
  assert(s.includes(`${+a.score}점합계`));
  assert(h.includes('여기서 결정</span></td><td><div class="nm">' + STEP[a.group] + '.'), a.address);
  for (const r of a.reasons) assert(s.includes(ctx.esc(vm.runInContext('srRound', ctx)(r))), a.address);
  for (const e of a.evidence) assert(h.includes(`tx:${e.h}`), a.address);
  if (!a.evidence.length && !screen.representatives.some(r => r.address === a.address)) assert(s.includes('저장된 근거 거래 예시가 없습니다'));
  // 거래 근거 구역: 검증된 거래는 7개 근거와 BaseScan 링크, 없으면 상태별 개수와 사유
  const dx = direct.addresses[a.address];
  assert(s.includes('거래 근거직접 근거 검증기'), a.address);
  assert(s.includes(`최근 거래 ${dx.transactions}건을 검사했습니다`), a.address);
  if (dx.episodes.length) {
    for (const e of dx.episodes) assert(h.includes(`tx:${e.tx}`), a.address);
    assert((s.match(/충족/g) || []).length >= 7 * dx.episodes.length, a.address);
  } else assert(s.includes('아비트라지로 검증된 거래가 없습니다'), a.address);
  if (!dx.episodes.length && dx.counts.hold) assert(s.includes(`보류 ${dx.counts.hold}건의 주요 사유`), a.address);
  assert.equal(a.group.startsWith('arbitrage'), dx.episodes.length > 0, a.address);
  if (a.group === 'pending_data') assert(s.includes('매도 후 ETH 수령 미관측') || s.includes('ETH 수령 판단 불가'), a.address);
  else assert(s.includes('보류 사유 없음'), a.address);
  if (a.entrypoint_match) { assert.equal(c.concentration, 0); assert(s.includes('ERC-4337 EntryPoint 공식 주소라 0점')); }
  if (a.trades.status === 'insufficient_observation') { assert.equal(c.alternating_trades, 0); assert(s.includes('매도 관측 부족 → 0점')); }
  if (a.truncated.out || a.truncated.in) assert(s.includes('잘림'));
  // 점수 항목마다 펼치면 근거 거래와 관측 범위 (근거가 없으면 없다고 명시)
  for (const item of ['활동', '집중', '교대']) {
    const i = h.indexOf(`<details class="rules-d" data-item="${item}">`);
    assert(i >= 0, `${a.address} ${item}`);
    const d = h.slice(i, h.indexOf('</details>', i));
    const ev = vm.runInContext('srItemEvidence', ctx)(a, item);
    assert(d.includes(`근거 거래 ${ev.length}건 · 관측 범위`), `${a.address} ${item}`);
    assert(d.includes('관측 구간') && d.includes('이 항목이 센 건수') && d.includes('수집 잘림'));
    if (ev.length) for (const e of ev) { assert(d.includes(`tx:${e.h}`)); assert(d.includes(`#${ctx.nf(e.block)}`)); }
    else assert(d.includes('이 항목의 근거 거래 예시 없음'), `${a.address} ${item}`);
  }
  // 근거 거래 목록: 시각(UTC)·블록·토큰 수량·원문 위치
  for (const e of a.evidence) {
    assert(h.includes(`#${ctx.nf(e.block)}`), a.address);
    for (const m of e.moves) assert(h.includes(m.ptr) && (m.pos === 'external' || h.includes(`로그 #${m.pos.slice(4)}`)), `${a.address} ${e.h}`);
  }
  if (a.evidence.length) assert(h.includes(a.raw_source.file));
});
// 항목별 근거 매핑: 교대 = 매수·매도 추정, 집중 = 예시 중 최다 상대와의 거래, 활동 = 저장된 예시 없음
const itemEv = vm.runInContext('srItemEvidence', ctx);
assert.equal(screen.addresses.filter(a => itemEv(a, '교대').length).length, 60);
assert.equal(screen.addresses.filter(a => itemEv(a, '집중').length).length, 61);
assert.equal(screen.addresses.filter(a => itemEv(a, '활동').length).length, 0);
for (const a of screen.addresses) {
  for (const e of itemEv(a, '교대')) assert(['buy', 'sell'].includes(e.kind));
  for (const e of itemEv(a, '집중')) assert.equal(e.peer.toLowerCase(), a.concentration.top_peer.toLowerCase());
}
// 수량은 원시 수량과 소수 자릿수로 만든다 (USDC 6자리, 18자리 토큰)
const amt = vm.runInContext('srAmt', ctx);
assert(amt({ raw: '99903300', dec: 6, sym: 'USDC' }).includes('>99.9033</span> USDC'));
assert(amt({ raw: '339216057588663528072', dec: 18, sym: 'SOSO' }).includes('>339.216058</span> SOSO'));
assert(amt({ raw: '5', dec: 0, sym: 'TKN' }).includes('>5</span> TKN'));
assert(amt({ raw: '100000000000', dec: 18, sym: 'ETH' }).includes('>0.0000001</span> ETH'));
assert(amt({ raw: null, dec: 18 }).includes('미관측'));
assert(amt({ raw: '7', dec: null, sym: null, token: '0xabcdefabcdefabcdefabcdefabcdefabcdefabcd' }).includes('원시 단위'));
// 대표 사례는 이전 근거 거래와 이전 → 현재 단계를 보여준다
vm.runInContext(`renderScreenAddr(srByAddr('${screen.representatives[0].address}'))`, ctx);
t = text();
assert(t.includes('이전 단계 아비트라지봇(정황강함) → 현재 단계 근거 부족'));
for (const h of screen.representatives[0].previous_source_hashes) assert(main.innerHTML.includes(`tx:${h}`));
assert(t.includes('NFT 처분 대금 가능성'));
// 기준 문구는 데이터의 임계값에서 만든다
assert(t.includes('하루 100건 이상인 날이 1일이면 0.5점'));
assert(t.includes('송신 기간 7일·송신 50건 이상, 시간대 균등도 0.9 이상'));
assert(t.includes('송신 20건 이상이고 최다 상대가 80% 이상이면 1점'));
assert(t.includes('추정 매매 30건 이상 · 적은 방향 35% 이상 · 방향 전환 50% 이상이면 1점'));
// 데이터에 없는 값은 0이 아니라 미관측
vm.runInContext(`const gap = JSON.parse(JSON.stringify(list[0]));
  gap.activity.peak_daily_outgoing = null; gap.activity.evenness = null; gap.concentration.top_peer_share = null;
  gap.trades.balance = null; gap.outgoing = null; gap.window = null; gap.eth_back_coverage = {};
  renderScreenAddr(gap);`, ctx);
t = text();
assert(t.includes('하루 최대 미관측건'));
assert(t.includes('시간대 균등도 미관측'));
assert(t.includes('최다 상대 비중 미관측'));
assert(t.includes('적은 방향 미관측'));
assert(t.includes('공통 관측 구간미관측'));
// 근거 거래의 블록·시각·수량이 데이터에 없으면 미관측 (0이나 빈칸으로 만들지 않는다)
vm.runInContext(`const bare = JSON.parse(JSON.stringify(list.find(a => a.evidence.some(e => e.kind === 'buy'))));
  for (const e of bare.evidence) { delete e.block; delete e.time; e.t = null; delete e.moves; }
  delete bare.raw_source; delete bare.activity.active_days;
  renderScreenAddr(bare);`, ctx);
t = text();
const evRows = main.innerHTML.slice(main.innerHTML.indexOf('<th>원문 위치</th>'));
assert((evRows.match(/미관측/g) || []).length >= 4);
assert(t.includes('송신이 있던 날 미관측일'));
assert(!main.innerHTML.includes('undefined') && !main.innerHTML.includes('NaN'));
assert(!main.innerHTML.includes('NaN'));
console.log('Screen list, filters, all 300 details, representatives and missing values passed');
