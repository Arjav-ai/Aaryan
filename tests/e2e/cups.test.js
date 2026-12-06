require('./_setup');
// Cup matches on the football page: league chips include the cups, "rough" and "neutral ground" labels, cup note in the match view.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json','utf8')); const now = Date.now();
D.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); g.date = g.start.slice(0,10); }); D.generated_at = new Date(now-60e3).toISOString();
const rough = D.games.find(g => g.rough), cup = D.games.find(g => g.cup && !g.rough);
const neu = JSON.parse(JSON.stringify(cup)); neu.id = 'NEU1'; neu.neutral = true; neu.home = 'Final Home'; neu.away = 'Final Away'; D.games.push(neu);
(async () => {
  const b = await chromium.launch(); const p = await (await b.newContext({ viewport: { width: 390, height: 844 } })).newPage(); const errs = [];
  p.on('pageerror', e => errs.push(String(e)));
  await p.route('**/predictions_soccer.json', r => r.fulfill({ json: D }));
  await p.goto(URL); await p.click('[data-sport=football]'); await p.click('[data-tab=matches]'); await p.waitForSelector('.mrow[data-open]');
  const chips = await p.locator('#lg-chips').innerText();
  const cupNames = [...new Set(D.games.filter(g => g.cup).map(g => g.league_name))];      // whichever cups play this week
  ok(`league chips include this week's cups (${cupNames.join(', ')})`, cupNames.length > 0 && cupNames.every(n => chips.includes(n)), chips.replace(/\n/g, ' | '));
  const rrow = p.locator(`.mrow[data-open="${rough.id}"]`);
  ok('a match with a lower-league side is marked rough in the list', /rough/.test(await rrow.innerText()));
  ok('a neutral-ground match says so in the list', /neutral ground/.test(await p.locator('.mrow[data-open="NEU1"]').innerText()));
  await rrow.click(); await p.waitForTimeout(300);
  const t1 = await p.locator('#list').innerText();
  ok('the rough match explains why', t1.includes(rough.rough), t1.slice(0, 300).replace(/\n/g, ' | '));
  await p.click('[data-back]'); await p.waitForTimeout(200);
  await p.locator(`.mrow[data-open="${cup.id}"]`).click(); await p.waitForTimeout(300);
  const t2 = await p.locator('#list').innerText();
  ok('a cup match says chances are for 90 minutes and to check line-ups', /90 minutes/.test(t2) && /line-ups/.test(t2));
  await p.click('[data-mv=bets]'); await p.waitForTimeout(200);
  ok('match bets work for a cup match', (await p.locator('.opt').count()) > 3);
  ok('no page errors', errs.length === 0, errs.join('|'));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
