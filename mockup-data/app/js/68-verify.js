/* ── 검증 · 성공 기준 (mockup-data/verify_expected.json 의 기대값 ↔ 화면에 실린 시스템 출력) ──
   기대값은 verify_expected.py 가 원본에서 따로 계산했다. 여기서는 시스템 출력을 경로로 찾아 비교만 한다. */
const VF = D.verify;
const VF_SRC = { criteria: D.criteria, criteriaInputs: D.criteriaInputs, screen: D.screen };
const VF_GROUP_LABEL = VF ? VF.groups : {};
const VF_CODE = { only_candidate: '유일 후보', closer_in_time_and_quantity: '시간·수량 모두 우세', alternative_selected: '더 가까운 후보 선택', ambiguous: '동률·상충',
  hold: '판단 보류', arbitrage_candidate: '아비트라지 후보', criteria_not_met: '기준 미충족', met: '충족', not_met: '미충족', pending: '검증 대기',
  insufficient_observation: '매도 관측 부족', automation_suspect: '자동화 의심', insufficient: '근거 부족', pending_data: '판정 보류' };
const VF_KEY = { link_window: '연결 시간창', quantity_tolerance: '연결 수량 차이', price_gap_share: '가격차 성분 비중', trade_interval: '매수·매도 간격',
  residual_position: '잔여 포지션', cost_coverage: '가격차 > 비용', same_subject: '같은 주체', same_asset: '같은 자산', candidate_link: '복수 후보 연결',
  opposite_sides_distinct_markets: '서로 다른 시장 반대 매매', alternative_explanations_reviewed: '대안 설명 검토', cash_flows_reconciled: '자금 흐름 대사' };

// 경로: /키/0/[k=v]/[k=v,k2=v2]/[k*=부분문자열]. 없으면 undefined (null 과 구분).
function vfGet(doc, path) {
  let cur = doc;
  for (const seg of String(path).split('/').slice(1)) {
    if (cur == null) return undefined;
    const m = /^\[(.*)\]$/.exec(seg);
    if (m) {
      if (!Array.isArray(cur)) return undefined;
      const conds = m[1].split(',').map(c => /^([^=*]+)(\*?=)(.*)$/.exec(c));
      const hit = cur.filter(x => x && conds.every(([, k, op, v]) => op === '*=' ? JSON.stringify(x[k] ?? null).includes(v) : String(x[k]) === v));
      if (hit.length !== 1) return undefined;
      cur = hit[0];
    } else if (Array.isArray(cur)) cur = cur[+seg];
    else cur = Object.prototype.hasOwnProperty.call(cur, seg) ? cur[seg] : undefined;
  }
  return cur;
}
// 정확한 유리수: 'a/b', 정수, 소수 문자열·숫자 → [분자, 분모] BigInt
function vfRat(v) {
  if (v == null || v === '') return null;
  const s = typeof v === 'number' ? String(v) : String(v).trim();
  if (!/^-?\d+(\.\d+)?(\/-?\d+)?$/.test(s)) return null;
  let [n, d = '1'] = s.split('/');
  let den = BigInt(d);
  if (n.includes('.')) { const [i, f] = n.split('.'); n = i + f; den *= 10n ** BigInt(f.length); }
  return [BigInt(n), den];
}
const vfGcd = (a, b) => { a = a < 0n ? -a : a; b = b < 0n ? -b : b; while (b) [a, b] = [b, a % b]; return a || 1n; };
function vfRatStr([n, d]) { if (d < 0n) { n = -n; d = -d; } const g = vfGcd(n, d); n /= g; d /= g; return d === 1n ? String(n) : `${n}/${d}`; }
const vfCanon = v => Array.isArray(v) ? v.map(vfCanon) : v && typeof v === 'object' ? Object.fromEntries(Object.keys(v).sort().map(k => [k, vfCanon(v[k])])) : v;
const vfSame = (a, b) => JSON.stringify(vfCanon(a)) === JSON.stringify(vfCanon(b));

// 시스템 값: 경로 하나, 또는 여러 경로의 정확한 합(성분 합 = 총손익 같은 항등식 확인용)
function vfSystem(spec, base) {
  const doc = VF_SRC[spec.src];
  if (!doc) return undefined;
  if (spec.sum_paths) {
    const xs = spec.sum_paths.map(p => vfRat(vfGet(doc, (base || '') + p)));
    if (xs.some(x => !x)) return undefined;
    return vfRatStr(xs.reduce(([a, b], [c, d]) => [a * d + c * b, b * d], [0n, 1n]));
  }
  const v = vfGet(doc, (base || '') + spec.path);
  if (spec.cmp === 'len') return Array.isArray(v) ? v.length : undefined;
  return v;
}
// 일치 판정. 기대값이 null 이면 시스템도 null 이어야 한다. 시스템 값이 없으면(undefined) 불일치.
function vfMatch(spec, e, v) {
  if (v === undefined) return false;
  if (spec.cmp === 'frac') {
    if (e == null || v == null) return e == null && v == null;
    const a = vfRat(e), b = vfRat(v);
    return !!a && !!b && a[0] * b[1] === b[0] * a[1];
  }
  if (spec.cmp === 'tol') {
    if (e == null || v == null) return e == null && v == null;
    return typeof v === 'number' && typeof e === 'number' && Math.abs(e - v) <= spec.tol;
  }
  if (spec.cmp === 'set') return Array.isArray(e) && Array.isArray(v) && vfSame([...e].sort(), [...v].sort());
  return vfSame(e, v);
}
function vfEvaluate(c) {
  if (c.excluded) return { c, status: 'excluded', items: [], okItems: 0 };
  const items = c.items.map(it => {
    const fields = c.field_specs.map(s => { const e = it.expected[s.name], v = vfSystem(s, it.base); return { s, e, v, ok: vfMatch(s, e, v) }; });
    return { it, fields, ok: fields.every(f => f.ok) };
  });
  const okItems = items.filter(x => x.ok).length;
  return { c, items, okItems, status: items.length && okItems === items.length ? 'match' : 'mismatch' };
}
const VF_RES = VF ? VF.checks.map(vfEvaluate) : [];
// 주소로 좁힌 화면: 여러 주소를 묶은 검사(c.rest·d.pending_addresses)는 그 주소 항목만으로 상태·차이를 센다.
// 다른 주소의 불일치가 이 주소 화면에 섞이지 않게 한다. 묶음 전체 결과는 all 에 남긴다.
function vfFocus(r, key) {
  if (!key || r.status === 'excluded' || r.items.length < 2) return r;
  const items = r.items.filter(x => x.it.key === key);
  if (!items.length) return r;
  const okItems = items.filter(x => x.ok).length;
  return { ...r, items, okItems, status: okItems === items.length ? 'match' : 'mismatch', all: r };
}
const vfShown = key => key ? VF_RES.filter(r => r.c.refs.includes(key)).map(r => vfFocus(r, key)) : VF_RES;
const vfCount = (st, list = VF_RES) => list.filter(r => r.status === st).length;
function vfSummary(list = VF_RES) {
  return { total: list.length, checked: list.length - vfCount('excluded', list), match: vfCount('match', list),
    mismatch: vfCount('mismatch', list), excluded: vfCount('excluded', list) };
}

// 값 표시
const VF_ST = { match: ['일치', 'k'], mismatch: ['불일치', 'r'], excluded: ['제외', 'o'] };
const vfFlag = st => `<span class="flag ${VF_ST[st][1]}">${VF_ST[st][0]}</span>`;
function vfNum(r) { const x = Number(r[0]) / Number(r[1]); return Math.abs(x) >= 1e9 || (x && Math.abs(x) < 1e-6) ? x.toExponential(6) : Number(x.toPrecision(9)).toLocaleString('ko-KR', { maximumFractionDigits: 12 }); }
function vfFmt(spec, v) {
  if (v === undefined) return '<span class="muted">시스템 출력에 없음</span>';
  if (v === null) return '<span class="muted">값 없음 (null)</span>';
  const r = vfRat(v);
  switch (spec.fmt) {
    case 'int': return r ? esc(BigInt(String(v).split('/')[0]).toLocaleString('ko-KR')) : esc(v);
    case 'frac': return r ? `<span title="정확한 값 ${esc(String(v))}">${vfNum(r)}</span>` : esc(v);
    case 'pct': return r ? `<span title="정확한 값 ${esc(String(v))}">${Number((Number(r[0]) / Number(r[1]) * 100).toPrecision(4))}%</span>` : esc(v);
    case 'num': return typeof v === 'number' ? esc(String(Number(v.toPrecision(12)))) : esc(v);
    case 'bool': return v === true ? '예' : v === false ? '아니오' : esc(v);
    case 'text': case 'group': return `${esc(VF_CODE[v] || v)}${VF_CODE[v] ? ` <span class="muted mono">${esc(v)}</span>` : ''}`;
    case 'list': return Array.isArray(v) ? (v.length ? v.map(x => esc(VF_KEY[x] || x)).join(' · ') : '<span class="muted">없음</span>') : esc(JSON.stringify(v));
    case 'hash': return `<span class="mono" title="${esc(v)}">${esc(short(String(v)))}</span>`;
    case 'json': return `<span class="mono" style="font-size:11.5px">${esc(Object.entries(v || {}).map(([k, x]) => `${k}=${x}`).join(' · '))}</span>`;
    default: return esc(typeof v === 'object' ? JSON.stringify(v) : v);
  }
}
const vfKeyFields = r => r.items[0].fields.filter(f => f.s.key);
const vfLines = (fs, side) => fs.map(f => `<div><span class="muted">${esc(f.s.label)}</span> ${vfFmt(f.s, side === 'e' ? f.e : f.v)}</div>`).join('');
function vfGroupCount(r, side) {
  const g = Object.create(null);
  for (const x of r.items) { const f = x.fields.find(f => f.s.name === 'group'); const v = f ? (side === 'e' ? f.e : f.v) : undefined; g[v] = (g[v] || 0) + 1; }
  return Object.entries(g).map(([k, n]) => `${esc(VF_CODE[k] || (k === 'undefined' ? '출력 없음' : k))} ${nf(n)}`).join(' · ');
}
// radius-data 없이 저장된 기대값을 그대로 쓴 검사는 새로 계산한 값처럼 보이지 않게 표시한다.
const vfReused = c => c.recomputed === false ? `<div><span class="flag o">저장된 기대값 재사용 (생성 시각 ${esc(c.computed_at || '미기록')})</span></div>` : '';
function vfCellExpected(r) {
  if (r.status === 'excluded') return `<span class="muted">${esc(r.c.reason)}</span>`;
  return (r.items.length === 1 ? vfLines(vfKeyFields(r), 'e') : `<div>${nf(r.items.length)}개 항목</div><div class="muted">${vfGroupCount(r, 'e')}</div>`) + vfReused(r.c);
}
function vfCellSystem(r) {
  if (r.status === 'excluded') return '<span class="muted">대조하지 않음</span>';
  if (r.all) return `${vfLines(vfKeyFields(r), 's')}<div class="muted" style="font-size:11.5px">이 주소만 판정 · 묶음 전체 ${nf(r.all.okItems)}/${nf(r.all.items.length)}개 일치</div>`;
  return r.items.length === 1 ? vfLines(vfKeyFields(r), 's') : `<div>${nf(r.okItems)}/${nf(r.items.length)}개 일치</div><div class="muted">${vfGroupCount(r, 's')}</div><div class="muted" style="font-size:11.5px">묶음 검사 1개로 집계 · 한 주소라도 다르면 불일치</div>`;
}
const vfSrcName = k => ({ criteria: 'criteria_case_results.json', criteriaInputs: 'criteria_case_inputs.json', screen: 'screen_review.json' }[k] || k);
function vfFieldTable(x) {
  return `<table class="tbl" style="font-size:12.5px"><thead><tr><th>항목</th><th>기대값 (별도 계산)</th><th>시스템 출력</th><th>일치</th></tr></thead><tbody>${x.fields.map(f => `<tr${f.ok ? '' : ' style="background:var(--risk-bg)"'}><td>${esc(f.s.label)}<div class="muted mono" style="font-size:11px">${esc(vfSrcName(f.s.src))}${f.s.sum_paths ? ' · 합' : ''}${f.s.tol ? ` · 허용오차 ${f.s.tol}` : ''}</div></td><td>${vfFmt(f.s, f.e)}</td><td>${vfFmt(f.s, f.v)}</td><td>${vfFlag(f.ok ? 'match' : 'mismatch')}</td></tr>`).join('')}</tbody></table>`;
}
// 불일치는 숨기지 않는다: 항목·필드별 차이를 그대로 보여준다.
function vfDiffs(r) {
  const bad = r.items.filter(x => !x.ok);
  if (!bad.length) return '';
  return `<div style="margin-top:6px"><b style="color:var(--risk)">차이 ${nf(bad.length)}건</b><ul style="margin:4px 0 0;padding-left:18px">${bad.slice(0, 50).map(x => `<li>${x.it.key ? `<span class="mono">${esc(short(x.it.key))}</span> · ` : ''}${x.fields.filter(f => !f.ok).map(f => `${esc(f.s.label)}: 기대 ${vfFmt(f.s, f.e)} / 시스템 ${vfFmt(f.s, f.v)}`).join(' · ')}</li>`).join('')}${bad.length > 50 ? `<li>외 ${nf(bad.length - 50)}건</li>` : ''}</ul>${r.c.note ? `<div class="muted">사유 검토 메모 · ${esc(r.c.note)}</div>` : ''}</div>`;
}
function vfLink(c) {
  if (!c.link) return '';
  if (c.link.startsWith('#/')) return c.link;
  const i = typeof CASES !== 'undefined' ? CASES.findIndex(x => x.case_id === c.link) : -1;
  return i >= 0 ? `#/criteria/${i}` : '';
}
function vfDetails(r, focus) {
  const c = r.c;
  const inputs = c.inputs.map(s => `<div class="mono" style="font-size:11px">${esc(s.file)}${s.sha256 ? ` · SHA-256 ${esc(s.sha256.slice(0, 12))}…` : ''}${s.digest_basis ? ` <span class="muted">(${esc(s.digest_basis)})</span>` : ''}</div>`).join('');
  const items = focus ? r.items.filter(x => x.it.key === focus) : r.items;
  const body = r.all ? `<p class="note" style="margin:0 0 6px">주소 <span class="mono">${esc(r.items[0].it.key)}</span> · <a href="#/screen/${esc(r.items[0].it.key)}">주소 검사 상세 →</a><br><span class="muted">이 행의 일치·차이는 이 주소 항목만 기준입니다. 묶음 전체(${nf(r.all.items.length)}개 주소)는 ${nf(r.all.okItems)}개 일치${r.all.status === 'mismatch' ? ` · 다른 주소 불일치 ${nf(r.all.items.length - r.all.okItems)}개는 <a href="#/verify">전체 검사</a>에서 확인` : ''}.</span></p>${vfFieldTable(r.items[0])}`
    : r.items.length === 1 ? vfFieldTable(r.items[0]) : items.length === 1 ? `<p class="note" style="margin:0 0 6px">주소 <span class="mono">${esc(items[0].it.key)}</span> · <a href="#/screen/${esc(items[0].it.key)}">주소 검사 상세 →</a></p>${vfFieldTable(items[0])}`
    : `<div class="xscroll" style="max-height:420px;overflow:auto"><table class="tbl" style="font-size:12px"><thead><tr><th>주소</th><th>기대 (점수 · 단계)</th><th>시스템 (점수 · 단계)</th><th>일치</th></tr></thead><tbody>${items.map(x => {
      const g = n => x.fields.find(f => f.s.name === n);
      const side = s => ['score', 'group'].map(n => g(n) ? vfFmt(g(n).s, s === 'e' ? g(n).e : g(n).v) : '').filter(Boolean).join(' · ') || x.fields.filter(f => f.s.key).map(f => vfFmt(f.s, s === 'e' ? f.e : f.v)).join(' · ');
      return `<tr><td><a class="mono" href="#/verify/${esc(x.it.key)}">${esc(short(x.it.key))}</a></td><td>${side('e')}</td><td>${side('s')}</td><td>${vfFlag(x.ok ? 'match' : 'mismatch')}</td></tr>`; }).join('')}</tbody></table></div>`;
  return `<details class="rules-d"${focus || r.status === 'mismatch' ? ' open' : ''}><summary>항목별 대조 · 입력 출처</summary>${body}<div style="margin-top:8px">${inputs}</div>${c.tolerance ? `<div class="muted" style="font-size:11.5px">비교 · ${esc(c.tolerance)}</div>` : ''}${c.note ? `<div class="muted" style="font-size:11.5px">메모 · ${esc(c.note)}</div>` : ''}</details>`;
}
function vfRow(r, focus) {
  const c = r.c, href = vfLink(c);
  return `<tr id="vf-${esc(c.id)}"><td style="white-space:nowrap">${esc(c.feature)}</td><td>${href ? `<a href="${href}">${esc(c.case)}</a>` : esc(c.case)}</td><td>${vfCellExpected(r)}</td><td>${vfCellSystem(r)}</td><td>${vfFlag(r.status)}</td><td style="min-width:260px;font-size:12px;color:var(--ink2)">${esc(c.method)}${vfDiffs(r)}${c.excluded ? '' : vfDetails(r, focus)}</td></tr>`;
}
const vfRelated = key => VF_RES.filter(r => r.c.refs.includes(key));
// 집계 설명: 묶음 검사는 주소 여러 개를 검사 1개로 센다.
function vfTally(g, rs, focused) {
  if (focused) return rs.some(r => r.all) ? '<p class="note" style="margin:0 16px 10px">묶음 검사는 이 주소 항목만으로 일치·불일치를 셉니다. 다른 주소의 차이는 이 화면에 섞이지 않습니다.</p>' : '';
  const s = vfSummary(rs), one = rs.filter(r => r.status !== 'excluded' && r.items.length === 1), bundles = rs.filter(r => r.items.length > 1);
  if (!bundles.length) return '';
  const rep = one.filter(r => /^c\.rep\./.test(r.c.id)).length, thr = one.filter(r => r.c.id === 'c.thresholds').length;
  const rest = one.length - rep - thr;
  const parts = [rep ? `대표 ${nf(rep)}건 각 1` : '', rest ? `${g === 'd' ? '보류 사례' : '단일 사례'} ${nf(rest)}건 각 1` : '',
    ...bundles.map(r => `${r.c.id === 'c.rest' ? '나머지' : '판정 보류 주소'} ${nf(r.items.length)}개 묶음 1 (${nf(r.items.length)}개 중 ${nf(r.okItems)}개 일치)`), thr ? '기준값 1' : ''].filter(Boolean);
  return `<p class="note" style="margin:0 16px 10px"><b>집계</b> · ${esc(VF.groups[g])} ${nf(s.match)}/${nf(s.checked)} 일치 = ${parts.join(' + ')}. 묶음 검사는 주소마다 대조하지만 검사 1개로 세며, 한 주소라도 다르면 묶음 전체가 불일치입니다.</p>`;
}

function renderVerify(focus) {
  document.title = '검증 · 성공 기준 · Intent';
  const key = focus ? String(focus).toLowerCase() : null;
  const shown = vfShown(key);
  const s = vfSummary(), addr = VF_RES.filter(r => r.c.group === 'c' && r.items.length && r.items[0].it.key).flatMap(r => r.items);
  const kpi = (label, n, sub) => `<div class="kpi"><span>${label}</span><b>${nf(n)}<small>개</small></b>${sub ? `<span>${sub}</span>` : ''}</div>`;
  const groups = Object.keys(VF.groups).map(g => [g, shown.filter(r => r.c.group === g)]).filter(([, rs]) => rs.length);
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>검증 · 성공 기준</h1><div class="sub">기능별로 시스템 코드와 따로 원본에서 계산한 기대값과 시스템 출력을 나란히 대조</div></div></div><div><span class="tag pending">구현 검증 · 정답 평가 아님</span></div></div>
  <div class="kpis">${kpi('검사', s.total)}${kpi('일치', s.match, `대조한 ${nf(s.checked)}개 중`)}${kpi('불일치', s.mismatch, s.mismatch ? '아래에 차이 표시' : '없음')}${kpi('제외', s.excluded, '원본 미보유')}${kpi('주소 단위 일치', addr.filter(x => x.ok).length, `${nf(addr.length)}개 주소 중`)}</div>
  <p class="note"><b>성공 기준</b> · 원본에서 따로 계산한 기대값과 시스템 출력이 모든 검사에서 일치하면, 데모의 기능(후보 선택·손익 계산·주소 점수·보류 처리·거래 추적)이 문서화된 규칙대로 동작한다는 뜻입니다. 지금 <b>검사 ${nf(s.checked)}개 중 ${nf(s.match)}개 일치</b>${s.mismatch ? ` · <b style="color:var(--risk)">불일치 ${nf(s.mismatch)}개</b>` : ''} · 제외 ${nf(s.excluded)}개.</p>
  ${key ? `<p class="note"><b>${esc(key.length > 42 ? '사례' : '주소')} <span class="mono">${esc(short(key))}</span> 관련 검사 ${nf(shown.length)}개만 표시</b> · 이 대상 기준 일치 ${nf(vfSummary(shown).match)} · 불일치 ${nf(vfSummary(shown).mismatch)} · <a href="#/verify">전체 검사 보기 →</a></p>` : ''}
  ${VF_RES.some(r => r.c.recomputed === false) ? `<p class="note"><b>저장된 기대값 재사용</b> · 검사 ${nf(VF_RES.filter(r => r.c.recomputed === false).length)}개는 원문(radius-data)이 없는 환경에서 다시 계산하지 않고 이전에 계산한 기대값을 그대로 썼습니다. 해당 행에 원래 생성 시각을 표시합니다.</p>` : ''}
  ${groups.map(([g, rs]) => { const gs = vfSummary(rs); return `<section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>${esc(g)}. ${esc(VF.groups[g])}</h3><p>검사 ${nf(gs.total)}개 · 일치 ${nf(gs.match)} · 불일치 ${nf(gs.mismatch)} · 제외 ${nf(gs.excluded)}</p></div>${vfTally(g, rs, !!key)}<div class="xscroll"><table class="tbl"><thead><tr><th>기능</th><th>사례</th><th>기대값 (별도 계산)</th><th>시스템 출력</th><th>일치</th><th>계산 방법</th></tr></thead><tbody>${rs.map(r => vfRow(r, key)).join('')}</tbody></table></div></section>`; }).join('')}
  ${shown.length ? '' : '<p class="note">이 대상과 연결된 검사가 없습니다.</p>'}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>이 검증이 말하는 것과 말하지 않는 것</h3><p>구현 검증 vs 정답 평가</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;line-height:1.7">
    <li><b>이 검증은 구현이 규칙대로 동작하는지 확인하는 것이며, 실제 차익거래 전략이 맞는지(정답)는 담당자 라벨 확보 후 따로 평가합니다.</b></li>
    <li>기대값은 <span class="mono">mockup-data/verify_expected.py</span>가 파이프라인 함수(criteria_v2·link_candidates·screen_scoring·rules.js 등)를 호출하지 않고 원본에서 다시 계산했습니다. 기준값은 문서화된 규칙에서 옮겨 적었습니다.</li>
    <li>시스템 출력은 이 사이트의 다른 화면이 쓰는 파일 그대로입니다: ${Object.values(VF.meta.system_sources).map(x => `<span class="mono">${esc(x)}</span>`).join(' · ')}.</li>
    <li>'제외'는 원본(영수증·로그 원문 등)이 레포와 이 PC에 없어 독립 계산을 하지 않은 항목입니다. 억지로 만들지 않았습니다.</li>
    <li>일치는 같은 입력에 같은 규칙을 적용했다는 뜻입니다. 임계값 자체가 맞는지, 입력 데이터가 완전한지는 별도 문제입니다.</li></ul></div></section>
  <p class="note">출처: <span class="mono">mockup-data/verify_expected.json</span> (${esc(VF.meta.version)} · 생성 ${esc(VF.meta.generated_at)}${VF.meta.generator_sha256 ? ` · 생성 코드 SHA-256 <span class="mono">${esc(VF.meta.generator_sha256.slice(0, 12))}…</span>` : ''}) · 시스템 결과 <span class="mono">screen_review.json</span>${D.screen && D.screen.meta ? ` (변환 ${esc(D.screen.meta.exported_at)} · 원본 보고서 ${esc(D.screen.meta.source_generated_at)})` : ''}. 저장된 결과끼리 비교하므로 분석 코드를 바꾸면 <span class="mono">mockup-data/VERIFY.md</span> 순서대로 다시 만들어야 합니다.</p>`;
  if (key) { const first = shown[0]; if (first) setTimeout(() => { const el = document.getElementById('vf-' + first.c.id); if (el && el.scrollIntoView) el.scrollIntoView({ block: 'start' }); }, 0); }
}
