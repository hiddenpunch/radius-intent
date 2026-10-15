// Batched, read-only adapter for reproducible event and window audits.
const fs = require('fs');
const {detectRules} = require('../mockup-data/rules.js');
const jobs = JSON.parse(fs.readFileSync(0, 'utf8'));
console.log(JSON.stringify(jobs.map(events => {
  const rows = events.map(e => ({...e, out: e.dir === 'out',
    wei: BigInt(e.wei), pn: e.peer_name || '',
    k: new Date(Date.parse(e.t + 'Z') + 9 * 3600e3).toISOString()
  })).sort((a,b) => a.t.localeCompare(b.t));
  const r = detectRules(rows);
  return {verdict: r.verdict, cycles: r.cycle.cycles.map(c => ({
    start: c.start.t, end: c.bridge.t, anchor_tx: c.bridge.h.toLowerCase(),
    tx_hashes: c.members.map(m => m.h.toLowerCase()),
    buy_tx_hashes: c.buys.map(m => m.h.toLowerCase())
  }))};
})));
