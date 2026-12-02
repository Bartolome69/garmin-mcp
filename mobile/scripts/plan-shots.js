#!/usr/bin/env node
// Screenshots of Plan · Week (this week, next week, three weeks on, and a far week in the states it can be in) and
// Plan · Block (the 12-, 20-, 25- and 26-week sample plans, a Garmin plan with no phase, and London on its Saturday) from a web export of the app
// in fixture mode, for a pull request's before and after. Same method for both sides: build each commit
// from a `git archive` copy, run this against each export with its prefix.
//
// The page's date is pinned (pin-day.js: Fri 22 Jan 2027, Europe/London), so the same weeks are shown on
// any day. Dark theme, device scale 2. Week at 390x844. Block at 390 and at 360 wide (the narrow phone,
// written as `<prefix>-block-20-360.png`), in a 1280 px tall window so the whole tab is on one image.
// These are web exports with sample data (the browser's system font): not an Android device or an iPhone. The "Plan" title is
// clipped by the tab pills in every web shot: an artifact of the web export's header, not of the app.
// The web build draws the Android layout (the FAB); the iOS button is covered by the Jest tests.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/plan-shots.js /tmp/web docs/native-app/screenshots/plan-coherence after
//
// A build without the `?weeks=` switch (a "before" from a commit that has none) can be given one by a local
// patch to its copy of features/sample/plan.ts; NO_WEEKS_12=1 skips the 12-week shots then.

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'shots');
const PREFIX = process.argv[4] || 'after';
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
  const written = [];
  const shot = async (page, name, full = false) => {
    await page.screenshot({ path: path.join(OUT, `${PREFIX}-${name}.png`), fullPage: full });
    written.push(`${PREFIX}-${name}.png`);
  };
  const open = async (url, day, width, height) => {
    const page = await browser.newPage({ viewport: { width, height }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: 'Europe/London' });
    await pinDay(page, day);
    await page.goto(`${base}${url}`);
    await page.waitForSelector('[data-testid="week-title"]', { timeout: 20000 });
    await page.waitForTimeout(800);
    return page;
  };
  // The Week tab at 390x844: this week, next week, and three weeks on.
  let page = await open('/plan', '2027-01-22', 390, 844);
  await shot(page, 'week-current');
  await click(page, 'week-next');
  await page.waitForTimeout(700);
  await shot(page, 'week-next');
  await click(page, 'week-next');
  await click(page, 'week-next');
  await page.waitForTimeout(700);
  await shot(page, 'week-future');
  await page.close();
  // Block: the 20- and 25-week plans (and the 12-week one where the build has the switch), at 390 wide and at 360 wide.
  const blocks = [['block-20', '/plan', '2027-01-22'], ['block-25', '/plan?weeks=25', '2027-01-22']];
  if (!process.env.NO_WEEKS_12) blocks.push(['block-12', '/plan?weeks=12', '2027-03-05']);
  // Builds with the round 2 switches: the longest plan (26 weeks), and a Garmin-led plan whose workouts name no phase.
  if (!process.env.NO_ROUND2) blocks.push(['block-26', '/plan?weeks=26', '2027-01-22'], ['block-garmin-no-phase', '/plan?plan=garmin&weeks=25', '2027-01-22']);
  // London 2027 on its Saturday (24 Apr, the two-day edition): the race day printed is the Saturday, with the same race week.
  if (!process.env.NO_ROUND2) blocks.push(['block-saturday', '/plan?weeks=25&race=sat', '2027-01-22']);
  for (const [name, url, day] of blocks) {
    // The page scrolls inside its own container, so a full-page capture does not reach past the screen: Block is
    // shot in a tall window (the whole tab on one image, down to Change the plan), 390 wide and 360 wide.
    for (const [width, height, suffix] of [[390, 1280, ''], [360, 1280, '-360']]) {
      page = await open(url, day, width, height);
      await click(page, 'plan-tab-Block');
      await page.waitForSelector('[data-testid="block"]', { timeout: 20000 });
      await page.waitForTimeout(600);
      await shot(page, `${name}${suffix}`);
      await page.close();
    }
  }
  // The Week tab on week 19 of the 26-week plan, a week outside the window of five: loaded on demand, while it loads, failed (with
  // Retry), and from a server with no such route. (`?week=19` opens on it; the `?week...` switches are features/plan/source.ts's.)
  if (!process.env.NO_ROUND2) {
    for (const [name, query] of [['week-far', ''], ['week-loading', '&weekdelay=60000'], ['week-error', '&weekfail=1'], ['week-unavailable', '&weekold=1']]) {
      page = await open(`/plan?weeks=26&week=19${query}`, '2027-01-22', 390, 844);
      await page.waitForTimeout(600);
      await shot(page, name);
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(`plan-shots: wrote ${written.length} screenshots to ${OUT}: ${written.join(', ')}`);
})();
