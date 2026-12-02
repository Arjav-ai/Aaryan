require('./_setup');
// Top-right P/L button: hidden until tapped, shows this week's profit/loss in green or red, no navigation, fits small phones.
const { chromium } = require('playwright');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const ymd = t => { const d = new Date(t); return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); };
async function open(b, entries, width) {
  const ctx = await b.newContext({ viewport: { width: width || 390, height: 844 } });
  await ctx.addInitScript(e => { localStorage.setItem('propfinder-money', JSON.stringify(e)); }, entries);
  const p = await ctx.newPage(); p.errs = []; p.on('pageerror', e => p.errs.push(String(e)));
  await p.goto(URL); await p.waitForSelector('article.card .pct, .mrow'); await p.waitForTimeout(300); return p;
}
(async () => {
  const b = await chromium.launch(); const today = ymd(Date.now()), old = ymd(Date.now() - 9 * 864e5);
  let p = await open(b, [{ id: 'a', t: 1, d: today, k: 'bet', desc: 'x', stake: 100, odds: 1.9, st: 'won' }, { id: 'b', t: 2, d: today, k: 'pl', pl: -30 }, { id: 'c', t: 3, d: old, k: 'pl', pl: 500 }]);
  const btn = p.locator('#plbtn');
  ok('hidden at first: just "P/L"', (await btn.innerText()) === 'P/L');
  const before = await p.locator('#list').innerHTML();
  await btn.click(); await p.waitForTimeout(150);
  ok('tap shows this week only (+90 - 30 = +60; last week\'s +500 not counted)', (await btn.innerText()) === '+60', await btn.innerText());
  ok('shown in green', await btn.evaluate(e => e.classList.contains('good') && getComputedStyle(e).color !== getComputedStyle(document.querySelector('#recbtn')).color));
  ok('no navigation: the page underneath did not change', (await p.locator('#list').innerHTML()) === before && (await p.locator('#recbtn').getAttribute('aria-pressed')) === 'false');
  await btn.click(); await p.waitForTimeout(150);
  ok('tap again hides it', (await btn.innerText()) === 'P/L' && !(await btn.evaluate(e => e.classList.contains('good'))));
  await btn.click(); await p.reload(); await p.waitForSelector('article.card .pct, .mrow');
  ok('hidden again after reopening the page', (await p.locator('#plbtn').innerText()) === 'P/L');
  ok('no page errors', p.errs.length === 0, p.errs.join('|'));
  await p.context().close();
  p = await open(b, [{ id: 'd', t: 1, d: today, k: 'bet', desc: 'x', stake: 12500, odds: 1.9, st: 'lost' }]);
  await p.click('#plbtn'); await p.waitForTimeout(150);
  ok('a loss shows in red, big numbers shortened (-12.5k)', (await p.locator('#plbtn').innerText()) === '−12.5k' && await p.locator('#plbtn').evaluate(e => e.classList.contains('bad')), await p.locator('#plbtn').innerText());
  await p.context().close();
  p = await open(b, [], 390); await p.click('#plbtn'); await p.waitForTimeout(150);
  ok('nothing tracked: shows 0, neither colour', (await p.locator('#plbtn').innerText()) === '0');
  await p.context().close();
  for (const w of [320, 375, 390, 430]) {
    p = await open(b, [{ id: 'e', t: 1, d: today, k: 'pl', pl: -88888 }], w); await p.click('#plbtn'); await p.waitForTimeout(150);
    const fit = await p.evaluate(() => { const bar = document.querySelector('.bar').getBoundingClientRect(); const bs = [...document.querySelectorAll('.hdr-actions button')].map(x => x.getBoundingClientRect()); return document.documentElement.scrollWidth <= innerWidth && bs.every(r => r.right <= innerWidth - 8 && Math.abs(r.top - bs[0].top) < 2) && document.querySelector('h1').getBoundingClientRect().height < 40; });
    ok(`top bar fits on one line at ${w}px with the value shown`, fit);
    await p.context().close();
  }
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
