require('./_setup');
// "Why this pick?" panel: opens from every kind of pick, every number in it matches the data, closes cleanly.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const NBA = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8'));
const FB = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json','utf8'));
const now = Date.now();
const fut = d => { d.games.forEach((g,i)=>{ g.start = new Date(now + 86400e3 + i*600e3).toISOString(); }); return d; };
fut(NBA); fut(FB);
const SC = { generated_at: new Date().toISOString(), since: '2026-11-28', sports: {
  nba: { name: 'NBA', tested: ['Props: test headline.', 'Games: picked 69%.'], settled: 50, logged: 60, games: { n: 50, winner_right: 0.6 },
         props: { n: 1000, stats: [{ stat: 'Points', n: 1242, said_over: 0.43, happened_over: 0.45, expected: 12.21, actual: 12.26 }] } },
  football: { name: 'Football (soccer)', tested: ['1,400 matches.'], games: { n: 265, winner_right: 0.675 }, props: { n: 1, stats: [] } } } };
const avg = a => a.reduce((x,y)=>x+y,0)/a.length;
(async () => {
  const b = await chromium.launch();
  for (const [w,h] of [[390,844],[1280,860]]) {
    const p = await (await b.newContext({ viewport: { width: w, height: h } })).newPage(); const errs = [];
    p.on('pageerror', e => errs.push(String(e)));
    await p.route('**/predictions.json*', r => r.fulfill({ json: NBA })); await p.route('**/predictions_soccer.json*', r => r.fulfill({ json: FB }));
    await p.route('**/scorecard.json*', r => r.fulfill({ json: SC }));
    await p.goto(URL); await p.waitForSelector('article.card .pct');
    const W = `[${w}px] `;
    // ---- a player prop card ----
    await p.click('#stat-chips [data-stat=pts]'); await p.waitForTimeout(500);
    const card = p.locator('article.card[data-key]').first();
    const key = await card.getAttribute('data-base');               // game|name|stat
    const [gid, name] = key.split('|'); const P = NBA.players.find(x => x.game === gid && x.name === name); const X = P.stats.pts;
    const line = parseFloat(await card.locator('[data-field=line]').inputValue());
    const btn = card.locator('.whybtn'); await btn.click(); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(300);
    const t = await p.locator('#whyb').innerText();
    ok(W+'card button opens the panel with the player and the same line', t.includes(name) && new RegExp('(Over|Under) ' + line).test(t), t.slice(0,160).replace(/\n/g,' | '));
    const bars = await p.locator('.wbar').evaluateAll(e => e.map(x => +x.querySelector('b').textContent));
    ok(W+'bars are the last 10 games from the data, oldest first', JSON.stringify(bars) === JSON.stringify(X.l10), JSON.stringify(bars)+' vs '+JSON.stringify(X.l10));
    const side = /Over/.test(await p.locator('.wbig span').innerText()) ? 'over' : 'under';
    const hits = X.l10.filter(v => side === 'over' ? v > line : v < line).length;
    ok(W+'"x of the last 10" counts the bars on the right side of the line', t.includes(`${hits} of the last ${X.l10.length}`) && (await p.locator('.wbar.hit').count()) === hits, `${hits} ${side} ${line}`);
    ok(W+'season average and home/away from the data', !X.ssn || (t.includes(String(+X.ssn[0].toFixed(1))) && t.includes(`(${X.ssn[1]} games)`)) , JSON.stringify(X.ssn));
    ok(W+'tonight\'s venue is marked', (await p.locator('.wrow.now').count()) === ((X.ha && (P.home ? X.ha[1] : X.ha[3])) ? 1 : 0));
    ok(W+'games against this opponent listed', X.vs ? t.includes(X.vs.join(', ')) : /no recent games/.test(t), JSON.stringify(X.vs));
    ok(W+'average of last 10 shown', t.includes(String(+avg(X.l10).toFixed(1))));
    ok(W+'chance ladder marks the line on the card', (await p.locator('.wl.on').innerText()).includes(String(line)));
    await p.waitForTimeout(400);
    const t3 = await p.locator('#whyb').innerText();
    ok(W+'live record for the stat from scorecard.json', /1,242 NBA points predictions/.test(t3) && /expected 12.21; players got 12.26/.test(t3), t3.slice(t3.indexOf('How the model'), t3.indexOf('How the model')+260).replace(/\n/g,' | '));
    const wide = await p.evaluate(() => { const s = document.querySelector('.whysheet'); return s.scrollWidth - s.clientWidth; });
    ok(W+'panel never scrolls sideways', wide <= 1, String(wide));
    ok(W+'page behind does not scroll while open', await p.evaluate(() => document.documentElement.classList.contains('whyopen')));
    await p.keyboard.press('Escape'); await p.waitForTimeout(150);
    ok(W+'Escape closes it and focus returns to the button', await p.locator('#why').isHidden() && await p.evaluate(() => document.activeElement && document.activeElement.classList.contains('whybtn')));
    await btn.click(); await p.waitForSelector('#why:not([hidden])'); await p.locator('.whyx').click();
    ok(W+'the close button closes it', await p.locator('#why').isHidden());
    // ---- NBA game: Best bets game picks and the match view ----
    await p.click('button[data-tab=matches]'); await p.waitForSelector('.mrow[data-open]');
    await p.locator('.mrow[data-open]').first().click(); await p.waitForSelector('.dcard .whybtn[data-why^="m|"]');
    const mid = await p.evaluate(() => document.querySelector('.dcard .whybtn[data-why^="m|"]').dataset.why.split('|')[1]); const G = NBA.games.find(g => g.id === mid);
    await p.locator('.dcard .whybtn[data-why^="m|"]').click(); await p.waitForSelector('#why:not([hidden])');
    const gt = await p.locator('#whyb').innerText();
    ok(W+'NBA game panel: predicted score from the model', gt.includes(`${Math.round(G.nba.mu_home)}`) && gt.includes(`${Math.round(G.nba.mu_away)}`) && /Predicted score/.test(gt));
    ok(W+'NBA game panel: last five results for both teams', (await p.locator('.wtwo .wf').count()) === G.form.home.length + G.form.away.length, `${await p.locator('.wtwo .wf').count()}`);
    const res = await p.locator('.wtwo .wr').allInnerTexts(); const want = [...G.form.away].reverse().concat([...G.form.home].reverse()).map(x => x[3] > x[4] ? 'W' : 'L');
    ok(W+'NBA game panel: W/L letters match the scores (away team first)', JSON.stringify(res) === JSON.stringify(want), res.join('')+' vs '+want.join(''));
    ok(W+'NBA game panel: meetings listed', (G.h2h.length ? (await p.locator('section .wform').last().locator('.wf').count()) === G.h2h.length : /No meetings/.test(gt)));
    await p.keyboard.press('Escape');
    // ---- football match: header and every market ----
    await p.click('button[data-sport=football]'); await p.waitForTimeout(800); await p.click('button[data-tab=matches]'); await p.waitForSelector('.mrow[data-open]');
    await p.locator('.mrow[data-open]').first().click(); await p.waitForSelector('.dcard .whybtn[data-why^="m|"]');
    const fid = await p.evaluate(() => document.querySelector('.dcard .whybtn[data-why^="m|"]').dataset.why.split('|')[1]); const F = FB.games.find(g => g.id === fid);
    const sx = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    ok(W+'match view with its Why button never scrolls sideways', sx <= 1, String(sx));
    await p.locator('.dcard .whybtn[data-why^="m|"]').click(); await p.waitForSelector('#why:not([hidden])');
    const ft = await p.locator('#whyb').innerText();
    ok(W+'football panel: expected goals from the data', ft.includes(F.xg_home.toFixed(2)) && ft.includes(F.xg_away.toFixed(2)));
    const mp = await p.locator('.wcr b').allInnerTexts();
    ok(W+'football panel: home/draw/away chances add to about 100%', mp.length === 3 && Math.abs(mp.reduce((a,x)=>a+(x.includes('90%+')?90:parseInt(x)),0) - 100) <= 2, mp.join(','));
    const fr = await p.locator('.wtwo .wr').allInnerTexts(); const fw = [...F.form.home].reverse().concat([...F.form.away].reverse()).map(x => x[3] > x[4] ? 'W' : x[3] < x[4] ? 'L' : 'D');
    ok(W+'football panel: form W/D/L matches the scores (home team first)', JSON.stringify(fr) === JSON.stringify(fw), fr.join('')+' vs '+fw.join(''));
    ok(W+'football panel: live record line', /picked the winner in 68% of 265/.test(ft), ft.slice(-400).replace(/\n/g,' | '));
    await p.keyboard.press('Escape');
    await p.click('[data-mv=bets]'); await p.waitForSelector('.mk .whybtn');
    const nm = await p.locator('.mk .whybtn').count();
    let allOpen = true;
    for (let i = 0; i < nm; i++) { await p.locator('.mk .whybtn').nth(i).click(); await p.waitForSelector('#why:not([hidden])'); const x = await p.locator('#whyb').innerText(); if (!/Model and bookmaker/.test(x) || /NaN|undefined/.test(x)) allOpen = false; await p.keyboard.press('Escape'); }
    ok(W+`every football market (${nm}) opens a panel with no NaN/undefined`, nm >= 6 && allOpen);
    // ---- a football player row in the match view ----
    await p.click('[data-mv=props]'); await p.waitForSelector('.prow .whybtn');
    await p.locator('.prow .whybtn').first().click(); await p.waitForSelector('#why:not([hidden])');
    const pt = await p.locator('#whyb').innerText();
    ok(W+'football player row opens its panel', /Last \d+ games against this line/.test(pt) && !/NaN|undefined/.test(pt), pt.slice(0,200).replace(/\n/g,' | '));
    await p.keyboard.press('Escape');
    // ---- the other sports open without errors ----
    for (const sp of ['nfl','cfb','tennis']) {
      await p.click(`button[data-sport=${sp}]`); await p.waitForTimeout(900); await p.click('button[data-tab=matches]').catch(()=>{}); await p.waitForTimeout(400);
      if (!(await p.locator('.mrow[data-open]').count())) { ok(W+`${sp}: no upcoming games to check`, true); continue; }
      await p.locator('.mrow[data-open]').first().click(); await p.waitForTimeout(500);
      const wb = p.locator('.dcard .whybtn, .mk .whybtn').first();
      if (!(await wb.count())) { ok(W+`${sp}: has a Why button`, false); continue; }
      await wb.click(); await p.waitForSelector('#why:not([hidden])');
      const x = await p.locator('#whyb').innerText(); ok(W+`${sp}: panel opens, recent form shown, no NaN/undefined`, /Recent form/.test(x) && !/NaN|undefined/.test(x), x.slice(0,120).replace(/\n/g,' | '));
      await p.keyboard.press('Escape');
    }
    ok(W+'no page errors', errs.length === 0, errs.join('|'));
  }
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
