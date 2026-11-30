require('./_setup');
// Price log: typed prices are saved automatically (one per bet, latest wins, none after kick-off), settled from results.json,
// and the "Vs bookmaker" screen compares the model with the bookmaker's margin-free chance.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const NBA = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8'));
function shifted(offsetMs) { const d = JSON.parse(JSON.stringify(NBA)); const now = Date.now(); d.games.forEach((g,i)=>{ g.start = new Date(now + offsetMs + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); d.generated_at = new Date(now-60e3).toISOString(); return d; }
async function open(b, data, results, ctx) {
  ctx = ctx || await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs=[];
  p.on('pageerror', e => p.errs.push(String(e))); p.on('console', m => { if (m.type()==='error' && !/Failed to load resource/.test(m.text())) p.errs.push(m.text()); });
  await p.route('**/predictions.json', r => r.fulfill({ json: data }));
  await p.route('**/calibration.json*', r => r.fulfill({ status: 404, body: '' }));
  await p.route('**/results.json*', r => results ? r.fulfill({ json: results }) : r.fulfill({ status: 404, body: '' }));
  await p.goto(URL); await p.waitForSelector('article.card .pct'); await p.waitForTimeout(400); return { p, ctx };
}
const prices = p => p.evaluate(() => JSON.parse(localStorage.getItem('propfinder-prices') || '[]'));
(async () => {
  const b = await chromium.launch();
  const D = shifted(86400e3);
  let { p, ctx } = await open(b, D, null);
  await p.click('#stat-chips [data-stat=pts]'); await p.waitForTimeout(200);
  const dk = await p.locator('article.card[data-key]').first().getAttribute('data-key');
  const card = p.locator(`article.card[data-key="${dk}"]`);
  const name = await card.locator('.name').first().innerText();
  const LN = parseFloat(await card.locator('[data-field=line]').inputValue() || await card.locator('[data-field=line]').getAttribute('placeholder'));
  await card.locator('[data-field=odds]').fill('1.9');
  await card.locator('[data-field=odds2]').fill('2.0');
  await p.waitForTimeout(800);
  ok('nothing saved while still typing (waits 2.5 s)', (await prices(p)).length === 0);
  await p.waitForTimeout(2600);
  let L = await prices(p);
  ok('both sides saved automatically, no button tapped', L.length === 2 && L.some(x=>x.sd==='over'&&x.od===1.9) && L.some(x=>x.sd==='under'&&x.od===2) && L.every(x=>x.ln===LN && x.pl===name && x.st==='pts' && x.gs>Date.now() && x.pr>0 && x.pr<1), JSON.stringify(L).slice(0,300));
  await card.locator('[data-field=odds]').fill('1.85'); await p.waitForTimeout(3000);
  L = await prices(p);
  ok('retyping a price replaces it (still one per side)', L.length === 2 && L.find(x=>x.sd==='over').od === 1.85, JSON.stringify(L.map(x=>[x.od,x.k,x.sd])));
  ok('the Track bet ledger is untouched', await p.evaluate(() => (JSON.parse(localStorage.getItem('propfinder-ledger')||'[]')).length) === 0);
  // a game bet price is logged too
  await p.close();
  // settle: player scored 25 -> over wins
  const over = L.find(x=>x.sd==='over'), under = L.find(x=>x.sd==='under');
  const res = { generated_at: new Date().toISOString(), days: 21, nba_stats: ['pts','reb','ast','fg3','pra','pr','pa','ra','stl','blk','tov'], nba: [{ key: over.gk, home: over.gk.split('|')[1], players: { [name]: [25,5,5,2,35,30,30,10,1,0,2] }, home_pts: 100, away_pts: 99 }], football: [], football_stats: [] };
  ({ p } = await open(b, D, res, ctx));
  await p.click('#recbtn'); await p.click('[data-rtab=book]'); await p.waitForTimeout(400);
  const t = await p.locator('#list').innerText();
  const q = (1/1.85)/((1/1.85)+(1/2.0)), m = over.pr/(over.pr+under.pr);
  const llm = -Math.log(m), llq = -Math.log(q);
  ok('scoreboard counts 2 settled, 1 compared', /2\s*settled/i.test(t) && /1\s*compared/i.test(t), t.slice(0,400).replace(/\n/g,' | '));
  ok(`model error ${llm.toFixed(3)} and bookmaker error ${llq.toFixed(3)} match an independent calculation`, t.includes(llm.toFixed(3)) && t.includes(llq.toFixed(3)));
  ok('with 1 bet it says far too few to tell', /far too few to tell/.test(t));
  const paper = [over, under].filter(x => x.p*x.od+x.pp-1 >= 0.03); const u = paper.reduce((a,x)=>a+(x.sd==='over'?x.od-1:-1),0);
  ok(`"bet what the model liked" = ${paper.length} bets, ${u.toFixed(2)} units`, paper.length ? t.includes((u>=0?'+':'−')+Math.abs(u).toFixed(2)) : /No settled bets the model rated/.test(t), t.slice(t.indexOf('If you had'), t.indexOf('If you had')+300).replace(/\n/g,' | '));
  L = await prices(p);
  ok('outcomes are frozen into the saved prices (survive results.json rolling over)', L.find(x=>x.sd==='over').out.s==='won' && L.find(x=>x.sd==='under').out.s==='lost');
  ok('no page errors', p.errs.length===0, p.errs.join('|'));
  await ctx.close();
  // in-play: the first game started a minute ago. If its props are still listed, a price typed now must not be saved.
  const D2 = shifted(86400e3); D2.games[0].start = new Date(Date.now()-60e3).toISOString();
  ({ p, ctx } = await open(b, D2, null));
  await p.click('#stat-chips [data-stat=pts]'); await p.waitForTimeout(100);
  const c2 = p.locator('article.card[data-key]').filter({ hasText: D2.games[0].home + ' ' }).filter({ hasText: D2.games[0].away }).first();
  if (await c2.count()) {
    const k2 = await c2.getAttribute('data-key'); const c3 = p.locator(`article.card[data-key="${k2}"]`);
    await c3.locator('[data-field=odds]').fill('1.9'); await p.waitForTimeout(3200);
    const L2 = await prices(p);
    ok('a price typed after kick-off is not saved', L2.length === 0, JSON.stringify(L2.map(x=>x.lab)));
  } else ok('started games have no prop cards to type into', true);
  await ctx.close(); await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
