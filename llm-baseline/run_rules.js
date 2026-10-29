// build_packs.py 가 만든 행 목록에 PoC 규칙 엔진을 돌려 결과만 출력한다.
const fs = require('fs');
const { detectRules, isBuy, isSell } = require('../mockup-data/rules.js');
const kst = t => new Date(new Date(t + 'Z').getTime() + 9 * 3600e3).toISOString();
const rows = JSON.parse(fs.readFileSync(process.argv[2])).map(r => ({ ...r, k: kst(r.t), wei: BigInt(r.wei) }));
const R = detectRules(rows);
if (process.argv.includes('--detail')) {
  const details = Object.fromEntries(Object.entries(R).map(([key, value]) => [key,
    value && typeof value === 'object'
      ? Object.fromEntries(Object.entries(value).filter(([k]) => k !== 'cycles').map(([k, v]) =>
          [k, k === 'members' ? v.slice(0, 6) : v]))
      : value]));
  details.roundtrip.examples = {
    buys: R.roundtrip.members.filter(isBuy).slice(0, 2),
    sells: R.roundtrip.members.filter(r => !isBuy(r) && isSell(r)).slice(0, 2)
  };
  details.relay.example_pairs = [];
  for (let i = 0; i < Math.min(R.relay.members.length, 4); i += 2) {
    details.relay.example_pairs.push([R.relay.members[i], R.relay.members[i + 1]]);
  }
  console.log(JSON.stringify(details, (_key, value) => typeof value === 'bigint' ? value.toString() : value));
  process.exit(0);
}
const pick = k => ({ hit: R[k].hit, n: R[k].n ?? null });
console.log(JSON.stringify({ verdict: R.verdict, cycle: pick('cycle'), roundtrip: { hit: R.roundtrip.hit }, fixed: pick('fixed'), relay: pick('relay'), lookalike: pick('lookalike'), allday: { hit: R.allday.hit, even: +R.allday.even.toFixed(2) } }));
