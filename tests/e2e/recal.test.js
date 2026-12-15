require('./_setup');
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const NBA = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8'));
const now = Date.now();
const N2 = JSON.parse(JSON.stringify(NBA)); N2.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); N2.generated_at = new Date(now-60e3).toISOString();
const CAL = { generated_at: new Date().toISOString(), min_n: { check: 100, adjust: 300 }, min_days: 5, sports: { nba: {
  pts: { n: 900, days: 8, said: 0.48, happened: 0.41, status: 'adjusted', a: -0.5 }, reb: { n: 900, days: 8, said: 0.45, happened: 0.45, status: 'weak', a: null }, ast: { n: 900, days: 8, said: 0.45, happened: 0.45, status: 'ok', a: null }, fg3: { n: 50, days: 2, said: 0.4, happened: 0.4, status: 'collecting', a: null } } } };
// independent NB maths
const lg = z => { const c=[76.18009172947146,-86.50532032941677,24.01409824083091,-1.231739572450155,0.1208650973866179e-2,-0.5395239384953e-5]; let x=z,y=z,t=x+5.5; t-=(x+0.5)*Math.log(t); let s=1.000000000190015; for(let j=0;j<6;j++) s+=c[j]/++y; return -t+Math.log(2.5066282746310005*s/x); };
const pmf = (mu, alpha, k) => { const r=1/alpha, p=r/(r+mu); return Math.exp(lg(k+r)-lg(r)-lg(k+1)+r*Math.log(p)+k*Math.log(1-p)); };
const cdf = (mu, alpha, k) => { let s=0; for (let i=0;i<=k;i++) s+=pmf(mu,alpha,i); return s; };
const sig = x => 1/(1+Math.exp(-x));
const shifted = (mu, alpha, line, a, side) => { const whole = Number.isInteger(line), f = Math.floor(line); const over = 1 - cdf(mu,alpha,f), push = whole ? pmf(mu,alpha,f) : 0; const base = 1 - push, pc = over/base; const q = sig(Math.log(pc/(1-pc)) + a) * base; return side==='over' ? q : base - q; };
async function open(b, cal) {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs=[];
  p.on('pageerror', e => p.errs.push(String(e))); p.on('console', m => { if (m.type()==='error' && !/Failed to load resource/.test(m.text())) p.errs.push(m.text()); });
  await p.route('**/predictions.json', r => r.fulfill({ json: N2 }));
  if (cal) await p.route('**/calibration.json*', r => r.fulfill({ json: cal })); else await p.route('**/calibration.json*', r => r.fulfill({ status: 404, body: '' }));
  await p.goto(URL); await p.waitForSelector('article.card .pct'); await p.waitForTimeout(500); return p;
}
const gather = async (p) => { const out = []; for (const st of ['pts','reb','ast']) { await p.click('#stat-chips [data-stat='+st+']'); await p.waitForTimeout(200); out.push(...await p.evaluate(() => [...document.querySelectorAll('article.card[data-key]')].slice(0,12).map(c => ({ game: (c.getAttribute('data-base')||'').split('|')[0], name: c.querySelector('.name').innerText, meta: c.querySelector('.meta').innerText, pct: c.querySelector('.pct').innerText, line: parseFloat(c.querySelector('[data-field=line]').value), badges: (c.querySelector('.badges')||{innerText:''}).innerText })))); } await p.click('#stat-chips [data-stat=all]'); return out; };
const cardOf = (p, name, label) => p.locator('article.card[data-key]', { hasText: name }).filter({ hasText: label });
(async () => {
  const b = await chromium.launch();
  const plain = await open(b, null);
  const base = await gather(plain);
  await plain.close();
  const p = await open(b, CAL);
  const now_ = await gather(p);
  const lab = { pts: 'Points', reb: 'Rebounds', ast: 'Assists', fg3: 'Threes' };
  let checked = 0, good = true, det = [];
  for (const r of now_) {
    const stat = Object.keys(N2.labels).find(k => r.meta.startsWith(N2.labels[k])); const pl = N2.players.find(x => x.name === r.name && x.stats[stat] && (r.game ? x.game === r.game : r.meta.includes(`${x.team} ${x.home?'vs':'at'} ${x.opp}`)));   // by game: a player can have two games on the page if (!pl) continue;
    const s = pl.stats[stat]; const m = /(\d+)%(\+)?/.exec(r.pct); const shown = parseInt(m[1])/100;
    const a = (CAL.sports.nba[stat] && CAL.sports.nba[stat].a) || 0;
    const exp = Math.min(shifted(s.mu, s.alpha, r.line, a, 'over'), 0.9);
    if (!(Math.abs(shown-exp) <= 0.012 || (m[2] && exp >= 0.895))) { good = false; det.push(`${r.name} ${stat}: page ${shown} vs ${exp.toFixed(3)}`); }
    checked++;
  }
  ok(`the shown chance equals an independent calculation with the shift (${checked} cards, points shifted by -0.5)`, good && checked > 5, det.join(' ; '));
  const ptsNow = now_.find(r => /^Points/.test(r.meta)), ptsBase = base.find(r => r.name === (ptsNow||{}).name && r.meta === ptsNow.meta);
  // the starting line is picked on the chance the card shows (with the shift), so every card still meets the 80% target
  ok('with the shift on, every starting line still shows at least 80%', now_.length > 5 && now_.every(r => parseInt(r.pct) >= 80), now_.filter(r => parseInt(r.pct) < 80).map(r => r.name + ' ' + r.pct).join(', '));
  const rebNow = now_.find(r => /^Rebounds/.test(r.meta)), rebBase = base.find(r => r.name === (rebNow||{}).name && r.meta === rebNow.meta);
  ok('a "weak" stat keeps its chance but gets a warning badge', rebNow && rebNow.pct === rebBase.pct && /No better than the average/.test(rebNow.badges), `${rebBase && rebBase.pct} / ${rebNow && rebNow.badges}`);
  ok('an "adjusted" stat is labelled', now_.filter(r => /^Points/.test(r.meta)).every(r => /Adjusted using past results/.test(r.badges)));
  ok('"ok" and "collecting" stats are unchanged and unlabelled', now_.filter(r => /^(Assists|Threes)/.test(r.meta)).every(r => !/Adjusted|No better/.test(r.badges)) && now_.filter(r => /^Assists/.test(r.meta)).every(r => base.find(x => x.name===r.name && x.meta===r.meta).pct === r.pct));
  // under side and whole-number lines
  await p.click('#stat-chips [data-stat=pts]'); await p.waitForTimeout(200);
  const c0 = cardOf(p, ptsNow.name, 'Points').first(); const plPts = N2.players.find(x => x.name === ptsNow.name && ptsNow.meta.includes(`${x.team} ${x.home?'vs':'at'} ${x.opp}`)); const s0 = plPts.stats.pts; const LN = Math.round(s0.mu);
  await c0.locator('[data-field=line]').fill(String(LN)); await p.waitForTimeout(250);
  const overShown = parseInt(/(\d+)%/.exec(await c0.locator('.pct').innerText())[1]) / 100; const overExp = shifted(s0.mu, s0.alpha, LN, -0.5, 'over');
  ok(`whole-number line ${LN} (a push is possible): over chance matches (${overExp.toFixed(3)})`, Math.abs(overShown - overExp) <= 0.012, String(overShown));
  const underTxt = await c0.locator('.oth').innerText(); const um = /Under[^:]*: (\d+)%/.exec(underTxt);
  ok('the under side uses the same shifted chance (over + under + push = 100%)', um && Math.abs(parseInt(um[1])/100 - Math.min(shifted(s0.mu, s0.alpha, LN, -0.5, 'under'), 0.9)) <= 0.012, underTxt);
  // odds -> edge uses the adjusted chance
  await c0.locator('[data-field=odds]').fill('2.0'); await p.waitForTimeout(250);
  const pushP = pmf(s0.mu, s0.alpha, LN); const edge = overExp * 2.0 + pushP - 1; /* a push gives the stake back */ const em = /([+-])(\d+)% edge/.exec(await c0.locator('.res').innerText());
  ok(`the edge uses the adjusted chance (${(edge*100).toFixed(0)}%)`, em && Math.abs((em[1]==='-'?-1:1)*parseInt(em[2]) - edge*100) <= 1.5, await c0.locator('.res').innerText());
  // model record screen
  await p.route('**/scorecard.json*', r => r.fulfill({ json: { generated_at: new Date().toISOString(), since: '2026-11-28', sports: { nba: { name: 'NBA', tested: ['x'], settled: 0, logged: 3 } } } }));
  await p.click('#recbtn'); await p.click('[data-rtab=model]'); await p.waitForSelector('.tested'); await p.waitForTimeout(300);
  const t = await p.locator('#list').innerText();
  ok('Model record has a Prop checks table with the four statuses', /Prop checks/.test(t) && /Adjusted \(-0\.5\)/.test(t) && /Weak/.test(t) && /Matches/.test(t) && /Collecting/.test(t), t.slice(t.indexOf('Prop checks'), t.indexOf('Prop checks') + 260).replace(/\n/g,' | '));
  ok('no page errors', p.errs.length===0, p.errs.join('|'));
  await p.close();
  // without the file everything is as before; a 404 is silent
  const q = await open(b, null); const same = await gather(q);
  ok('with no calibration file all chances equal the unadjusted ones', JSON.stringify(same.map(x=>x.pct))===JSON.stringify(base.map(x=>x.pct)) && q.errs.length===0, q.errs.join('|'));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
