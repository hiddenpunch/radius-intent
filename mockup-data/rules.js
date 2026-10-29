// 규칙 탐지 엔진 (목업 인라인용 · node 검증용 겸용)
const BRIDGE_M = new Set(['bridge', 'depositNative', 'depositV3', 'depositForBurn', 'depositErc20']);
const isBridge = (m, nm) => BRIDGE_M.has(m) || /RelayDepository|RelayApprovalProxy|SpokePool|Bridge|Wormhole|TokenMessenger|GasZip/i.test(nm || '');
const ms = r => new Date(r.t + 'Z').getTime();
const eth = r => Number(r.wei) / 1e18;
const has = (r, s) => r.tok.some(x => x[0] === s);
const isBuy = r => r.out && r.ok && (/ETHForTokens/i.test(r.m) || (/swap/i.test(r.m) && has(r, '+') && (r.wei > 0n || has(r, '-'))));
const isSell = r => r.out && r.ok && (/TokensForETH/i.test(r.m) || (/swap/i.test(r.m) && r.tok.some(x => x[0] === '-' && !/USDC|WETH/.test(x[1]))));
const lookalike = (a, b) => a && b && a.toLowerCase() !== b.toLowerCase() && a.slice(2, 6).toLowerCase() === b.slice(2, 6).toLowerCase() && a.slice(-3).toLowerCase() === b.slice(-3).toLowerCase();

function detectRules(rows) {
  const out = rows.filter(r => r.out);
  const R = {};

  // R1 입금 → 매수 → 반출 사이클
  const cycles = []; let until = 0;
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i];
    if (!r.ok || r.out || ms(r) < until || eth(r) < 0.05) continue;
    const t0 = ms(r); const buys = []; let br = null;
    for (let j = i + 1; j < rows.length && ms(rows[j]) - t0 <= 30 * 60e3; j++) {
      const q = rows[j]; if (!q.out || !q.ok) continue;
      if (isBridge(q.m, q.pn)) { if (buys.length) { br = q; break; } }
      else if (isBuy(q)) buys.push(q);
    }
    if (buys.length && br) { cycles.push({ start: r, buys, bridge: br, members: [r, ...buys, br], delay: ms(buys[0]) - t0, dur: ms(br) - t0 }); until = ms(br); }
  }
  const med = a => { const s = a.slice().sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : 0; };
  R.cycle = { hit: cycles.length >= 3, n: cycles.length, delay: med(cycles.map(c => c.delay)), dur: med(cycles.map(c => c.dur)), members: cycles.flatMap(c => c.members), cycles };

  // R2 왕복 스왑: 매수와 매도가 비슷하게 섞이고, 방향이 자주 바뀐다
  const swaps = out.filter(r => isBuy(r) || isSell(r));
  const dirs = swaps.map(r => isBuy(r) ? 'B' : 'S');
  let switches = 0; for (let i = 1; i < dirs.length; i++) if (dirs[i] !== dirs[i - 1]) switches++;
  const nb = dirs.filter(d => d === 'B').length, ns = dirs.length - nb;
  const balance = dirs.length ? Math.min(nb, ns) / dirs.length : 0;
  const switchRate = dirs.length > 1 ? switches / (dirs.length - 1) : 0;
  R.roundtrip = { hit: dirs.length >= 30 && balance >= 0.35 && switchRate >= 0.5, buys: nb, sells: ns, balance, switchRate, members: swaps };

  // R3 같은 금액 반복
  const valued = out.filter(r => r.wei > 0n);
  const cnt = new Map(); for (const r of valued) cnt.set(String(r.wei), (cnt.get(String(r.wei)) || 0) + 1);
  let topW = null, topC = 0; for (const [w, c] of cnt) if (c > topC) { topW = w; topC = c; }
  const share3 = valued.length ? topC / valued.length : 0;
  R.fixed = { hit: topC >= 5 && share3 >= 0.4, n: topC, of: valued.length, share: share3, wei: topW, members: valued.filter(r => String(r.wei) === topW) };

  // R4 받아서 넘기기: 받은 뒤 72시간 안에 다른 곳으로 의미 있는 금액을 보냄, 보내는 곳 3곳 이하
  const ins = rows.filter(r => !r.out && (r.wei > 0n || has(r, '+')));
  const fwd = []; const peersOut = new Set(out.filter(r => r.wei > 0n || has(r, '-')).map(r => r.peer.toLowerCase()));
  for (const a of ins) {
    const b = out.find(q => ms(q) > ms(a) && ms(q) - ms(a) <= 72 * 3600e3 && q.peer.toLowerCase() !== a.peer.toLowerCase() && (eth(q) >= 0.001 || q.tok.some(x => x[0] === '-' && x[2] >= 1)));
    if (b) fwd.push([a, b]);
  }
  R.relay = { hit: fwd.length >= 3 && peersOut.size <= 3, n: fwd.length, peers: peersOut.size, members: fwd.flat() };

  // R5 위장 주소 접촉: 진짜 상대(내가 서명해 보낸 곳)와 앞 4·끝 3자리가 같은 다른 주소가 보낸 거래
  const genuine = [...new Set(out.map(r => r.peer.toLowerCase()))];
  const pois = rows.filter(r => !r.out && genuine.some(g => lookalike(r.peer, g)));
  const mimicked = [...new Set(pois.map(r => genuine.find(g => lookalike(r.peer, g))))];
  R.lookalike = { hit: pois.length >= 1, n: pois.length, from: [...new Set(pois.map(r => r.peer))], mimicked, members: pois };

  // R6 24시간 가동
  const hrs = new Array(24).fill(0); for (const r of out) hrs[+r.k.slice(11, 13)]++;
  const tot = out.length; const H = -hrs.filter(c => c).reduce((s, c) => s + (c / tot) * Math.log(c / tot), 0);
  const even = tot ? H / Math.log(24) : 0;
  const spanD = tot ? (ms(out[out.length - 1]) - ms(out[0])) / 864e5 : 0;
  R.allday = { hit: even >= 0.9 && spanD >= 7 && tot >= 50, even, spanD, members: [] };

  // 규칙 판정 (시범)
  let verdict = '판정 보류';
  if (R.cycle.hit) verdict = '아비트라지 후보 (대응 시장 미검증)';
  else if (R.roundtrip.hit) verdict = '왕복 스왑 봇';
  else if (R.relay.hit) verdict = '거래소 중계 지갑';
  else if (R.fixed.hit && Number(R.fixed.wei) < 1e13) verdict = '주소 위장 공격';
  else if (!R.allday.hit && tot >= 30) verdict = '사람 행동에 가까움';
  R.verdict = verdict;
  return R;
}
if (typeof module !== 'undefined') module.exports = { detectRules, isBridge, isBuy, isSell };
