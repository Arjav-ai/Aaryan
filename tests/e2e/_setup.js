// Required first by every end-to-end test: each new browser context behaves like a returning user
// (intro already dismissed, "More filters" panel open, last visit ended on Most probable) so the tests can reach every control directly.
// A test that wants the first-visit experience passes { firstVisit: true } as a context option.
const { chromium } = require('playwright');
const launch = chromium.launch.bind(chromium);
chromium.launch = async (o) => {
  const b = await launch(o); const nc = b.newContext.bind(b);
  b.newContext = async (opts = {}) => {
    const { firstVisit, realCalibration, motion, ...rest } = opts;
    // page transitions update the page a frame after a tap; tests read it straight away, so they run with reduced motion
    // (the page then switches instantly, as it does for people with that setting). transitions.test.js runs with motion.
    const c = await nc(motion ? rest : { reducedMotion: 'reduce', ...rest });
    // tests check the page's maths against the raw model; the live recalibration file would shift it (tests/e2e/recal.test.js
    // covers that). A page-level route in a test still wins over this one.
    if (!realCalibration) await c.route('**/calibration.json*', r => r.fulfill({ json: { sports: {} } }));   // an empty file, not a 404: some tests count console errors
    if (!firstVisit) await c.addInitScript(() => { try { localStorage.setItem('propfinder-intro-seen', '1'); localStorage.setItem('propfinder-filters-open', '1'); if (!localStorage.getItem('propfinder-v1')) localStorage.setItem('propfinder-v1', JSON.stringify({ tab: 'probable' })); } catch (e) {} });
    return c;
  };
  return b;
};
