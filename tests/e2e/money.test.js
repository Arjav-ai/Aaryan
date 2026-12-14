require('./_setup');
// Past days on the Matches tab, and the Profit tracker (bets, parlays, plain profit/loss, weekly totals, slip parlays that settle themselves).
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8')); const now = Date.now();
D.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); D.generated_at = new Date(now-60e3).toISOString();
const ymd = t => { const d = new Date(t); return d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0')+'-'+String(d.getDate()).padStart(2,'0'); };
const Y = ymd(now - 86400e3), Y2 = ymd(now - 2*86400e3);
// results: two NBA games yesterday, one the day before; log: the model's chances before them
const RES = { generated_at: new Date().toISOString(), days: 21, nba_stats: ['pts','reb','ast','fg3','pra','pr','pa','ra','stl','blk','tov'], football_stats: [], football: [], nfl: [], cfb: [], tennis: [],
  nba: [ { key: Y+'|BOS', date: Y, home: 'BOS', away: 'NYK', home_pts: 110, away_pts: 100, players: {} },
         { key: Y+'|LAL', date: Y, home: 'LAL', away: 'DEN', home_pts: 99, away_pts: 120, players: {} },
         { key: Y2+'|MIA', date: Y2, home: 'MIA', away: 'CHI', home_pts: 101, away_pts: 98, players: {} } ] };
const LOG = { games: { 'nba:1': { sport: 'nba', id: '1', date: Y, home: 'BOS', away: 'NYK', p_home: 0.64 }, 'nba:2': { sport: 'nba', id: '2', date: Y, home: 'LAL', away: 'DEN', p_home: 0.58 } }, props: {} };
async function page(b, ctx) {
  ctx = ctx || await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs = [];
  p.on('pageerror', e => p.errs.push(String(e)));
  await p.route('**/predictions.json', r => r.fulfill({ json: D })); await p.route('**/calibration.json*', r => r.fulfill({ status: 404, body: '' }));
  await p.route('**/results.json*', r => r.fulfill({ json: RES })); await p.route('**/prediction_log.json*', r => r.fulfill({ json: LOG }));
  await p.goto(URL); await p.waitForSelector('article.card .pct, .mrow'); return { p, ctx };
}
(async () => {
  const b = await chromium.launch();
  let { p, ctx } = await page(b);
  await p.click('[data-tab=matches]'); await p.waitForSelector('.daystrip');
  const chips = await p.locator('.daystrip').innerText();
  ok('day strip: Upcoming plus past days with results', /Upcoming/.test(chips) && /Yesterday/.test(chips) && (await p.locator('.daystrip [data-pday]').count()) === 3, chips.replace(/\n/g, ' | '));
  await p.click(`[data-pday="${Y}"]`); await p.waitForTimeout(400);
  const t = await p.locator('#list').innerText();
  ok('past day lists the finished games with final scores', (await p.locator('.mrow.past').count()) === 2 && /110/.test(t) && /120/.test(t));
  ok('model pick marked right and wrong, and the day summary counts them', /BOS ✓/.test(t) && /LAL ✗/.test(t) && /right in 1 of 2/.test(t), t.slice(0, 500).replace(/\n/g, ' | '));
  ok('pre-game chances shown (64% / 36%)', /64%/.test(t) && /36%/.test(t));
  await p.click('[data-pday=""]'); await p.waitForTimeout(300);
  ok('Upcoming goes back to the normal list', (await p.locator('.mrow.past').count()) === 0 && (await p.locator('.mrow[data-open]').count()) > 0);
  // profit tracker
  await p.click('#recbtn'); await p.click('[data-rtab=money]'); await p.waitForTimeout(300);
  ok('Profit tab is empty at first', /Nothing tracked yet/.test(await p.locator('#list').innerText()));
  await p.click('[data-mny=addbet]'); await p.fill('#m-desc', 'Celtics ML'); await p.fill('#m-stake', '100'); await p.fill('#m-odds', '1.90'); await p.selectOption('#m-st', 'won'); await p.click('[data-mny=savebet]'); await p.waitForTimeout(200);
  await p.click('[data-mny=addbet]'); await p.click('[data-mkind=parlay]'); await p.fill('#m-desc', 'Three-leg'); await p.fill('#m-stake', '50'); await p.fill('#m-odds', '6.5'); await p.click('[data-mny=savebet]'); await p.waitForTimeout(200);
  await p.click('[data-mny=addpl]'); await p.click('[data-mpl=loss]'); await p.fill('#m-amt', '30'); await p.fill('#m-desc', 'cash bets'); await p.click('[data-mny=savepl]'); await p.waitForTimeout(200);
  let m = await p.locator('#list').innerText();
  ok('this week = +90 (won bet) - 30 (loss entered); the open parlay is not counted yet', /\+60\.00\s*this week/.test(m) && /1 bet not decided yet/.test(m), m.slice(0, 300).replace(/\n/g, ' | '));
  ok('validation: missing stake is refused', await (async () => { await p.click('[data-mny=addbet]'); await p.click('[data-mny=savebet]'); const e = await p.locator('#m-err').innerText(); await p.click('[data-mny=cancel]'); return /stake/.test(e); })());
  // last week entry (7 days back is always last week; 8 days back on a Monday is the week before)
  await p.click('[data-mny=addpl]'); await p.fill('#m-amt', '200'); await p.fill('#m-date', ymd(now - 7*86400e3)); await p.click('[data-mny=savepl]'); await p.waitForTimeout(200);
  m = await p.locator('#list').innerText();
  ok('a profit entered for last week lands in last week and all time', /\+200\.00\s*last week/.test(m) && /\+260\.00\s*all time/.test(m), m.slice(0, 200).replace(/\n/g, ' | '));
  ok('week by week table has two weeks', (await p.locator('.wrow').count()) === 2);
  // cash out the parlay for 120 -> +70
  const pid = await p.locator('[data-mny=cash]').first().getAttribute('data-mid');
  await p.click('[data-mny=cash]'); await p.fill('#m-cash', '120'); await p.click('[data-mny=cashsave]'); await p.waitForTimeout(200);
  m = await p.locator('#list').innerText();
  ok('cashing out the parlay for 120 on a 50 stake adds +70', /\+130\.00\s*this week/.test(m), m.slice(0, 200).replace(/\n/g, ' | '));
  const saved = await p.evaluate(() => JSON.parse(localStorage.getItem('propfinder-money') || '[]'));
  ok('entries saved (device copy when no Claude storage)', saved.length === 4 && saved.some(e => e.k === 'pl' && e.pl === -30));
  // reload keeps them
  await p.reload(); await p.waitForSelector('article.card .pct, .mrow'); await p.click('#recbtn'); await p.click('[data-rtab=money]'); await p.waitForTimeout(300);
  ok('still there after reload', /\+330\.00\s*all time/.test(await p.locator('#list').innerText()));
  const sw = await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
  ok('no sideways scroll on a phone', sw);
  ok('no page errors', p.errs.length === 0, p.errs.join('|'));
  await ctx.close();
  // parlay from the slip settles itself
  ({ p, ctx } = await page(b));
  await p.click('[data-tab=probable]').catch(()=>{}); await p.click('#stat-chips [data-stat=pts]'); await p.waitForTimeout(300);
  const card = p.locator('article.card[data-key]').first(); const dk = await card.getAttribute('data-key'); const c = p.locator(`article.card[data-key="${dk}"]`);
  const name = await c.locator('.name').first().innerText(); const line = parseFloat(await c.locator('[data-field=line]').inputValue() || await c.locator('[data-field=line]').getAttribute('placeholder'));
  await c.locator('[data-field=odds]').fill('1.8'); await p.waitForTimeout(400);
  await c.locator('.slp').first().click(); await p.waitForTimeout(200); await p.click('#slipopen'); await p.waitForTimeout(200);
  await p.fill('#slip-stake', '40'); await p.click('[data-mny=slipsave]'); await p.waitForTimeout(200);
  ok('slip saved to the tracker', /Saved to your profit tracker/.test(await p.locator('#list').innerText()));
  const ent = (await p.evaluate(() => JSON.parse(localStorage.getItem('propfinder-money') || '[]')))[0];
  ok('the saved slip keeps its leg so it can settle', ent && ent.legs && ent.legs.length === 1 && ent.legs[0].pl === name && ent.stake === 40 && Math.abs(ent.odds - 1.8) < 1e-9, JSON.stringify(ent).slice(0, 200));
  await ctx.close();
  // results arrive: the player went over -> won 40 * 0.8 = +32
  const g0 = D.games.find(g => ent.legs[0].gk === g.date + '|' + g.home);
  RES.nba.push({ key: ent.legs[0].gk, date: g0.date, home: g0.home, away: g0.away, home_pts: 100, away_pts: 90, players: { [name]: [Math.ceil(line + 5), 5, 5, 2, 40, 30, 30, 10, 1, 0, 2] } });
  const ctx2 = await b.newContext({ viewport: { width: 390, height: 844 } }); await ctx2.addInitScript(e => { localStorage.setItem('propfinder-money', JSON.stringify([e])); }, ent);
  ({ p } = await page(b, ctx2));
  await p.click('#recbtn'); await p.click('[data-rtab=money]'); await p.waitForTimeout(500);
  m = await p.locator('#list').innerText();
  ok('the slip bet settled itself from the result: +32.00', /\+32\.00/.test(m) && /✓/.test(m), m.slice(0, 400).replace(/\n/g, ' | '));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
