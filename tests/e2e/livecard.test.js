require('./_setup');
// Live scores switch inside a match: off by default; switching on morphs into a progress bar while the tracker
// starts, then shows the score; switching off leaves a stop note for the tracker. Fake connector + fake database.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const fake = () => {
  window.__calls = []; window.__sets = [];
  const docObj = p => ({ path: p, onSnapshot: (cb) => { if (p === 'live/current') window.__snap = cb; return () => {}; },
    get: async () => ({ exists: false, data: () => null }), set: async v => { window.__sets.push([p, v]); },
    collection: (c) => ({ get: async () => ({ docs: [] }), doc: id => docObj(p + '/' + c + '/' + id) }) });
  const db = { doc: docObj, collection: c => ({ get: async () => ({ docs: [] }), doc: id => docObj(c + '/' + id) }) };
  window.claude = { use: async n => n === 'mcp' ? { callTool: async (srv, tool, args) => { window.__calls.push([srv, tool, args]); return {}; } } : n === 'db' ? db : null };
};
(async () => {
  const b = await chromium.launch();
  const LV = JSON.parse(fs.readFileSync('/home/user/aaryan/data/live.json', 'utf8'));
  const P = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json', 'utf8'));
  const now = Date.now();
  const g = P.games.find(x => Date.parse(x.start) <= now && now - Date.parse(x.start) < 6 * 36e5 && LV.games.some(l => l.id === String(x.id)));
  const later = P.games.find(x => Date.parse(x.start) - now > 60 * 60000);
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: 'no-preference' });
  await ctx.addInitScript(fake);
  const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
  await p.goto(URL); await p.waitForTimeout(1200);
  await p.click('[data-tab=matches]'); await p.waitForTimeout(500);
  // pre-game match: switch shown but not yet available
  if (later) {
    await p.evaluate(id => document.querySelector(`.mrow[data-open="${id}"]`).click(), String(later.id)); await p.waitForTimeout(800);
    const sw = p.locator('#list .ltsw');
    ok('pre-game match page has the Live scores switch, off', (await sw.count()) === 1 && (await sw.getAttribute('aria-checked')) === 'false');
    ok('more than 20 min before the start it is not available yet, and says when', (await sw.isDisabled()) && /from 20 minutes before the start/.test(await p.locator('#list').innerText()));
    await p.evaluate(() => document.querySelector('[data-back]').click()); await p.waitForTimeout(600);
  }
  if (!g) { ok('no game in progress right now (live part skipped)', true); }
  else {
    await p.evaluate(id => document.querySelector(`.mrow[data-live="${id}"]`).click(), String(g.id)); await p.waitForTimeout(800);
    const sw = p.locator('#list .ltsw');
    ok('live game page: switch is off by default and can be switched on', (await sw.getAttribute('aria-checked')) === 'false' && !(await sw.isDisabled()));
    ok('says it only uses the allowance when switched on', /only uses your Claude allowance when you want it/.test(await p.locator('#list').innerText()));
    await p.evaluate(() => document.querySelector('#list .ltsw').click()); await p.waitForTimeout(300);
    const calls = await p.evaluate(() => window.__calls);
    ok('switching on starts live tracking (once)', calls.length === 1 && calls[0][2].trigger_id === 'trig_0158WZiXw3yghvKLSPm1eBCA', JSON.stringify(calls));
    ok('the switch turns into a progress bar', (await p.locator('#list .luprog[data-kind=lt]').count()) === 1 && (await sw.count()) === 0);
    await p.waitForTimeout(2200);
    ok('bar says what is happening', /Asking Claude|Starting the score tracker/.test(await p.locator('#list .luprog[data-kind=lt] > .lulab').innerText()));
    // the tracker's first update arrives
    const upd = JSON.parse(JSON.stringify(LV)); const t0 = Date.now();
    upd.generated_at = new Date(t0).toISOString(); upd.tracking_until = new Date(t0 + 90 * 60000).toISOString();
    const lg = upd.games.find(x => x.id === String(g.id)); lg.state = 'in'; lg.away_score = 12; lg.home_score = 10; lg.detail = '1st 4:12';
    await p.evaluate(d => window.__snap({ exists: true, data: () => d }), upd); await p.waitForTimeout(200);
    ok('first scores arrive: bar completes with "Live scores on"', (await p.locator('#list .luprog.fin[data-kind=lt]').count()) === 1);
    await p.waitForTimeout(1300);
    const txt = (await p.locator('#list').innerText()).replace(/\s+/g, ' ');
    ok('then the card shows the live score and the switch is on', txt.includes('12 \u2013 10') && (await p.locator('#list .ltsw').getAttribute('aria-checked')) === 'true', txt.slice(0, 300));
    ok('the big score at the top shows it too', (await p.locator('#list .bigscore').innerText()).includes('12'));
    // switch off
    await p.evaluate(() => document.querySelector('#list .ltsw').click()); await p.waitForTimeout(300);
    const sets = await p.evaluate(() => window.__sets.filter(s => s[0] === 'live/stop'));
    ok('switching off leaves a stop note for the tracker', sets.length === 1 && sets[0][1].at > t0 - 1000);
    ok('card says it is switching off', /switching off/.test(await p.locator('#list').innerText()));
    // tracker stops: tracking_until = now
    const fin = JSON.parse(JSON.stringify(upd)); fin.generated_at = new Date().toISOString(); fin.tracking_until = new Date().toISOString();
    await p.evaluate(d => window.__snap({ exists: true, data: () => d }), fin); await p.waitForTimeout(400);
    ok('after the tracker stops the switch is off again', (await p.locator('#list .ltsw').getAttribute('aria-checked')) === 'false');
    ok('no extra tracker starts happened', (await p.evaluate(() => window.__calls.length)) === 1);
  }
  ok('no sideways scroll', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
  ok('no page errors', errs.length === 0, errs.join(' | '));
  await b.close();
  R.forEach(r => console.log(r.join(' ')));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
