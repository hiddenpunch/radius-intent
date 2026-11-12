/* ── home ── */
function renderHome() {
  document.title = 'Intent · Base 주소·거래 조사';
  $('#main').innerHTML = `<div class="home2">
    <div class="search big" id="home-search"></div>
  </div>
  ${SR ? `<section class="pn" style="margin-top:22px"><div class="pn-h"><h3>주소 검사 결과</h3><p>무작위 활동 주소 ${SR_ADDRS.length}개 · 저장된 검사 결과 조회 (새 분석 아님)</p></div><div class="pn-b"><p style="margin:0;font-size:13.5px">${SR_ORDER.map(k => `${SR_GROUP[k][0]} <b>${SR_ADDRS.filter(a => a.group === k).length}</b>`).join(' · ')} · 아비트라지 단계 <b>${SR_ADDRS.filter(a => /^arbitrage/.test(a.group)).length}</b> <span class="muted">${SR_ADDRS.some(a => /^arbitrage/.test(a.group)) ? '(직접 근거 검증기 결과)' : '(직접 근거 검증기 비활성이라 구조상 0)'}</span> · <a href="#/screen">주소 검사 결과 보기 →</a>${typeof DE !== 'undefined' && DE ? ' · <a href="#/evidence">직접 근거 검증기 →</a>' : ''}</p></div></section>` : ''}
  ${typeof VF !== 'undefined' && VF ? (s => `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>검증 · 성공 기준</h3><p>원본에서 따로 계산한 기대값과 시스템 출력 대조 · 구현 검증 (정답 평가 아님)</p></div><div class="pn-b"><p style="margin:0;font-size:13.5px">검사 <b>${s.total}</b>개 · 일치 <b>${s.match}</b> · 불일치 <b>${s.mismatch}</b> · 제외 <b>${s.excluded}</b> <span class="muted">(원본 미보유)</span> · <a href="#/verify">검증 결과 보기 →</a></p></div></section>`)(vfSummary()) : ''}
  <div class="cols half" style="margin-top:22px">
    <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>분석한 주소</h3><p>${D.profiles.length}곳</p></div>
      <table class="tbl"><tbody>${D.profiles.map(p => `<tr class="row" data-href="#/a/${p.id}"><td style="width:40px">${identicon(p.addr, 28)}</td><td><span class="mono" style="font-size:12.5px">${short(p.addr)}</span><br><span class="muted" style="font-size:12px">${esc(p.origin)}</span></td><td style="text-align:right">${verdictTag(p, 1)}</td></tr>`).join('')}</tbody></table></section>
    <section class="pn" style="overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>거래</h3><p>전체 ${nf(D.profiles.reduce((s, p) => s + p.rows.length, 0))}건 중 일부</p></div>
      <table class="tbl"><tbody>${NOTABLE.map(x => `<tr class="row" data-href="#/tx/${x.h}"><td style="width:40px"><span class="dotic" style="width:28px;height:28px">${icTx}</span></td><td><b style="font-size:13px">${esc(action(x.r))}</b><br><span class="muted" style="font-size:12px">${esc(x.why)} · <span class="mono">${short(x.h)}</span></span></td><td class="tm" style="text-align:right">${x.r.day.slice(2).replace(/-/g, '.')}</td></tr>`).join('')}</tbody></table></section>
  </div>
  <section style="margin-top:22px">${secHead('연결 그래프', '공통 상대와 주소 간 거래')}<div id="graph"></div></section>`;
  $$('#main tr.row[data-href]').forEach(tr => tr.addEventListener('click', () => { location.hash = tr.dataset.href.slice(1); }));
  mountSearch($('#home-search'));
  GraphView($('#graph'), D.profiles.filter(p => !p.override));
}

