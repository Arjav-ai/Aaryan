require('./_setup');
// After tapping Refresh: the page looks for new data, reloads when it arrives, and says so when it never does.
const { chromium } = require('playwright'); const fs = require('fs');
const URL = 'http://localhost:8765/index.html'; const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const BASE = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json', 'utf8'));
const FAKE = `window.claude={use:async n=>n==='mcp'?{callTool:async()=>({content:[],payload:{}})}:null};`;
async function page(b, tapAgoMin, genFn) {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs = []; p.loads = 0;
  p.on('pageerror', e => p.errs.push(String(e))); p.on('load', () => p.loads++);
  await p.addInitScript(FAKE + `try{if(!sessionStorage.getItem('seeded')){localStorage.setItem('propfinder-refresh',String(Date.now()-${tapAgoMin}*60000));sessionStorage.setItem('seeded','1')}}catch(e){}`);
  await p.route('**/predictions.json*', r => { const d = JSON.parse(JSON.stringify(BASE)); d.generated_at = genFn(); return r.fulfill({ json: d }); });
  await p.goto(URL); await p.waitForSelector('#list article.card'); await p.waitForTimeout(300); return p;
}
(async () => {
  const b = await chromium.launch();
  // 1. tapped 10 minutes ago, data is still from yesterday: the page says the refresh did not update anything
  let p = await page(b, 10, () => new Date(Date.now() - 20 * 3600e3).toISOString());
  let t = await p.locator('#rpanel').innerText();
  ok('a refresh that never arrived is reported (after 8 minutes)', /did not update the data/.test(t) && /bad/.test(await p.locator('#rpanel').getAttribute('class')), t);
  ok('and the button can be tapped again', !(await p.locator('#rbtn').isDisabled()));
  await p.context().close();
  // 2. tapped 2 minutes ago: waiting message, no false alarm
  p = await page(b, 2, () => new Date(Date.now() - 20 * 3600e3).toISOString());
  t = await p.locator('#rpanel').innerText();
  ok('while waiting it shows the progress board (reloads itself), no alarm', /reloads itself/.test(t) && !/did not update/.test(t), t);
  await p.context().close();
  // 3. tapped 2 minutes ago; the new data appears after the first load -> the page reloads itself once and shows it
  let n = 0; const newGen = new Date(Date.now() - 30e3).toISOString();
  p = await page(b, 2, () => (n++ === 0 ? new Date(Date.now() - 20 * 3600e3).toISOString() : newGen));
  const loads0 = p.loads; await p.waitForTimeout(33000);
  ok('when the new data arrives the page reloads itself', p.loads === loads0 + 1, `${loads0} -> ${p.loads}`);
  await p.waitForSelector('#list article.card'); await p.waitForTimeout(32000);
  ok('it reloads only once (no loop)', p.loads === loads0 + 1, String(p.loads));
  ok('no page errors', p.errs.length === 0, p.errs.join('|'));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
