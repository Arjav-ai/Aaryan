require('./_setup');
// Swipe right to go back: real touch events (CDP) on an iPhone-sized page.
const { chromium } = require('playwright');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
(async () => {
  const b = await chromium.launch();
  try {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
  const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
  const cdp = await ctx.newCDPSession(p);
  const swipe = async (x0, y0, dx, dy = 0, steps = 10, ms = 16) => {
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: x0, y: y0 }] });
    for (let i = 1; i <= steps; i++) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: x0 + dx * i / steps, y: y0 + dy * i / steps }] }); await p.waitForTimeout(ms); }
    await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
    await p.waitForTimeout(500);
  };
  const inMatch = async () => (await p.locator('#list [data-back]').count()) > 0;
  await p.goto(URL); await p.waitForTimeout(900);
  await p.click('[data-tab=matches]'); await p.waitForTimeout(500);
  const before = await p.locator('#list').innerText();
  await swipe(60, 400, 220);
  ok('on the match list (nothing to go back to) a swipe does nothing', !(await inMatch()) && (await p.locator('.mrow').count()) > 0 && errs.length === 0);
  await p.evaluate(() => document.querySelector('.mrow').click()); await p.waitForTimeout(800);
  ok('opened a match page', await inMatch());
  await swipe(60, 420, 50, 0, 10, 40);   // short, slow
  ok('a short slow swipe does not go back', await inMatch());
  ok('the page springs back to its place', await p.evaluate(() => getComputedStyle(document.getElementById('list')).transform === 'none' || document.getElementById('list').style.transform === ''));
  await swipe(200, 420, 40, 260);         // mostly vertical
  ok('a vertical drag does not go back', await inMatch());
  // during a swipe the page follows the finger and the arrow shows
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: 60, y: 420 }] });
  for (let i = 1; i <= 8; i++) { await cdp.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: 60 + 20 * i, y: 422 }] }); await p.waitForTimeout(16); }
  const mid = await p.evaluate(() => ({ t: document.getElementById('list').style.transform, o: +document.getElementById('swipeback').style.opacity, armed: document.getElementById('swipeback').classList.contains('armed') }));
  ok('mid-swipe: page follows the finger, arrow visible and armed past the threshold', /translateX\(1[0-9]{2}/.test(mid.t) && mid.o > 0.9 && mid.armed, JSON.stringify(mid));
  await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); await p.waitForTimeout(600);
  ok('lifting past the threshold goes back to the list', !(await inMatch()) && (await p.locator('.mrow').count()) > 0);
  ok('page is back in place after going back', await p.evaluate(() => document.getElementById('list').style.transform === ''));
  // fast flick
  await p.evaluate(() => document.querySelector('.mrow').click()); await p.waitForTimeout(800);
  await swipe(60, 420, 80, 0, 3, 0);
  ok('a quick flick goes back too', !(await inMatch()));
  // inside a sideways scroller the swipe belongs to the scroller
  await p.evaluate(() => document.querySelector('.mrow').click()); await p.waitForTimeout(800);
  const sc = await p.evaluate(() => { const els = [...document.querySelectorAll('#list *')].filter(e => e.scrollWidth > e.clientWidth + 2 && /auto|scroll/.test(getComputedStyle(e).overflowX)); if (!els.length) return null; const r = els[0].getBoundingClientRect(); window.scrollTo(0, scrollY + r.top - 300); const r2 = els[0].getBoundingClientRect(); return { x: r2.left + 20, y: r2.top + r2.height / 2, cls: els[0].className }; });
  if (sc) {
    await p.evaluate(() => { const els = [...document.querySelectorAll('#list *')].filter(e => e.scrollWidth > e.clientWidth + 2 && /auto|scroll/.test(getComputedStyle(e).overflowX)); els[0].scrollLeft = 60; });
    await swipe(sc.x, sc.y, 200); ok('swiping inside a sideways strip that is scrolled along does not go back (' + sc.cls + ')', await inMatch());
    await p.evaluate(() => { const els = [...document.querySelectorAll('#list *')].filter(e => e.scrollWidth > e.clientWidth + 2 && /auto|scroll/.test(getComputedStyle(e).overflowX)); els[0].scrollLeft = 0; });
    await p.waitForTimeout(200);
    await swipe(sc.x, sc.y, 200); ok('...but at its start the swipe goes back', !(await inMatch()));
    await p.evaluate(() => document.querySelector('.mrow').click()); await p.waitForTimeout(800);
  }
  else ok('no sideways strip on this page (skipped)', true);
  // Why panel: swipe closes it, stays on the match
  const why = p.locator('[data-why]').first();
  if (await why.count()) {
    await why.evaluate(e => e.click()); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(300);
    await swipe(60, 600, 220);
    ok('with the Why panel open, a swipe closes the panel', await p.locator('#why').isHidden());
    ok('...and stays on the match page', await inMatch());
  }
  // Model screen and bet-slip-like views
  await swipe(60, 420, 220); await p.waitForTimeout(300);
  await p.evaluate(() => document.getElementById('recbtn').click()); await p.waitForTimeout(600);
  ok('Model screen open', (await p.locator('#recbtn').getAttribute('aria-pressed')) === 'true');
  await swipe(60, 420, 220);
  ok('a swipe leaves the Model screen', (await p.locator('#recbtn').getAttribute('aria-pressed')) === 'false');
  // typing in a box: swipe starting on an input is ignored
  await p.evaluate(() => document.getElementById('livebtn').click()); await p.waitForTimeout(600);
  await swipe(60, 420, 220);
  ok('a swipe leaves the Live screen', (await p.locator('#livebtn').getAttribute('aria-pressed')) === 'false');
  ok('no sideways page scroll after swiping', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  ok('no page errors', errs.length === 0, errs.join(' | '));
  } catch (e) { R.push(['FAIL', 'crashed: ' + String(e).split('\n')[0]]); }
  await b.close();
  R.forEach(r => console.log(r.join(' ')));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
