require('./_setup');
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const FB = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json','utf8'));
const now = Date.now();
const F2 = JSON.parse(JSON.stringify(FB)); F2.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); F2.generated_at = new Date(now-60e3).toISOString();
const g0 = F2.games.find(g => !g.book) || F2.games[0];
const goalsOver = (grid, side, line) => { let win = 0, push = 0; for (let i = 0; i < grid.length; i++) for (let j = 0; j < grid[i].length; j++) { const tg = side === 'home' ? i : j; const p = grid[i][j]; if (tg > line) win += p; else if (tg === line) push += p; } return { win, push }; };
async function open(b, results) {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs=[];
  p.on('pageerror', e => p.errs.push(String(e))); p.on('console', m => { if (m.type()==='error' && !/Failed to load resource/.test(m.text())) p.errs.push(m.text()); });
  await p.route('**/predictions_soccer.json', r => r.fulfill({ json: F2 }));
  if (results) await p.route('**/results.json', r => r.fulfill({ json: results }));
  await p.goto(URL); await p.waitForSelector('.card, .mrow'); await p.click('[data-sport=football]'); await p.waitForFunction(n => document.querySelectorAll('.mrow[data-open]').length === n, F2.games.length);
  await p.locator(`.mrow[data-open="${g0.id}"]`).click(); await p.waitForSelector('.srow'); await p.click('[data-mv=bets]'); await p.waitForSelector('.mk'); return p;
}
(async () => {
  const b = await chromium.launch();
  let p = await open(b);
  const titles = (await p.locator('.mk-title').allInnerTexts()).map(s=>s.toLowerCase());
  ok('both teams have a goals market, in this order: result, handicap, total, home goals, away goals, both teams to score', titles.length===6 && titles[3]===`${g0.home} goals`.toLowerCase() && titles[4]===`${g0.away} goals`.toLowerCase(), titles.join('|'));
  for (const [idx, side] of [[3,'home'],[4,'away']]) {
    const mk = p.locator('.mk').nth(idx);
    const line = parseFloat(await mk.locator('[data-field=mline]').inputValue());
    ok(`${side} team goals start at 1.5`, line===1.5, String(line));
    const o = goalsOver(g0.grid, side, 1.5); const shown = (await mk.locator('.opct').allInnerTexts()).map(s=>parseInt(s)/100);
    ok(`${side} over 1.5 and under 1.5 equal the scoreline grid (${(o.win*100).toFixed(0)}% / ${((1-o.win)*100).toFixed(0)}%)`, Math.abs(shown[0]-o.win) <= 0.011 && Math.abs(shown[1]-(1-o.win)) <= 0.011, shown.join(','));
    ok(`${side} option labels name the team and the line`, (await mk.locator('.olab').allInnerTexts()).join('|') === `${g0[side]} over 1.5 goals|${g0[side]} under 1.5 goals`, (await mk.locator('.olab').allInnerTexts()).join('|'));
  }
  // change the line to 0.5 and to a whole number (a push is possible)
  const mk = p.locator('.mk').nth(3); await mk.locator('[data-field=mline]').fill('0.5'); await p.waitForTimeout(250);
  let o = goalsOver(g0.grid, 'home', 0.5); let sh = parseInt(await mk.locator('.opct').first().innerText())/100;
  ok(`home over 0.5 goals matches the grid (${(o.win*100).toFixed(0)}%)`, Math.abs(sh - o.win) <= 0.011, String(sh));
  await mk.locator('[data-field=mline]').fill('2'); await p.waitForTimeout(250);
  o = goalsOver(g0.grid, 'home', 2); sh = parseInt(await mk.locator('.opct').first().innerText())/100;
  ok(`home over 2 goals (push possible) matches the grid (${(o.win*100).toFixed(0)}%, push ${(o.push*100).toFixed(0)}%)`, Math.abs(sh - o.win) <= 0.011, String(sh));
  // the two team markets add up with the total: P(home over 0.5) is at least P(total over 0.5)'s home share... check the bound P(home>=1) <= P(total>=1)
  const totOver05 = 1 - g0.grid[0][0]; const homeOver05 = goalsOver(g0.grid, 'home', 0.5).win; const awayOver05 = goalsOver(g0.grid, 'away', 0.5).win;
  ok('sanity: either team scoring at least once is at least as likely as one team scoring', totOver05 >= Math.max(homeOver05, awayOver05) - 1e-9);
  await mk.locator('[data-field=mline]').fill('1.5'); await p.waitForTimeout(200);
  ok('no free price is shown for team goals (none exists), only the break-even', /Break-even/.test(await mk.locator('.oedge').first().innerText()) && !/DraftKings/.test(await mk.locator('.oedge').first().innerText()));
  ok('no page errors', p.errs.length===0, p.errs.join('|'));
  await p.close();
  // tracking and settling
  const results = { generated_at: new Date().toISOString(), days: 21, nba_stats:[], football_stats:['shots','sot','goals','assists'], nba:[], nfl:[], cfb:[], tennis:[], football: [{ key: String(g0.id), home: g0.home, away: g0.away, home_goals: 3, away_goals: 0, players: {} }] };
  for (const [name, idx, sel, expect] of [['home over 1.5 with a 3-0 result is won', 3, 0, /won/i], ['away over 1.5 with a 3-0 result is lost', 4, 0, /lost/i], ['away under 1.5 with a 3-0 result is won', 4, 1, /won/i]]) {
    p = await open(b, results);
    const opt = p.locator('.mk').nth(idx).locator('.opt').nth(sel); await opt.locator('input').fill('1.9'); await p.waitForTimeout(250); await opt.locator('.trk').click(); await p.waitForTimeout(250);
    await p.click('#recbtn'); await p.waitForTimeout(500); const tx = await p.locator('#list').innerText();
    ok(name, expect.test(tx) && /final 3/.test(tx), tx.slice(0,170).replace(/\n/g,' | '));
    await p.close();
  }
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
