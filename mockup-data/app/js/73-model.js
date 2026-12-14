/* ── 규칙 vs 학습 모델 (mockup-data/model_compare.json 그대로 · 저장된 결과 조회, 새 분석 아님) ──
   같은 거래·같은 예비 라벨에서 검증기(규칙)와 학습 모델을 나란히 비교한다. 라벨은 사람이 확인한 것이 아니다. */
const MC = D.model;
const MC_METHOD = { v2: '검증기 v2 (규칙)', v1: '검증기 v1 (규칙)', gbdt: 'GBDT (학습 모델)', logit: '로지스틱 회귀 (학습 기준선)', gbdt_alt: 'GBDT 다른 구현 (참고)' };
const MC_METHOD_ORDER = ['v2', 'v1', 'gbdt', 'logit', 'gbdt_alt'];
const MC_SUBSET_ORDER = ['answer_set', 'answer_set_not_adjudicated', 'all'];
const MC_PAIR = { gbdt_vs_v2: 'GBDT ↔ 검증기 v2', logit_vs_v2: '로지스틱 회귀 ↔ 검증기 v2', gbdt_vs_logit: 'GBDT ↔ 로지스틱 회귀', v2_vs_v1: '검증기 v2 ↔ v1', gbdt_alt_vs_v2: 'GBDT 다른 구현 ↔ 검증기 v2' };
const MC_METRIC = { precision: '예비 라벨 일치(통과 중)', recall: '예비 라벨 아비트라지 중 찾은 비율', f1: 'F1' };
const MC_STATUS = { arbitrage_validated: '아비트라지 검증', hold: '보류', not_arbitrage: '비아비트라지', liquidation: '청산', lp_redemption: 'LP 회수' };
const MC_LABEL = { arbitrage: '아비트라지', not_arbitrage: '아비트라지 아님', lp_redemption: 'LP 회수 (아님)', liquidation: '청산 (아님)' };
const MC_SOURCE = { answer_set: '예비 라벨 표본', r300_validated: '300개 주소 · v1 검증', r300_other: '300개 주소 · 나머지',
  r300_new_validated: '300개 주소 · v2 새 검증', r300_not_validated: '300개 주소 · 미검증' };
// 예비 라벨을 붙인 판정 실행. 2차 1회차를 읽은 뒤 v2 규칙 하나(native_outflow_as_cost)를 고쳤다.
const MC_RUN = { blind: '1차', blind_v2: '2차 2회차', blind_v2_run1: '2차 1회차' };
const mcPct = v => v == null || !isFinite(v) ? '-' : `${Number((v * 100).toFixed(1))}%`;
const mcPp = v => v == null || !isFinite(v) ? '-' : `${v >= 0 ? '+' : ''}${Number((v * 100).toFixed(1))}%p`;  // 비율 차이는 퍼센트포인트
const mcCi = ci => ci ? `${mcPct(ci[0])} ~ ${mcPct(ci[1])}` : '-';
// 비율 {k, n, value, ci} → '46/46 · 100%' 와 아래 줄 구간
const mcRatio = r => r && r.n ? `${nf(r.k)}/${nf(r.n)} · ${mcPct(r.value)}<div class="muted" style="font-size:11px">${mcCi(r.ci)}</div>` : '<span class="muted">-</span>';

function mcMethodTable(s) {
  return `<div class="xscroll"><table class="tbl" style="font-size:12.5px"><thead><tr><th>방법</th><th style="text-align:right">예비 라벨 일치(통과 중)</th><th style="text-align:right">예비 라벨 아비트라지 중 찾은 비율</th><th style="text-align:right">F1 (두 값의 조화평균)</th><th style="text-align:right">맞게 잡음 · 잘못 잡음 · 놓침</th></tr></thead><tbody>
    ${MC_METHOD_ORDER.filter(m => s.methods[m]).map(m => { const x = s.methods[m]; return `<tr><td>${MC_METHOD[m]}</td><td class="num" style="text-align:right">${mcRatio(x.precision)}</td><td class="num" style="text-align:right">${mcRatio(x.recall)}</td><td class="num" style="text-align:right">${mcPct(x.f1)}<div class="muted" style="font-size:11px">${mcCi(x.f1_ci)}</div></td><td class="num" style="text-align:right">${nf(x.tp)} · ${nf(x.fp)} · ${nf(x.fn)}</td></tr>`; }).join('')}
  </tbody></table></div>`;
}
function mcPairs(s) {
  return `<ul style="margin:8px 0 0;padding-left:18px;font-size:13px;line-height:1.7">${Object.entries(s.pairs).map(([k, p]) =>
    `<li><b>${MC_PAIR[k] || esc(k)}</b> · ${Object.entries(p.verdict).map(([m, v]) => `${MC_METRIC[m]} ${esc(v)}`).join(' · ')} <span class="muted">(F1 차이 ${mcPp(p.f1_diff)}, 짝지은 부트스트랩 ${p.f1_diff_ci ? `${mcPp(p.f1_diff_ci[0])} ~ ${mcPp(p.f1_diff_ci[1])}` : '-'})</span></li>`).join('')}</ul>`;
}
function mcImportance(list, n = 12) {
  const top = list.slice(0, n), max = Math.max(1e-9, ...top.map(x => Math.max(0, x.gbdt_drop || 0)));
  return `<table class="rules">${top.map(x => `<tr style="cursor:default"><td style="width:42%"><div class="nm">${esc(x.text)}</div><div class="muted mono" style="font-size:11px">${esc(x.feature)}</div></td>
    <td><div style="height:10px;border-radius:5px;background:var(--ink);width:${Math.max(1, Math.round(100 * Math.max(0, x.gbdt_drop || 0) / max))}%"></div>
    <div class="muted" style="font-size:11px;margin-top:3px">GBDT ${(x.gbdt_drop || 0).toFixed(4)} · 로지스틱 ${(x.logit_drop || 0).toFixed(4)} · 계수 ${x.logit_coef >= 0 ? '+' : ''}${x.logit_coef.toFixed(2)}</div></td></tr>`).join('')}</table>`;
}
function mcDisagreeRows(list) {
  return list.map(d => `<tr><td class="mono" style="font-size:12px">${esc(d.tx)}</td><td>${esc(MC_RUN[d.run] || d.run)} · ${esc(MC_SOURCE[d.source] || d.source)}</td><td>${esc(MC_LABEL[d.label] || d.label)}</td><td>${esc(MC_STATUS[d.v2] || d.v2)}</td><td class="num" style="text-align:right">${mcPct(d.gbdt_prob)}</td><td>${d.right === 'model' ? '모델' : '규칙'}</td></tr>`).join('');
}

function renderModel() {
  document.title = '규칙 vs 학습 모델 · Intent';
  const m = MC, a = m.subsets.answer_set, all = m.subsets.all, h = m.hold;
  const gA = a.methods.gbdt, vA = a.methods.v2, pv = a.pairs.gbdt_vs_v2.verdict, alt = a.pairs.gbdt_alt_vs_v2;
  const apart = a.seed_f1.gbdt.precision_overlaps_v2.filter(o => !o).length, nSeeds = a.seed_f1.gbdt.seeds.length;
  const groups = {};
  m.disagreements.forEach(d => { (groups[d.cause] = groups[d.cause] || []).push(d); });
  const kpi = (name, main, sub) => `<div class="kpi"><span>${name}</span><b>${main}</b><span>${sub}</span></div>`;
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>규칙 vs 학습 모델</h1><div class="sub">같은 거래·같은 예비 라벨로 검증기(규칙)와 학습 모델을 나란히 비교합니다</div></div></div><div><span class="tag pending">저장된 결과 조회 · 새 분석 아님</span></div></div>
  <p class="note"><span class="tag pending">예비 비교</span> <b>이 비교는 AI 가 붙인 예비 라벨로 학습하고 채점한 예비 비교입니다.</b> 중간보고서에는 검토 라벨이 확보되면 비교한다고 썼으므로 이 결과로 성능을 주장하지 않습니다. 숫자는 AI 라벨과의 일치입니다. 아래에서 '예비 라벨 일치(통과 중)'는 검증기가 통과시키거나 모델이 아비트라지로 낸 것 중 예비 라벨도 아비트라지인 비율이고, '예비 라벨 아비트라지 중 찾은 비율'은 예비 라벨 아비트라지 중 그렇게 낸 비율입니다.</p>
  <p class="note"><span class="tag pending">예비 라벨, 사람 확인 전</span> 라벨 출처 ${esc(m.labels_source)}. 예비 라벨이 있는 거래 ${nf(m.rows)}건 (1차·2차 1회차·2차 2회차 판정 실행 전부, 아비트라지 ${nf(m.positives)}건, 판단 불가 ${nf(m.unclear_excluded)}건은 뺌).</p>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>무엇이 다른가</h3><p>둘 다 거래 한 건이 아비트라지인지 답합니다</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13.5px;line-height:1.75">
    <li><b>규칙(직접 근거 검증기)</b>은 영수증 로그와 블록 상태로 7개 근거를 하나씩 확인하고, 거래마다 <b>어느 로그가 근거인지</b> 보여 줍니다. 근거를 다 확인하지 못하면 '보류'로 남깁니다. 이 비교에서 보류는 '아비트라지 아님'으로 셉니다.</li>
    <li><b>학습 모델</b>은 영수증에서 바로 뽑은 숫자 ${nf(Object.keys(m.features).length)}개(스왑 수, 풀 수, 토큰 순증감, 가스비 등)로 아비트라지일 확률을 냅니다. 검증기의 판정·근거는 입력에 넣지 않았습니다. 모델은 <b>왜 그렇게 판단했는지 거래별 근거를 보여 주지 못하고</b>, 어떤 숫자가 전체적으로 판단에 많이 쓰였는지(특징 중요도)만 보여 줍니다.</li>
    <li>같은 운영자의 거래가 학습과 평가에 함께 들어가지 않도록, 송신자나 호출 컨트랙트를 공유하는 거래를 한 묶음(${nf(m.groups)}개)으로 보고 묶음 단위로 ${nf(m.n_splits)}번 나눠 평가했습니다. 모델 구현: <span class="mono">${esc(m.gbdt_implementation)}</span>, <span class="mono">${esc(m.logit_implementation)}</span>.${m.gbdt_alt_implementation ? ` 같은 나누기로 다른 GBDT 구현(<span class="mono">${esc(m.gbdt_alt_implementation)}</span>)도 돌려 표의 '다른 구현' 줄에 적었습니다. lightgbm 이 설치돼 있지 않으면 같은 명령이 sklearn 구현으로 돌기 때문입니다.` : ''}</li></ul></div></section>
  <div class="kpis" style="grid-template-columns:repeat(4,minmax(0,1fr))">
    ${kpi('규칙 v2 예비 라벨 일치(통과 중)', `${nf(vA.precision.k)}/${nf(vA.precision.n)}`, `예비 라벨 표본 · 95% 구간 ${mcCi(vA.precision.ci)}`)}
    ${kpi('규칙 v2 예비 라벨 아비트라지 중 찾은 비율', `${nf(vA.recall.k)}/${nf(vA.recall.n)}`, `예비 라벨 표본 · 95% 구간 ${mcCi(vA.recall.ci)}`)}
    ${kpi('GBDT 예비 라벨 일치(통과 중)', `${nf(gA.precision.k)}/${nf(gA.precision.n)}`, `예비 라벨 표본 · 95% 구간 ${mcCi(gA.precision.ci)}`)}
    ${kpi('GBDT 예비 라벨 아비트라지 중 찾은 비율', `${nf(gA.recall.k)}/${nf(gA.recall.n)}`, `예비 라벨 표본 · 95% 구간 ${mcCi(gA.recall.ci)}`)}
  </div>
  <p class="note"><b>한 줄 요약 (예비 라벨 표본, GBDT ↔ 규칙 v2).</b> 예비 라벨 아비트라지 중 찾은 비율: ${esc(pv.recall)}. 모델은 규칙이 보류한 아비트라지를 더 많이 찾습니다. 예비 라벨 일치(통과 중): ${esc(pv.precision)}. 아닌 거래를 아비트라지로 잡은 건수가 규칙 ${nf(vA.fp)}건, 모델 ${nf(gA.fp)}건입니다.${apart && apart < nSeeds ? ` 이 예비 라벨 일치(통과 중) 판정은 경계에 있습니다. 묶음 나누기 시드 ${nf(nSeeds)}개 중 ${nf(apart)}개에서만 구간이 안 겹칩니다${alt ? `. 다른 구현으로는 '${esc(alt.verdict.precision)}' 입니다` : ''}.` : ''} F1: <b>${esc(pv.f1)}</b>. 라벨이 예비이고 표본이 작아서, 어느 쪽이 낫다고 결론 내리지 않습니다.</p>
  ${MC_SUBSET_ORDER.filter(k => m.subsets[k]).map(k => { const s = m.subsets[k]; return `<section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>${esc(s.text.replace(/정답셋/g, '예비 라벨 표본'))}</h3><p>거래 ${nf(s.n)}건 · 아비트라지 ${nf(s.positives)}건 · 묶음 ${nf(s.groups)}개</p></div>${mcMethodTable(s)}
    <div class="pn-b">${mcPairs(s)}<p class="note">모델 결과는 묶음 나누기 순서(시드)를 바꾸면 조금 움직입니다. 시드 ${s.seed_f1.gbdt.seeds.join('·')} 에서 GBDT F1 ${mcPct(s.seed_f1.gbdt.min)} ~ ${mcPct(s.seed_f1.gbdt.max)}, 로지스틱 ${mcPct(s.seed_f1.logit.min)} ~ ${mcPct(s.seed_f1.logit.max)}. 위 표는 시드 0 입니다.</p></div></section>`; }).join('')}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>규칙이 보류한 거래에서 모델은</h3><p>보류 ${nf(h.n)}건 중 예비 라벨 아비트라지 ${nf(h.arbitrage)}건</p></div><div class="pn-b">
    <p style="margin:0;font-size:13.5px">GBDT 는 보류 거래 중 아비트라지 ${nf(h.gbdt.tp)}건을 찾았고, 아닌 거래 ${nf(h.gbdt.fp)}건을 아비트라지로 잡았습니다 (예비 라벨 일치(통과 중) ${mcPct(h.gbdt.precision.value)}, 95% 구간 ${mcCi(h.gbdt.precision.ci)}). 규칙이 판단을 낸 거래 ${nf(h.v2_decided_accuracy.n)}건에서는 규칙이 ${nf(h.v2_decided_accuracy.k)}건을 맞혔습니다.</p>
    <p class="note">보류를 모델로 채우면 놓친 아비트라지는 줄지만, 그 판정에는 거래별 근거가 없습니다. 보류를 줄이려면 규칙이 해석하지 못한 풀·이익 수령 주소를 넓히는 것이 근거를 남기는 길입니다.</p></div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>모델이 많이 쓴 특징</h3><p>평가 묶음에서 그 특징 값을 섞었을 때 성능(AP 점수)이 떨어진 정도 · 위 ${nf(Math.min(12, m.importance.length))}개</p></div><div class="pn-b">${mcImportance(m.importance)}
    <p class="note">이것이 모델이 보여 줄 수 있는 '이유'의 전부입니다. 전체 거래에 대한 평균이라 한 거래가 왜 그렇게 나왔는지는 알 수 없습니다. 계수는 로지스틱 회귀(값을 표준화한 뒤)의 방향입니다.</p></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>규칙과 모델이 갈린 거래 ${nf(m.disagreements.length)}건</h3><p>검증기 v2 와 GBDT 의 판단이 다른 거래 · 원인 묶음별</p></div><div class="pn-b">
    ${Object.entries(m.disagreement_causes).map(([c, n]) => `<details class="rules-d"><summary>${esc(c)} · <b>${nf(n)}건</b></summary><div class="xscroll"><table class="tbl" style="margin-top:8px;font-size:12px"><thead><tr><th>거래</th><th>집합</th><th>예비 라벨</th><th>검증기 v2</th><th style="text-align:right">GBDT 확률</th><th>맞은 쪽</th></tr></thead><tbody>${mcDisagreeRows(groups[c] || [])}</tbody></table></div></details>`).join('')}
    <p class="note">모델이 아닌 거래를 아비트라지로 잡은 경우 중 가장 흔한 것은, 출발 토큰으로 돌아오는 순환은 있지만 순증가가 가스비보다 작은 거래입니다. 모델의 특징에는 USDC 같은 토큰 이익을 ETH 로 바꾼 값이 없어서 이익과 가스비를 비교하지 못합니다. 규칙은 가격을 읽어 이 비교를 합니다. 자세한 원인 분석은 <span class="mono">data-pipeline/reports/MODEL_COMPARE.md</span>.</p></div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>한계</h3><p>이 결과를 읽을 때</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">
    <li>라벨은 사람이 아니라 독립 판정 에이전트가 붙인 예비 라벨입니다. 그 판정 에이전트도 '순환 + 가스비보다 큰 순증가'를 보는 규칙이라, 모델은 아비트라지 자체보다 그 판정 방식을 흉내 낸 것일 수 있습니다.</li>
    <li>300개 주소 거래 일부는 검증기 결과로 골라 라벨을 붙였습니다(v2 새 검증 거래). 그래서 '전체' 표는 표본이 검증기 쪽으로 기울어 있습니다. 검증기와 무관하게 고른 것은 예비 라벨 표본입니다.</li>
    <li>v2 규칙은 재판정 58건을 읽고 만들었습니다. 덜 맞춘 비교는 '재판정 58건 밖' 표입니다.</li>
    <li>2차 1회차 라벨에서 규칙과 어긋난 3건을 보고 v2 규칙 하나를 고쳤습니다(그 3건은 지금 보류). 그래서 '전체' 표의 규칙 예비 라벨 일치(통과 중)는 그만큼 유리합니다.</li>
    <li>중간보고서 F-08 은 '같은 입력 특징'으로 비교하자고 했지만, 여기서 모델은 영수증 원문만 보고 규칙은 블록 상태(가격)도 읽습니다. 토큰 순증감도 늘어난·줄어든 토큰 수와 WETH·USDC 양만 넣었고, 다른 토큰의 양은 넣지 않았습니다.</li>
    <li>모델 설정값은 고정했고 찾지 않았습니다. 판정 기준 확률은 ${mcPct(m.threshold)} 입니다.</li></ul>
    <p class="note">출처: <span class="mono">mockup-data/model_compare.json</span> ← <span class="mono">data-pipeline/model_compare.py</span> (${esc(m.version)}, ${esc(m.generated_at)}). 네트워크 요청 ${nf(m.network_requests)}건, 저장된 영수증 원문만 읽었습니다.</p></div></section>`;
}
