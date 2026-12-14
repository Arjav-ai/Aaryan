require('./_setup');
// Self-correction on the page: a "Form" badge and a plain reason on adjusted players, and a Model record table of what was learned.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8')); const now = Date.now();
D.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); D.generated_at = new Date(now-60e3).toISOString();
D.players.forEach(p => Object.values(p.stats).forEach(s => delete s.form));
const P0 = D.players.find(p => p.stats.pts); const P0_NAME = P0.name; D.players.filter(p => p.name === P0_NAME && p.stats.pts).forEach(p => { p.stats.pts.form = [8, 'played more minutes than usual last game']; });
D.selfcorrect = { pts: { w_min: 0.15, w_rate: 0.025, gain: 0.008, n: 8000, on: true }, blk: { w_min: 0, w_rate: 0, gain: -0.001, n: 8000, on: false } };
(async () => {
  const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage(); const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.route('**/predictions.json', r => r.fulfill({ json: D })); await p.route('**/calibration.json*', r => r.fulfill({ status: 404, body: '' }));
  await p.goto(URL); await p.waitForSelector('article.card .pct');
  await p.click('#stat-chips [data-stat=pts]'); await p.fill('#q', P0.name); await p.waitForTimeout(900);
  const card = p.locator('article.card[data-key]').filter({ hasText: 'Points' }).first();
  const t = await card.innerText();
  ok('adjusted player shows a Form +8% badge', /Form \+8%/.test(t), t.slice(0, 200).replace(/\n/g, ' | '));
  // the reason sits in the "Why this pick?" panel (it replaced the old Details fold)
  await card.locator('.whybtn').click(); await p.waitForSelector('#why:not([hidden])');
  const t2 = await p.locator('#whyb').innerText();
  ok('the reason is spelled out in the Why panel', /Form \+8%:.*played more minutes than usual last game/.test(t2), t2.slice(0, 400).replace(/\n/g, ' | '));
  await p.keyboard.press('Escape');
  const others = await p.evaluate(() => [...document.querySelectorAll('article.card[data-key]')].length);
  await p.fill('#q', ''); await p.waitForTimeout(900);
  const withBadge = await p.evaluate(() => [...document.querySelectorAll('article.card[data-key]')].filter(c => [...c.querySelectorAll('.badge')].some(b => /^Form /.test(b.textContent))).map(c => c.querySelector('.name').textContent));
  ok('no other player has the badge', withBadge.every(n => n === P0_NAME), withBadge.join(','));
  await p.click('#recbtn'); await p.click('[data-rtab=model]'); await p.waitForTimeout(600);
  const m = await p.locator('#list').innerText();
  ok('Model record explains the learning and lists stats on/off', /Learning from its misses/.test(m) && /Points\s+0\.15\s+0\.03\s+On/.test(m) && /Blocks\s+–\s+–\s+Off/.test(m), m.slice(m.indexOf('Learning'), m.indexOf('Learning') + 700).replace(/\n/g, ' | '));
  ok('no page errors', errs.length === 0, errs.join('|'));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
