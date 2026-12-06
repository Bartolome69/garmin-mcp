#!/usr/bin/env node
// Before/after evidence for the race result: the web app's run screen (light and dark) and the native Run Detail
// for the same synthetic runs, 411x923 at twice the pixel density, full length.
//
//   <prefix>-pwa-<case>-<light|dark>.png     <prefix>-native-<case>.png     (native is dark only: the app has no light theme)
//   cases: battersea (a race, 1:25 goal, a PB-free negative split), nogoal, blowup, easy (not a race: unchanged)
//
// Both sides draw the answer the server's run analysis wrote for the fixture (tests/fixtures/run_detail/<name>.expected.json),
// and the native side is the web export of the fixture build opened with ?insets=pixel: a react-native-web export in
// Chromium, an approximation of a phone, not a device. "Before" is the same script run on a checkout of origin/main
// with the same worlds, so the only difference is the code.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/race-shots.js /tmp/web <outdir> <prefix> [repo root, default this one]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');

const WEB = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || '../.github/pr-assets/race-result');
const PREFIX = process.argv[4] || 'after';
const REPO = path.resolve(process.argv[5] || path.join(__dirname, '..', '..'));
const PWA_DIR = path.join(REPO, 'garmin_mcp', 'app');
const FIX = path.join(REPO, 'tests', 'fixtures', 'run_detail');
const W = 411, H = 923;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json', '.webmanifest': 'application/json', '.svg': 'image/svg+xml' };
const CASES = [['battersea', 'race_battersea_half'], ['nogoal', 'race_no_goal'], ['blowup', 'race_blowup'], ['easy', 'easy_run']];
const answerNow = (name) => JSON.parse(fs.readFileSync(path.join(FIX, `${name}.json`), 'utf8')).now;
const answer = (name) => JSON.parse(fs.readFileSync(path.join(FIX, `${name}.expected.json`), 'utf8'));

function serveStatic(root) {
  return new Promise((ok) => {
    const server = http.createServer((req, res) => {
      const url = decodeURIComponent(req.url.split('?')[0]);
      let file = path.join(root, url);
      if (!file.startsWith(root) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(root, 'index.html');
      res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream' });
      fs.createReadStream(file).pipe(res);
    });
    server.listen(0, () => ok(server));
  });
}

// What must not be on a finished screen.
function problems(label, text) {
  const bad = [];
  if (/\bNaN\b|undefined|\[object|null\b/.test(text)) bad.push('NaN/undefined/null text');
  if (/(^|\s)0:00(\s|$)/.test(text) && /no_hr|missed/.test(label)) bad.push('0:00 for missing data');
  return bad.map((b) => `${label}: ${b}`);
}

async function pwaShot(browser, base, name, file, scheme) {
  const run = answer(name);
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, serviceWorkers: 'block', deviceScaleFactor: 2, colorScheme: scheme });
  await ctx.addInitScript(() => { localStorage.setItem('daash.access', 'x'); localStorage.setItem('daash.refresh', 'y'); });
  await ctx.route('**/*', async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== 'localhost') return r.fulfill({ status: 200, body: '' });
    if (u.pathname === '/app/api/event') return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith('/app/api/')) {
      if (u.pathname === `/app/api/run/${run.activity_id}`) return r.fulfill({ json: run });
      return r.fulfill({ json: { error: 'not in this shot' } });
    }
    const fp = path.join(PWA_DIR, u.pathname.replace(/^\/app\/?/, '') || 'index.html');
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || 'application/octet-stream' });
    return r.fulfill({ status: 404, body: '' });
  });
  const page = await ctx.newPage();
  await page.clock.install({ time: new Date(run.now_for_shot || '2026-12-07T08:30:00Z') });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/app/#/run/${run.activity_id}`);
  await page.waitForSelector('.verdict');
  await page.waitForTimeout(600);
  const text = await page.evaluate(() => document.body.innerText);
  // A tall viewport rather than a full-page capture, so the fixed tab bar stays at the foot of the screen instead of landing mid-page.
  const total = await page.evaluate(() => Math.max(document.documentElement.scrollHeight, document.body.scrollHeight));
  await page.setViewportSize({ width: W, height: Math.max(H, total) });
  await page.waitForTimeout(500);
  await page.screenshot({ path: file });
  await ctx.close();
  return [...errors.map((e) => `pwa ${name}: page error ${e}`), ...problems(`pwa ${name}`, text)];
}

async function nativeShot(browser, base, name, file) {
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 2, colorScheme: 'dark', timezoneId: 'UTC' });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  // The sample is dated from the device's clock; fix the date to the run's day.
  await page.clock.setFixedTime(new Date(answerNow(name)));
  await page.goto(`${base}/plan/run/fixture-${name}?insets=pixel`);
  await page.waitForSelector('[data-testid="verdict"]', { timeout: 20000 });
  await page.waitForTimeout(800);
  // The screen scrolls inside its own view: grow the viewport by what is hidden so one capture shows all of it.
  const hidden = await page.evaluate(() => {
    const el = Array.from(document.querySelectorAll('[data-testid="run"]')).filter((e) => e.getBoundingClientRect().width > 0).pop();
    return el ? Math.max(0, el.scrollHeight - el.clientHeight) : 0;
  });
  await page.setViewportSize({ width: W, height: H + hidden });
  await page.waitForTimeout(500);
  const text = await page.evaluate(() => document.body.innerText);
  await page.screenshot({ path: file });
  await page.close();
  return [...errors.map((e) => `native ${name}: page error ${e}`), ...problems(`native ${name}`, text)];
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const native = await serveStatic(WEB);
  const browser = await chromium.launch();
  const found = [];  // the web app is served by the browser's own routing (every request is answered in pwaShot)
  try {
    for (const [short, name] of CASES) {
      for (const scheme of ['light', 'dark']) {
        found.push(...await pwaShot(browser, 'http://localhost', name, path.join(OUT, `${PREFIX}-pwa-${short}-${scheme}.png`), scheme));
      }
      found.push(...await nativeShot(browser, `http://localhost:${native.address().port}`, name, path.join(OUT, `${PREFIX}-native-${short}.png`)));
      console.log(`  wrote ${PREFIX} pwa (light, dark) and native for ${short}`);
    }
  } finally {
    await browser.close();
    native.close();
  }
  found.forEach((f) => console.log(`  PROBLEM  ${f}`));
  process.exit(found.length ? 1 : 0);
})();
