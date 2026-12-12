require('./_setup');
// Page transitions with motion on: opening a match morphs the tile into the header (shared name "mhero"), Back reverses it,
// no duplicate-name errors, and the page ends in the right state. With reduced motion the page switches instantly.
const { chromium } = require('playwright');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, motion: true }); const p = await ctx.newPage(); const errs = [];
  p.on('pageerror', e => errs.push(String(e))); p.on('console', m => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) errs.push(m.text()); });
  await p.goto(URL); await p.waitForSelector('.card'); await p.click('[data-tab=matches]'); await p.waitForTimeout(700);
  ok('the browser supports page transitions', await p.evaluate(() => typeof document.startViewTransition === 'function'));
  const tiles = p.locator('.mrow[data-open]'); const id1 = await tiles.nth(0).getAttribute('data-open');
  const during = p.evaluate(() => new Promise(res => { const seen = new Set(); const t0 = performance.now(); (function tick() { document.getAnimations().forEach(a => { const s = a.effect && a.effect.pseudoElement; if (s) seen.add(s.replace(/\(.*\)/, '')); }); if (performance.now() - t0 < 500) requestAnimationFrame(tick); else res([...seen]); })(); }));
  await tiles.nth(0).click();
  const seen = await during;
  ok('opening a match runs a page transition', seen.some(s => /view-transition/.test(s)), seen.join(','));
  await p.waitForTimeout(700);
  ok('the match page is shown and its header carries the shared name', (await p.locator('.dcard').count()) === 1 && (await p.locator('.dcard').evaluate(e => getComputedStyle(e).viewTransitionName)) === 'mhero');
  await p.click('[data-back]'); await p.waitForTimeout(800);
  ok('Back returns to the list and the opened tile carries the shared name', (await tiles.count()) > 1 && (await p.locator(`.mrow[data-open="${id1}"]`).evaluate(e => getComputedStyle(e).viewTransitionName)) === 'mhero');
  await tiles.nth(1).click(); await p.waitForTimeout(800);
  ok('opening a second match works (no duplicate names)', (await p.locator('.dcard').count()) === 1);
  await p.click('[data-back]'); await p.waitForTimeout(800);
  await p.click('[data-tab=best]'); await p.waitForTimeout(800);
  ok('switching tab with a transition lands on the tab', (await p.locator('[data-tab=best]').getAttribute('aria-selected')) === 'true');
  ok('no errors (no aborted transitions)', errs.length === 0, errs.join(' | '));
  await ctx.close();
  const rm = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage();   // reduced motion (setup default)
  await rm.goto(URL); await rm.waitForSelector('.card'); await rm.click('[data-tab=matches]'); await rm.waitForTimeout(400);
  await rm.locator('.mrow[data-open]').first().click();
  ok('with reduced motion the match page is there at once', (await rm.locator('.dcard').count()) === 1);
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
