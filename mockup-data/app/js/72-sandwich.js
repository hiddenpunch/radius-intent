/* ── 샌드위치 탐지 (mockup-data/sandwich.json 그대로 · 저장된 결과 조회, 새 분석 아님) ──
   같은 블록·같은 풀에서 앞서 사기 → 피해자 거래 → 뒤따라 팔기 3건 묶음과, 뒤따르기만 하는 백런을 센 결과다. 정답 라벨이 아니다. */
const SW = D.sandwich;
const SW_ROLE = { front: '앞서 사기', victim: '피해자 거래', back: '뒤따라 팔기' };
const SW_ROLE_TEXT = {
  front: '공격자가 피해자보다 먼저 같은 방향으로 거래해, 피해자가 받을 값을 나쁘게 밀어 놓습니다.',
  victim: '피해자는 밀려난 값에 거래합니다. 받는 토큰이 그만큼 줄어듭니다.',
  back: '공격자가 앞에서 받은 만큼을 바로 되돌려, 처음 낸 토큰보다 많이 돌려받습니다.' };
const SW_VALIDATED_ROLE = {
  sandwich_front: '샌드위치의 앞서 사기', sandwich_back: '샌드위치의 뒤따라 팔기', sandwich_victim: '샌드위치의 피해자',
  closed_round_trip_front: '이익 없는 왕복의 앞', closed_round_trip_back: '이익 없는 왕복의 뒤', closed_round_trip_victim: '이익 없는 왕복 사이 거래',
  loose_front: '느슨한 규칙(±10%)의 앞', loose_back: '느슨한 규칙(±10%)의 뒤', loose_victim: '느슨한 규칙(±10%)의 사이 거래',
  backrun_arbitrage: '백런 아비트라지 (바로 앞 거래를 되돌림)', backrun_adjacent: '바로 앞 거래의 반대 방향 (순환 없음)',
  backrun_target: '바로 다음 거래가 반대 방향으로 따라옴' };
const swMiss = '<span class="muted">미관측</span>';
const swTx = (chain, h) => `<a class="mono" href="${chain === 'eth' ? `https://etherscan.io/tx/${h}` : scanTx(h)}" target="_blank" rel="noopener">${short(h)}</a>`;
const swPct = v => v == null || !isFinite(v) ? swMiss : `${Number((v * 100).toFixed(2))}%`;
const swCi = r => r && r.ci ? `95% 구간 ${swPct(r.ci[0])} ~ ${swPct(r.ci[1])}` : '';
const swAmt = (v, sym) => v == null ? swMiss : `${esc(v)} ${esc(sym || '원시 단위')}`;

// 실행별 결과 표 한 줄
function swRunRow(r) {
  const td = v => `<td class="num" style="text-align:right">${v}</td>`;
  return `<tr><td><b>${esc(r.label)}</b><div class="muted" style="font-size:11.5px">${r.chain === 'eth' ? '이더리움' : 'Base'} · 블록 ${nf(r.first_block)} ~ ${nf(r.last_block)} · ${esc(r.start_utc)} ~ ${esc(r.end_utc)} UTC</div></td>
    ${td(nf(r.blocks))}${td(nf(r.swap_transactions))}${td(nf(r.opportunities))}${td(`<b>${nf(r.sandwiches)}</b>`)}${td(nf(r.sandwich_adjacent))}${td(nf(r.null_model.mean))}${td(nf(r.backruns_adjacent))}${td(nf(r.backrun_arbitrage))}</tr>`;
}
// 사례 1건의 흐름: 앞서 사기 → 피해자 → 뒤따라 팔기
function swFlowHtml(c, chain) {
  if (!c) return '<p class="note" style="margin:0">보여 줄 사례가 없습니다.</p>';
  const steps = c.steps.map(s => `<div style="flex:1;min-width:180px;border:1px solid var(--line);border-radius:12px;padding:10px 12px;background:${s.role === 'victim' ? 'var(--panel)' : '#fff'}">
      <div style="font-size:12px" class="muted">거래 순서 ${nf(s.index)}번 · ${swTx(chain, s.tx)}</div>
      <div style="font-weight:700;margin:2px 0">${SW_ROLE[s.role]}</div>
      <div style="font-size:13px">${swAmt(s.paid, s.paid_symbol)} 내고 → ${swAmt(s.got, s.got_symbol)} 받음</div>
      <div class="muted" style="font-size:11.5px;margin-top:2px">보낸 주소 <span class="mono">${esc(s.sender)}</span></div>
      <div class="muted" style="font-size:11.5px;margin-top:4px">${SW_ROLE_TEXT[s.role]}</div></div>`);
  return `<p style="margin:0 0 8px;font-size:13.5px">블록 ${nf(c.block)} · ${esc(c.pair || '')} 풀 <span class="mono">${esc(c.market)}</span> (${esc(c.kind)}) · 공격자 <span class="mono">${esc(c.attacker)}</span></p>
    <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:stretch">${steps.join('<div style="align-self:center" class="muted">→</div>')}</div>
    <table class="rules" style="margin-top:10px">${[
      ['같은 토큰 순증가', `${swAmt(c.gain, c.base_symbol)} <span class="muted">(뒤에서 받은 양 − 앞에서 낸 양)</span>`],
      ['가스비', `${swAmt(c.gas, c.base_symbol)} <span class="muted">(앞·뒤 거래 두 건)</span>`],
      ['가스 뺀 손익', `<b>${swAmt(c.net, c.base_symbol)}</b>`],
      ['되판 비율', `${esc(c.closure)} <span class="muted">(뒤에서 판 양 ÷ 앞에서 산 양, 1 ± 0.0001 안이어야 함)</span>`],
      ['전송 로그 대조', c.transfer_matches ? '공격자 주소의 토큰 전송 합계가 스왑 계산과 같습니다' : '전송 합계가 스왑 계산과 다릅니다 (다른 주소에 보관했거나 같은 거래에서 다른 일도 함)']]
      .map(([k, v]) => `<tr style="cursor:default"><td style="width:130px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>`;
}
// 이더리움에서 잡은 샌드위치 표 (거래 해시는 Etherscan 링크)
function swCaseRows(cases) {
  return cases.map(c => {
    const at = r => c.steps.filter((s, i, all) => s.role === r && all.findIndex(x => x.tx === s.tx && x.role === r) === i);  // 한 거래에 스왑이 둘이면 한 번만
    const net = c.net == null ? '<span class="muted">가스 환산 못 함</span>' : `${esc(c.net)} ${esc(c.base_symbol || '')}`;
    return `<tr><td class="num">${nf(c.block)}</td><td>${esc(c.pair || '?')}<div class="muted" style="font-size:11px">${esc(c.kind)}</div></td><td>${at('front').map(s => swTx('eth', s.tx)).join('')}</td><td>${at('victim').map(s => swTx('eth', s.tx)).join('<br>')}</td><td>${at('back').map(s => swTx('eth', s.tx)).join('')}</td><td class="num" style="text-align:right">${esc(c.gain)} ${esc(c.base_symbol || '')}</td><td class="num" style="text-align:right">${net}</td></tr>`;
  }).join('');
}
function swValidatedHtml(r) {
  const v = r && r.validated_check;
  if (!v) return '<p class="note" style="margin:0">아직 확인하지 않았습니다.</p>';
  const roles = Object.entries(v.roles || {});
  const legs = ['sandwich_front', 'sandwich_back', 'sandwich_victim'].reduce((a, k) => a + (v.roles[k] || 0), 0);
  return `<p style="margin:0 0 8px;font-size:13.5px">무작위 300개 주소에서 아비트라지로 검증된 거래 <b>${nf(v.transactions)}건</b>이 들어 있는 블록 ${nf(r.blocks)}개를 통째로 받아 같은 규칙으로 다시 봤습니다.
    샌드위치의 앞·뒤·피해자인 거래는 <b>${nf(legs)}건</b>입니다.</p>
    ${roles.length ? `<ul style="margin:4px 0 0;padding-left:18px;font-size:13px;line-height:1.7">${roles.map(([k, n]) => `<li>${esc(SW_VALIDATED_ROLE[k] || k)} ${nf(n)}건</li>`).join('')}</ul>` : '<p class="note">어떤 묶음에도 속하지 않았습니다.</p>'}
    <p class="note">검증된 아비트라지가 샌드위치의 일부라면 이익이 가격 차이가 아니라 피해자의 손해에서 나왔다는 다른 설명이 생깁니다. 백런은 남의 거래가 만든 가격 차이를 되돌리는 아비트라지라 이 설명과 부딪히지 않습니다.</p>`;
}

// Base 에서 규칙에 걸린 건: 앞 거래가 피해자를 보고 들어갈 수 있었던 순서인가 (블록 안 수수료 순서로 추정한 200ms 조각)
function swBaseHitsHtml(b, e) {
  const seg = b.segments_per_block, hits = b.hits || [];
  const segTxt = seg ? `Base 블록은 수수료 순서가 처음부터 다시 시작되는 지점으로 나누면 블록당 ${nf(seg.median)}조각(중앙값)입니다. 2초 블록을 200ms 조각 10개로 만드는 구조(Flashblocks)와 맞습니다.` : '';
  const one = h => `블록 ${nf(h.block)}: 앞서 사기와 뒤따라 팔기 사이가 거래 ${nf(h.index_gap)}개이고, 추정 조각이 앞 ${nf(h.segments.front)}번 · 피해자 ${h.segments.victims.map(nf).join('·')}번 · 뒤 ${nf(h.segments.back)}번입니다${h.split_eoa ? ' (앞과 뒤를 보낸 주소도 다름, 같은 봇 컨트랙트)' : ''}.`;
  const blind = hits.filter(h => !h.front_victim_same_segment).length;
  return `<p style="margin:0 0 6px">${segTxt}${hits.length ? ` 이 1시간에 규칙에 걸린 ${nf(hits.length)}건은 이렇습니다. ${hits.map(one).join(' ')} ${blind === hits.length ? '앞 거래가 피해자보다 앞선 조각에 이미 들어가 있어, 피해자 거래를 보고 끼어든 것일 수 없습니다. 같은 봇이 시간을 두고 팔았다 되산 왕복에 피해자 모양의 거래가 우연히 끼인 것으로 봅니다.' : ''}${e ? ` 이더리움 ${nf(e.sandwiches)}건 중 ${nf(e.sandwich_adjacent)}건은 앞·피해자·뒤가 바로 붙은 3건이었습니다.` : ''}` : ''}</p>`;
}

function renderSandwich() {
  document.title = '샌드위치 탐지 · Intent';
  const R = SW.runs, b = R.base_1h, e = R.eth_1h, a = R.answer_set, v = R.random300_validated;
  const kpi = (name, main, sub) => `<div class="kpi"><span>${name}</span><b>${main}</b><span>${sub}</span></div>`;
  const runs = ['base_1h', 'eth_1h', 'answer_set', 'random300_validated'].filter(k => R[k]).map(k => R[k]);
  const legs = v && v.validated_check ? ['sandwich_front', 'sandwich_back', 'sandwich_victim'].reduce((s, k) => s + (v.validated_check.roles[k] || 0), 0) : null;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>샌드위치 탐지</h1><div class="sub">앞서 사고 → 피해자 거래 → 뒤따라 파는 3건 묶음을 블록 영수증으로 찾습니다</div></div></div><div><span class="tag pending">저장된 결과 조회 · 새 분석 아님</span></div></div>
  <div class="kpis">
    ${b ? kpi('Base 1시간 샌드위치', nf(b.sandwiches), `블록 ${nf(b.blocks)}개 · 연속 3건 ${nf(b.sandwich_adjacent)}건`) : ''}
    ${e ? kpi('이더리움 1시간 샌드위치', nf(e.sandwiches), `블록 ${nf(e.blocks)}개 · 공격자 ${nf(e.sandwich_attackers)}곳`) : ''}
    ${b ? kpi('Base 백런', nf(b.backruns_adjacent), `그중 아비트라지 순환 ${nf(b.backrun_arbitrage)}건`) : ''}
    ${e ? kpi('이더리움 백런', nf(e.backruns_adjacent), `그중 아비트라지 순환 ${nf(e.backrun_arbitrage)}건`) : ''}
    ${v && v.validated_check ? kpi('검증된 거래 중 샌드위치', nf(legs), `300개 주소의 검증 거래 ${nf(v.validated_check.transactions)}건`) : ''}
  </div>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>왜 Base 에서는 0에 가까운가</h3><p>앞서기는 막혀 있고 뒤따르기만 남습니다</p></div><div class="pn-b" style="font-size:13.5px;line-height:1.7">
    <p style="margin:0 0 6px">샌드위치를 하려면 남의 거래가 블록에 들어가기 <b>전에</b> 그 거래를 보고, 그 <b>앞</b>에 내 거래를 끼워 넣어야 합니다.</p>
    <p style="margin:0 0 6px"><b>이더리움</b>은 대기 중인 거래가 누구나 볼 수 있는 대기실(공개 멤풀)에 올라오고, 블록을 만드는 쪽이 수수료를 많이 낸 거래를 앞에 세웁니다. 그래서 남의 거래를 보고 더 높은 수수료로 앞에 끼어들 수 있습니다.</p>
    <p style="margin:0 0 6px"><b>Base</b>는 시퀀서 한 곳(Coinbase 운영)이 순서를 정하고, 대기 중인 거래를 밖에 보여 주지 않습니다(비공개 멤풀). 남의 거래가 보이는 때는 이미 순서가 정해져 블록 조각이 나온 뒤라, 그 앞에 끼어들 수 없습니다. 바로 뒤에 붙는 것(백런)만 할 수 있습니다.</p>
    ${b ? swBaseHitsHtml(b, e) : ''}
    <p class="note" style="margin:0">같은 탐지기가 이더리움에서는 ${e ? `1시간에 ${nf(e.sandwiches)}건` : '샌드위치'}을 잡습니다. 탐지기가 고장 나서 Base 가 0인 것이 아니라는 확인(양성 대조군)입니다. 이 설명은 구조에 대한 것이고, 시퀀서 자신이 순서를 바꾸지 않는다는 보장은 이 데이터로 확인할 수 없습니다.</p></div></section>
  ${e ? `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>이더리움 사례 1건</h3><p>한 블록 안에서 연속한 거래 3건</p></div><div class="pn-b">${swFlowHtml(e.case, 'eth')}</div></section>` : ''}
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>실행별 결과</h3><p>같은 규칙 · 같은 코드</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>표본</th><th style="text-align:right">블록</th><th style="text-align:right">스왑 거래</th><th style="text-align:right">끼어들 기회</th><th style="text-align:right">샌드위치</th><th style="text-align:right">그중 연속 3건</th><th style="text-align:right">순서 섞은 대조 평균</th><th style="text-align:right">백런</th><th style="text-align:right">백런 아비트라지</th></tr></thead><tbody>${runs.map(swRunRow).join('')}</tbody></table></div>
    <div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">
      <li><b>끼어들 기회</b>: 같은 블록·같은 풀에서 서로 다른 주소 2곳 이상이 거래한 경우입니다. Base 1시간에 ${b ? nf(b.opportunities) : '-'}번 있었지만 샌드위치는 ${b ? nf(b.sandwiches) : '-'}건입니다${b ? ` (기회당 ${swCi(b.per_opportunity)})` : ''}.</li>
      <li><b>순서 섞은 대조</b>: 블록 안 거래 순서만 무작위로 섞어 ${e ? nf(e.null_model.rounds) : 10}번 다시 센 평균입니다. 실제 값이 이보다 훨씬 크면 순서를 일부러 맞춘 것입니다.</li>
      <li><b>백런</b>: 어떤 거래 바로 다음 거래가 다른 주소에서 같은 풀을 반대 방향으로 거래한 경우입니다. 그 거래 안에 같은 토큰으로 돌아오는 순환(여러 풀)이 있으면 <b>백런 아비트라지</b>로 셉니다.</li>
      ${e ? `<li>이더리움 ${nf(e.sandwiches)}건 중 앞·피해자·뒤가 연속한 거래 순서(간격 2)인 것은 ${nf(e.sandwich_adjacent)}건입니다. 가스 뺀 손익을 계산할 수 있는 ${nf(e.profit_priced)}건 중 이익인 것은 ${nf(e.profitable_after_gas.k)}건(${swPct(e.profitable_after_gas.value)}, ${swCi(e.profitable_after_gas)})입니다.</li>` : ''}
    </ul></div></section>
  ${e ? `<section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>이더리움에서 잡은 샌드위치 ${nf(e.cases.length)}건</h3><p>거래를 누르면 Etherscan 원문</p></div><div class="xscroll"><table class="tbl" style="font-size:12.5px"><thead><tr><th>블록</th><th>풀 (시작/상대 토큰)</th><th>앞서 사기</th><th>피해자</th><th>뒤따라 팔기</th><th style="text-align:right">같은 토큰 순증가</th><th style="text-align:right">가스 뺀 손익</th></tr></thead><tbody>${swCaseRows(e.cases)}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0">가스는 앞·뒤 거래의 가스비 합입니다. 시작 토큰이 ETH/WETH 가 아니고 풀의 다른 토큰도 ETH/WETH 가 아니면 가스를 환산하지 않았습니다. 블록 생산자에게 따로 보낸 ETH 는 보이지 않아 실제 손익은 이보다 작을 수 있습니다.</p></div></section>` : ''}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>검증된 아비트라지가 샌드위치였나</h3><p>대안 설명 검사 보강</p></div><div class="pn-b">${swValidatedHtml(v)}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>판정 규칙</h3><p>모두 같은 블록, 같은 풀 안에서</p></div><div class="pn-b"><ol style="margin:0;padding-left:18px;font-size:13px;line-height:1.7">
    <li>공격자가 토큰 X 로 Y 를 삽니다 (앞서 사기).</li>
    <li>그 뒤, 공격자가 아닌 주소가 같은 방향(X → Y)으로 거래합니다 (피해자). 한 건 이상.</li>
    <li>그 뒤, 공격자가 Y 를 팔아 X 를 받습니다 (뒤따라 팔기).</li>
    <li>뒤에서 판 Y 가 앞에서 산 Y 와 1 ± 0.0001 배 안으로 같아야 합니다. 산 것을 그대로 되판 왕복만 봅니다.</li>
    <li>X 를 처음 낸 것보다 많이 돌려받아야 합니다 (같은 토큰 순증가). 그다음 가스비를 빼서 손익을 따로 적습니다.</li></ol>
    <p class="note">공격자가 같은지는 보낸 주소(EOA)와 호출한 컨트랙트로 두 번 봅니다. 누구나 쓰는 공개 라우터는 같은 공격자로 보지 않습니다.</p></div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>한계</h3><p>이 결과를 읽을 때</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">
    <li>표본은 Base 1시간(${b ? `${esc(b.start_utc)} ~ ${esc(b.end_utc)} UTC` : '-'}), 같은 시간대 이더리움 1시간, 정답셋 60블록, 검증 거래가 있는 블록입니다. 다른 날·시간대는 보지 않았습니다.</li>
    <li>같은 블록·같은 풀 안의 샌드위치만 봅니다. 여러 블록·여러 풀에 걸친 변형과 체인을 넘나드는 변형은 잡지 못합니다.</li>
    <li>해석하는 스왑 이벤트는 Uniswap V2·V3·V4, Aerodrome, Pancake V3, Balancer V3 입니다. 그 밖의 거래소는 빠집니다.</li>
    <li>피해자가 잃은 금액은 계산하지 않았습니다. 손익은 USD 로 바꾸지 않고 토큰 단위로 적습니다.</li></ul>
    <p class="note">출처: <span class="mono">mockup-data/sandwich.json</span> ← <span class="mono">radius-data/sandwich/*.json</span> (탐지기 ${esc(SW.meta.version)}, 코드 SHA-256 <span class="mono">${esc(String(SW.meta.code_sha256 || '').slice(0, 12))}…</span>, 변환 ${esc(SW.meta.exported_at)})</p></div></section>`;
}
