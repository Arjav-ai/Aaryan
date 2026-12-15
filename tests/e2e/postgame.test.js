require('./_setup');
// Match report: opens from finished games, numbers match postgame.json, reads well on a phone.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const PG = JSON.parse(fs.readFileSync('/home/user/aaryan/data/postgame.json','utf8')).games;
const SHOT = process.env.SHOT;
(async () => {
  const b = await chromium.launch();
  for (const [w,h] of [[390,844],[1280,860]]) {
    const p = await (await b.newContext({ viewport: { width: w, height: h } })).newPage(); const errs = [];
    p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    const W = `[${w}px] `;
    for (const sp of ['football','nba','nfl','tennis']) {
      const keys = Object.keys(PG).filter(k => k.startsWith(sp+'|'));
      if (!keys.length) { ok(W+sp+': has reports', false); continue; }
      // the Juventus game for football, else the newest report with players
      let k = sp === 'football' && PG['football|401874783'] ? 'football|401874783' : keys.filter(k => PG[k].players.length || sp==='tennis').sort((a,b)=>PG[b].date<PG[a].date?-1:1)[0];
      const G = PG[k], key = k.slice(sp.length+1);
      await p.click(`[data-sport=${sp}]`); await p.waitForTimeout(700);
      await p.click('[data-tab=matches]'); await p.waitForSelector('.daystrip');
      await p.click(`[data-pday="${G.date}"]`); await p.waitForTimeout(900);
      const btn = p.locator(`[data-why="r|${sp}|${key}"]`);
      ok(W+sp+': finished game shows a Match report button', await btn.count() === 1, k);
      if (!await btn.count()) continue;
      await btn.click(); await p.waitForSelector('#why:not([hidden])'); await p.waitForTimeout(300);
      const t = await p.locator('#whyb').innerText();
      const first = (sp==='football'||sp==='tennis') ? ['hs','as'] : ['as','hs'];
      ok(W+sp+': final score', t.includes(`${G[first[0]]}–${G[first[1]]}`), t.slice(0,120).replace(/\n/g,' | '));
      ok(W+sp+': headline', !G.headline || t.includes(G.headline));
      const nq = G.xa ? G.xa.quality.length : 0;
      ok(W+sp+': every stat row shown', (await p.locator('#whyb .pgs').count()) === G.stats.length + nq, `${await p.locator('#whyb .pgs').count()} vs ${G.stats.length}+${nq}`);
      if (sp === 'football') {
        const X = G.xa;
        ok(W+'football: has shot analysis', !!X);
        if (X) {
          const st = await p.locator('#whyb .pgst').innerText();
          const flat = s => s.replace(/\s+/g, ' ').trim();
          ok(W+'football: every story line shown', X.story.every(l => flat(st).includes(flat(l.replace(/^(\d+'(?:\+\d+')?): /, '$1 ')))), X.story.find(l => !flat(st).includes(flat(l.replace(/^(\d+'(?:\+\d+')?): /, '$1 ')))) || '');
          ok(W+'football: key moments get their own line', (await p.locator('#whyb .pgst p.ev').count()) === X.story.filter(l => /^\d+'/.test(l)).length);
          ok(W+'football: result-from-chances bar adds to 100%', Math.abs(X.fair.home + X.fair.draw + X.fair.away - 1) < 0.01 && (await p.locator('#whyb .pgfair i').count()) === 3);
          ok(W+'football: xG totals shown', t.includes(X.xg.home.toFixed(2)) && t.includes(X.xg.away.toFixed(2)));
          const svg = await p.locator('#whyb svg.pgx').boundingBox();
          ok(W+'football: chance timeline drawn and fits', svg && svg.width > 250 && svg.width <= w, JSON.stringify(svg));
          const goalsDrawn = await p.locator('#whyb svg.pgx circle').count();
          ok(W+'football: one marker per goal on the timeline', goalsDrawn === X.timeline.filter(s => s[3] === 'g').length + X.own.length, `${goalsDrawn}`);
          ok(W+'football: biggest chances listed', (await p.locator('#whyb .pgtr').count()) === X.top.length);
          ok(W+'football: goalkeepers named', ['home','away'].every(sd => !X.gk[sd].name || t.includes(X.gk[sd].name)));
          ok(W+'football: chance creators table', [...X.players.home, ...X.players.away].every(r => t.includes(r[0])));
          const cells = await p.locator('#whyb .pgpt').first().locator('span').allInnerTexts();
          const r0 = X.players.home[0] || X.players.away[0];
          ok(W+'football: chance creators show shots on target', cells.slice(0,7).join('|').replace(/\n/g,' ') === 'Player|Shots|On target|Goals|xG|Key passes|xA' && cells[9] === String(r0[2]), cells.slice(0,10).join('|'));
          const ov = await p.evaluate(() => [...document.querySelectorAll('#whyb .pgpt span')].some(e => e.scrollWidth > e.clientWidth + 1));
          ok(W+'football: chance creators table fits', !ov);
          const h4 = await p.locator('#whyb h4').allInnerTexts();
          ok(W+'football: story comes first', h4[0] === 'How the match went', h4.slice(0,3).join(' / '));
        }
      }
      const rs = [...G.team.home.reasons, ...G.team.away.reasons];
      ok(W+sp+': team reasons shown', rs.every(r => t.includes(r)), rs.find(r => !t.includes(r)) || '');
      ok(W+sp+': players and their reasons shown', G.players.every(pl => t.includes(pl.name) && pl.reasons.every(r => t.includes(r))));
      ok(W+sp+': no NaN/undefined', !/NaN|undefined/.test(t));
      const sw = await p.evaluate(() => { const s = document.querySelector('#whyb'); return [s.scrollWidth, s.clientWidth, document.documentElement.scrollWidth, innerWidth]; });
      ok(W+sp+': no sideways scroll', sw[0] <= sw[1] + 1 && sw[2] <= sw[3] + 1, JSON.stringify(sw));
      if (SHOT && sp === 'football') await p.locator('.whysheet').screenshot({ path: `${SHOT}/report_${w}.png` });
      await p.keyboard.press('Escape'); await p.waitForTimeout(200);
      ok(W+sp+': closes', await p.locator('#why').isHidden());
      await p.click('[data-pday=""]'); await p.waitForTimeout(300);
    }
    ok(W+'no page errors', !errs.length, errs.join(' | '));
    await p.close();
  }
  await b.close();
  R.forEach(r => console.log(r[0], r[1], r[2] ? '-- ' + r[2] : ''));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
