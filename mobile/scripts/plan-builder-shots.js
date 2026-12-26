#!/usr/bin/env node
// Screenshots of the plan builder for a pull request, from a web export of the app in fixture mode (the sample runner,
// synthetic): each step, the start sheet, the preview, the send and Change this plan. Then a check that nothing on any
// of them is wider than the screen.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/plan-builder-shots.js /tmp/web docs/native-app/screenshots/plan-builder
//
// <name>-390.png (390x844) and <name>-360.png (360x800), dark, device scale 2, the page's date pinned (pin-day.js).
// The web build shows a form sheet as a card and draws no icons (no SF Symbols).

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'shots');
const SIZES = { 390: 844, 360: 800 };
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

const sel = (id) => `[data-testid="${id}"]`;
/** The topmost of a control: the steps under this one are still in the page. */
const top = (page, id) => page.locator(sel(id)).filter({ visible: true }).last();
const tap = async (page, id) => { await top(page, id).dispatchEvent('click'); await page.waitForTimeout(700); };
const at = (id) => async (page) => { await top(page, id).waitFor({ timeout: 10000 }); };
const STEPS = [['2', 'Looks right'], ['3', 'Looks right'], ['4', 'Looks right'], ['5', 'Continue'], ['6', 'Continue'], ['7', 'Continue']];
/** From step 1 on to `step`, by its own buttons. */
const to = (step) => async (page) => {
  await at('build-1')(page);
  for (const [n, label] of STEPS) {
    if (n === '5') await at('build-amount-build')(page);
    await tap(page, `button-${label}`);
    await at(`build-${n}`)(page);
    if (n === step) return;
  }
};
const steps = (...all) => async (page) => { for (const s of all) await s(page); };
const press = (id) => (page) => tap(page, id);

const SHOTS = [
  { name: '1-your-running', url: '/build?from=plan', step: at('build-1'), grow: true },
  { name: '2-races', url: '/build', step: to('2'), grow: true },
  { name: '3-days-and-start', url: '/build', step: to('3'), grow: true },
  { name: '3-start-sheet', url: '/build', step: steps(to('3'), press('build-start'), at('build-start-sheet')) },
  { name: '4-how-much', url: '/build', step: to('4'), grow: true },
  { name: '5-injuries', url: '/build', step: to('5'), grow: true },
  { name: '6-style', url: '/build', step: to('6'), grow: true },
  { name: '7-your-plan', url: '/build', step: steps(to('7'), press('build-adult')), grow: true },
  { name: '7-your-plan-replacing', url: '/build?replace=1&from=change', step: to('7') },
  { name: '8-sending', url: '/build', step: steps(to('7'), press('build-adult'), press('button-Put it on my Garmin'), at('build-sending')) },
  { name: '9-done', url: '/build', step: steps(to('7'), press('build-adult'), press('button-Put it on my Garmin'), at('build-done')) },
  { name: 'add-a-race', url: '/build', step: steps(to('2'), press('button-Add a race'), at('build-race-sheet')) },
  { name: 'my-numbers', url: '/build', step: steps(at('build-1'), press('button-Change'), at('build-numbers-sheet')) },
  { name: 'change-this-plan', url: '/plan/life', step: at('plan-rebuild') },
];

function serve() {
  return new Promise((ok) => {
    const server = http.createServer((req, res) => {
      const url = decodeURIComponent(req.url.split('?')[0]);
      let file = path.join(ROOT, url);
      if (!file.startsWith(ROOT) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(ROOT, 'index.html');
      res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream' });
      fs.createReadStream(file).pipe(res);
    });
    server.listen(0, () => ok(server));
  });
}

/** Grow the viewport by what the screen's scroll views hide, so one capture holds the whole of a step. */
async function grow(page) {
  for (let i = 0; i < 2; i++) {
    const hidden = await page.evaluate(() => {
      let most = 0;
      for (const e of document.querySelectorAll('*')) {
        const r = e.getBoundingClientRect();
        if (!r.width || r.right <= 0 || r.left >= innerWidth) continue;
        if (!/auto|scroll/.test(getComputedStyle(e).overflowY)) continue;
        most = Math.max(most, e.scrollHeight - e.clientHeight);
      }
      return most;
    });
    if (hidden <= 2) return;
    const vp = page.viewportSize();
    await page.setViewportSize({ width: vp.width, height: Math.min(vp.height + hidden, 6000) });
    await page.waitForTimeout(500);
  }
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const written = [], failed = [], errors = [];
  const jobs = SHOTS.flatMap((s) => [390, 360].map((width) => ({ s, width })));
  const worker = async () => {
    for (let job = jobs.shift(); job; job = jobs.shift()) {
      const { s, width } = job;
      const page = await browser.newPage({ viewport: { width, height: SIZES[width] }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: 'Europe/London' });
      page.on('pageerror', (e) => errors.push(`${s.name}-${width}: ${e.message}`));
      await pinDay(page, MID_PLAN);
      try {
        await page.goto(`${base}${s.url}`);
        await page.waitForTimeout(1200);
        if (s.step) await s.step(page);
        if (s.grow) await grow(page);
        await page.waitForTimeout(400);
        const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        if (wide > 0) errors.push(`${s.name}-${width}: ${wide} px wider than the screen`);
        const name = `${s.name}-${width}.png`;
        await page.screenshot({ path: path.join(OUT, name) });
        written.push(name);
      } catch (e) {
        failed.push(`${s.name}-${width}: ${e.message.split('\n')[0]}`);
      }
      await page.close();
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
  await browser.close();
  server.close();
  console.log(`plan-builder-shots: wrote ${written.length} screenshots to ${OUT}`);
  for (const w of written) console.log(`  ${w}`);
  if (failed.length) { console.log(`plan-builder-shots: not reached\n  ${failed.join('\n  ')}`); process.exitCode = 1; }
  if (errors.length) console.log(`plan-builder-shots: page errors\n  ${errors.join('\n  ')}`);
})();
