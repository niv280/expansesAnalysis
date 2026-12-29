// Small interface behaviours that need no server round-trip:
//   * KPI figures count from their previous value to the new one,
//   * panels fade in the first time they scroll into view,
//   * the Fetch button shows that it is running and ignores a second click.
(function () {
  'use strict';
  const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // --- KPI count-up ---------------------------------------------------------
  const lastValue = new Map();            // tile label -> last number shown
  function parse(text) {
    const m = String(text).match(/^(\D*?)(-?[\d,]+(?:\.\d+)?)(.*)$/);
    if (!m) return null;
    const digits = m[2].replace(/,/g, '');
    return { prefix: m[1], value: Number(digits), suffix: m[3], decimals: (digits.split('.')[1] || '').length };
  }
  function format(p, v) {
    return p.prefix + v.toLocaleString('en-US', { minimumFractionDigits: p.decimals, maximumFractionDigits: p.decimals }) + p.suffix;
  }
  function countUp(el) {
    if (el.dataset.uiDone) return;
    el.dataset.uiDone = '1';
    const final = el.textContent, p = parse(final), key = el.dataset.kpi;
    if (!p || !Number.isFinite(p.value)) return;
    const from = lastValue.has(key) ? lastValue.get(key) : 0;
    lastValue.set(key, p.value);
    if (reduce || from === p.value) return;
    const start = performance.now(), duration = 650;
    (function frame(now) {
      const t = Math.min(1, (now - start) / duration), eased = 1 - Math.pow(1 - t, 3);
      if (!el.isConnected) return;
      el.textContent = t < 1 ? format(p, from + (p.value - from) * eased) : final;
      if (t < 1) requestAnimationFrame(frame);
    })(start);
  }

  // --- panel reveal ---------------------------------------------------------
  const io = 'IntersectionObserver' in window && !reduce
    ? new IntersectionObserver(entries => entries.forEach(e => {
        if (e.isIntersecting) {
          e.target.classList.add('is-in'); io.unobserve(e.target);
          // Once shown, drop both classes so the panel is an ordinary element again.
          setTimeout(() => e.target.classList.remove('ui-reveal', 'is-in'), 600);
        }
      }), { rootMargin: '0px 0px -6% 0px', threshold: 0.05 })
    : null;
  function reveal(panel) {
    if (!io || panel.dataset.uiSeen) return;
    panel.dataset.uiSeen = '1';
    // Only panels below the fold are hidden first; what is already on screen stays put.
    if (panel.getBoundingClientRect().top < window.innerHeight * 0.9) return;
    panel.classList.add('ui-reveal');
    io.observe(panel);
  }

  // --- Fetch button busy state ----------------------------------------------
  let busyTimer = null;
  function setBusy(on) {
    const btn = document.getElementById('fetch_data');
    if (!btn) return;
    btn.classList.toggle('is-busy', on);
    btn.setAttribute('aria-busy', on ? 'true' : 'false');
    clearTimeout(busyTimer);
    if (on) busyTimer = setTimeout(() => setBusy(false), 30 * 60 * 1000);   // never stay stuck
  }
  document.addEventListener('click', e => {
    const btn = e.target.closest && e.target.closest('#fetch_data');
    if (btn && !btn.classList.contains('is-busy')) setBusy(true);
  }, true);

  // --- wire everything to Dash's re-renders -----------------------------------
  function scan(root) {
    if (!root.querySelectorAll) return;
    root.querySelectorAll('.kpi-value').forEach(countUp);
    root.querySelectorAll('.ui-panel').forEach(reveal);
    if (root.matches && root.matches('.kpi-value')) countUp(root);
  }
  new MutationObserver(records => {
    for (const r of records) {
      r.addedNodes.forEach(n => { if (n.nodeType === 1) scan(n); });
      // The fetch is over when its summary opens or its feedback line changes.
      const t = r.target.nodeType === 1 ? r.target : r.target.parentElement;
      if (t && t.closest && (t.closest('#transfer_feedback') || t.closest('#fetch_summary_body'))) setBusy(false);
    }
  }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
  if (document.readyState !== 'loading') scan(document); else document.addEventListener('DOMContentLoaded', () => scan(document));
})();
