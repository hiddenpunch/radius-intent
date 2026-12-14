/* ── 청산 판정기 (mockup-data/liquidation.json 그대로 · 저장된 결과 조회, 새 분석 아님) ──
   청산 이벤트가 있는 거래 한 건씩 상환·압류·보너스·가스·청산자 순변화를 확인한 결과다. 정답 라벨이 아니다. */
const LQ = D.liquidation;
const LQ_STATUS = { liquidation_validated: '청산 검증', liquidation_unprofitable: '순수익 없음', liquidation_not_subject: '청산자 아님', hold: '보류' };
const LQ_STATUS_ORDER = ['liquidation_validated', 'liquidation_unprofitable', 'liquidation_not_subject', 'hold'];
const LQ_GATE_NAME = { successful_execution: '실행 성공', liquidation_event: '청산 이벤트', repay_seize_recovered: '상환·압류 복원',
  complete_cash_flow: '전체 자금 흐름', net_profit: '순수익', bonus_source: '보너스 수익원', alternatives: '대안 설명' };
const LQ_GATE_TEXT = {
  successful_execution: '거래가 실패하지 않고 끝까지 실행됐습니다.',
  liquidation_event: '대출 프로토콜의 청산 이벤트가 있고, 청산자가 이 거래를 보낸 EOA·호출 컨트랙트 쪽입니다.',
  repay_seize_recovered: '청산자가 갚은 부채 토큰과 받은 담보 토큰의 전송을 로그에서 찾았습니다.',
  complete_cash_flow: '플래시론·스왑까지 포함해 청산자 쪽의 모든 토큰·ETH 이동을 설명할 수 있습니다.',
  net_profit: '프로토콜 오라클 가격(직전 블록)으로 환산한 청산자 순변화에서 가스(L2 실행 + L1 데이터)를 빼도 남습니다.',
  bonus_source: '이익의 70% 이상이 청산 보너스(받은 담보 가치 − 갚은 부채 가치)로 설명됩니다.',
  alternatives: '유동성 회수, 갚지 않은 플래시론, 다른 컨트랙트의 대출 이벤트 같은 다른 설명이 없습니다.',
};
const LQ_PROTOCOL = { aave_v3: 'Aave V3 계열', compound_v2: 'Compound V2 계열', morpho_blue: 'Morpho Blue' };
const LQ_RUNS = [['known_arb5', '알려진 5개', '비공개 주소 · 가림'], ['controls', '대조군', '비공개 주소 · 가림'],
  ['random300', '무작위 300개', '주소당 최근 거래 최대 50건'], ['answer_set', '예비 라벨 표본', '예비 라벨 거래']];
const LQ_SET = { answer_set: '예비 라벨 표본 1차 (184건)', r300_validated: '무작위 300 · 검증 표본', r300_other: '무작위 300 · 나머지 표본', blind_v2: '예비 라벨 표본 2차 (blind_v2)' };
const LQ_TRADE = { met: '확인', not_met: '기준 미달', insufficient_observation: '매도 관측 부족' };
const lqMiss = '<span class="muted">미관측</span>';
const lqEth = v => v == null ? lqMiss : `${esc(v)} ETH`;
const lqPct = v => v == null || !isFinite(v) ? lqMiss : `${Number((v * 100).toFixed(1))}%`;
const lqCounts = c => LQ_STATUS_ORDER.map(s => `${LQ_STATUS[s]} ${nf(c[s] || 0)}`).join(' · ');
const lqMasked = s => /…/.test(String(s));  // 가린 주소·해시는 링크를 걸지 않는다
const lqTx = h => lqMasked(h) ? `<span class="mono">${esc(h)}</span>` : `<a class="mono" href="${scanTx(h)}" target="_blank" rel="noopener">${short(h)}</a>`;
const lqAddr = a => a == null ? lqMiss : lqMasked(a) ? `<span class="mono">${esc(a)}</span>` : `<a class="mono" href="${scanAddr(a)}" target="_blank" rel="noopener">${short(a)}</a>`;
// 한쪽 자산: '1.05 WETH (1.05 ETH)'. 기호를 모르면 토큰 주소, 소수 자릿수를 모르면 원시 단위
function lqSide(s) {
  const sym = s.symbol ? esc(s.symbol) : s.token ? lqAddr(s.token) : '자산 미관측';
  const amt = s.amount != null ? `${esc(s.amount)} ${sym}` : s.raw != null ? `${esc(s.raw)} <span class="muted">원시 단위</span> ${sym}` : lqMiss;
  return `${amt} <span class="muted">(${s.value_eth == null ? '가치 미산정' : `${esc(s.value_eth)} ETH`})</span>`;
}
function lqGatesHtml(e) {
  return `<table class="rules">${e.gates.map(g => {
    const st = DE_GATE_ST[g.status] || [esc(g.status), ''];
    const loc = g.log_indices.length ? `로그 #${g.log_indices.map(esc).join(', #')}` : g.rpc_sources ? '노드 조회 값' : '거래 영수증';
    return `<tr style="cursor:default"><td style="width:96px;padding-top:10px"><span class="flag ${st[1]}">${st[0]}</span></td><td><div class="nm">${LQ_GATE_NAME[g.id] || esc(g.id)}</div><div class="th">${LQ_GATE_TEXT[g.id] || ''}</div><div class="muted" style="font-size:11.5px;margin-top:2px;word-break:break-all">${esc(g.detail || '')} · 근거 위치 ${loc}${g.rpc_sources ? ` (+ 노드 조회 ${g.rpc_sources}건)` : ''}</div></td></tr>`;
  }).join('')}</table>`;
}
function lqEpisodeHtml(e, open) {
  const m = e.money, kv = rows => `<table class="rules" style="margin-top:8px">${rows.map(([k, v]) => `<tr style="cursor:default"><td style="width:130px;padding-right:12px" class="nm">${k}</td><td>${v}</td></tr>`).join('')}</table>`;
  const liqs = e.liquidations.map(l => `<div>${esc(LQ_PROTOCOL[l.protocol] || l.protocol)} · 로그 #${nf(l.log_index)} · 차입자 ${lqAddr(l.borrower)}<br>갚은 부채 ${lqSide(l.debt)}<br>받은 담보 ${lqSide(l.collateral)}<br>보너스 ${lqEth(l.bonus_eth)}</div>`).join('<hr style="border:0;border-top:1px solid var(--line);margin:6px 0">');
  // 가린 실행(알려진 5개·대조군)은 블록·시각·해시 대신 순번 ID만 있다 (셋이 함께 있으면 전체 주소를 되찾을 수 있어서)
  const where = e.tx ? `${lqTx(e.tx)} · 블록 #${nf(e.block)} · ${e.time ? esc(String(e.time).replace('T', ' ').replace(/Z$/, '')) + ' UTC' : lqMiss}` : `${esc(e.id)} <span class="muted">(블록·시각·해시 비공개)</span>`;
  // 보너스가 가스 전 이익보다 크면 비중은 100% 로 잘린다: 이익 전부가 보너스로 설명되지만 보너스 일부만 남았다는 뜻
  const share = m.bonus_share == null ? lqMiss : lqPct(+m.bonus_share) + (m.gross_eth != null && m.bonus_eth != null && +m.bonus_eth > +m.gross_eth ? ` <span class="muted">(보너스 ${esc(m.bonus_eth)} ETH 가 가스 전 이익 ${esc(m.gross_eth)} ETH 보다 큼 · 보너스 일부만 남음${m.verified ? '' : ' · 잠정'})</span>` : '');
  return `<details class="rules-d"${open ? ' open' : ''}><summary>${esc(LQ_STATUS[e.status] || e.status)} · ${where}</summary>
    ${kv([['청산', liqs || lqMiss], ...(e.unsupported.length ? [['해석 못 한 청산 이벤트', esc(e.unsupported.join(', '))]] : []),
      ['송신 EOA · 호출', `${lqAddr(e.eoa)} → ${lqAddr(e.contract)}`],
      ['보너스 합계', lqEth(m.bonus_eth)], ['청산자 순변화 (가스 전)', `${lqEth(m.gross_eth)}${m.verified ? '' : ' <span class="muted">(자금 흐름 미검증 · 잠정)</span>'}`],
      ['가스', `${lqEth(m.gas_eth)} <span class="muted">(L2 실행 ${esc(m.l2_eth)} + L1 데이터 ${esc(m.l1_eth)})</span>`],
      ['가스 뺀 순수익', `<b>${lqEth(m.net_eth)}</b>`], ['보너스 비중', share],
      ...(m.left_unlinked_eth ? [['로그 없이 나간 ETH', `${lqEth(m.left_unlinked_eth)} <span class="muted">(받은 곳을 몰라 손실로 단정하지 않음)</span>`]] : []),
      ['플래시론', e.flash_loan ? (e.flash_repaid ? '사용 · 같은 거래에서 상환' : '사용 · 상환 미확인') : '없음'],
      ['스왑', `해석된 스왑 ${nf(e.swaps)}건${e.generic_markets ? ` · 공개 시장 확인 거래 ${nf(e.generic_markets)}건` : ''}`]])}
    <div class="muted" style="font-size:12px;margin:10px 0 2px">7개 근거 · 로그 #은 거래 영수증의 로그 번호</div>${lqGatesHtml(e)}
    ${e.rules.length ? `<div class="muted" style="font-size:11.5px;margin-top:6px">적용 규칙 · <span class="mono">${e.rules.map(esc).join(', ')}</span></div>` : ''}</details>`;
}
// 주소 상세 화면의 '청산 근거' 구역. x 를 주면(실시간 판정) 저장된 결과 대신 그 값을 쓴다. 청산 거래가 없으면 그리지 않는다
function lqAddressSection(addr, x = LQ && LQ.addresses[String(addr).toLowerCase()]) {
  if (!x || !x.transactions) return '';
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>청산 근거</h3><p>청산 판정기 · 청산 이벤트가 있는 거래 한 건씩 7개 근거 확인</p></div><div class="pn-b">
    <p style="margin:0 0 8px;font-size:13.5px">검사한 거래 중 청산 이벤트가 있는 거래 ${nf(x.transactions)}건 · ${lqCounts(x.counts)}</p>
    ${x.episodes.map((e, i) => lqEpisodeHtml(e, i === 0)).join('')}
    <p class="note">청산 검증은 판정기 기준으로 7개 근거를 모두 확인했다는 뜻입니다(검토용이며 확정 라벨이 아닙니다). 이 주소가 청산 봇인지는 위 판정 단계(검증된 독립 청산 2건 이상 + 점수)로 따로 봅니다. <a href="#/liquidation">청산 판정기 설명과 결과 →</a></p></div></section>`;
}

function renderLiquidation() {
  document.title = '청산 판정기 · Intent';
  const m = LQ.meta, kn = LQ.runs.known_arb5, st = LQ.stages.known_arb5, ag = LQ.agreement;
  const gateSt = s => (DE_GATE_ST[s] || [s])[0];
  const runRow = ([k, label, sub]) => { const r = LQ.runs[k]; return `<tr><td><b>${label}</b><div class="muted" style="font-size:11.5px">${sub}</div></td><td class="num" style="text-align:right">${nf(r.scanned)}</td><td class="num" style="text-align:right">${nf(r.transactions)}</td>${LQ_STATUS_ORDER.map(s => `<td class="num" style="text-align:right">${nf(r.counts[s])}</td>`).join('')}</tr>`; };
  const states = ['met', 'not_met', 'pending', 'alternative_observed'];
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>청산 판정기</h1><div class="sub">청산 이벤트가 있는 거래가 보너스로 수익을 낸 청산인지 거래 한 건씩 확인합니다</div></div></div><div><span class="tag pending">저장된 결과 조회 · 새 분석 아님</span></div></div>
  <p class="note">판정기 <span class="mono">${esc(m.version)}</span> · 결과 생성 ${esc(m.generated_at)} · 직접 근거 검증기가 '청산'으로만 표시하던 거래를 다시 봅니다. 판정은 확정 라벨이 아니라 검토용입니다.</p>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>무엇을 확인하나</h3><p>7개 근거를 모두 채워야 '청산 검증'입니다. 확인하지 못한 근거는 '확인 대기'로 남기고 보류합니다.</p></div><div class="pn-b"><table class="rules">${m.gates.map((g, i) => `<tr style="cursor:default"><td style="width:32px;padding-top:8px"><b>${i + 1}</b></td><td><div class="nm">${LQ_GATE_NAME[g]}</div><div class="th">${LQ_GATE_TEXT[g]}</div></td></tr>`).join('')}</table>
    <p class="note">상태는 네 가지입니다. ${LQ_STATUS_ORDER.map(s => `<b>${LQ_STATUS[s]}</b>`).join(' · ')}. 순수익 없음은 자금 흐름을 다 맞췄는데 가스를 빼면 남지 않는 거래, 청산자 아님은 청산자가 이 거래의 주체가 아닌 거래입니다. 지원 프로토콜: ${Object.values(LQ_PROTOCOL).map(esc).join(' · ')}. 가격은 각 프로토콜 오라클의 직전 블록 값입니다.</p>
    <details class="rules-d"><summary>규칙 ${Object.keys(m.rules).length}개 (이름과 뜻)</summary><table class="rules">${Object.entries(m.rules).map(([k, v]) => `<tr style="cursor:default"><td style="width:220px" class="mono">${esc(k)}</td><td class="th">${esc(v)}</td></tr>`).join('')}</table></details></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>검사 결과</h3><p>검사한 거래 중 청산 이벤트가 있는 거래만 판정</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>대상</th><th style="text-align:right">검사 거래</th><th style="text-align:right">청산 거래</th>${LQ_STATUS_ORDER.map(s => `<th style="text-align:right">${LQ_STATUS[s]}</th>`).join('')}</tr></thead><tbody>${LQ_RUNS.map(runRow).join('')}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0">알려진 5개의 청산 거래 ${nf(kn.transactions)}건: 보너스 합계 ${lqEth(kn.bonus_eth)} (산정 ${nf(kn.bonus_valued)}건) · 검증된 거래의 가스 뺀 순수익 합계 ${lqEth(kn.validated_net_eth)} · 가스 합계 ${lqEth(kn.gas_eth)}. 무작위 300개·대조군·예비 라벨 표본에는 청산 이벤트가 있는 거래가 없었습니다. 그래서 이 판정기의 결과는 지금은 알려진 5개에서만 나옵니다.</p></div></section>
  <div class="cols half" style="margin-top:16px">
    <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>근거별 상태 · 알려진 5개</h3><p>청산 거래 ${nf(kn.transactions)}건</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>근거</th>${states.map(s => `<th style="text-align:right">${gateSt(s)}</th>`).join('')}</tr></thead><tbody>${m.gates.map(g => `<tr><td>${LQ_GATE_NAME[g]}</td>${states.map(s => `<td class="num" style="text-align:right">${nf((kn.gate_status[g] || {})[s] || 0)}</td>`).join('')}</tr>`).join('')}</tbody></table></div></section>
    <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>송신 EOA별 · 알려진 5개</h3><p>주소는 0x 다음 4자·끝 4자만 (0x1234…abcd)</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>EOA</th><th style="text-align:right">청산 거래</th>${LQ_STATUS_ORDER.map(s => `<th style="text-align:right">${LQ_STATUS[s]}</th>`).join('')}</tr></thead><tbody>${kn.by_eoa.map(b => `<tr><td class="mono" style="font-size:12px">${esc(b.eoa)}</td><td class="num" style="text-align:right">${nf(b.transactions)}</td>${LQ_STATUS_ORDER.map(s => `<td class="num" style="text-align:right">${nf(b.counts[s])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>
      <div class="pn-b"><p class="note" style="margin:0">알려진 5개의 거래 틀에는 다섯 주소가 호출한 컨트랙트를 함께 쓴 다른 EOA의 거래도 들어 있습니다.</p></div></section>
  </div>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>주소 단계 · 알려진 5개 EOA</h3><p>청산 봇 단계는 검증된 독립 청산 2건 이상 + 점수 기준 + 수집 잘림 없음. 아비트라지 단계가 먼저입니다</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>EOA</th><th>단계</th><th style="text-align:right">점수</th><th style="text-align:right">검증된 아비트라지</th><th style="text-align:right">검증된 청산</th><th>매도 관측</th></tr></thead><tbody>${st.map(s => `<tr><td class="mono" style="font-size:12px">${esc(s.eoa)}</td><td>${srTag(s.group, 1)}</td><td class="num" style="text-align:right">${srPt(s.score)}</td><td class="num" style="text-align:right">${nf(s.arbitrage_episodes)}</td><td class="num" style="text-align:right">${nf(s.liquidation_episodes)}</td><td>${esc(LQ_TRADE[s.trade_check] || s.trade_check)}</td></tr>`).join('')}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0">EOA 자신이 보낸 거래의 수집 원문(주소마다 송신·수신 최근 기록)으로 점수를 다시 매겼습니다. 검증된 청산이 많아도 매도 관측이 부족하거나 아비트라지 단계가 먼저 정해지면 청산 봇 단계로 가지 않습니다.</p></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>예비 라벨과의 대조</h3><p>라벨의 청산 표시 ↔ 영수증의 청산 이벤트 유무</p></div><div class="xscroll"><table class="tbl"><thead><tr><th>표본</th><th style="text-align:right">거래</th><th style="text-align:right">둘 다 청산</th><th style="text-align:right">라벨만</th><th style="text-align:right">판정기만</th><th style="text-align:right">둘 다 아님</th><th>일치율 (95% 구간)</th></tr></thead><tbody>${Object.entries(ag.sets).map(([k, s]) => `<tr><td>${esc(LQ_SET[k] || k)}</td><td class="num" style="text-align:right">${nf(s.n)}</td><td class="num" style="text-align:right">${nf(s.both)}</td><td class="num" style="text-align:right">${nf(s.label_only)}</td><td class="num" style="text-align:right">${nf(s.ours_only)}</td><td class="num" style="text-align:right">${nf(s.neither)}</td><td>${nf(s.agreement.k)}/${nf(s.agreement.n)} · ${lqPct(s.agreement.value)} <span class="muted">(${lqPct(s.agreement.ci[0])} ~ ${lqPct(s.agreement.ci[1])})</span></td></tr>`).join('')}</tbody></table></div>
    <div class="pn-b"><p class="note" style="margin:0"><b>라벨 출처</b> · ${esc(ag.labels_source)}. ${esc(ag.note)}</p></div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>청산 거래 ${nf(kn.episodes.length)}건 · 알려진 5개</h3><p>주소는 가리고 블록·시각·거래 해시는 싣지 않음 · 금액은 유효숫자 3자리 · 펼치면 상환·압류·보너스·가스와 7개 근거</p></div><div class="pn-b">${kn.episodes.map(e => lqEpisodeHtml(e, false)).join('')}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>이 결과의 한계</h3></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">
    <li>지원하지 않는 청산 이벤트(예: Compound V3 Comet 의 흡수)는 판정하지 않고 보류합니다.</li>
    <li>가격은 프로토콜 오라클 값이라 실제로 팔 수 있던 가격과 다를 수 있습니다. Morpho 의 USDC 대출은 Uniswap V3 WETH/USDC 풀 가격으로 ETH 환산합니다.</li>
    <li>로그 없이 나간 ETH(내부 전송)는 받은 곳을 알 수 없어, 이 때문에 순수익이 음수로 보이면 '순수익 없음' 대신 보류합니다.</li>
    <li>예비 라벨에는 청산으로 표시된 거래가 없어, 라벨과의 일치율은 청산을 찾는 능력을 재지 못합니다.</li>
    <li>${esc(m.scope)}</li></ul></div></section>
  <p class="note">출처: <span class="mono">mockup-data/liquidation.json</span> ← <span class="mono">data-pipeline/liquidation.py</span> 결과 ${Object.values(m.sources).map(s => `<span class="mono">${esc(s.file)}</span> (SHA-256 <span class="mono">${esc(s.sha256.slice(0, 12))}…</span>)`).join(' · ')} · 변환 ${esc(m.exported_at)}</p>`;
}
