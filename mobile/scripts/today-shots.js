#!/usr/bin/env node
// Screenshots of Today (the next-run card with its share icon, the week strip and its "This week" header) from a
// web export of the app in fixture mode, for a pull request's before and after. Same method for both sides: build
// each commit from a `git archive` copy, run this against each export with its prefix.
//
// The page's date is pinned to Wed 20 Jan 2027 (pin-day.js, Europe/London), so the week strip shows two done days
// (Mon 18, Tue 19), today (Wed 20, easy), planned days (Fri 22 intervals, Sun 24 long) and two rest days (Thu 21,
// Sat 23) on any day this is run. Dark theme, device scale 2, at 390x844 and 360x800 (the narrow phone).
// These are web exports with sample data (the browser's system font): not an Android device or an iPhone.
// The web build draws no SF Symbols or Material icons (SymbolView has no web renderer), so the share icon is an
// empty 44 pt target in the "after" images: today-check.js measures it, and Jest asserts its label, size and place.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/today-shots.js /tmp/web docs/native-app/screenshots/today-tidy after
//
// Writes <prefix>-today-390.png and <prefix>-today-360.png, plus <prefix>-today-week-strip-rest.png (the week
// card on its own, at 360) for the "after" side.

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'shots');
const PREFIX = process.argv[4] || 'after';
const DAY = '2027-01-20';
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

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  const written = [];
  for (const [width, height] of [[390, 844], [360, 800]]) {
    const page = await browser.newPage({ viewport: { width, height }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: 'Europe/London' });
    await pinDay(page, DAY);
    await page.goto(`${base}/today`);
    // The text, not a test id: the "before" build has no week-heading id.
    await page.getByText('This week', { exact: true }).first().waitFor({ timeout: 20000 });
    await page.waitForTimeout(800);
    const name = `${PREFIX}-today-${width}.png`;
    await page.screenshot({ path: path.join(OUT, name) });
    written.push(name);
    if (width === 360 && PREFIX === 'after') {
      const card = page.locator('[data-testid="week"]').filter({ has: page.locator('[data-testid="week-heading"]') }).first();
      const strip = `${PREFIX}-today-week-strip-rest.png`;
      await card.screenshot({ path: path.join(OUT, strip) });
      written.push(strip);
    }
    await page.close();
  }
  await browser.close();
  server.close();
  console.log(`today-shots: wrote ${written.length} screenshots to ${OUT}: ${written.join(', ')}`);
})();
