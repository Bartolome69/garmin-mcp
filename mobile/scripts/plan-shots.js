#!/usr/bin/env node
// Screenshots of Plan · Week (this week, and a week two on) and Plan · Block (the 20-week sample, and
// the 25- and 12-week ones where the build has the `?weeks=` switch) from a web export, for a pull
// request's before and after. The page's date is pinned (pin-day.js), so the same weeks are shown on any
// day. The web build draws the Android layout (the FAB); the iOS button is covered by the Jest tests.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/plan-shots.js /tmp/web docs/native-app/screenshots/plan-coherence/after

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'shots');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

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

const click = (page, id) => page.locator(`[data-testid="${id}"]`).first().dispatchEvent('click');

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  const shot = async (page, name, full = false) => page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: full });
  for (const width of [360, 390]) {
    for (const scheme of ['dark', 'light']) {
      if (scheme === 'light' && width !== 360) continue; // dark first (the reference is dark); light once, at the narrow phone
      const open = async (url, day) => {
        const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: scheme, deviceScaleFactor: 2, timezoneId: 'Europe/London' });
        await pinDay(page, day);
        await page.goto(`${base}${url}`);
        await page.waitForSelector('[data-testid="week-title"]', { timeout: 20000 });
        await page.waitForTimeout(600);
        return page;
      };
      const tag = `${width}-${scheme}`;
      // The week, this week and two weeks on (a future week).
      let page = await open('/plan', '2027-01-22');
      await shot(page, `week-current-${tag}`);
      await click(page, 'week-next');
      await click(page, 'week-next');
      await page.waitForTimeout(600);
      await shot(page, `week-future-${tag}`);
      await page.close();
      // Block, the 20-week sample, and (a build with the switch) the 25- and 12-week ones.
      for (const [name, url, day] of [['block-20', '/plan', '2027-01-22'], ['block-25', '/plan?weeks=25', '2027-01-22'], ['block-12', '/plan?weeks=12', '2027-03-05']]) {
        if (name !== 'block-20' && process.env.NO_WEEKS_SWITCH) continue;
        page = await open(url, day);
        await click(page, 'plan-tab-Block');
        await page.waitForSelector('[data-testid="block"]', { timeout: 20000 });
        await page.waitForTimeout(500);
        await shot(page, `${name}-${tag}`, true);
        await page.close();
      }
    }
  }
  await browser.close();
  server.close();
  console.log(`plan-shots: wrote ${fs.readdirSync(OUT).length} screenshots to ${OUT}`);
})();
