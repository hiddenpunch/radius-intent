/* ── boot ── */
let lastW = innerWidth;
addEventListener('resize', () => { clearTimeout(route.rz); route.rz = setTimeout(() => { if (Math.abs(innerWidth - lastW) < 8) return; lastW = innerWidth; route.keepScroll = true; route(); }, 150); });
route();
if (document.fonts) document.fonts.ready.then(() => { route.keepScroll = true; route(); });
