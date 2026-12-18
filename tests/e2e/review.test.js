require('./_setup');
// Monthly review card (scorecard.json "review") and saved line-up checks scored on the Model tab.
// The line-up check uses a fake Claude answer; the result comes from a made-up results.json entry for that match.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
(async () => {
  const b = await chromium.launch();
  const SCD = JSON.parse(fs.readFileSync('/home/user/aaryan/data/scorecard.json', 'utf8'));
  const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json', 'utf8'));
  const now = new Date().toISOString();
  const g = D.games.find(x => x.start > now && D.players.filter(p => p.game === x.id && p.stats.shots).length >= 6);
  const ps = D.players.filter(p => p.game === g.id && p.stats.shots && !p.stats.saves);
  const A = ps.find(p => /Started [5-8] of/.test(p.tag || '')) || ps[0], B = ps.find(p => p !== A), X = ps.find(p => p !== A && p !== B);
  const ans = { official: true, summary: 'XIs out.', players: { [A.name]: 'start', [B.name]: 'bench', [X.name]: 'out' }, sources: [] };
  const RES = JSON.parse(fs.readFileSync('/home/user/aaryan/data/results.json', 'utf8'));
  // the match finished: A had a big game (the line-up number, higher, is closer), B played little, X did not play
  RES.football = [{ key: String(g.id), date: g.date, home: g.home, away: g.away, home_goals: 2, away_goals: 1,
    players: { [A.name]: [5, 2, 1, 0], [B.name]: [0, 0, 0, 0] } }].concat(RES.football || []);
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
  await ctx.addInitScript(a => { window.__LUANS = a; const s = () => 0; s.limits = async () => ({ webSearch: true });
    s.json = () => new Promise(r => setTimeout(() => r(JSON.parse(JSON.stringify(window.__LUANS))), 150)); window.claude = { use: async n => n === 'sample' ? s : null }; }, ans);
  let served = false;
  await ctx.route('**/results.json*', r => served ? r.fulfill({ contentType: 'application/json', body: JSON.stringify(RES) }) : r.fulfill({ contentType: 'application/json', body: JSON.stringify({ ...RES, football: [] }) }));
  await ctx.route('**/scorecard.json*', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(SCD) }));
  const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
  await p.goto(URL); await p.waitForTimeout(800);
  // ---- review card ----
  await p.click('#recbtn'); await p.waitForTimeout(300); await p.click('[data-rtab=model]'); await p.waitForTimeout(800);
  const card = p.locator('article.card', { hasText: 'Review: where the model went wrong' });
  ok('Model tab shows the review card', (await card.count()) === 1);
  const t = (await card.innerText()).replace(/\s+/g, ' ');
  const fb = SCD.review.sports.football, nb = SCD.review.sports.nba;
  ok('review says it changes nothing', t.includes('Report only: nothing here changes the predictions yet'));
  ok('review shows how many listed players did not play', t.includes(fb.dnp.did_not_play + ' of ' + fb.dnp.listed + ' players we listed did not play') && t.includes(nb.dnp.did_not_play + ' of ' + nb.dnp.listed));
  if (fb.props.findings.length) { const f = fb.props.findings[0]; ok('review lists the strongest pattern with its numbers', t.includes(f.stat) && t.includes(f.n + ' predictions') && t.includes('We said over ' + Math.round(f.said * 100) + '%'), f.stat); }
  if (fb.subs && fb.subs.shots) ok('review reports what a substitute appearance was worth vs the 30% rule', t.includes(Math.round(fb.subs.shots.sub_worth * 100) + '%') && t.includes('assumes 30%'));
  await card.locator('summary', { hasText: 'Every situation' }).first().click(); await p.waitForTimeout(200);
  ok('"Every situation" opens the tables', (await card.locator('details[open] .ctab').count()) >= 3);
  ok('past months are listed', (await card.locator('summary', { hasText: 'Past months' }).count()) === (SCD.review_months.length ? 1 : 0));
  ok('no line-up check card before any check', (await p.locator('article.card', { hasText: 'Your line-up checks' }).count()) === 0);
  ok('review: no NaN/undefined', !/NaN|undefined/.test(t));
  // ---- run a line-up check (saved), then mark it ----
  await p.click('[data-rtab=mine]').catch(() => {}); await p.goto(URL); await p.waitForTimeout(800);
  await p.click('[data-sport=football]'); await p.waitForTimeout(800); await p.click('[data-tab=matches]'); await p.waitForTimeout(300);
  await p.locator(`.mrow[data-open="${g.id}"]`).click(); await p.waitForTimeout(500);
  await p.click('[data-lu=go]'); await p.waitForSelector('.lucard.on', { timeout: 5000 });
  const saved = await p.evaluate(() => JSON.parse(localStorage.getItem('propfinder-lineups') || '{}'));
  const sv = saved['football-' + g.id];
  ok('the check is saved with before/after numbers', sv && sv.rows.some(r => r[0] === A.name && r[1] === 'shots' && r[3] > r[2]) && sv.rows.some(r => r[0] === X.name && r[3] === null) && sv.st[A.name] === 'start', JSON.stringify(sv && sv.rows.slice(0, 3)));
  served = true;
  await p.goto(URL); await p.waitForTimeout(900);
  await p.click('#recbtn'); await p.waitForTimeout(300); await p.click('[data-rtab=model]'); await p.waitForTimeout(800);
  const lc = p.locator('article.card', { hasText: 'Your line-up checks' });
  const lt = (await lc.innerText().catch(() => '')).replace(/\s+/g, ' ');
  ok('Model tab shows the saved check, marked', lt.includes('1 check saved, 1 marked'), lt);
  ok('says the line-up number was closer for the starter', /closer for [1-9]\d* and further for \d+ of \d+ player numbers/.test(lt), lt);
  ok('counts the player called out who did not play', lt.includes('would not play: 1 did not, 0 did'), lt);
  ok('counts named players who played', /named in the line-up: 2 played, 0 did not/.test(lt), lt);
  ok('says it is too few to judge', lt.includes('too few to judge'));
  const frozen = await p.evaluate(id => JSON.parse(localStorage.getItem('propfinder-lineups'))[id].out, 'football-' + g.id);
  ok('the score is frozen in the saved check', frozen && frozen.n > 0 && frozen.outRight === 1);
  ok('no page errors', errs.length === 0, errs.join(' | '));
  await b.close();
  R.forEach(r => console.log(r[0], r[1], r[0] === 'FAIL' ? r[2] : ''));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
