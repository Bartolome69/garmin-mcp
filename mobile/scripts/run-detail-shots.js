#!/usr/bin/env node
// Side-by-side evidence for the Run Detail rebuild: the web app's run screen and the native
// Run Detail screen for the same synthetic run, at 390x844 and twice the pixel density, full length.
//
//   pwa-sharpener.png     native-sharpener.png     Tue 1 Dec Sharpener 4 x 1 km
//   pwa-easy.png          native-easy.png          the easy run
//
// Both sides draw the answer the server's run analysis wrote for the fixture
// (tests/fixtures/run_detail/<name>.expected.json, which tests/run_detail_test.py proves against the
// real route): the web app is served from garmin_mcp/app with that answer as the API's reply (as
// tests/app_run_detail_test.js does), and the native screen is the web export of the app with sample
// data, which opens `fixture-<name>` exactly as the server wrote it. The native shots are therefore
// a react-native-web export in Chromium, an approximation of a phone, not an Android device.
//
// Build the web export from a path with no hidden directory in it (Metro skips them, and the export
// then has no routes: "No routes found"; a git worktree under .claude/ is one):
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/run-detail-shots.js /tmp/web ../docs/native-app/screenshots/run-detail

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');

const WEB = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || '../docs/native-app/screenshots/run-detail');
const REPO = path.resolve(__dirname, '..', '..');
const PWA_DIR = path.join(REPO, 'garmin_mcp', 'app');
const FIX = path.join(REPO, 'tests', 'fixtures', 'run_detail');
const W = 390, H = 844;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json', '.webmanifest': 'application/json', '.svg': 'image/svg+xml' };
const CASES = [['sharpener', 'sharpener_4x1km'], ['easy', 'easy_run']];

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

async function pwaShot(browser, base, name, file) {
  const run = answer(name);
  const ctx = await browser.newContext({ viewport: { width: W, height: H }, serviceWorkers: 'block', deviceScaleFactor: 2, colorScheme: 'light' });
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
  await page.clock.install({ time: new Date('2026-12-01T08:30:00Z') });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await page.goto(`${base}/app/#/run/${run.activity_id}?from=plan`);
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
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 2, colorScheme: 'light', timezoneId: 'UTC' });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  // The sample is dated from the device's clock; fix the date to the run's day.
  await page.clock.setFixedTime(new Date('2026-12-01T10:00:00Z'));
  await page.goto(`${base}/plan/run/fixture-${name}`);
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
      found.push(...await pwaShot(browser, 'http://localhost', name, path.join(OUT, `pwa-${short}.png`)));
      found.push(...await nativeShot(browser, `http://localhost:${native.address().port}`, name, path.join(OUT, `native-${short}.png`)));
      console.log(`  wrote pwa-${short}.png and native-${short}.png`);
    }
  } finally {
    await browser.close();
    native.close();
  }
  found.forEach((f) => console.log(`  PROBLEM  ${f}`));
  process.exit(found.length ? 1 : 0);
})();
