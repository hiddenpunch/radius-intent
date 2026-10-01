// build_packs.py 가 만든 행 목록에 PoC 규칙 엔진을 돌려 결과만 출력한다.
const fs = require('fs');
const { detectRules } = require('../mockup-data/rules.js');
const kst = t => new Date(new Date(t + 'Z').getTime() + 9 * 3600e3).toISOString();
const rows = JSON.parse(fs.readFileSync(process.argv[2])).map(r => ({ ...r, k: kst(r.t), wei: BigInt(r.wei) }));
const R = detectRules(rows);
const pick = k => ({ hit: R[k].hit, n: R[k].n ?? null });
console.log(JSON.stringify({ verdict: R.verdict, cycle: pick('cycle'), roundtrip: { hit: R.roundtrip.hit }, fixed: pick('fixed'), relay: pick('relay'), lookalike: pick('lookalike'), allday: { hit: R.allday.hit, even: +R.allday.even.toFixed(2) } }));
