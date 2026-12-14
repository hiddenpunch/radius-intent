/* ── router ── */
const st = { cyc: exCycle, txDir: 'all', txHit: false, txLimit: 100 };
function route() {
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  if (route.keepScroll && parts[0] === 'live' && parts[1] && parts[1].toLowerCase() === renderLive.cur && liveTimer) { route.keepScroll = false; return; }
  if (curGraph) curGraph.destroy();
  if (parts[0] === 'a' && P[parts[1]]) { renderSide(parts[1]); renderAddr(P[parts[1]], parts[2] === 'why' ? parts[3] : null); }
  else if (parts[0] === 'tx' && parts[1] && !txLookup(parts[1]).p && parts[1] !== T.hash && criteriaByHash(parts[1])) { renderSide('criteria'); renderCriteriaCase(criteriaByHash(parts[1])); }
  else if (parts[0] === 'tx' && /^0x[0-9a-f]{64}$/i.test(parts[1] || '') && (parts[2] === 'live' || (!txLookup(parts[1]).p && parts[1] !== T.hash))) { renderSide(''); renderTxLive(parts[1].toLowerCase()); }   // 저장된 자료에 없는 거래(또는 /live): 실시간 분석
  else if (parts[0] === 'tx' && parts[1]) { renderSide(parts[1]); renderTxPage(parts[1]); }
  else if (parts[0] === 'criteria' && CASES.length) { renderSide('criteria'); if (parts[1] === 'vs') renderCriteriaList(+parts[2], +parts[3]); else if (CASES[parts[1]]) renderCriteriaCase(CASES[parts[1]]); else renderCriteriaList(); }
  else if (parts[0] === 'screen' && SR) { renderSide('screen'); clearInterval(srLiveTimer); if (srByAddr(parts[1])) renderScreenAddr(srByAddr(parts[1])); else if (/^0x[0-9a-f]{40}$/i.test(parts[1] || '')) renderScreenLive(parts[1].toLowerCase()); else renderScreenList(parts[1] === 'f' && (SR_GROUP[parts[2]] || parts[2] === 'rep') ? parts[2] : null); }
  else if (parts[0] === 'evidence' && DE) { renderSide('evidence'); renderEvidence(); }
  else if (parts[0] === 'liquidation' && typeof LQ !== 'undefined' && LQ) { renderSide('liquidation'); renderLiquidation(); }
  else if (parts[0] === 'sandwich' && SW) { renderSide('sandwich'); renderSandwich(); }
  else if (parts[0] === 'model' && MC) { renderSide('model'); renderModel(); }
  else if (parts[0] === 'operators' && OP_GRAPH) { renderSide('operators'); renderOperators(); }
  else if (parts[0] === 'verify' && VF) { renderSide('verify'); renderVerify(parts[1] || null); }
  else if (parts[0] === 'calibration' && typeof CB !== 'undefined' && CB) { renderSide('calibration'); renderCalibration(); }
  else if (parts[0] === 'review' && parts[1] === 'sandwich' && typeof RS !== 'undefined' && RS) { renderSide('review'); renderReviewSandwich(parts[2] || null); }
  else if (parts[0] === 'review' && typeof RV !== 'undefined' && RV) { renderSide('review'); renderReview(parts[1] || null); }
  else if (parts[0] === 'compare') { renderSide('compare'); renderCompare(); }
  else if (parts[0] === 'live' && parts[1]) { renderSide(''); renderLive(parts[1].toLowerCase()); }
  else { renderSide('home'); renderHome(); }
  document.body.classList.toggle('rv-page', parts[0] === 'review');   // 검토 화면은 좁은 폭에서 위쪽 메뉴 띠를 숨긴다 (styles.css)
  $('#top-search').style.visibility = parts.length ? '' : 'hidden';
  if (!route.keepScroll) scrollTo(0, 0);
  route.keepScroll = false;
}
addEventListener('hashchange', route);
const secHead = (t, meta) => `<div class="sec-h"><h2>${t}</h2>${meta ? `<span class="meta">${meta}</span>` : ''}</div>`;

