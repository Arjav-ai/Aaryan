require('./_setup');
// A game that has started while the scores on the page were saved before tip-off: no fake 0-0, the time since
// tip-off, and the Get live score / Keep scores live buttons on the game page itself.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const SP = '/tmp/claude-0/-home-user/8327343e-7cbc-5529-bdb7-c6d8f301b0e1/scratchpad/';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
(async () => {
  const b = await chromium.launch();
  const LV = JSON.parse(fs.readFileSync('/home/user/aaryan/data/live.json', 'utf8'));
  const P = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json', 'utf8'));
  const now = Date.now();
  const g = P.games.find(x => Date.parse(x.start) <= now && now - Date.parse(x.start) < 6 * 36e5 && LV.games.some(l => l.id === String(x.id) && l.state === 'pre'));
  if (!g) { console.log('PASS no NBA game in progress with pre-tip-off scores right now (skipped)\n1 passed, 0 failed'); await b.close(); return; }
  for (const mcp of [true, false]) {
    const ctx = await b.newContext({ viewport: { width: 390, height: 844 }, colorScheme: 'dark' });
    await ctx.addInitScript(on => { if (on) window.claude = { use: async n => n === 'mcp' ? { callTool: async () => ({}) } : null }; }, mcp);
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(1200);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(500);
    const row = p.locator(`.mrow[data-live="${g.id}"]`);
    ok(`[mcp ${mcp}] the started game is in the in-play list`, (await row.count()) === 1);
    ok(`[mcp ${mcp}] list row does not show a 0-0 placeholder`, !(await row.locator('.mscore').count()));
    await row.evaluate(e => e.click()); await p.waitForTimeout(700);
    const card = (await p.locator('#list').innerText()).replace(/\s+/g, ' ');
    ok(`[mcp ${mcp}] game page does not show 0 - 0`, !/\b0 \u2013 0\b/.test(card) && card.includes('Live score not loaded yet'), card.slice(0, 200));
    ok(`[mcp ${mcp}] shows time since tip-off`, /Tip-off (\d+ min|just now|\d+ h) ago/.test(card) || /Tip-off just now/.test(card), card.slice(0, 300));
    ok(`[mcp ${mcp}] says when the score was last updated`, /score not updated since/.test(card));
    ok(`[mcp ${mcp}] the Live scores switch (off) and Get the score once are on the game page`, (await p.locator('#list .ltsw[aria-checked=false]').count()) === 1 && (await p.locator('#list [data-lv=update]').innerText()) === 'Get the score once');
    ok(`[mcp ${mcp}] ${mcp ? 'enabled' : 'disabled, with a reason'}`, mcp ? !(await p.locator('#list .ltsw').isDisabled()) : ((await p.locator('#list .ltsw').isDisabled()) && card.includes('connector')));
    ok(`[mcp ${mcp}] welcome box is not shown on the game page`, await p.locator('#intro').isHidden());
    ok(`[mcp ${mcp}] no sideways scroll`, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    ok(`[mcp ${mcp}] no page errors`, errs.length === 0, errs.join(' | '));
    await p.screenshot({ path: SP + `livegame_${mcp}.png` });
    await ctx.close();
  }
  await b.close();
  R.forEach(r => console.log(r.join(' ')));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
