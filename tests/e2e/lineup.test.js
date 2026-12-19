require('./_setup');
// Line-up check (football + NBA): a fake Claude "sample" answers with made-up line-ups for one real match. Checks that only
// that match page's prop chances change (starter up, substitute down, missing player removed, NBA minutes shared out),
// that "Show original numbers" restores them, that the rest of the page is untouched, and the not-available path.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const fake = (noWeb) => {
  const s = function () { return Promise.reject({ code: 'invalid_request' }); };
  s.limits = async () => noWeb ? { maxPromptBytes: 262144 } : { maxPromptBytes: 262144, webSearch: true };
  s.json = (prompt, opts) => { window.__lu = { prompt, opts, n: (window.__lu ? window.__lu.n : 0) + 1 };
    return new Promise(res => setTimeout(() => res(JSON.parse(JSON.stringify(window.__LUANS))), 300)); };
  window.claude = { use: async n => n === 'sample' ? s : null };
};
async function muOf(p, name) {
  const r = p.locator(`.mkts .prow[data-player="${name.toLowerCase()}"] .spred b`).first();
  return (await r.count()) ? parseFloat(await r.innerText()) : null;
}
(async () => {
  const b = await chromium.launch();
  const now = new Date().toISOString();
  // ---------- football ----------
  {
    const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json', 'utf8'));
    const g = D.games.find(x => x.start > now && D.players.filter(p => p.game === x.id && p.stats.shots).length >= 6);
    const ps = D.players.filter(p => p.game === g.id && p.stats.shots && !p.stats.saves);
    const part = ps.filter(p => /Started [5-8] of/.test(p.tag || ''));
    const A = part[0] || ps[0], B = ps.find(p => p !== A), X = ps.find(p => p !== A && p !== B), U = ps.find(p => ![A, B, X].includes(p));
    const ans = { official: true, summary: 'Both teams named their XIs an hour before kick-off.', players: { [A.name]: 'start', [B.name]: 'bench', [X.name]: 'out' },
      sources: [{ title: 'Team news', url: 'https://example.com/news' }, { title: 'Bad link', url: 'javascript:alert(1)' }] };
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
    await ctx.addInitScript(fake, false);
    await ctx.addInitScript(a => { window.__LUANS = a; }, ans);
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    await p.click('[data-sport=football]'); await p.waitForTimeout(800);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(400);
    await p.locator(`.mrow[data-open="${g.id}"]`).click(); await p.waitForTimeout(600);
    await p.click('[data-pmk=shots]'); await p.waitForTimeout(300);
    const card = p.locator('.lucard:not(.ltcard)');
    ok('football: match page shows the line-up card with the button', (await card.count()) === 1 && (await card.locator('[data-lu=go]').count()) === 1);
    const before = { A: await muOf(p, A.name), B: await muOf(p, B.name), X: await muOf(p, X.name), U: await muOf(p, U.name) };
    await card.locator('[data-lu=go]').click(); await p.waitForTimeout(80);
    ok('football: shows "Checking line-ups" while Claude searches', (await p.locator('.lucard:not(.ltcard)').innerText()).includes('Checking line-ups'));
    await p.waitForSelector('.lucard.on:not(.ltcard)', { timeout: 5000 });
    const lu = await p.evaluate(() => window.__lu);
    ok('football: asks Claude with web search on', lu && lu.opts && lu.opts.webSearch === true);
    ok('football: prompt lists both teams and the players', lu.prompt.includes(A.name) && lu.prompt.includes(U.name) && lu.prompt.includes('"start"') && lu.prompt.includes('"bench"'));
    const after = { A: await muOf(p, A.name), B: await muOf(p, B.name), X: await muOf(p, X.name), U: await muOf(p, U.name) };
    const f = Math.min(Math.max((+(/(\d+) of last/.exec(A.tag) || [0, 7])[1]) / 10, 0.3), 1);
    const expA = A.stats.shots.mu * Math.min(1 / (f + (1 - f) * 0.3), 2.5);
    ok('football: starter expected shots go up by the start-rate rule', after.A > before.A - 0.001 && Math.abs(after.A - expA) < 0.06, `${before.A} -> ${after.A} (exp ${expA.toFixed(2)}, ${A.tag})`);
    ok('football: substitute expected shots go down', after.B < before.B, `${before.B} -> ${after.B}`);
    ok('football: player not in the squad is removed', before.X != null && after.X == null);
    ok('football: player not found keeps his number', after.U === before.U, `${before.U} -> ${after.U}`);
    ok('football: badges say Starting / On the bench', (await p.locator(`.prow[data-player="${A.name.toLowerCase()}"] .badge.good`).first().innerText()) === 'Starting' &&
      (await p.locator(`.prow[data-player="${B.name.toLowerCase()}"] .badge.warn`).first().innerText()) === 'On the bench');
    const ct = (await p.locator('.lucard:not(.ltcard)').innerText()).replace(/\s+/g, ' ');
    ok('football: card says official, counts, summary and caveat', ct.includes('Official line-ups') && ct.includes('1 starting') && ct.includes('1 on the bench') && ct.includes('1 not playing') && ct.includes('named their XIs') && ct.includes('not tested'), ct);
    ok('football: only https sources are linked', (await p.locator('.lusrc a').count()) === 1 && (await p.locator('.lusrc a').getAttribute('href')) === 'https://example.com/news');
    // the chance shown on a row matches the adjusted number (type a line, read the chance)
    const row = p.locator(`.mkts .prow[data-player="${A.name.toLowerCase()}"]`).first();
    await row.locator('input[data-field=line]').fill('0.5'); await p.waitForTimeout(200);
    const shown = await row.locator('.sres').innerText();
    ok('football: typing a line still works on an adjusted row', /\d+%/.test(shown), shown.slice(0, 60));
    // why panel uses the adjusted row
    await row.locator('[data-why^="p|"]').first().click(); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(200);
    const why = await p.locator('#whyb').innerText();
    ok('football: Why panel opens for an adjusted row', why.length > 50);
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);
    // other views keep the original number
    await p.click('[data-back]'); await p.waitForTimeout(300);
    await p.click('[data-tab=best]'); await p.waitForTimeout(500);
    await p.fill('#q', A.name); await p.waitForTimeout(500);
    const ob = p.locator(`.srow[data-base="${g.id}|${A.name}|shots"] .spred b`).first();
    const other = (await ob.count()) ? parseFloat(await ob.innerText()) : null;
    ok('football: outside the match page the original number is used', other != null && other === before.A, `${other} vs ${before.A}`);
    await p.fill('#q', ''); await p.waitForTimeout(300);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(300);
    await p.locator(`.mrow[data-open="${g.id}"]`).click(); await p.waitForTimeout(500);
    await p.click('[data-pmk=shots]'); await p.waitForTimeout(300);
    ok('football: going back to the match keeps the line-ups on', (await p.locator('.lucard.on:not(.ltcard)').count()) === 1 && (await muOf(p, B.name)) === after.B);
    await p.click('[data-lu=off]'); await p.waitForTimeout(300);
    ok('football: "Show original numbers" restores them', (await muOf(p, A.name)) === before.A && (await muOf(p, X.name)) === before.X && (await p.locator('[data-lu=on]').count()) === 1);
    await p.click('[data-lu=on]'); await p.waitForTimeout(300);
    ok('football: "Use line-ups" applies them again without a new search', (await muOf(p, A.name)) === after.A && (await p.evaluate(() => window.__lu.n)) === 1);
    const sw = await p.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
    ok('football: no sideways scroll at 390px', sw[0] <= sw[1] + 1, JSON.stringify(sw));
    ok('football: no page errors', errs.length === 0, errs.join(' | '));
    await ctx.close();
  }
  // ---------- NBA ----------
  {
    const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json', 'utf8'));
    const g = D.games.find(x => x.start > now && D.players.filter(p => p.game === x.id && p.home).length >= 5);
    const home = D.players.filter(p => p.game === g.id && p.home && p.stats.pts).sort((a, b) => b.minutes - a.minutes);
    const OUT = home[0], T = home[1];
    const ans = { official: false, summary: 'Star ruled out with a sore knee.', players: { [OUT.name]: 'out', [T.name]: 'start' }, sources: [] };
    g.nba.whatif = { [OUT.name]: { sit: [-3.0, -2.0] }, [T.name]: { sit: [-1, -1], play: [0.4, 0.2] } };   // T: home, questionable-like
    const ctx = await b.newContext({ viewport: { width: 1280, height: 860 } });
    await ctx.route('**/predictions.json*', r => r.fulfill({ contentType: 'application/json', body: JSON.stringify(D) }));
    await ctx.addInitScript(fake, false);
    await ctx.addInitScript(a => { window.__LUANS = a; }, ans);
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    await p.click('[data-sport=nba]'); await p.waitForTimeout(800);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(400);
    await p.locator(`.mrow[data-open="${g.id}"]`).click(); await p.waitForTimeout(600);
    await p.click('[data-pmk=pts]'); await p.waitForTimeout(300);
    const away = D.players.find(x => x.game === g.id && !x.home && x.stats.pts);
    const bT = await muOf(p, T.name), bO = await muOf(p, OUT.name), bA = await muOf(p, away.name);
    await p.click('[data-lu=go]'); await p.waitForSelector('.lucard.on:not(.ltcard)', { timeout: 5000 });
    const aT = await muOf(p, T.name);
    const tm = D.players.filter(x => x.game === g.id && x.home);
    const kept = tm.filter(x => x !== OUT).reduce((s, x) => s + x.minutes, 0);
    const nm = Math.min(40, T.minutes + OUT.minutes * T.minutes / kept);
    const exp = T.stats.pts.mu * nm / T.minutes;
    ok('NBA: the player ruled out is removed', bO != null && (await muOf(p, OUT.name)) == null);
    ok('NBA: teammate gets his share of the minutes (capped at 40)', Math.abs(aT - exp) < 0.06 && aT > bT, `${bT} -> ${aT} (exp ${exp.toFixed(2)})`);
    ok('NBA: the other team is unchanged', bA != null && (await muOf(p, away.name)) === bA);
    const ct = (await p.locator('.lucard:not(.ltcard)').innerText()).replace(/\s+/g, ' ');
    ok('NBA: card says predicted (not official) and 1 out', ct.includes('Not official yet') && ct.includes('1 out') && ct.includes('minutes are shared'), ct);
    // game bets move by the what-if effects: margin -3.0 + 0.4 = -2.6, total -2.0 + 0.2 = -1.8
    const ct2 = (await p.locator('.lucard:not(.ltcard)').innerText()).replace(/\s+/g, ' ');
    ok('NBA: card explains the game-bet change', ct2.includes('Game bets: expected margin') && ct2.includes(OUT.name + ' out') && ct2.includes('3 for his team') && ct2.includes(T.name + ' playing'), ct2);
    await p.click('[data-mv=bets]'); await p.waitForTimeout(400);
    ok('NBA: line-up card also shows on Game bets', (await p.locator('.lucard.on:not(.ltcard)').count()) === 1);
    const ml = async () => parseFloat(await p.locator('.mk[data-kind=ml] .opt[data-sel=home] .opct').innerText());
    const tot = async () => (await p.locator('.mk[data-kind=ptot] .opt[data-sel=over] .opct').innerText());
    const hAfter = await ml(), oAfter = await tot();
    const hint = await p.locator('.hint').filter({ hasText: 'predicts each team' }).innerText();
    const expM = g.nba.mu_margin - 2.6, expT = g.nba.mu_total - 1.8;
    ok('NBA: predicted score uses the adjusted margin and total', hint.includes(Math.round(Math.round((expT - expM) / 2 * 10) / 10) + ' \u2013 ' + Math.round(Math.round((expT + expM) / 2 * 10) / 10)), hint);
    await p.click('[data-lu=off]'); await p.waitForTimeout(300);
    const hBefore = await ml(), oBefore = await tot();
    ok('NBA: home win chance falls with the star out', hAfter < hBefore, `${hBefore} -> ${hAfter}`);
    ok('NBA: total over chance falls too', parseFloat(oAfter) < parseFloat(oBefore), `${oBefore} -> ${oAfter}`);
    await p.click('[data-lu=on]'); await p.waitForTimeout(300);
    ok('NBA: switching back on restores the adjusted chance', (await ml()) === hAfter);
    // why panel for the moneyline uses the adjusted game
    await p.locator('.mk[data-kind=ml] [data-why]').first().click(); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(200);
    const why = (await p.locator('#whyb').innerText()).replace(/\s+/g, ' ');
    const fav = expM >= 0 ? (g.home_name || g.home) : (g.away_name || g.away);
    ok('NBA: Why panel shows the adjusted margin', why.includes('Expected margin ' + fav + ' by ' + String(+Math.abs(expM).toFixed(1))), why.slice(0, 400));
    await p.keyboard.press('Escape'); await p.waitForTimeout(200);
    // the game list keeps the original chances
    await p.click('[data-back]'); await p.waitForTimeout(400);
    const listPct = await p.locator(`.mrow[data-open="${g.id}"] .mpct`).allInnerTexts();
    ok('NBA: game list keeps the original chances', listPct.join(' ').includes(Math.round(hBefore) + '%'), listPct.join(' ') + ' vs ' + hBefore);
    ok('NBA: no page errors', errs.length === 0, errs.join(' | '));
    await ctx.close();
  }
  // ---------- not available: no web search, and no Claude at all ----------
  for (const mode of ['noweb', 'none']) {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 } });
    if (mode === 'noweb') await ctx.addInitScript(fake, true);
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    await p.click('[data-sport=nba]'); await p.waitForTimeout(800);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(400);
    await p.locator('.mrow[data-open]').first().click(); await p.waitForTimeout(500);
    const muBefore = await p.locator('.mkts .prow .spred b').first().innerText();
    await p.click('[data-lu=go]'); await p.waitForTimeout(800);
    const t = await p.locator('.lucard:not(.ltcard)').innerText();
    ok(`${mode}: explains why the check cannot run`, /cannot search the web|needs the Claude app/.test(t), t);
    ok(`${mode}: numbers unchanged`, (await p.locator('.mkts .prow .spred b').first().innerText()) === muBefore);
    ok(`${mode}: no page errors`, errs.length === 0, errs.join(' | '));
    await ctx.close();
  }
  await b.close();
  R.forEach(r => console.log(r[0], r[1], r[0] === 'FAIL' ? r[2] : ''));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
