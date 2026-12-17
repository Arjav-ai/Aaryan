require('./_setup');
// "Bet early" label (NBA): chip on the game row, explanation box on the game page and in the match preview, and the
// trial's record on the Model tab. Uses one real game, labelled through an intercepted predictions.json, and a
// made-up settled trial in scorecard.json, so the test does not depend on tonight's slate.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
(async () => {
  const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json', 'utf8'));
  const now = Date.now();
  const g = D.games.find(x => x.nba && new Date(x.start).getTime() > now + 3600e3) || D.games[0];
  D.games.forEach(x => { delete x.early; });
  g.start = new Date(now + 6 * 3600e3).toISOString();
  g.early = { side: 'away', line: -7.5, model: -1.0, gap: 8.5, provider: 'DraftKings' };
  const other = D.games.find(x => x !== g && x.nba);
  const SCD = JSON.parse(fs.readFileSync('/home/user/aaryan/data/scorecard.json', 'utf8'));
  SCD.sports.nba.early = { n: 3, pending: 1, gap: 4, toward: 2, against: 1, same: 0, avg_moved: 0.7, won: 2, lost: 1, push: 0,
    recent: [{ date: '2026-12-15', home: 'PHI', away: 'DAL', side: 'away', line: -7.5, close: -5.5, gap: 8.5, moved: 2, result: 'won', score: [105, 110] },
             { date: '2026-12-14', home: 'BOS', away: 'WAS', side: 'home', line: -10, close: -12, gap: 5, moved: 2, result: 'won', score: [90, 115] },
             { date: '2026-12-13', home: 'MIA', away: 'NYK', side: 'home', line: 2.5, close: 3.5, gap: 4.4, moved: -1, result: 'lost', score: [110, 101] }] };
  const b = await chromium.launch();
  for (const [w, h] of [[390, 844], [1280, 860]]) {
    const ctx = await b.newContext({ viewport: { width: w, height: h } });
    await ctx.route('**/predictions.json*', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(D) }));
    await ctx.route('**/scorecard.json*', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(SCD) }));
    const p = await ctx.newPage(); const errs = [];
    p.on('pageerror', e => errs.push(String(e)));
    const W = `[${w}px] `;
    await p.goto(URL); await p.waitForTimeout(800);
    await p.click('[data-sport=nba]'); await p.waitForTimeout(700);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(500);
    const row = p.locator(`.mrow[data-open="${g.id}"]`);
    ok(W + 'labelled game row shows the Bet early chip', (await row.locator('.echip').count()) === 1, await row.innerText().catch(() => ''));
    ok(W + 'only labelled games get the chip', (await p.locator(`.mrow[data-open="${other.id}"] .echip`).count()) === 0);
    await row.click(); await p.waitForTimeout(700);
    const box = p.locator('.dcard .verdict.early');
    ok(W + 'game page shows the Bet early box', (await box.count()) === 1);
    const t = (await box.innerText()).replace(/\s+/g, ' ');
    const away = g.away_name || g.away, home = g.home_name || g.home;
    ok(W + 'box names the pick and the number', t.includes('Bet early: ' + away + ' +7.5'), t.slice(0, 80));
    ok(W + 'box gives our number and the bookmaker\'s', t.includes('Our model has ' + away + ' by 1') && t.includes('DraftKings has ' + home + ' by 7.5') && t.includes('8.5 points apart'), t);
    ok(W + 'box says to bet only at that number or better', t.includes('Only bet it at ' + away + ' +7.5 or better'));
    ok(W + 'box shows the trial so far', /moved our way in 2 of 3 labelled games/.test(t) && t.includes('won 2, lost 1'), t.slice(-160));
    ok(W + 'box: no NaN/undefined', !/NaN|undefined|null/.test(t));
    const sw = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    ok(W + 'no sideways scroll on the game page', sw[0] <= sw[1] + 1, JSON.stringify(sw));
    // match preview
    await p.locator(`[data-why="v|${g.id}"]`).first().click(); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(300);
    const pv = (await p.locator('#whyb').innerText()).replace(/\s+/g, ' ');
    const iPick = pv.indexOf("The model's pick"), iEarly = pv.indexOf('Bet early: ' + away + ' +7.5');
    ok(W + 'match preview opens the pick section with the Bet early box', iPick >= 0 && iEarly > iPick && iEarly - iPick < 40, `${iPick} ${iEarly}`);
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);
    // model record
    await p.click('#recbtn'); await p.waitForTimeout(400);
    await p.click('[data-rtab=model]'); await p.waitForTimeout(800);
    const rec = (await p.locator('main, body').first().innerText()).replace(/\s+/g, ' ');
    const ri = rec.toLowerCase().indexOf('bet early trial');
    ok(W + 'Model tab has the Bet early trial', ri >= 0 && rec.includes('3 finished.') && rec.includes('Line moved our way 2, against us 1'), rec.slice(Math.max(ri, 0), ri + 300));
    ok(W + 'trial table lists the picks with the labelled and final numbers', rec.includes('DAL +7.5') && rec.includes('+5.5') && rec.includes('BOS -10') && rec.includes('-12') && rec.includes('MIA +2.5'));
    const sw2 = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    ok(W + 'no sideways scroll on the Model tab', sw2[0] <= sw2[1] + 1, JSON.stringify(sw2));
    ok(W + 'no page errors', !errs.length, errs.join(' | '));
    await ctx.close();
  }
  await b.close();
  R.forEach(r => console.log(r[0], r[1], r[2] ? '-- ' + r[2] : ''));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
