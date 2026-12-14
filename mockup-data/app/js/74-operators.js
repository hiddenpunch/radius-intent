/* ── 운영 주체 · 행동 패턴 (mockup-data/operator_graph.json, patterns.json 그대로 · 저장된 결과 조회, 새 분석 아님) ──
   확인(confirmed) 간선과 정해 둔 규칙으로만 묶은 운영 주체 후보와, 추정(inferred) 관계를 따로 보여 준다.
   어느 쪽도 같은 운영자로 확정하지 않는다. 기업 제공 주소와 대조군은 가린 주소(0x1234…abcd)로만 싣는다. */
const OP_GRAPH = D.operatorGraph;
const OP_PAT = D.patterns;
const OP_EDGE = { calls: '호출', transfer: '자금 이동', gas_funding: '첫 ETH 공급', owner: '소유자(owner)', hardcoded: '코드에 주소 박힘',
  uses_pool: '풀 사용', pool_token: '풀의 토큰', shared_contract: '같은 컨트랙트를 주로 호출', same_funder: '첫 ETH 를 같은 곳에서 받음' };
const OP_RULE = { K1_owner: '컨트랙트의 owner() 값이 그 주소', K2_hardcoded_caller: '호출하는 EOA 주소가 컨트랙트 코드에 박혀 있음',
  K3_funded_by_owner: '호출하는 EOA 가 그 컨트랙트 owner 에게서 ETH 를 직접 받음' };
const OP_GROUP = { random300: '무작위 300개', known_arb5: '기업 제공 봇', controls_automation: '대조군 · 자동화', controls_human: '대조군 · 사람',
  other_callers: '같은 컨트랙트의 다른 송신자', funder: '자금원', owner: 'owner' };
const OP_KIND = { eoa: '지갑(EOA)', contract: '컨트랙트', token: '토큰', pool: '풀', unknown: '확인 안 한 주소' };
const OP_FLOW = { sink: '한 곳으로 보냄', collect: '여러 곳에서 모음', distribute: '여러 곳으로 나눠 보냄', mixed: '섞임' };
const OP_FLOW_TEXT = { sink: '값을 보낸 이동의 80% 이상이 한 주소로 갑니다', collect: '받은 상대가 보낸 상대의 5배 이상 (10곳 이상). 받은 상대에 풀·에어드롭처럼 여러 주소에 보내는 공용 상대가 섞여 있어, 자금을 한곳에 모은다는 뜻은 아닐 수 있습니다',
  distribute: '보낸 상대가 받은 상대의 5배 이상 (10곳 이상)', mixed: '위 세 모양에 해당하지 않음' };
const opLevel = lv => lv === 'confirmed' ? '<span class="flag k" title="온체인 거래·호출 결과로 직접 확인">확인</span>'
  : '<span class="flag o" title="같은 컨트랙트·같은 자금원 같은 추정. 묶음에 쓰지 않음">추정</span>';
const opMasked = id => /…/.test(id || '');
// 주소 표시: 가린 주소는 그대로(링크 없음), 300개 주소는 주소 검사 결과로, 그 밖은 BaseScan
function opAddr(id, opts = {}) {
  if (!id) return '<span class="muted">없음</span>';
  if (opMasked(id)) return `<span class="mono" title="공개 범위 때문에 가린 주소">${esc(id)}</span>`;
  const name = opts.name ? ` <span class="muted">${esc(opts.name)}</span>` : '';
  if (typeof srByAddr === 'function' && srByAddr(id)) return `<a class="mono" href="#/screen/${esc(id)}">${esc(short(id))}</a>${name}`;
  return `<a class="mono" href="${scanAddr(id)}" target="_blank" rel="noopener">${esc(short(id))}</a>${name}`;
}
const opTx = h => !h ? '' : /…/.test(h) ? `<span class="mono" title="비공개 주소의 거래라 가림">${esc(h)}</span>`
  : `<a class="mono" href="${scanTx(h)}" target="_blank" rel="noopener">${esc(h.slice(0, 10))}…</a>`;
const opNode = n => `${opAddr(n.id, { name: n.public_name })} <span class="muted" style="font-size:11.5px">${esc(OP_KIND[n.kind] || n.kind)}${n.code_bytes ? ` · 코드 ${nf(n.code_bytes)}바이트` : ''}${n.group ? ` · ${esc(OP_GROUP[n.group] || n.group)}` : ''}</span>`;

// 지표 값 표시
const OP_FEAT = Object.fromEntries(((OP_PAT && OP_PAT.features) || []).map(f => [f.name, f]));
function opVal(name, v) {
  if (v == null) return '<span class="muted">값 없음</span>';
  if (name === 'gap_median_s') return dur(v);
  if (/_per_day$/.test(name)) return `${nf(v, v < 10 ? 1 : 0)}건/일`;
  if (/^(fan_|token_kinds)/.test(name)) return `${nf(v)}곳`.replace('곳', name === 'token_kinds' ? '종' : '곳');
  if (/hhi|evenness/.test(name)) return Number(v).toFixed(2);
  return pct(v);
}
const opPct1 = v => v == null ? '-' : `${(v * 100).toFixed(1)}%`;  // 사례 표 비중은 보고서와 같은 소수 한 자리
const opZ = z => z == null ? '' : `z ${z > 0 ? '+' : ''}${Number(z).toFixed(1)}`;
const opReason = ([name, z], f) => `${esc((OP_FEAT[name] || { ko: name }).ko)} <b>${z > 0 ? '높음' : '낮음'}</b> <span class="muted">(${opVal(name, f ? f[name] : null)} · ${opZ(z)})</span>`;
const opReasons = r => (r.reasons || []).map(x => opReason(x, r.f)).join('<br>');

/* 기업 제공 봇 사례 그림: 왼쪽 컨트랙트, 가운데 송신 EOA, 오른쪽 첫 ETH 자금원. 실선 = 확인, 점선 묶음 = 추정.
   점선 테두리는 같은 컨트랙트 추정 묶음에 든 행(in_shared)만 감싼다. 그 행을 위로 모은다. */
function opCaseSvg(c) {
  const rows = c.callers.filter(r => r.in_shared).concat(c.callers.filter(r => !r.in_shared)), nIn = rows.filter(r => r.in_shared).length, H = Math.max(160, rows.length * 30 + 50), W = 720, cy = H / 2;
  const funders = [...new Set(rows.map(r => r.first_funder).filter(Boolean))];
  const fy = i => funders.length === 1 ? cy : 40 + i * (H - 80) / (funders.length - 1);
  const ry = i => 30 + i * 30, maxC = Math.max(...rows.map(r => r.calls || 0), 1);
  const col = r => r.group === 'known_arb5' ? 'var(--ink)' : '#8A8981';
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="같은 컨트랙트를 호출한 EOA 와 첫 ETH 자금원" style="max-width:${W}px;display:block;font-size:11px">`;
  if (nIn) s += `<rect x="${250}" y="14" width="200" height="${nIn * 30 + 4}" rx="10" fill="none" stroke="#C87619" stroke-dasharray="5 4"/><text x="350" y="10" text-anchor="middle" fill="#A84A0B">추정 · 같은 컨트랙트를 주로 호출 (${nf(nIn)}개)</text>`;
  rows.forEach((r, i) => {
    const w = 1 + 4 * Math.log10(1 + r.calls) / Math.log10(1 + maxC);
    s += `<line x1="120" y1="${cy}" x2="262" y2="${ry(i)}" stroke="${col(r)}" stroke-width="${w.toFixed(2)}" opacity=".75"><title>호출 ${nf(r.calls)}건 (확인)</title></line>`;
    const fi = funders.indexOf(r.first_funder);
    if (fi >= 0) s += `<line x1="438" y1="${ry(i)}" x2="590" y2="${fy(fi)}" stroke="${r.funder_is_owner ? '#1F8A5B' : '#2D72D2'}" stroke-width="1.4"><title>첫 ETH 공급 (확인)</title></line>`;
    s += `<circle cx="268" cy="${ry(i)}" r="5" fill="${col(r)}"/><text x="278" y="${ry(i) + 4}" fill="${col(r)}" font-family="var(--mono)">${esc(r.id)}</text><text x="432" y="${ry(i) + 4}" text-anchor="end" fill="#8A8981">${nf(r.calls)}건</text>`;
  });
  s += `<rect x="20" y="${cy - 26}" width="100" height="52" rx="10" fill="#fff" stroke="var(--ink)"/><text x="70" y="${cy - 6}" text-anchor="middle" font-weight="700">컨트랙트</text><text x="70" y="${cy + 10}" text-anchor="middle" font-family="var(--mono)">${esc(c.contract)}</text>`;
  if (c.code_bytes) s += `<text x="70" y="${cy + 40}" text-anchor="middle" fill="#8A8981">코드 ${nf(c.code_bytes)}바이트</text>`;
  funders.forEach((f, i) => { s += `<circle cx="596" cy="${fy(i)}" r="6" fill="#fff" stroke="#2D72D2" stroke-width="2"/><text x="608" y="${fy(i) + 4}" font-family="var(--mono)">${esc(f)}</text>`; });
  if (funders.length) s += `<text x="596" y="${H - 6}" text-anchor="middle" fill="#8A8981">첫 ETH 자금원</text>`;
  return s + '</svg>';
}

// 시간대 유사도 기준값: 무작위 300개 주소 쌍 중 경계(0.98) 이상인 비율. 24시간 도는 봇끼리는 원래 높다
function opHourBase(c) {
  const g = (c.inferred || []).find(x => x.kind === 'shared_contract' && x.hour_similarity), b = c.hour_baseline;
  if (!g || !b) return '';
  const p = b.pairs || {}, sh = k => p[k] && p[k].share != null ? pct(p[k].share) : '-';
  return ` 이 지갑들의 24시간 송신 분포 유사도는 ${g.hour_similarity.min.toFixed(2)}~${g.hour_similarity.max.toFixed(2)} 입니다. 다만 무작위 300개 주소 쌍도 ${b.threshold} 이상이 전체 ${sh('all')}, 자동화 의심끼리 ${sh('automation_suspect')}, 아비트라지 단계끼리 ${sh('arbitrage')} 라서, 하루 내내 도는 봇끼리는 이 지표로 잘 구분되지 않습니다.`;
}

function opCaseHtml(c) {
  if (!c) return '<p class="note" style="margin:0">기업 제공 봇의 호출 컨트랙트를 그래프에서 찾지 못했습니다.</p>';
  const main = r => (r.share || 0) >= 0.8;  // 송신의 80% 이상 = 주로 호출 (주소 선별의 한 상대 반복과 같은 기준)
  const known = c.callers.filter(r => r.group === 'known_arb5' && main(r)), knownFew = c.callers.filter(r => r.group === 'known_arb5' && !main(r));
  const others = c.callers.filter(r => r.group !== 'known_arb5'), othersMain = others.filter(main);
  const days = c.callers.map(r => r.funded_on || '').filter(Boolean), dayTop = Object.entries(days.reduce((m, d) => (m[d] = (m[d] || 0) + 1, m), {})).sort((a, b) => b[1] - a[1])[0];
  const fundSame = new Set(c.callers.map(r => r.first_funder).filter(Boolean)), withheld = (c.inferred || []).filter(g => g.withheld);
  const ownerTxt = c.owner_status === 'ok' ? `owner() 값은 <span class="mono">${esc(c.owner)}</span> 입니다${c.owner_is_caller ? ' (호출 EOA 중 하나)' : ''}.`
    : `owner() 를 읽지 못했습니다 (<span class="mono">${esc(c.owner_status || '읽지 않음')}</span>). 소유 관계로는 묶을 수 없습니다.`;
  return `<p style="margin:0 0 8px;font-size:13.5px">기업 담당자가 준 EOA 5개 중 <b>${known.length}개</b>가 같은 컨트랙트 <span class="mono">${esc(c.contract)}</span>${c.code_bytes ? ` (코드 ${nf(c.code_bytes)}바이트)` : ''}를 각각 <b>${known.map(r => nf(r.calls)).join(' / ')}회</b> 호출했습니다 (0 주소로 보낸 송신을 뺀 비중 ${known.map(r => opPct1(r.share || 0)).join(' / ')} · 전체 송신 기준 ${known.map(r => opPct1(r.share_all)).join(' / ')}).${knownFew.length ? ` 나머지 중 ${knownFew.length}개도 이 컨트랙트를 ${knownFew.map(r => nf(r.calls)).join(' / ')}회 호출했습니다 (송신의 ${knownFew.map(r => opPct1(r.share || 0)).join(' / ')}).` : ''}
    검증기가 이 컨트랙트의 최근 호출을 모을 때 다른 송신 EOA <b>${others.length}개</b>도 보였고, 그중 ${othersMain.length}개는 송신의 80% 이상이 이 컨트랙트입니다. ${ownerTxt}</p>
    <p style="margin:0 0 8px;font-size:13.5px">${c.cluster ? `확인 간선과 규칙으로 <b>운영 주체 후보 ${esc(c.cluster)}</b>에 묶였습니다.` : '<b>확인 간선과 규칙으로는 묶이지 않았습니다.</b> 같은 컨트랙트를 주로 호출한다는 <b>추정</b> 관계로만 이어집니다.'}
    첫 ETH 를 보낸 주소는 ${nf(fundSame.size)}곳입니다${fundSame.size < c.callers.length ? ' (여러 EOA 가 같은 곳에서 처음 ETH 를 받음 = 추정 관계)' : ''}.${dayTop && dayTop[1] > 1 ? ` 처음 ETH 를 받은 날은 ${esc(dayTop[0])} 에 ${nf(dayTop[1])}개가 몰려 있습니다 (시간 패턴 = 추정).` : ''}${opHourBase(c)}${withheld.length ? ` 이 컨트랙트의 송신 EOA 가 든 추정 묶음 ${nf(withheld.length)}개는 공개 범위 때문에 화면 데이터에 싣지 않았습니다 (가린 주소와 전체 주소가 함께 들어 있어 가린 주소를 되찾을 수 있음).` : ''}</p>
    <div class="xscroll">${opCaseSvg(c)}</div>
    <div class="xscroll"><table class="tbl" style="margin-top:8px"><thead><tr><th>송신 EOA (가림)</th><th>집단</th><th style="text-align:right">이 컨트랙트 호출</th><th style="text-align:right">송신 중 비중 (0 주소 제외)</th><th style="text-align:right">전체 송신 중</th><th>첫 ETH 자금원 (이름만)</th><th>처음 받은 날 (UTC)</th><th>자금원 = owner</th><th>추정 묶음</th></tr></thead><tbody>
    ${c.callers.map(r => `<tr><td class="mono" style="font-size:12.5px">${esc(r.id)}</td><td>${esc(OP_GROUP[r.group] || r.group)}</td><td class="num" style="text-align:right">${nf(r.calls)}</td><td class="num" style="text-align:right">${opPct1(r.share)}</td><td class="num" style="text-align:right">${opPct1(r.share_all)}</td><td class="mono" style="font-size:12.5px">${esc(r.first_funder || '못 찾음')}</td><td class="tm">${esc(r.funded_on || '-')}</td><td>${r.funder_is_owner ? '예' : '아니오'}</td><td>${r.in_shared ? '듦' : '<span class="muted">밖</span>'}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="note">선 굵기 = 호출 수(로그 눈금) · 실선은 확인된 거래, 주황 점선 테두리는 같은 컨트랙트 추정 묶음에 든 지갑입니다(테두리 밖·표의 '밖'은 이 컨트랙트를 호출했지만 송신 20건 미만이거나 송신의 80% 미만이라 묶음 기준에 못 미친 지갑). 기업 제공 주소와 그 주소로만 알게 된 주소는 모두 가렸습니다. 첫 ETH 자금원은 가린 주소 대신 이름(자금원 1, 2…)만, 받은 때는 날짜까지만 싣습니다. 호출 수는 수집한 최근 이력(최대 6,000건) 기준이고, 다른 송신 EOA 는 검증기 표본(최근 200건)에서 보인 주소입니다.</p>`;
}

function opClusterHtml(c) {
  return `<details class="rules-d" style="margin-top:8px"><summary><b>${esc(c.id)}</b> · 주소 ${nf(c.members.length)}개 · 규칙 ${c.rules.map(r => esc(r.split('_')[0])).join(', ')}</summary>
    <ul style="margin:6px 0;padding-left:18px;font-size:13px;line-height:1.8">${c.members.map(n => `<li>${opNode(n)}</li>`).join('')}</ul>
    <div class="xscroll"><table class="tbl"><thead><tr><th>간선</th><th>수준</th><th>보낸 쪽 → 받는 쪽</th><th>근거</th></tr></thead><tbody>
    ${c.edges.map(e => `<tr><td>${esc(OP_EDGE[e.kind] || e.kind)}${e.count ? ` <span class="muted">${nf(e.count)}건</span>` : ''}</td><td>${opLevel(e.level)}</td><td>${opAddr(e.src)} → ${opAddr(e.dst)}</td><td style="font-size:12px">${e.tx.map(opTx).join(' ')}${e.source_sha256 ? ` <span class="muted">원문 SHA-256 <span class="mono">${esc(e.source_sha256.slice(0, 12))}…</span></span>` : ''}</td></tr>`).join('')}
    </tbody></table></div>
    <p class="note" style="margin-top:6px">${c.links.map(l => `${esc(l.rule.split('_')[0])}: ${opAddr(l.a)} ↔ ${opAddr(l.b)} (${esc(OP_RULE[l.rule] || l.rule)})`).join('<br>')}</p></details>`;
}

function opInferredRows(list) {
  return list.map(g => `<tr><td>${esc(OP_EDGE[g.kind] || g.kind)}</td><td>${opNode(g.via)}</td><td class="num" style="text-align:right">${nf(g.size)}</td>
    <td style="font-size:12px">${g.members.slice(0, 6).map(m => opAddr(m.id)).join(', ')}${g.size > 6 ? ` <span class="muted">외 ${nf(g.size - 6)}개</span>` : ''}</td>
    <td style="font-size:12px">${g.kind === 'shared_contract' ? (g.hour_similarity ? `시간대 유사도 ${g.hour_similarity.min.toFixed(2)}~${g.hour_similarity.max.toFixed(2)}` : '') : g.common_funder ? '<span class="flag o">공용 자금원일 수 있음</span>' : ''}</td></tr>`).join('');
}

function renderOperators() {
  document.title = '운영 주체 · 행동 패턴 · Intent';
  const m = OP_GRAPH.meta || {}, req = m.requests || {}, ec = OP_GRAPH.edge_counts || {};
  const sumLv = lv => Object.entries(ec).filter(([k]) => k.endsWith(':' + lv)).reduce((s, [, v]) => s + v, 0);
  const analysed = ['random300', 'known_arb5', 'other_callers'].reduce((s, k) => s + (OP_GRAPH.sets[k] || 0), 0);
  const kpi = (label, n, sub) => `<div class="kpi"><span>${label}</span><b>${nf(n)}</b>${sub ? `<span>${sub}</span>` : ''}</div>`;
  const clusters = OP_GRAPH.clusters || [], inf = OP_GRAPH.inferred || [];
  const wd = OP_GRAPH.withheld || {}, wInf = Object.values(wd.inferred || {}).reduce((s, n) => s + n, 0), wCl = wd.clusters || 0;
  const multiEoa = clusters.filter(c => c.members.filter(n => n.kind === 'eoa').length >= 2);
  const shared = inf.filter(g => g.kind === 'shared_contract'), funders = inf.filter(g => g.kind === 'same_funder');
  const P2 = OP_PAT || {}, S = P2.summary || {}, top = (P2.top || []).map(a => P2.addresses[a]).filter(Boolean);
  const others = (P2.others || []).filter(r => r.group !== 'other_callers' || r.out_tx);
  $('#main').innerHTML = `<div class="ahead"><div class="aid"><span class="dotic" style="width:48px;height:48px;border-radius:12px;font-size:20px;background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line)">${icGrid}</span><div><h1>운영 주체 · 행동 패턴</h1><div class="sub">여러 지갑을 쓰는 운영 주체 후보와 주소별 행동 지표</div></div></div><div><span class="tag pending">저장된 결과 조회 · 새 분석 아님</span></div></div>
  <p class="note"><b>읽는 법</b> · <b>운영 주체 후보</b>는 온체인에서 직접 확인한 관계(${opLevel('confirmed')})에 정해 둔 규칙 3개만 적용해 묶은 것입니다. 같은 컨트랙트를 주로 쓰거나 같은 곳에서 처음 ETH 를 받은 관계는 ${opLevel('inferred')}으로 따로 보여 주고 묶음에 쓰지 않습니다. <b>어느 쪽도 같은 운영자라고 확정하지 않습니다.</b></p>
  <div class="kpis">${kpi('분석한 지갑', analysed, `무작위 ${nf(OP_GRAPH.sets.random300)} · 기업 제공 ${nf(OP_GRAPH.sets.known_arb5)} · 다른 송신자 ${nf(OP_GRAPH.sets.other_callers)}`)}${kpi('확인 간선', sumLv('confirmed'))}${kpi('추정 간선', sumLv('inferred'))}${kpi('운영 주체 후보', clusters.length + wCl, `지갑 2개 이상 ${nf(multiEoa.length)}${wCl ? ` · 화면에서 뺀 것 ${nf(wCl)}` : ''}`)}${kpi('추정 묶음', inf.length + wInf, `컨트랙트 ${nf(shared.length + ((wd.inferred || {}).shared_contract || 0))} · 자금원 ${nf(funders.length + ((wd.inferred || {}).same_funder || 0))}${wInf ? ` · 화면에서 뺀 것 ${nf(wInf)}` : ''}`)}</div>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>기업이 준 봇: 같은 컨트랙트를 쓰는 지갑들</h3><p>중간보고서 7.4 관찰 · 주소는 모두 가림</p></div><div class="pn-b">${opCaseHtml(OP_GRAPH.case)}</div></section>
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>운영 주체 후보 ${nf(clusters.length + wCl)}개</h3><p>확인 간선 + 규칙으로만 묶음 · 같은 운영자 확정 아님${wCl ? ` · ${nf(wCl)}개는 공개 범위 때문에 목록에서 뺌` : ''}</p></div><div class="pn-b">
    ${srKv(Object.entries(OP_GRAPH.rules).map(([k, v]) => [esc(k.split('_')[0]), esc(OP_RULE[k] || v)]))}
    ${clusters.length ? clusters.map(opClusterHtml).join('') : '<p class="note">규칙에 맞는 묶음이 없습니다.</p>'}
    <p class="note">owner() 를 확인한 봇 후보 컨트랙트 ${nf(OP_GRAPH.bot_contracts)}개 · 결과 ${Object.entries(OP_GRAPH.owners || {}).map(([k, v]) => `${esc(k)} ${nf(v)}`).join(' · ')} · 첫 ETH 자금원 확인 ${nf(OP_GRAPH.funding.found)}/${nf(OP_GRAPH.funding.total)}</p></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>추정 관계 ${nf(inf.length + wInf)}개</h3><p>${opLevel('inferred')} 묶음에 쓰지 않음 · 공용 서비스·거래소일 수 있음${wInf ? ` · ${nf(wInf)}개는 공개 범위 때문에 목록에서 뺌` : ''}</p></div>
    ${[[shared, '같은 컨트랙트를 주로 호출 (송신의 80% 이상)'], [funders, '첫 ETH 를 같은 곳에서 받음']].map(([list, title]) => { const sorted = list.slice().sort((a, b) => b.size - a.size || (a.via.id < b.via.id ? -1 : 1)); return `<h4 style="margin:10px 18px 4px;font-size:13px">${title} · ${nf(list.length)}개</h4>
    <div class="xscroll"><table class="tbl"><thead><tr><th>관계</th><th>공통 상대</th><th style="text-align:right">지갑 수</th><th>지갑</th><th>참고</th></tr></thead><tbody>${opInferredRows(sorted.slice(0, 8))}</tbody></table></div>
    ${sorted.length > 8 ? `<details class="rules-d" style="margin:4px 18px 10px"><summary>나머지 ${nf(sorted.length - 8)}개 보기</summary><div class="xscroll"><table class="tbl"><tbody>${opInferredRows(sorted.slice(8))}</tbody></table></div></details>` : ''}`; }).join('')}</section>
  ${OP_PAT ? opPatternsHtml(P2, S, top, others) : ''}
  <section class="pn" style="margin-top:16px"><div class="pn-h"><h3>이 결과의 한계</h3><p>하지 않은 것 · 범위를 줄인 것</p></div><div class="pn-b"><ul style="margin:0;padding-left:18px;font-size:13px;color:var(--ink2);line-height:1.7">
    <li>내부 거래(trace)를 볼 수 없어 컨트랙트가 보낸 ETH, 컨트랙트 배포자는 보지 않았습니다. 첫 ETH 자금원도 외부 거래만 셉니다.</li>
    <li>owner() 만 읽었습니다. 권한을 저장소 값이나 다른 함수로 관리하는 컨트랙트는 소유 관계가 보이지 않습니다.</li>
    <li>owner() 는 고정 블록(${nf(m.to_block || 0)}) 시점의 값이라 호출 당시의 owner 와 다를 수 있습니다. K3 는 여러 사용자에게 ETH 를 보내는 서비스의 owner 를 따로 거르지 않습니다.</li>
    <li>코드를 확인한 상대는 지갑마다 호출 상위 ${nf((m.parameters || {}).top_peers || 3)}곳과 자금원·owner 뿐입니다. 나머지 상대는 '확인 안 한 주소'입니다.</li>
    <li>추정 관계는 공용 서비스(게임·브리지·거래소)를 함께 쓴 결과일 수 있습니다. 운영자 판단에 쓰지 않습니다.</li>
    <li>첫 ETH 는 금액이 0보다 크면 셉니다. 아주 적은 금액(먼지 송금)도 첫 자금원이 되어, 같은 자금원 묶음 일부는 먼지 송금만으로 생겼습니다.</li>
    <li>자금 흐름 '여러 곳에서 모음'은 받은 상대 수로만 정합니다. 풀·에어드롭처럼 여러 주소에 보내는 공용 상대가 섞여 있어 자금을 한곳에 모은다는 뜻이 아닐 수 있습니다.</li>
    <li>이상 점수는 무작위 300개 기준으로 드문 행동이라는 뜻이고, 위험·불법·아비트라지 판정이 아닙니다. 확정 라벨로 보정하지 않았습니다.</li>
    <li>GNN 은 이번 범위에서 하지 않았습니다. 온톨로지는 이 그래프의 스키마 정의(<span class="mono">data-pipeline/ontology.json</span>)까지입니다.</li></ul></div></section>
  <p class="note">출처: <span class="mono">mockup-data/operator_graph.json</span> (${esc(OP_GRAPH.version)} · 생성 ${esc((m.generated_at || '').slice(0, 19))} · 고정 블록 ${nf(m.to_block || 0)} · 수집 때 새 RPC 요청 ${nf(m.collection_requests || 0)}건 · 이번 실행 ${nf(req.new || 0)}건)${OP_PAT ? ` · <span class="mono">mockup-data/patterns.json</span> (${esc(OP_PAT.version)})` : ''} · 전체 결과는 레포 밖 <span class="mono">radius-data/operator/</span></p>`;
}

function opPatternsHtml(P2, S, top, others) {
  const sumRow = (k, label) => S[k] ? `<tr><td>${label}</td><td class="num" style="text-align:right">${nf(S[k].n)}</td><td class="num" style="text-align:right">${nf(S[k].flagged)}</td><td class="num" style="text-align:right">${S[k].score_median == null ? '-' : S[k].score_median.toFixed(2)}</td><td style="font-size:12px">${Object.entries(S[k].flow).sort((a, b) => b[1] - a[1]).map(([f, n]) => `${esc(OP_FLOW[f] || f)} ${nf(n)}`).join(' · ')}</td><td class="num" style="text-align:right">${S[k].path_reuse_median == null ? '-' : pct(S[k].path_reuse_median)} <span class="muted">(${nf(S[k].with_path)})</span></td></tr>` : '';
  const stage = P2.stage_vs_flag && P2.stage_vs_flag.flagged;
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>행동 패턴 지표</h3><p>반복 경로 · 자금 집중·분산 · 이상 패턴</p></div><div class="pn-b">
    <p style="margin:0 0 8px;font-size:13.5px">지표 ${nf(P2.features.length)}개를 주소마다 계산하고, 무작위 300개의 중앙값·흩어짐(MAD 기반 값과 평균 절대 편차 기반 값 중 큰 쪽)과 비교해 얼마나 드문지(z)를 셉니다. 가장 드문 지표 3개의 |z| 평균이 <b>이상 점수</b>이고, ${nf(P2.meta.parameters.flag_score)} 이상이면 '이상'으로 표시합니다. 이 기준값은 지표 하나의 수정 z 에 쓰는 관례값을 빌려 온 탐색값이고, 이 데이터나 라벨로 보정하지 않았습니다. 이상은 드문 행동이라는 뜻일 뿐입니다.</p>
    <div class="xscroll"><table class="tbl"><thead><tr><th>집단</th><th style="text-align:right">주소</th><th style="text-align:right">이상 표시</th><th style="text-align:right">점수 중앙값</th><th>자금 흐름 모양</th><th style="text-align:right">경로 재사용 중앙값 (경로 있는 주소)</th></tr></thead><tbody>
    ${sumRow('random300', '무작위 300개 (기준)')}${sumRow('known_arb5', '기업 제공 봇 5개')}${sumRow('controls_automation', '대조군 · 자동화')}${sumRow('controls_human', '대조군 · 사람')}${sumRow('other_callers', '같은 컨트랙트의 다른 송신자')}</tbody></table></div>
    ${stage ? `<p class="note">이상으로 표시된 300개 주소의 주소 검사 단계: ${Object.entries(stage).sort((a, b) => b[1] - a[1]).map(([g, n]) => `${esc((typeof SR_GROUP !== 'undefined' && SR_GROUP[g] ? SR_GROUP[g][0] : g))} ${nf(n)}`).join(' · ')}</p>` : ''}
    <details class="rules-d" style="margin-top:8px"><summary>지표 ${nf(P2.features.length)}개의 뜻</summary>${srKv(P2.features.map(f => [esc(f.ko), `${esc(f.text)}${f.transform === 'log' ? ' <span class="muted">(log 눈금으로 비교)</span>' : ''}`]))}
      ${srKv(Object.entries(OP_FLOW).map(([k, v]) => [`흐름 · ${esc(v)}`, esc(OP_FLOW_TEXT[k])]))}</details></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>이상 점수 상위 ${nf(top.length)}개 (무작위 300개)</h3><p>행을 누르면 주소 검사 결과 · 이유 = 가장 드문 지표 3개</p></div>
    <div class="xscroll"><table class="tbl"><thead><tr><th>순위</th><th>주소</th><th style="text-align:right">이상 점수</th><th>이유</th><th>흐름</th></tr></thead><tbody>
    ${top.map(r => `<tr${opMasked(r.id) ? '' : ` class="row" data-href="#/screen/${esc(r.id)}"`}><td class="num">${nf(r.rank)}</td><td>${opAddr(r.id)}</td><td class="num" style="text-align:right"><b>${r.score.toFixed(2)}</b></td><td style="font-size:12.5px">${opReasons(r)}</td><td>${esc(OP_FLOW[r.flow.shape] || r.flow.shape)}</td></tr>`).join('')}</tbody></table></div></section>
  <section class="pn" style="margin-top:16px;overflow:hidden"><div class="pn-h" style="padding-bottom:10px"><h3>기업 제공 봇 · 대조군은 어디쯤인가</h3><p>무작위 300개 점수 중 몇 %보다 높은지 · 주소는 가림</p></div>
    <div class="xscroll"><table class="tbl"><thead><tr><th>주소 (가림)</th><th>집단</th><th style="text-align:right">이상 점수</th><th style="text-align:right">300개 대비</th><th>이유</th><th style="text-align:right">경로 재사용</th></tr></thead><tbody>
    ${others.map(r => `<tr><td class="mono" style="font-size:12.5px">${esc(r.id)}</td><td>${esc(OP_GROUP[r.group] || r.group)}</td><td class="num" style="text-align:right">${r.score == null ? '-' : r.score.toFixed(2)}${r.flagged ? ' <span class="flag o">이상</span>' : ''}</td><td class="num" style="text-align:right">${r.percentile == null ? '-' : `상위 ${pct(1 - r.percentile)}`}</td><td style="font-size:12.5px">${opReasons(r)}</td><td class="num" style="text-align:right">${r.f.path_reuse == null ? '<span class="muted">경로 없음</span>' : `${pct(r.f.path_reuse)} <span class="muted">(${nf(r.path.with_path)}건)</span>`}</td></tr>`).join('')}</tbody></table></div>
    <p class="note" style="padding:0 18px 14px">대조군 8개는 무작위 300개에서 고른 주소라 기준 집단에도 들어 있습니다. 기업 제공 5개는 알려진 양성 예시이지만 표본이 5개뿐이라 이 점수로 봇을 가려낼 수 있다고 말할 수 없습니다.</p></section>`;
}

/* 주소 상세(67-screen.js renderScreenAddr)의 '행동 패턴' 구역. 대조군 8개는 가린 주소로 찾는다. */
function opPatternSection(addr) {
  if (!OP_PAT) return '';
  const a = String(addr).toLowerCase(), r = OP_PAT.addresses[a] || OP_PAT.addresses[short(a)];
  if (!r) return '';
  const inC = (OP_GRAPH && OP_GRAPH.clusters || []).filter(c => c.members.some(n => n.id === r.id));
  const inI = (OP_GRAPH && OP_GRAPH.inferred || []).filter(g => g.members.some(n => n.id === r.id));
  const f = r.f, p = r.path || {};
  return `<section class="pn" style="margin-top:16px"><div class="pn-h"><h3>행동 패턴</h3><p>무작위 300개 기준 · 이상 = 드문 행동, 위험 판정 아님</p></div><div class="pn-b">${srKv([
    ['이상 점수', `<b>${r.score == null ? '-' : r.score.toFixed(2)}</b> · 300개 중 ${nf(r.rank)}위${r.flagged ? ' <span class="flag o">이상</span>' : ''}${r.reasons.length ? `<br><span style="font-size:12.5px">${opReasons(r)}</span>` : ''}`],
    ['반복 경로', p.with_path ? `검증 거래 ${nf(p.episodes)}건 중 스왑 경로 ${nf(p.with_path)}건 · 서로 다른 경로 ${nf(p.distinct)}개 · 재사용 <b>${pct(f.path_reuse)}</b> · 가장 많이 쓴 경로 ${pct(p.top_share)}${r.path.top_path ? `<br><span class="muted" style="font-size:12px">풀 ${r.path.top_path.map(x => opAddr(x)).join(' → ')}</span>` : ''}` : `<span class="muted">스왑이 있는 검증 거래 없음 (검사 ${nf(p.episodes || 0)}건)</span>`],
    ['자금 흐름 모양', `<b>${esc(OP_FLOW[r.flow.shape] || r.flow.shape)}</b> <span class="muted">· ${esc(OP_FLOW_TEXT[r.flow.shape] || '')}</span>`],
    ['보낸 쪽', `값 있는 이동 ${nf(r.flow.out_moves)}건 · 상대 ${opVal('fan_out', f.fan_out)} · 집중도(HHI) ${opVal('out_hhi', f.out_hhi)} · 최다 상대 ${r.flow.out_top_share == null ? '-' : pct(r.flow.out_top_share)}${r.flow.out_top ? ` (${opAddr(r.flow.out_top)})` : ''}`],
    ['받은 쪽', `값 있는 이동 ${nf(r.flow.in_moves)}건 · 상대 ${opVal('fan_in', f.fan_in)} · 집중도(HHI) ${opVal('in_hhi', f.in_hhi)} · 최다 상대 ${r.flow.in_top_share == null ? '-' : pct(r.flow.in_top_share)}${r.flow.in_top ? ` (${opAddr(r.flow.in_top)})` : ''}`],
    ['활동', `하루 송신 ${opVal('out_per_day', f.out_per_day)} · 간격 중앙값 ${opVal('gap_median_s', f.gap_median_s)} · 시간대 균등도 ${opVal('hour_evenness', f.hour_evenness)} · 금액 없는 호출 ${opVal('zero_value_share', f.zero_value_share)}`],
    ['운영 주체 관계', `${inC.length ? inC.map(c => `운영 주체 후보 <b>${esc(c.id)}</b>`).join(', ') : '확인 규칙으로 묶인 후보 없음'}${inI.length ? `<br>${opLevel('inferred')} ${inI.map(g => `${esc(OP_EDGE[g.kind])} (${nf(g.size)}개)`).join(', ')}` : ''}`]])}
    <p class="note">관측 구간 ${r.window ? `${esc(r.window[0].slice(0, 10))} ~ ${esc(r.window[1].slice(0, 10))}` : '-'} (수집한 최근 이력의 공통 구간). <a href="#/operators">운영 주체 · 행동 패턴 전체 →</a></p></div></section>`;
}
