require('./_setup');
// Match preview: opens from a game's page, shows the favourite, every factor from preview.py, hot players, what the model
// does not know; reads well on a phone.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const FILES = { football: 'predictions_soccer', nba: 'predictions', nfl: 'predictions_nfl', tennis: 'predictions_tennis' };
(async () => {
  const b = await chromium.launch();
  for (const [w,h] of [[390,844],[1280,860]]) {
    const p = await (await b.newContext({ viewport: { width: w, height: h } })).newPage(); const errs = [];
    p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    const W = `[${w}px] `;
    for (const [sp, f] of Object.entries(FILES)) {
      const D = JSON.parse(fs.readFileSync(`/home/user/aaryan/data/${f}.json`, 'utf8'));
      const up = x => !x.start || Date.parse(x.start) > Date.now() + 600e3;   // the page hides games that have started
      const g = D.games.find(x => x.preview && x.book && up(x)) || D.games.find(x => x.preview && up(x));
      if (!g) { ok(W+sp+': no upcoming game with a preview in this data (skipped)', true); continue; }
      ok(W+sp+': every game has a preview', D.games.filter(x => (x.grid || x.nba) && !x.preview).length === 0);
      await p.click(`[data-sport=${sp}]`); await p.waitForTimeout(700);
      await p.click('[data-tab=matches]'); await p.waitForTimeout(400);
      await p.evaluate(id => { const el = [...document.querySelectorAll('[data-game],[data-mid],[data-open]')].find(e => (e.dataset.game||e.dataset.mid||e.dataset.open) === id); if (el) el.click(); }, String(g.id));
      await p.waitForTimeout(700);
      const btn = p.locator(`[data-why="v|${g.id}"]`);
      ok(W+sp+': game page has a Match preview button', await btn.count() >= 1);
      if (!await btn.count()) continue;
      await btn.first().click(); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(300);
      const t = await p.locator('#whyb').innerText();
      const flat = s => s.replace(/\s+/g, ' ');
      ok(W+sp+': titled Match preview', t.startsWith('Match preview'));
      ok(W+sp+': every factor shown with its explanation', g.preview.factors.every(x => flat(t).includes(flat(x.k)) && flat(t).includes(flat(x.txt))), (g.preview.factors.find(x => !flat(t).includes(flat(x.txt)))||{}).txt || '');
      ok(W+sp+': one bar per factor', (await p.locator('#whyb .pvr').count()) === g.preview.factors.length);
      ok(W+sp+': names the favourite', /makes .+ favourites at \d+%/.test(flat(t)), flat(t).slice(0, 300));
      ok(W+sp+': how the model works', flat(t).includes(flat(g.preview.method)));
      ok(W+sp+': what the model does not know', g.preview.ignores.every(x => flat(t).includes(flat(x))));
      if (g.book) ok(W+sp+': value check against the bookmaker', /Best value at|No clear value/.test(t));
      if (sp !== 'tennis') ok(W+sp+': hot players section', /Hot players|Cold players/.test(t));
      // a hot player's numbers come straight from the data
      const hot = await p.locator('#whyb .pgp').first();
      if (await hot.count()) {
        const name = await hot.locator('b').first().innerText();
        const pl = D.players.find(x => String(x.game) === String(g.id) && x.name === name);
        ok(W+sp+': hot player is in this game', !!pl, name);
      }
      ok(W+sp+': no NaN/undefined', !/NaN|undefined|null/.test(t));
      const sw = await p.evaluate(() => { const s = document.querySelector('#whyb'); return [s.scrollWidth, s.clientWidth, document.documentElement.scrollWidth, innerWidth]; });
      ok(W+sp+': no sideways scroll', sw[0] <= sw[1] + 1 && sw[2] <= sw[3] + 1, JSON.stringify(sw));
      await p.keyboard.press('Escape'); await p.waitForTimeout(200);
      ok(W+sp+': closes', await p.locator('#why').isHidden());
    }
    ok(W+'no page errors', !errs.length, errs.join(' | '));
    await p.close();
  }
  await b.close();
  R.forEach(r => console.log(r[0], r[1], r[2] ? '-- ' + r[2] : ''));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
