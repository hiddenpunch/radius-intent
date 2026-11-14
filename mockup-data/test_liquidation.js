/* Offline regression for #/liquidation (71-liquidation.js) and the '청산 근거' section, with the actual liquidation.json. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = p => JSON.parse(fs.readFileSync(path.join(__dirname, p), 'utf8'));
const liquidation = read('liquidation.json');
const screen = read('screen_review.json');
const direct = read('direct_evidence.json');
const source = ['67-screen.js', '69-evidence.js', '71-liquidation.js'].map(f => fs.readFileSync(path.join(__dirname, 'app/js', f), 'utf8')).join('');
const main = { innerHTML: '', addEventListener() {} };
const ctx = { D: { screen, direct, liquidation }, document: {}, esc: s => String(s ?? '').replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`),
  short: s => s.slice(0, 6) + '…' + s.slice(-4), scanTx: s => `tx:${s}`, scanAddr: s => `addr:${s}`, nf: v => Number(v).toLocaleString('ko-KR'),
  pct: v => Math.round(v * 100) + '%', identicon: () => '', icGrid: '', route: {}, location: {}, $: () => main, $$: () => [] };
vm.createContext(ctx);
vm.runInContext(source, ctx);
const run = s => vm.runInContext(s, ctx);
const plain = x => JSON.parse(JSON.stringify(x));
const text = () => main.innerHTML.replace(/<[^>]+>/g, '');

// 7개 근거 설명은 데이터의 근거 목록과 1:1, 상태 이름은 판정기의 네 상태
assert.deepEqual(liquidation.meta.gates, plain(Object.keys(run('LQ_GATE_NAME'))));
assert.deepEqual(liquidation.meta.gates, plain(Object.keys(run('LQ_GATE_TEXT'))));
assert.deepEqual(Object.keys(liquidation.runs.known_arb5.counts), plain(run('LQ_STATUS_ORDER')));
// 가린 주소·해시는 링크를 걸지 않는다
assert(!run("lqTx('0x1234ab…cdef')").includes('href'));
assert(run("lqTx('0x" + '1'.repeat(64) + "')").includes('href="tx:0x'));
assert(!run("lqAddr('0x1234…abcd')").includes('href'));
// 자산 표시: 소수 자릿수를 알면 기호와 함께, 가치가 없으면 '가치 미산정'
assert.equal(run("lqSide({token:'0xab', symbol:'WETH', amount:'1.05', raw:'1050000000000000000', value_eth:'1.05'})").replace(/<[^>]+>/g, ''), '1.05 WETH (1.05 ETH)');
assert(run("lqSide({token:'0x" + 'a'.repeat(40) + "', symbol:null, amount:null, raw:'7', value_eth:null})").includes('원시 단위'));
assert(run("lqSide({token:'0xab', symbol:'X', amount:'1', raw:'1', value_eth:null})").includes('가치 미산정'));

// 화면: 실행 4개의 개수는 JSON 값 그대로, 알려진 5개는 주소가 가려진 채로
run('renderLiquidation()');
const page = text(), kn = liquidation.runs.known_arb5;
assert(page.includes('청산 판정기'));
for (const g of liquidation.meta.gates) assert(page.includes(run(`LQ_GATE_NAME[${JSON.stringify(g)}]`)));
assert(page.includes(`청산 거래 ${Number(kn.transactions).toLocaleString('ko-KR')}건`));
assert.equal((main.innerHTML.match(/<details class="rules-d">/g) || []).length, kn.episodes.length + 1);  // 거래마다 하나 + 규칙 목록
for (const e of kn.episodes) assert(/…/.test(e.eoa), 'known_arb5 행은 가린다');
// 가린 실행: 블록·시각·해시가 함께 있으면 공개 체인에서 전체 주소를 되찾을 수 있다 → 순번 ID 만, 금액은 유효숫자 3자리, 원시 수량 없음
const sig = v => String(v).replace(/^-/, '').replace(/e[+-]?\d+$/, '').replace('.', '').replace(/^0+/, '').length;
for (const k of ['known_arb5', 'controls']) for (const [i, e] of liquidation.runs[k].episodes.entries()) {
  assert.equal(e.id, `청산 ${String(i + 1).padStart(2, '0')}`);
  assert(e.tx == null && e.block == null && e.time == null, `${k} 행에 블록·시각·해시가 없다`);
  for (const l of e.liquidations) for (const s of [l.debt, l.collateral]) {
    assert.equal(s.raw, null);
    for (const v of [s.amount, s.value_eth]) if (v != null) assert(sig(v) <= 3, v);
  }
  for (const [key, v] of Object.entries(e.money)) if (typeof v === 'string') assert(sig(v) <= 3, `${key} ${v}`);
  for (const g of e.gates) assert(!/[1-9]\d{5,}/.test(g.detail) && !/0x[0-9a-f]{64}/i.test(g.detail), g.detail);
}
for (const b of kn.by_eoa) for (const v of [b.bonus_eth, b.validated_net_eth]) assert(sig(v) <= 3, v);
assert(!/T\d\d:\d\d/.test(JSON.stringify(liquidation.runs.known_arb5)) && !/T\d\d:\d\d/.test(JSON.stringify(liquidation.stages)), '초 단위 시각 없음');
for (const s of liquidation.stages.known_arb5) assert(!('window' in s));
assert(main.innerHTML.includes('(블록·시각·해시 비공개)') && !main.innerHTML.includes('블록 #'));
assert(!/0x[0-9a-f]{40}/i.test(JSON.stringify(kn)), 'known_arb5 블록에 가리지 않은 주소가 없다');
assert(!/0x[0-9a-f]{40}/i.test(JSON.stringify(liquidation.runs.controls)));
assert(!/0x[0-9a-f]{40}/i.test(JSON.stringify(liquidation.stages)));
for (const s of Object.values(liquidation.agreement.sets)) assert(page.includes(`${s.agreement.k}/${s.agreement.n}`));

// 공개 표본 행(무작위 300개)은 해시 링크·블록·시각을 그린다. 스왑과 공개 시장 거래는 따로 센다. 보너스가 이익보다 크면 그렇다고 적는다
ctx.pub = Object.assign(plain(kn.episodes[0]), { id: null, tx: '0x' + '2'.repeat(64), block: 123, time: '2026-10-01T00:00:00.000Z', swaps: 0, generic_markets: 1 });
ctx.pub.money = Object.assign(ctx.pub.money, { bonus_eth: '0.5', gross_eth: '0.01', bonus_share: '1', verified: true });
const pub = run('lqEpisodeHtml(pub, true)'), pubText = pub.replace(/<[^>]+>/g, '');
assert(pub.includes('href="tx:0x') && pubText.includes('블록 #123') && pubText.includes('2026-10-01 00:00:00.000 UTC'));
assert(pubText.includes('해석된 스왑 0건 · 공개 시장 확인 거래 1건') && !pubText.includes('건 포함)'));
assert(pubText.includes('보너스 0.5 ETH 가 가스 전 이익 0.01 ETH 보다 큼'));

// 주소 상세 '청산 근거': 청산 거래가 없으면 그리지 않고, 있으면 거래마다 펼침
assert.equal(run("lqAddressSection('0x" + '0'.repeat(40) + "')"), '');
assert.equal(run('lqAddressSection("0x00", {transactions: 0, counts: {}, episodes: []})'), '');
ctx.x = { transactions: kn.episodes.length, counts: kn.counts, episodes: kn.episodes.slice(0, 2) };
const sec = run('lqAddressSection("0x00", x)');
assert(sec.includes('청산 근거') && (sec.match(/<details/g) || []).length === 2 && sec.includes('<details class="rules-d" open>'));

// 67-screen.js 연결: 청산 단계 이름·다음 확인·결정 순서
for (const g of ['liquidation_strong', 'liquidation_episode']) {
  assert(run(`SR_GROUP[${JSON.stringify(g)}]`)[0].startsWith('청산'));
  assert(run(`SR_NEXT[${JSON.stringify(g)}]`).includes('청산 근거'));
  assert.equal(run(`srDecided({group: ${JSON.stringify(g)}})`), 0);
}
// 주소 상세: 저장된 300개 주소(청산 거래 없음)에는 '청산 근거'가 없고, 실시간 결과에 청산이 있으면 '거래 근거' 다음에 나온다
ctx.a0 = screen.addresses[0];
run('renderScreenAddr(a0)');
assert(!main.innerHTML.includes('<h3>청산 근거</h3>'));
ctx.live = { direct: direct.addresses[screen.addresses[0].address], tokens: {}, liquidation: ctx.x,
  meta: { to_block_hex: '0x1', n_per_target: 50, versions: { criteria: 'c', verifier: 'v' }, requests: {}, code_sha256: {} } };
run('renderScreenAddr(a0, live)');
const html = main.innerHTML;
assert(html.includes('<h3>청산 근거</h3>') && html.indexOf('<h3>거래 근거</h3>') < html.indexOf('<h3>청산 근거</h3>'));
console.log('test_liquidation.js ok');
