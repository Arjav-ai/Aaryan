require('./_setup');
// Line-up check "button to progress" transition: the button becomes a progress bar that fills while Claude searches,
// completes with "Line-ups found", then turns into the result card; Stop and errors turn it back into a button.
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const fake = (mode) => {
  const s = function () { return Promise.reject({ code: 'invalid_request' }); };
  s.limits = async () => ({ maxPromptBytes: 262144, webSearch: true });
  s.json = (prompt, opts) => { window.__called = true; return new Promise((res, rej) => {
    if (opts.signal) opts.signal.addEventListener('abort', () => rej({ code: 'cancelled' }));
    if (mode === 'appcancel') { setTimeout(() => rej({ code: 'cancelled' }), 400); return; }
    setTimeout(() => mode === 'fail' ? rej({ code: 'rate_limited' }) : res(JSON.parse(JSON.stringify(window.__LUANS))), mode === 'slow' ? 60000 : 3200);
  }); };
  const sv = document.startViewTransition; if (sv) document.startViewTransition = function (f) { if (document.documentElement.classList.length === 0 && !window.__navvt) window.__vt = (window.__vt || 0) + 1; return sv.call(document, f); };
  window.claude = { use: async n => n === 'sample' ? s : null };
};
const clipR = async p => p.evaluate(() => { const f = document.querySelector('.luprog .lufill'); if (!f) return null; const c = f.style.clipPath; if (/^inset\(0(px)? round/.test(c)) return 0; const m = /inset\(0(?:px)? ([\d.]+)%/.exec(c); return m ? +m[1] : null; });
(async () => {
  const b = await chromium.launch();
  const now = new Date().toISOString();
  const D = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions_soccer.json', 'utf8'));
  const g = D.games.find(x => x.start > now && D.players.filter(p => p.game === x.id && p.stats.shots).length >= 6);
  const ps = D.players.filter(p => p.game === g.id && p.stats.shots);
  const ans = { official: true, summary: 'XIs named.', players: { [ps[0].name]: 'start' }, sources: [] };
  async function open(mode, w = 390) {
    const ctx = await b.newContext({ viewport: { width: w, height: 844 } });
    await ctx.addInitScript(fake, mode); await ctx.addInitScript(a => { window.__LUANS = a; }, ans);
    const p = await ctx.newPage(); p.errs = []; p.on('pageerror', e => p.errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    await p.click('[data-sport=football]'); await p.waitForTimeout(700);
    await p.click('[data-tab=matches]'); await p.waitForTimeout(400);
    await p.locator(`.mrow[data-open="${g.id}"]`).click(); await p.waitForTimeout(700);
    return p;
  }
  // success path
  {
    const p = await open('ok');
    ok('button is marked for the morph', (await p.locator('[data-lu=go]').getAttribute('data-lum')) === '1');
    await p.evaluate(() => { window.__called = false; document.querySelector('[data-lu=go]').click(); window.__sync = window.__called; });
    await p.waitForTimeout(150);
    const bar = p.locator('.luprog');
    ok('button turns into a progress bar', (await bar.count()) === 1 && (await p.locator('[data-lu=go]').count()) === 0);
    ok('bar is marked for the morph and is a progressbar', (await bar.getAttribute('data-lum')) === '1' && (await bar.getAttribute('role')) === 'progressbar');
    ok('the search starts straight from the tap (no waiting for a transition)', await p.evaluate(() => window.__sync === true));
    ok('Stop is offered while searching', (await p.locator('[data-lu=stop]').count()) === 1);
    const r0 = await clipR(p); await p.waitForTimeout(2100); const r1 = await clipR(p);
    ok('bar fills over time', r0 != null && r1 != null && r1 < r0 - 2, `${r0} -> ${r1}`);
    const lab = await p.locator('.luprog > .lulab').innerText();
    ok('label says what is happening and counts seconds', /Looking for the starting XIs|Starting the search/.test(lab) && /\ds/.test(lab), lab);
    ok('only one element is marked for the morph', (await p.locator('[data-lum]').count()) === 1);
    ok('no page transition is used (no header or card flicker)', await p.evaluate(() => !window.__vt));
    await p.waitForSelector('.luprog.fin', { timeout: 4000 });
    ok('on success the bar completes with "Line-ups found"', (await p.locator('.luprog.fin').innerText()).includes('Line-ups found'));
    await p.waitForTimeout(250);
    const r2 = await clipR(p);
    ok('bar fills to 100%', r2 === 0, String(r2));
    await p.waitForSelector('.lucard.on', { timeout: 3000 });
    ok('then the result card replaces the bar', (await p.locator('.luprog').count()) === 0 && (await p.locator('[data-lu=off]').count()) === 1);
    ok('result button is marked, Check again is not', (await p.locator('[data-lu=off]').getAttribute('data-lum')) === '1' && (await p.locator('[data-lu=go2]').getAttribute('data-lum')) === null);
    await p.click('[data-lu=go2]'); await p.waitForTimeout(150);
    ok('Check again also becomes the bar', (await p.locator('.luprog').count()) === 1);
    await p.waitForSelector('.lucard.on', { timeout: 6000 });
    ok('success path: no page errors', p.errs.length === 0, p.errs.join(' | '));
    await p.context().close();
  }
  // stop
  {
    const p = await open('slow');
    await p.click('[data-lu=go]'); await p.waitForTimeout(1200);
    await p.click('[data-lu=stop]'); await p.waitForTimeout(700);
    ok('Stop turns the bar back into the button', (await p.locator('.luprog').count()) === 0 && (await p.locator('[data-lu=go]').count()) === 1);
    await p.waitForTimeout(1500);
    ok('timer stops after Stop (no bar comes back)', (await p.locator('.luprog').count()) === 0);
    ok('stop path: no page errors', p.errs.length === 0, p.errs.join(' | '));
    await p.context().close();
  }
  // error
  {
    const p = await open('fail');
    await p.click('[data-lu=go]'); await p.waitForSelector('.lucard.bad', { timeout: 6000 });
    ok('an error turns the bar into "Try again"', (await p.locator('.luprog').count()) === 0 && (await p.locator('.lucard.bad [data-lu=go]').innerText()) === 'Try again');
    ok('error path: no page errors', p.errs.length === 0, p.errs.join(' | '));
    await p.context().close();
  }
  // the app cancels the search (not the user): show a message instead of silently going back
  {
    const p = await open('appcancel');
    await p.click('[data-lu=go]'); await p.waitForSelector('.lucard.bad', { timeout: 4000 });
    ok('a search cancelled by the app explains itself', (await p.locator('.lucard.bad').innerText()).includes('stopped before it finished'));
    ok('app-cancel path: no page errors', p.errs.length === 0, p.errs.join(' | '));
    await p.context().close();
  }
  // reduced motion + narrow phone: still works, no sideways scroll
  {
    const ctx = await b.newContext({ viewport: { width: 360, height: 780 }, reducedMotion: 'reduce' });
    await ctx.addInitScript(fake, 'ok'); await ctx.addInitScript(a => { window.__LUANS = a; }, ans);
    const p = await ctx.newPage(); const errs = []; p.on('pageerror', e => errs.push(String(e)));
    await p.goto(URL); await p.waitForTimeout(800);
    await p.click('[data-sport=football]'); await p.waitForTimeout(700); await p.click('[data-tab=matches]'); await p.waitForTimeout(400);
    await p.locator(`.mrow[data-open="${g.id}"]`).click(); await p.waitForTimeout(500);
    await p.click('[data-lu=go]'); await p.waitForTimeout(400);
    ok('reduced motion: bar still shows', (await p.locator('.luprog').count()) === 1);
    ok('360px: no sideways scroll with the bar', await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await p.screenshot({ path: '/tmp/claude-0/-home-user/8327343e-7cbc-5529-bdb7-c6d8f301b0e1/scratchpad/luprog.png' });
    await p.waitForSelector('.lucard.on', { timeout: 6000 });
    ok('reduced motion: finishes', true);
    ok('reduced motion: no page errors', errs.length === 0, errs.join(' | '));
  }
  await b.close();
  R.forEach(r => console.log(r.join(' ')));
  const f = R.filter(r => r[0] === 'FAIL').length; console.log(`${R.length - f} passed, ${f} failed`); process.exit(f ? 1 : 0);
})();
