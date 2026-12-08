#!/usr/bin/env node
// Today's above-the-fold rule (the restyle: design brief N01): at 390x844 the next session's primary,
// "See the session", is fully visible without scrolling, with and without the Done today card above it;
// before the plan starts, the plan start card is. This week may scroll. Measured in a browser on
// the web build of the app, against the room an iPhone actually leaves: the status
// bar and safe area at the top (59 pt) and the tab bar with the home indicator at
// the bottom (49 + 34 pt). The web build has neither, so they're added here.
// An approximation of a phone (the web uses the browser's system font), not a
// replacement for checking on one.
//
// Three days, because the sample is dated from the device's clock and the page's clock is
// pinned (pin-day.js): mid-plan (Fri 22 Jan 2027: today's session), an easy day (Wed 20 Jan 2027: the
// easy run done this morning, Friday's session next) and the week before week 1 (Mon 30 Nov 2026:
// "Your plan starts Mon 7 Dec"; there is no session card then).
//
// Measured from the top of the first thing Today draws in its scroll view (the
// "Sample data" label, a banner or the header, whichever comes first), not from the
// header, so nothing drawn above the header can push This week out unseen.
//
//   npm run layout   (exports the web build with sample data, runs this and plan-check.js)
//   or: EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//       node scripts/layout-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, PLAN_STARTS_LATER, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const W = 390, H = 844, IOS_TOP = 59, IOS_BOTTOM = 49 + 34;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

const DONE_THIS_MORNING = '2027-01-20';
const DAYS = [
  { iso: MID_PLAN, name: 'mid-plan', shot: 'today', cards: [['"See the session"', 'button-See the session']] },
  { iso: DONE_THIS_MORNING, name: 'done this morning', shot: 'today-done', cards: [['Done today', 'done-today'], ['"See the session"', 'button-See the session']] },
  { iso: PLAN_STARTS_LATER, name: 'plan starts later', shot: 'today-later', cards: [['plan start card', 'plan-start']], says: 'Your plan starts Mon 7 Dec' },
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

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  for (const day of DAYS) {
    for (const scheme of ['dark']) {
      const page = await browser.newPage({ viewport: { width: W, height: H }, colorScheme: scheme, deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, day.iso);
      await page.goto(`${base}/today`);
      await page.waitForSelector('[data-testid="week"]', { timeout: 20000 });
      await page.waitForTimeout(500);
      const box = async (id) => (await page.locator(`[data-testid="${id}"]`).first().boundingBox());
      // The top of the first child of Today's scroll content with any height.
      const top = await page.locator('[data-testid="today"]').first().evaluate((el) => {
        const content = el.firstElementChild || el;
        const first = Array.from(content.children).find((c) => c.getBoundingClientRect().height > 0) || content;
        return { y: first.getBoundingClientRect().top, id: first.getAttribute('data-testid') || first.tagName.toLowerCase() };
      });
      const scrolled = await page.evaluate(() => window.scrollY);
      const room = H - IOS_TOP - IOS_BOTTOM;
      for (const [name, id] of day.cards) {
        const b = await box(id);
        if (!b) { console.log(`  FAIL  ${day.name}, ${scheme}: ${name} is not on the screen`); failed++; continue; }
        const bottom = Math.round(b.y + b.height - top.y);
        const ok = bottom <= room;
        console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${day.name}, ${scheme}: ${name} ends ${bottom} pt below the top of the first thing drawn (${top.id}); room on an iPhone: ${room} pt`);
        if (!ok) failed++;
      }
      if (day.says) {
        const said = (await page.locator('[data-testid="plan-start"]').first().textContent().catch(() => '')) || '';
        const ok = said.includes(day.says);
        console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${day.name}, ${scheme}: Today says "${day.says}"`);
        if (!ok) failed++;
      }
      if (scrolled) { console.log(`  FAIL  ${day.name}, ${scheme}: the page had scrolled (${scrolled})`); failed++; }
      if (errors.length) { console.log(`  FAIL  ${day.name}, ${scheme}: page errors: ${errors.join('; ')}`); failed++; }
      if (SHOTS) {
        fs.mkdirSync(SHOTS, { recursive: true });
        await page.screenshot({ path: path.join(SHOTS, `${day.shot}-${scheme}.png`) });
      }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nabove the fold at 390x844: "See the session" fully visible mid-plan and after a run this morning, the plan start card before the plan starts');
  process.exit(failed ? 1 : 0);
})();
