#!/usr/bin/env node
// Screenshots of Remove this plan for the pull request, from a web export of the app in fixture mode (the sample runner,
// synthetic): Plan · Week with its link, the sheet with Remove, the confirm, the no-plan state after, an older server, a
// plan Daash didn't make, and a failure. Build from a `git archive` copy (outside .claude), then:
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/remove-plan-shots.js /tmp/web docs/native-app/screenshots/remove-plan
//
// <name>-390.png (390x844) and <name>-360.png (360x800), dark, device scale 2, the page's date pinned (pin-day.js).
// The web build has no system alert, so the confirm and the error are the app's web stand-in for it (ui/ConfirmDialog.tsx):
// the same words and buttons iOS and Android show in their own alert. Icons draw nothing on the web (no SF Symbols).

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
const tap = async (page, id) => {
  await page.locator(sel(id)).filter({ visible: true }).first().dispatchEvent('click');
  await page.waitForTimeout(900);
};
const toSheet = async (page) => { await tap(page, 'plan-change'); await page.locator(sel('life-sheet')).first().waitFor({ timeout: 10000 }); };
const toConfirm = async (page) => { await toSheet(page); await tap(page, 'plan-remove'); await page.locator(sel('confirm-dialog')).first().waitFor({ timeout: 10000 }); };

const SHOTS = [
  { name: 'plan-link', url: '/plan', grow: true },
  { name: 'sheet-remove', url: '/plan', step: toSheet },
  { name: 'confirm', url: '/plan', step: toConfirm },
  {
    name: 'plan-removed', url: '/plan',
    step: async (page) => { await toConfirm(page); await tap(page, 'button-Remove plan'); await page.locator(sel('plan-empty')).filter({ visible: true }).first().waitFor({ timeout: 10000 }); },
  },
  {
    name: 'error', url: '/plan?removefail=1',
    step: async (page) => { await toConfirm(page); await tap(page, 'button-Remove plan'); await page.getByText('The plan wasn’t removed').first().waitFor({ timeout: 10000 }); },
  },
  { name: 'old-server-link', url: '/plan?removeold=1', grow: true },
  { name: 'old-server-sheet', url: '/plan?removeold=1', step: toSheet },
  { name: 'garmin-sheet', url: '/plan?removegarmin=1', step: toSheet },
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

/** Grow the viewport by what the screen's scroll views hide, so one capture holds the whole of Plan · Week. */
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
  const browser = await chromium.launch();
  const written = [], failed = [], errors = [];
  for (const s of SHOTS) {
    for (const width of [390, 360]) {
      const page = await browser.newPage({ viewport: { width, height: SIZES[width] }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: 'Europe/London' });
      page.on('pageerror', (e) => errors.push(`${s.name}-${width}: ${e.message}`));
      await pinDay(page, MID_PLAN);
      try {
        await page.goto(`${base}${s.url}`);
        await page.locator(sel('week-title')).filter({ visible: true }).first().waitFor({ timeout: 20000 });
        await page.waitForTimeout(1200);
        if (s.step) await s.step(page);
        if (s.grow) await grow(page);
        await page.waitForTimeout(400);
        const name = `${s.name}-${width}.png`;
        await page.screenshot({ path: path.join(OUT, name) });
        written.push(name);
      } catch (e) {
        failed.push(`${s.name}-${width}: ${e.message.split('\n')[0]}`);
      }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(`remove-plan-shots: wrote ${written.length} screenshots to ${OUT}`);
  for (const w of written) console.log(`  ${w}`);
  if (failed.length) { console.log(`remove-plan-shots: not reached\n  ${failed.join('\n  ')}`); process.exitCode = 1; }
  if (errors.length) console.log(`remove-plan-shots: page errors\n  ${errors.join('\n  ')}`);
})();
