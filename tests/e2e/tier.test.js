require('./_setup');
// Market notes on the verdict: points = heavily bet, steals = lightly bet, rebounds = no note; only shown when the verdict says value.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8')); const now = Date.now();
D.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); D.generated_at = new Date(now-60e3).toISOString();
(async () => {
  const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage(); const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.route('**/predictions.json', r => r.fulfill({ json: D })); await p.route('**/calibration.json*', r => r.fulfill({ status: 404, body: '' }));
  await p.goto(URL); await p.waitForSelector('article.card .pct');
  async function note(stat, odds) {
    await p.click(`#stat-chips [data-stat=${stat}]`); await p.waitForTimeout(200);
    const dk = await p.locator('article.card[data-key]').first().getAttribute('data-key'); const c = p.locator(`article.card[data-key="${dk}"]`);
    await c.locator('[data-field=odds]').fill(String(odds)); await p.waitForTimeout(300);
    return c.locator('.vbox').innerText();
  }
  const a = await note('pts', 5); ok('points + big edge: heavily bet note', /Heavily bet market/.test(a), a);
  const b2 = await note('stl', 5); ok('steals + big edge: lightly bet note', /Lightly bet market/.test(b2), b2);
  const c = await note('reb', 5); ok('rebounds: no market note', c.length > 0 && !/bet market/.test(c), c);
  const d = await note('pts', 1.01); ok('no note when the verdict is not value', !/bet market/.test(d), d);
  ok('no page errors', errs.length === 0, errs.join('|'));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
