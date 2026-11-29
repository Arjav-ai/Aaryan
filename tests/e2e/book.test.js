require('./_setup');
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const NBA = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8'));
const FB = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json','utf8'));
const now = Date.now();
const fut = (d, n=0) => { const c = JSON.parse(JSON.stringify(d)); c.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); c.generated_at = new Date(now-60e3).toISOString(); return c; };
const N2 = fut(NBA), F2 = fut(FB);
const g0 = N2.games.find(g=>g.book) , f0 = F2.games.find(g=>g.book && g.book.ml && g.book.ml.draw);
const Phi = z => 0.5*(1+(()=>{ const s=z<0?-1:1,x=Math.abs(z)/Math.SQRT2,t=1/(1+0.3275911*x); return s*(1-(((((1.061405429*t-1.453152027)*t)+1.421413741)*t-0.284496736)*t+0.254829592)*t*Math.exp(-x*x)); })());
const CAP = 0.9;
async function open(b, routes={}) {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs=[];
  p.on('pageerror', e => p.errs.push(String(e))); p.on('console', m => { if (m.type()==='error' && !/Failed to load resource/.test(m.text())) p.errs.push(m.text()); });
  await p.route('**/predictions.json', r => r.fulfill({ json: N2 })); await p.route('**/predictions_soccer.json', r => r.fulfill({ json: F2 }));
  if (routes.live) await p.route('**/live.json*', r => r.fulfill({ json: routes.live }));
  await p.goto(URL); await p.waitForSelector('.card, .mrow'); return p;
}
(async () => {
  const b = await chromium.launch();
  let p = await open(b);
  await p.click('[data-tab=matches]'); await p.waitForSelector('.mrow[data-open]');
  await p.locator(`.mrow[data-open="${g0.id}"]`).click(); await p.waitForSelector('.srow'); await p.click('[data-mv=bets]'); await p.waitForSelector('.mk');
  const note = await p.locator('#list').innerText();
  ok('the game bets page says the grey odds are free DraftKings prices', /DraftKings' prices from ESPN/.test(note));
  const bk = g0.book;
  const spreadLine = parseFloat(await p.locator('.mk').nth(1).locator('[data-field=mline]').inputValue());
  const totalLine = parseFloat(await p.locator('.mk').nth(2).locator('[data-field=mline]').inputValue());
  ok(`default handicap and total lines are the book's (${bk.spread.line}, ${bk.total.line})`, spreadLine===bk.spread.line && totalLine===bk.total.line, `${spreadLine}, ${totalLine}`);
  const inputs = p.locator('.opt input');
  const ph = await inputs.evaluateAll(els => els.map(e => ({ ph: e.placeholder, val: e.value })));
  ok('odds boxes are empty with the book price as grey placeholder', ph.every(x=>x.val==='' && /^\d\.\d\d$/.test(x.ph)), JSON.stringify(ph.slice(0,3)));
  const expected = [bk.ml.away, bk.ml.home, bk.spread.away, bk.spread.home, bk.total.over, bk.total.under].map(x=>x.toFixed(2));
  ok('placeholders are the book prices in the order shown (away/home, away/home, over/under)', JSON.stringify(ph.map(x=>x.ph))===JSON.stringify(expected), ph.map(x=>x.ph).join(','));
  // independent edge for home moneyline: the page's moneyline formula, capped at 90%
  const nb = g0.nba; const h = 1-Phi((0.5-nb.mu_margin)/nb.sd_margin), a = Phi((-0.5-nb.mu_margin)/nb.sd_margin); const pHome = Math.min(h/(h+a), CAP);
  const edge = pHome*bk.ml.home - 1; const optHome = p.locator('.mk').first().locator('.opt').nth(1);
  const shown = await optHome.locator('.oedge').innerText(); const m = /([+-])(\d+)% edge/.exec(shown);
  ok(`home moneyline edge vs the book matches an independent calculation (${(edge*100).toFixed(0)}%)`, m && Math.abs((m[1]==='-'?-1:1)*parseInt(m[2]) - edge*100) <= 1.5, shown);
  ok('the book price is labelled with its source and there is no Track button on book prices', /DraftKings/.test(shown) && (await optHome.locator('.trk').count())===0, shown);
  // typing your own odds overrides the book
  await optHome.locator('input').fill('2.50'); await p.waitForTimeout(250);
  const e2 = pHome*2.5 - 1; const s2 = await optHome.locator('.oedge').innerText(); const m2 = /([+-])(\d+)% edge/.exec(s2);
  ok('typed odds override the book price and can be tracked', m2 && Math.abs((m2[1]==='-'?-1:1)*parseInt(m2[2]) - e2*100) <= 1.5 && (await optHome.locator('.trk').count())===1, s2);
  await optHome.locator('input').fill(''); await p.waitForTimeout(250);
  ok('clearing them goes back to the book price', /DraftKings/.test(await optHome.locator('.oedge').innerText()));
  // changing the line away from the book line removes the book price (it belongs to that line)
  await p.locator('.mk').nth(2).locator('[data-field=mline]').fill(String(totalLine+5)); await p.waitForTimeout(250);
  const ph2 = await p.locator('.mk').nth(2).locator('.opt input').evaluateAll(els => els.map(e=>e.placeholder));
  ok('a different total line has no book price (placeholder "Odds")', ph2.every(x=>x==='Odds'), ph2.join(','));
  await p.locator('.mk').nth(2).locator('[data-field=mline]').fill(String(totalLine)); await p.waitForTimeout(250);
  ok('going back to the book line brings the price back', (await p.locator('.mk').nth(2).locator('.opt input').first().evaluate(e=>e.placeholder))===bk.total.over.toFixed(2));
  ok('no page errors', p.errs.length===0, p.errs.join('|'));
  // Best bets section
  await p.click('[data-back]'); await p.click('[data-tab=best]'); await p.waitForSelector('h3');
  const h3s = await p.locator('h3').allInnerTexts();
  ok('Best bets has a "Free odds: model vs DraftKings" section', h3s.some(t=>/Free odds/i.test(t)), h3s.join('|'));
  const cards = await p.locator('h3', { hasText: /Free odds/i }).locator('xpath=following-sibling::article[contains(@class,"card")]').evaluateAll(els => els.slice(0,8).map(e => e.innerText));
  const edges = cards.map(t => { const m = /([+-])(\d+)% edge/.exec(t); return m ? (m[1]==='-'?-1:1)*parseInt(m[2]) : null; }).filter(x=>x!==null);
  ok('the gaps are sorted from biggest to smallest and all positive', edges.length>0 && edges.every((x,i)=>i===0||edges[i-1]>=x) && edges.every(x=>x>=0), edges.join(','));
  await p.close();
  // football (soccer): home / draw / away prices
  p = await open(b); await p.click('[data-sport=football]'); await p.waitForTimeout(700); await p.click('[data-tab=matches]'); await p.waitForSelector('.mrow[data-open]');
  await p.locator(`.mrow[data-open="${f0.id}"]`).click(); await p.waitForSelector('.srow'); await p.click('[data-mv=bets]'); await p.waitForSelector('.mk');
  const ph3 = await p.locator('.mk').first().locator('.opt input').evaluateAll(els => els.map(e=>e.placeholder));
  const bf = f0.book;
  ok('1X2 shows home / draw / away book prices', JSON.stringify(ph3)===JSON.stringify([bf.ml.home,bf.ml.draw,bf.ml.away].map(x=>x.toFixed(2))), ph3.join(','));
  ok('soccer handicap and total lines come from the book', parseFloat(await p.locator('.mk').nth(1).locator('[data-field=mline]').inputValue())===bf.spread.line && parseFloat(await p.locator('.mk').nth(2).locator('[data-field=mline]').inputValue())===bf.total.line);
  await p.close();
  // fresher prices in live.json replace the ones in the predictions file
  const fresh = { generated_at: new Date(now-30e3).toISOString(), games: [{ sport:'nba', id: g0.id, state:'pre', start: g0.start, league_name:'NBA', home: g0.home_name, away: g0.away_name, home_id:'1', away_id:'2', home_code:g0.home, away_code:g0.away, home_score:0, away_score:0, book: { provider:'DraftKings', ml:{ home: 3.33, away: 1.33 }, spread: bk.spread, total: bk.total } }] };
  p = await open(b, { live: fresh }); await p.click('[data-tab=matches]'); await p.waitForSelector('.mrow[data-open]');
  await p.locator(`.mrow[data-open="${g0.id}"]`).click(); await p.waitForSelector('.srow'); await p.click('[data-mv=bets]'); await p.waitForSelector('.mk');
  const ph4 = await p.locator('.mk').first().locator('.opt input').evaluateAll(els => els.map(e=>e.placeholder));
  ok('a fresher price from live.json is used', JSON.stringify(ph4)===JSON.stringify(['1.33','3.33']), ph4.join(','));
  ok('no NaN/undefined', !/NaN|undefined|Infinity/.test(await p.locator('#list').innerText()) && p.errs.length===0, p.errs.join('|'));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
