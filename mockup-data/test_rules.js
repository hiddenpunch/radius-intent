const { detectRules } = require('./rules.js');
const ev = require('./events.json');
const kst = t => new Date(new Date(t + 'Z').getTime() + 9 * 3600e3).toISOString();
const NAMES = { '0xbcf1d8f8e1b11a85c99d780fc2ed2a42eda7a047':'아비트라지 봇','0xf22cdb20645601f2a88e8cf33cd7aafdfa00f440':'사람 같은 지갑','0x5ad23b36897e13753d40a7d790d096ea40582c36':'왕복 스왑 봇','0x27f82210689e5edbdb66344daba90dbe82366598':'거래소 중계','0x27f85a583c8088e96df72111fd23dcc154e00598':'위장 공격' };
for (const [a, list] of Object.entries(ev)) {
  const rows = list.map(x => ({ t: x.t, k: kst(x.t), out: x.dir === 'out', m: x.m, wei: BigInt(x.wei), peer: x.peer, pn: x.peer_name || '', tok: x.tok, ok: x.ok, h: x.h })).sort((p, q) => p.t < q.t ? -1 : 1);
  const R = detectRules(rows);
  console.log(`\n=== ${NAMES[a]} → 규칙 판정: ${R.verdict}`);
  console.log(`  R1 사이클 ${R.cycle.hit ? '✓' : '·'} n=${R.cycle.n} 입금→첫매수 ${Math.round(R.cycle.delay/1000)}초 사이클 ${Math.round(R.cycle.dur/60000)}분`);
  console.log(`  R2 왕복   ${R.roundtrip.hit ? '✓' : '·'} 매수 ${R.roundtrip.buys}/매도 ${R.roundtrip.sells} 균형=${R.roundtrip.balance.toFixed(2)} 전환=${R.roundtrip.switchRate.toFixed(2)}`);
  console.log(`  R3 고정액 ${R.fixed.hit ? '✓' : '·'} ${R.fixed.n}/${R.fixed.of} (${R.fixed.share.toFixed(2)}) wei=${R.fixed.wei}`);
  console.log(`  R4 중계   ${R.relay.hit ? '✓' : '·'} n=${R.relay.n} 보낸곳=${R.relay.peers}`);
  console.log(`  R5 위장   ${R.lookalike.hit ? '✓' : '·'} n=${R.lookalike.n} from=${R.lookalike.from.map(x=>x.slice(0,10))} 흉내=${R.lookalike.mimicked.map(x=>x.slice(0,10))}`);
  console.log(`  R6 24시간 ${R.allday.hit ? '✓' : '·'} 균등=${R.allday.even.toFixed(2)} 기간=${R.allday.spanD.toFixed(0)}일`);
}
