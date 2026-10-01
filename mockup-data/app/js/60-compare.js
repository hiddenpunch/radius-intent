/* ── compare ── */
function renderCompare() {
  document.title = '주소 비교 · Intent';
  const a = P.relay.addr, b = P.poison.addr, hl = s => `<em>${s.slice(0, 6)}</em>${s.slice(6, -3)}<em>${s.slice(-3)}</em>`;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>주소 비교</h1><div class="sub">분석한 주소 ${D.profiles.length}개에 같은 규칙 여섯 개를 돌린 결과 · 칸을 누르면 그 패턴으로 이동</div></div></div></div>
  <section class="pn" style="margin-top:20px"><div class="xscroll"><table class="cmp"><thead><tr><th>주소</th><th>판정</th>${RK.map(k => `<th style="text-align:center">${RULES[k].sh}</th>`).join('')}<th>발신</th><th>기간</th><th>상대</th><th>간격</th></tr></thead><tbody>
  ${D.profiles.map(p => `<tr><td><a class="who" href="#/a/${p.id}">${identicon(p.addr, 32)}<div><b>${esc(p.name)}</b><span>${short(p.addr)}</span></div></a></td><td>${verdictTag(p, 1)}</td>${RK.map(k => `<td class="c"><a class="cell" href="#/a/${p.id}/why/${k}" data-tip="${esc(RULES[k].nm)}\n${esc(RULES[k].val(p.R))}"><span class="dot${p.R[k].hit ? ' on' + (p.id === 'poison' && k === 'fixed' ? ' risk' : '') : ''}"></span></a></td>`).join('')}<td class="num">${nf(p.f.sent)}</td><td class="num">${nf(p.f.span_days, 0)}일</td><td class="num">${nf(p.f.peers)}곳</td><td class="num">${dur(p.f.gap_median_s)}</td></tr>`).join('')}
  </tbody></table></div></section>
  <div class="cols half" style="margin-top:16px">
    <section class="pn twin"><div class="pn-h"><h3>글자가 거의 같은 두 주소</h3><p>진짜 상대와 위장 주소</p></div><div class="pn-b">
      <div class="addr"><div class="lb"><b>거래소 중계 지갑</b><span>예시 지갑이 실제로 보내는 곳</span></div><span class="mono">${hl(a)}</span></div>
      <div class="addr"><div class="lb"><b class="r">주소 위장 공격</b><span>먼지 금액을 뿌리는 곳</span></div><span class="mono">${hl(b)}</span></div>
      <p class="note">간격, 상대 수, 경로 반복만 보면 둘은 비슷하게 나옵니다. 가르는 건 <b>금액 패턴</b>(같은 먼지 금액 반복)과 <b>흉내 낸 상대</b>입니다.</p>
    </div></section>
    <section class="pn"><div class="pn-h"><h3>규칙에 하나도 안 걸린 주소</h3><p>그것도 정보</p></div><div class="pn-b">
      <p style="margin:0;color:var(--ink2)">사람 행동에 가까운 지갑은 반복 규칙에 걸리지 않습니다. 상대 주소가 ${nf(P.human.f.peers)}곳, 쓴 기능이 ${P.human.f.methods}가지로 가장 다양하고, 새벽 0–7시에는 한 건도 보내지 않았습니다. 반복이 없다는 것 자체가 판정 근거가 됩니다.</p>
      <div class="chart" id="hrs-h" style="margin-top:12px"></div>
    </div></section>
  </div>`;
  drawHours(P.human, $('#hrs-h'), 70);
}

