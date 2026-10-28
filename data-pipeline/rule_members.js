// 행 목록에 PoC 규칙 엔진을 돌려 규칙별 요약 수치와 근거 거래(members)를 출력한다. detail_report.py 가 쓴다.
// 행 변환은 llm-baseline/run_rules.js 와 같다. rules.js 는 고치지 않는다.
const fs = require('fs');
const { detectRules } = require('../mockup-data/rules.js');
const kst = t => new Date(new Date(t + 'Z').getTime() + 9 * 3600e3).toISOString();
const rows = JSON.parse(fs.readFileSync(process.argv[2])).map(r => ({ ...r, k: kst(r.t), wei: BigInt(r.wei) }));
const R = detectRules(rows);
const tx = r => ({ h: r.h, t: r.t, out: r.out, peer: r.peer, wei: String(r.wei), m: r.m, tok: r.tok });
// 매수·매도 방향: isBuy 가 내보내지 않으므로 한 행만 넣어 rules.js 의 판정을 그대로 받는다
const dir = r => detectRules([r]).roundtrip.buys ? 'B' : 'S';
const pairs = []; for (let i = 0; i < R.relay.members.length; i += 2) pairs.push([tx(R.relay.members[i]), tx(R.relay.members[i + 1])]);
// 시간대별 송신 수: rules.js 의 allday 와 같게 KST(k) 로 센다
const hrs = new Array(24).fill(0); for (const r of rows) if (r.out) hrs[+r.k.slice(11, 13)]++;
console.log(JSON.stringify({
  verdict: R.verdict,
  roundtrip: { hit: R.roundtrip.hit, buys: R.roundtrip.buys, sells: R.roundtrip.sells, balance: R.roundtrip.balance, switchRate: R.roundtrip.switchRate,
    members: R.roundtrip.members.map(tx), dirs: R.roundtrip.members.map(dir).join('') },
  relay: { hit: R.relay.hit, n: R.relay.n, peers: R.relay.peers, pairs },
  fixed: { hit: R.fixed.hit, wei: R.fixed.wei, n: R.fixed.n, of: R.fixed.of, share: R.fixed.share, members: R.fixed.members.map(tx) },
  lookalike: { hit: R.lookalike.hit, n: R.lookalike.n, from: R.lookalike.from, mimicked: R.lookalike.mimicked, members: R.lookalike.members.map(tx) },
  allday: { hit: R.allday.hit, even: R.allday.even, spanD: R.allday.spanD, tz: 'KST', hours: hrs },
}));
