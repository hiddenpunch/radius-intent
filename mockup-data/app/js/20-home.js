/* ── home ── */
function renderHome() {
  document.title = 'Intent · Base 주소·거래 조사';
  $('#main').innerHTML = `<div class="home2">
    <div class="search big" id="home-search"></div>
  </div>
  ${SR ? `<section class="pn" style="margin-top:22px"><div class="pn-h"><h3>주소 검사 결과</h3><p>무작위 활동 주소 ${SR_ADDRS.length}개 · 저장된 검사 결과 조회 (새 분석 아님)</p></div><div class="pn-b"><p style="margin:0;font-size:13.5px">${SR_ORDER.map(k => `${SR_GROUP[k][0]} <b>${SR_ADDRS.filter(a => a.group === k).length}</b>`).join(' · ')} · 아비트라지 단계 <b>${SR_ADDRS.filter(a => /^arbitrage/.test(a.group)).length}</b> <span class="muted">${SR_ADDRS.some(a => /^arbitrage/.test(a.group)) ? '(직접 근거 검증기 결과)' : '(직접 근거 검증기 비활성이라 구조상 0)'}</span> · <a href="#/screen">주소 검사 결과 보기 →</a>${typeof DE !== 'undefined' && DE ? ' · <a href="#/evidence">직접 근거 검증기 →</a>' : ''}</p></div></section>` : ''}
  ${typeof VF !== 'undefined' && VF ? (s => `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>검증 · 성공 기준</h3><p>원본에서 따로 계산한 기대값과 시스템 출력 대조 · 구현 검증 (정답 평가 아님)</p></div><div class="pn-b"><p style="margin:0;font-size:13.5px">검사 <b>${s.total}</b>개 · 일치 <b>${s.match}</b> · 불일치 <b>${s.mismatch}</b> · 제외 <b>${s.excluded}</b> <span class="muted">(원본 미보유)</span> · <a href="#/verify">검증 결과 보기 →</a></p></div></section>`)(vfSummary()) : ''}
  ${(rows => rows.length ? `<section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>최종 확장 화면</h3><p>저장된 결과 조회 · 새 분석 아님</p></div>
    <table class="tbl"><tbody>${rows.map(([h, t, d]) => `<tr class="row" data-href="${h}"><td style="width:40px"><span class="dotic" style="width:28px;height:28px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span></td><td><b style="font-size:13px">${t}</b><br><span class="muted" style="font-size:12px">${d}</span></td></tr>`).join('')}</tbody></table></section>` : '')([
    typeof LQ !== 'undefined' && LQ && ['#/liquidation', '청산 판정기', '청산 거래를 7개 근거로 한 건씩 확인'],
    typeof SW !== 'undefined' && SW && ['#/sandwich', '샌드위치 탐지', '같은 블록의 앞·피해자·뒤 거래 묶음 · Base와 이더리움 비교'],
    typeof MC !== 'undefined' && MC && ['#/model', '규칙 vs 학습 모델', '같은 예비 라벨로 검증기와 학습 모델 비교'],
    typeof OP_GRAPH !== 'undefined' && OP_GRAPH && ['#/operators', '운영 주체 · 행동 패턴', '여러 지갑을 쓰는 운영 주체 후보와 드문 행동'],
    typeof CB !== 'undefined' && CB && ['#/calibration', '재현 검증 · 점수 보정', '화면 숫자를 원본에서 다시 계산 · 점수 가중치 비교'],
    typeof RV !== 'undefined' && RV && ['#/review', '검토 · 라벨 남기기', '사람이 거래를 보고 라벨을 남기는 화면']].filter(Boolean))}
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

