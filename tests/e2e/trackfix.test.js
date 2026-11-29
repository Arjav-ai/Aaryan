require('./_setup');
const { chromium } = require('playwright');
const fs = require('fs');
const URL = 'http://localhost:8765/index.html';
const R = []; const ok = (n, c, x='') => R.push([c?'PASS':'FAIL', n, x]);
const NBA = JSON.parse(fs.readFileSync('/home/user/aaryan/data/predictions.json','utf8'));
const now = Date.now(); const G0 = NBA.games[0];
const N2 = JSON.parse(JSON.stringify(NBA)); N2.games.forEach((g,i)=>{ g.start = new Date(now + (i===0 ? -3600e3 : 86400e3 + i*3600e3)).toISOString(); }); N2.generated_at = new Date(now-600e3).toISOString();
const game = (extra={}) => Object.assign({ sport:'nba', league:'nba', league_name:'NBA', id:G0.id, start:new Date(now-3600e3).toISOString(), state:'in', detail:'Q3 5:00', clock:'5:00', period:3, f:0.6, home_id:'1', away_id:'2', home_code:G0.home, away_code:G0.away, home:G0.home_name, away:G0.away_name, home_score:70, away_score:65 }, extra);
const doc = (ageSec, tracking) => ({ generated_at: new Date(Date.now()-ageSec*1000).toISOString(), ...(tracking ? { tracking_until: new Date(Date.now()+3600e3).toISOString() } : {}), games: [game()] });
// fake claude: mcp callTool (can fail), db whose push never fires (get returns whatever window.__doc holds)
const FAKE = (fail) => `window.__PF_POLL_MS=400; window.__calls=[]; window.__doc=null;
 window.claude={use:async n=>{
  if(n==='mcp') return {callTool:async(s,t,a)=>{window.__calls.push([s,t,a]); ${fail?`throw {code:'${fail}'};`:'return {};'}}};
  if(n==='user') return {id:async()=>'u1'};
  if(n==='db') return {doc:p=>({get:async()=>window.__doc?{exists:true,data:()=>window.__doc}:{exists:false,data:()=>({})},set:async()=>{},onSnapshot:()=>()=>{}})};
  return null; }};`;
async function open(b, { fail, live, seed } = {}) {
  const ctx = await b.newContext({ viewport: { width: 390, height: 844 } }); const p = await ctx.newPage(); p.errs=[];
  p.on('pageerror', e => p.errs.push(String(e))); p.on('console', m => { if (m.type()==='error' && !/Failed to load resource/.test(m.text())) p.errs.push(m.text()); });
  await p.addInitScript(FAKE(fail)); if (seed) await p.addInitScript(seed);
  await p.route('**/predictions.json', r => r.fulfill({ json: N2 }));
  await p.route('**/live.json*', r => r.fulfill({ json: live || { generated_at: new Date(now-1800e3).toISOString(), games: [game()] } }));
  await p.goto(URL); await p.waitForSelector('.card, .mrow'); await p.click('[data-tab=matches]'); await p.waitForSelector('[data-live]'); return p;
}
(async () => {
  const b = await chromium.launch();
  // 1. tap from the Games screen: feedback appears right away and the run is requested once
  let p = await open(b);
  const btn = p.locator('[data-lv=track]').first();
  ok('the Keep scores live button is offered on Games and enabled', await btn.isEnabled());
  await btn.click(); await p.waitForTimeout(400);
  const calls = await p.evaluate(()=>window.__calls);
  ok('it requests the tracking task once', calls.length===1 && calls[0][1]==='fire_trigger' && calls[0][2].trigger_id==='trig_0158WZiXw3yghvKLSPm1eBCA', JSON.stringify(calls));
  ok('a message on the Games screen says tracking was requested and when to expect the first update', await p.locator('#lpanel').isVisible() && /requested at/.test(await p.locator('#lpanel').innerText()), await p.locator('#lpanel').innerText());
  ok('the button is not offered again while waiting', (await p.locator('[data-lv=track]').count())===0 || await p.locator('[data-lv=track]').first().isDisabled());
  // the push is silent but the page asks for the document itself and picks up the newer scores
  await p.evaluate(() => { window.__doc = { generated_at: new Date().toISOString(), tracking_until: new Date(Date.now()+3600e3).toISOString(), games: [Object.assign({}, { sport:'nba', league_name:'NBA', id:'%G%', start:new Date().toISOString(), state:'in', detail:'Q3 4:00', clock:'4:00', period:3, f:0.62, home_code:'X', away_code:'Y', home:'Home', away:'Away', home_score:77, away_score:70 })] }; });
  await p.evaluate(id => { window.__doc.games[0].id = id; }, G0.id);
  await p.waitForTimeout(2500);
  const txt = await p.locator('#list').innerText();
  ok('without any push, polling brings in the newer score (77) and shows tracking on', /77/.test(txt) && /tracking on/.test(txt), txt.slice(0,160).replace(/\n/g,' | '));
  await p.waitForTimeout(3500);
  ok('the "requested" message goes away once the first update has arrived', await p.locator('#lpanel').isHidden());
  ok('no page errors', p.errs.length===0, p.errs.join('|'));
  await p.close();
  // 2. permission refused / connector missing: the message shows on the Games screen, not only on Live
  p = await open(b, { fail: 'approval_required' });
  await p.locator('[data-lv=track]').first().click(); await p.waitForTimeout(500);
  ok('a refused request says why, on the Games screen', await p.locator('#lpanel').isVisible() && /permission/i.test(await p.locator('#lpanel').innerText()), await p.locator('#lpanel').innerText());
  ok('and the button can be tried again', await p.locator('[data-lv=track]').first().isEnabled());
  await p.close();
  // 3. a run that stopped without switching itself off no longer pretends tracking is on
  const stale = { generated_at: new Date(now-20*60e3).toISOString(), tracking_until: new Date(now+3600e3).toISOString(), games: [game()] };
  p = await open(b, { live: stale });
  ok('stale "tracking on" (last update 20 minutes ago) offers the button again', (await p.locator('[data-lv=track]').count())>=1 && !/tracking on/.test(await p.locator('#list').innerText()), (await p.locator('#list').innerText()).slice(0,140).replace(/\n/g,' | '));
  await p.close();
  // 4. fresh tracking really on
  const fresh = { generated_at: new Date(now-30e3).toISOString(), tracking_until: new Date(now+3600e3).toISOString(), games: [game()] };
  p = await open(b, { live: fresh });
  ok('fresh tracking shows "tracking on" and hides the start button', /tracking on/.test(await p.locator('#list').innerText()) && (await p.locator('[data-lv=track]').count())===0);
  // 5. nothing requested after a long time: the panel tells the truth
  p.on('dialog', d => d.dismiss());
  await p.close();
  p = await open(b, { seed: `localStorage.setItem('propfinder-track', String(Date.now()-6*60000));` });
  await p.waitForTimeout(3500);
  ok('six minutes after a request with no update, the page says no update has arrived and allows another try', /No update has arrived/.test(await p.locator('#lpanel').innerText()) && (await p.locator('[data-lv=track]').first().isEnabled()), await p.locator('#lpanel').innerText().catch(()=>''));
  await b.close();
  R.forEach(r => console.log(r.join(' | '))); const f = R.filter(r=>r[0]==='FAIL').length; console.log(`${R.length-f} passed, ${f} failed`);
})().catch(e => { console.log('CRASH', e); process.exit(1); });
