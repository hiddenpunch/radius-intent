/* ── router ── */
const st = { cyc: exCycle, txDir: 'all', txHit: false, txLimit: 100 };
function route() {
  const parts = location.hash.replace(/^#\/?/, '').split('/').filter(Boolean);
  if (route.keepScroll && parts[0] === 'live' && parts[1] && parts[1].toLowerCase() === renderLive.cur && liveTimer) { route.keepScroll = false; return; }
  if (curGraph) curGraph.destroy();
  if (parts[0] === 'a' && P[parts[1]]) { renderSide(parts[1]); renderAddr(P[parts[1]], parts[2] === 'why' ? parts[3] : null); }
  else if (parts[0] === 'tx' && parts[1]) { renderSide(parts[1]); renderTxPage(parts[1]); }
  else if (parts[0] === 'compare') { renderSide('compare'); renderCompare(); }
  else if (parts[0] === 'live' && parts[1]) { renderSide(''); renderLive(parts[1].toLowerCase()); }
  else { renderSide('home'); renderHome(); }
  $('#top-search').style.visibility = parts.length ? '' : 'hidden';
  if (!route.keepScroll) scrollTo(0, 0);
  route.keepScroll = false;
}
addEventListener('hashchange', route);
const secHead = (t, meta) => `<div class="sec-h"><h2>${t}</h2>${meta ? `<span class="meta">${meta}</span>` : ''}</div>`;

