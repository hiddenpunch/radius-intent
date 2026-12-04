/* ── 재현 검증 · 자동화 점수 보정 (mockup-data/calibration.json 그대로 · 저장된 결과 조회, 새 분석 아님) ──
   재현 검증: 화면 숫자가 원본 결과에서 다시 나오는지 따로 계산해 본 검사 수. 라벨이 맞는지는 보지 않는다.
   보정: 출처가 다른 라벨로 가중치·기준점 설정을 비교한 결과. 라벨은 사람이 하나하나 확인한 정답이 아니다. */
const CB = D.calib;
const CB_STAGE = { arbitrage_strong: '아비트라지 봇 정황 강함', arbitrage_episode: '에피소드 근거 충족', automation_suspect: '자동화 의심',
  pending_data: '판정 보류', insufficient: '근거 부족' };
const CB_STAGE_ORDER = ['arbitrage_strong', 'arbitrage_episode', 'automation_suspect', 'pending_data', 'insufficient'];
const CB_PART = { activity: '활동', concentration: '상대 집중', alternating_trades: '매매 교대' };
const CB_CAT = { report: '보고서 검증기 (원문·코드 해시·수치 재현) · 원래 계산 함수로 다시 돌림', screen: '주소 검사 화면의 단계·점수 · 따로 다시 계산',
  direct: '직접 근거 화면의 개수 · 따로 다시 계산', answer_set: '정답셋 평가 숫자 · 따로 다시 계산' };
const cbPct = v => v == null || !isFinite(v) ? '<span class="muted">계산 안 됨</span>' : `${Number((v * 100).toFixed(1))}%`;
const cbCi = ci => ci ? `<div class="muted" style="font-size:11px">95% ${Number((ci[0] * 100).toFixed(1))}~${Number((ci[1] * 100).toFixed(1))}%</div>` : '';
// 설정 한 줄 요약: '활동 1 · 상대 집중 1 · 매매 교대 1 / 기준 2점'
const cbConfig = c => `${Object.keys(CB_PART).map(k => `${CB_PART[k]} ${c.weights[k]}`).join(' · ')} / 기준 ${c.threshold}점`;
// 지표 표 한 줄
function cbMetricRow(name, m) {
  const n = v => `<td class="num" style="text-align:right">${nf(v)}</td>`;
  return `<tr><td>${name}</td>${n(m.tp)}${n(m.fp)}${n(m.tn)}${n(m.fn)}${n(m.abstain)}<td class="num" style="text-align:right">${cbPct(m.precision)}${cbCi(m.precision_ci)}</td><td class="num" style="text-align:right">${cbPct(m.recall)}${cbCi(m.recall_ci)}</td><td class="num" style="text-align:right">${cbPct(m.f1)}</td><td class="num" style="text-align:right">${cbPct(m.abstain_rate)}</td></tr>`;
}
// 허점별 검사 표 한 줄
const cbHoleRow = (h, i) => `<tr><td class="num">${i + 1}</td><td><b>${esc(h.title)}</b><div class="muted" style="font-size:12px">${esc(h.how)}</div>${h.note ? `<div style="font-size:12px;margin-top:2px">${esc(h.note)}</div>` : ''}</td><td class="num" style="text-align:right">${nf(h.passed)}/${nf(h.checks)}</td><td style="font-size:12px">${h.negative_tests.length}개 <span class="muted mono" style="font-size:11px">${h.negative_tests.map(esc).join(', ')}</span></td></tr>`;
// 단계별 개수 비교 (지금 ↔ 학습 분할 최고 설정을 적용했다면)
function cbStageRows(st) {
  return CB_STAGE_ORDER.map(g => `<tr><td>${CB_STAGE[g]}</td><td class="num" style="text-align:right">${nf(st.current[g] || 0)}</td><td class="num" style="text-align:right">${nf(st.proposal[g] || 0)}</td></tr>`).join('');
}

function renderCalibration() {
  document.title = '재현 검증 · 점수 보정 · Intent';
  const r = CB.repro, c = CB.calibration, s = r.summary, dec = c.decision, st = c.stages;
  const pos = c.sources.reduce((a, x) => a + x.positive, 0), neg = c.sources.reduce((a, x) => a + x.negative, 0);
  const kpi = (name, main, sub) => `<div class="kpi"><span>${name}</span><b>${main}</b><span>${sub}</span></div>`;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>재현 검증 · 점수 보정</h1><div class="sub">화면 숫자를 원본에서 다시 계산해 보고, 자동화 점수의 가중치를 출처가 다른 예비 라벨로 비교합니다</div></div></div><div><span class="tag pending">저장된 결과 조회 · 새 분석 아님</span></div></div>
  <div class="kpis" style="grid-template-columns:repeat(4,minmax(0,1fr))">
    ${kpi('재현 검사 통과', `${nf(r.passed)}/${nf(r.total)}`, r.all_passed ? '모두 통과' : '실패 있음')}
    ${kpi('아비트라지 단계 주소', `${nf(s.screen.arbitrage)}개`, '300개 중 · 다시 계산한 값')}
    ${kpi('검증된 거래', `${nf(s.direct.validated)}건`, `검사한 ${nf(s.direct.transactions)}건 중`)}
    ${kpi('정답셋 예비 라벨 일치(통과 중) · 예비 라벨 아비트라지 중 찾은 비율', `${s.answer_set.v2.precision.join('/')} · ${s.answer_set.v2.recall.join('/')}`, '예비 라벨 기준 · 검증기 v2')}
  </div>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>1. 재현 검증</h3><p>저장된 원문과 결과만으로 화면 숫자가 다시 나오는지 봅니다 (네트워크 없음)</p></div><div class="pn-b">
    <p style="margin:0 0 8px;font-size:13.5px">검사 ${nf(r.total)}개 중 ${nf(r.passed)}개 통과. 이 중 <b>${nf(r.independent.checks)}개</b>(${r.independent.categories.map(k => `${esc(CB_CAT[k].split(' · ')[0])} ${nf(r.by_category[k].checks)}`).join(' · ')})는 원래 계산 함수를 쓰지 않고 따로 짠 계산으로 다시 셌습니다. 같은 함수를 다시 쓰면 같은 실수를 못 잡기 때문입니다. 나머지 <b>${nf(r.reused.checks)}개</b>(보고서 검증기)는 원래 계산 함수를 다시 돌려 원문·코드 해시·수치가 맞는지 본 것입니다.</p>
    <div class="xscroll"><table class="tbl" style="font-size:13px"><thead><tr><th>묶음</th><th style="text-align:right">통과/검사</th></tr></thead><tbody>${Object.entries(r.by_category).map(([k, v]) => `<tr><td>${esc(CB_CAT[k] || v.name)}</td><td class="num" style="text-align:right">${nf(v.passed)}/${nf(v.checks)}</td></tr>`).join('')}</tbody></table></div>
    <div style="margin-top:14px;font-size:13.5px"><b>중간보고서에서 남긴 허점과 막은 방법</b> <span class="muted">(음성 테스트 = 일부러 망가뜨린 입력을 넣으면 실패하는지 보는 테스트)</span></div>
    <div class="xscroll"><table class="tbl" style="margin-top:6px;font-size:13px"><thead><tr><th>#</th><th>허점 · 막은 방법</th><th style="text-align:right">통과/검사</th><th>음성 테스트</th></tr></thead><tbody>${r.holes.map(cbHoleRow).join('')}</tbody></table></div>
    ${r.failures.length ? `<p class="note"><b>실패한 검사</b> ${r.failures.map(f => esc(f.check)).join(', ')}</p>` : ''}
    <p class="note">${esc(r.scope)} 한 검사가 두 허점에 함께 셀 수 있어 허점별 합은 전체 검사 수와 다릅니다.</p></div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>2. 자동화 점수 보정</h3><p>활동·상대 집중·매매 교대의 가중치(지금 각 1)와 기준점(지금 2점)</p></div><div class="pn-b">
    <p style="margin:0 0 8px;font-size:14px"><b>결론: ${dec.apply ? '새 설정을 권합니다' : '현재 값을 유지합니다'}.</b> ${esc(dec.reason)}</p>
    <p class="note" style="margin-top:0">라벨은 양성 ${nf(pos)}개 · 음성 ${nf(neg)}개뿐입니다. 사람이 하나하나 확인한 라벨이 아니며, 담당자에게 받은 대표 10건 판정은 ${nf(c.human_labels)}건입니다.</p>
    <div class="xscroll"><table class="tbl" style="margin-top:8px;font-size:13px"><thead><tr><th>라벨 출처</th><th style="text-align:right">양성</th><th style="text-align:right">음성</th><th style="text-align:right">뺌</th></tr></thead><tbody>${c.sources.map(x => `<tr><td><b>${esc(x.name)}</b><div class="muted" style="font-size:12px">${esc(x.basis)}${x.found != null ? ` · 찾은 판정 ${nf(x.found)}건` : ''}</div></td><td class="num" style="text-align:right">${nf(x.positive)}</td><td class="num" style="text-align:right">${nf(x.negative)}</td><td class="num" style="text-align:right">${nf(x.excluded)}</td></tr>`).join('')}</tbody></table></div>
    ${c.excluded.length ? `<ul style="margin:8px 0 0;padding-left:18px;font-size:12.5px;line-height:1.7">${c.excluded.map(e => `<li><span class="mono">${esc(e.address)}</span> ${esc(e.reason)}</li>`).join('')}</ul>` : ''}
    <div style="margin-top:14px;font-size:13.5px"><b>설정별 결과</b> <span class="muted">학습 ${nf(c.splits.train.positive)}+${nf(c.splits.train.negative)}개 · 보류(검증) ${nf(c.splits.validation.positive)}+${nf(c.splits.validation.negative)}개 (양성+음성), 같은 운영자로 보일 수 있는 주소는 같은 쪽에 둠</span></div>
    <div class="xscroll"><table class="tbl" style="margin-top:6px;font-size:12.5px"><thead><tr><th>설정 · 분할</th><th style="text-align:right">TP</th><th style="text-align:right">FP</th><th style="text-align:right">TN</th><th style="text-align:right">FN</th><th style="text-align:right">보류</th><th style="text-align:right">정밀도</th><th style="text-align:right">재현율</th><th style="text-align:right">F1</th><th style="text-align:right">보류율</th></tr></thead><tbody>
      ${cbMetricRow(`현재 값 · 학습<div class="muted" style="font-size:11px">${cbConfig(c.current.config)}</div>`, c.current.train)}
      ${cbMetricRow('현재 값 · 보류(검증)', c.current.validation)}
      ${cbMetricRow(`학습 최고 · 학습<div class="muted" style="font-size:11px">${cbConfig(c.proposal.config)}</div>`, c.proposal.train)}
      ${cbMetricRow('학습 최고 · 보류(검증)', c.proposal.validation)}</tbody></table></div>
    <p class="note">후보 ${nf(c.candidates)}개(가중치 0.5/1/1.5 × 기준점 1.5/2/2.5/3) 중 학습 분할에서만 골랐고, 같은 점수인 후보가 ${nf(c.ties)}개입니다. 보류된 양성은 재현율에서 놓친 것으로 셉니다. 음성이 분할마다 ${nf(c.splits.validation.negative)}개라 정밀도와 오탐은 사실상 잴 수 없습니다.</p>
    ${st ? `<div style="margin-top:14px;font-size:13.5px"><b>학습 최고 설정을 300개에 적용했다면</b> <span class="muted">(적용하지 않음 · 참고용)</span></div>
    <div class="xscroll"><table class="tbl" style="margin-top:6px;font-size:13px"><thead><tr><th>단계</th><th style="text-align:right">지금</th><th style="text-align:right">적용했다면</th></tr></thead><tbody>${cbStageRows(st)}</tbody></table></div>
    <p class="note">바뀌는 주소: ${Object.entries(st.transitions).map(([k, n]) => { const [a, b] = k.split('->'); return `${CB_STAGE[a] || esc(a)} → ${CB_STAGE[b] || esc(b)} ${nf(n)}개`; }).join(' · ') || '없음'}. 활동 하나만으로 자동화 의심이 되는 설정이라, 음성 라벨 없이 쓰면 오탐이 얼마나 늘지 모릅니다.</p>` : ''}
    <details class="rules-d" style="margin-top:10px"><summary>라벨 ${nf(c.labels.length)}개 · 지금 점수와 단계</summary><div class="xscroll"><table class="tbl" style="margin-top:6px;font-size:12.5px"><thead><tr><th>주소</th><th>출처</th><th>라벨</th><th>분할</th><th style="text-align:right">지금 점수</th><th>지금 단계</th><th>학습 최고 설정</th></tr></thead><tbody>${c.labels.map(l => `<tr><td class="mono" style="font-size:12px">${esc(l.address)}</td><td>${esc((c.sources.find(x => x.source === l.source) || {}).name || l.source)}</td><td>${l.label ? '자동화' : '자동화 아님'}</td><td>${l.split === 'train' ? '학습' : '보류(검증)'}</td><td class="num" style="text-align:right">${nf(l.score, 1)}</td><td>${CB_STAGE[l.stage] || esc(l.stage)}</td><td>${l.proposal_positive ? '자동화 의심 이상' : '기준 미만'} (${nf(l.proposal_score, 1)}점)</td></tr>`).join('')}</tbody></table></div></details>
  </div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>한계</h3><p>이 결과를 읽을 때</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">
    <li>라벨이 매우 적고(양성 ${nf(pos)} · 음성 ${nf(neg)}) 어느 것도 사람이 거래를 하나하나 확인한 정답이 아닙니다.</li>
    <li>음성 라벨은 우리 규칙이 '사람에 가까움'으로 고른 대조군입니다. 그중 1개는 직접 근거 검증기가 아비트라지 거래를 찾아 뺐습니다.</li>
    <li>번들러는 공식 EntryPoint 를 부르기 때문에 상대 집중 점수가 0으로 정해져 있어, 지금 설정에서는 활동 1점만 받습니다. 번들러를 자동화로 세면 재현율이 낮게 나옵니다.</li>
    <li>${esc(c.known_time_point)}. 같은 시점 자료가 아닙니다.</li>
    <li>재현 검증은 계산이 다시 나오는지만 봅니다. 체인 위 사실이나 라벨이 맞는지는 보지 않습니다.</li>
    <li>보고서 검증기 ${nf(r.reused.checks)}개는 원래 계산 함수를 다시 부르므로, 그 함수 자체에 있는 오류(공통 구현 오류)는 잡지 못합니다. 따로 계산한 ${nf(r.independent.checks)}개도 같은 명세를 보고 옮긴 것이라 명세가 틀렸다면 함께 틀립니다.</li></ul>
    <p class="note">출처: <span class="mono">mockup-data/calibration.json</span> (변환 ${esc(CB.meta.exported_at)}, 재현 검증 ${esc(CB.meta.repro_generated_at)}, 라벨 ${esc(CB.meta.labels_generated_at)}, 새 네트워크 요청 누적 ${nf(CB.meta.network_requests)}건)</p></div></section>`;
}
