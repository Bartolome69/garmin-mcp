#!/usr/bin/env node
// Screenshots of the screens whose primary action changed colour (every primary is the orange accent; red is for destructive
// confirms only), from a web export of the app in fixture mode, for a pull request's before and after. Same method for both
// sides: build each commit from a `git archive` copy, run this against each export with its prefix.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/accent-shots.js /tmp/web docs/native-app/screenshots/accent-primary after
//
// The page's date is pinned (pin-day.js, Europe/London), so the sample is dated the same on both sides. Today is shot on a day
// the plan has an easy session (Wed 20 Jan 2027), where "Go as planned" is offered; the persona's usual day is a back-off day with
// no primary. Dark theme, 390 wide at device scale 2 (light mode is checked by the Jest contrast tests). These are web exports with
// sample data (the browser's system font): not an Android device or an iPhone. The web build draws the Android layout (the FAB).
// A step that cannot be reached on a build (a "before" with a different label) is skipped and said, never faked.

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'shots');
const PREFIX = process.argv[4] || 'after';
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

// Fri 22 Jan 2027, week 7 of the sample plan; and Wed 20 Jan, whose session is easy (so Today offers "Go as planned").
const MID_PLAN = '2027-01-22';
const EASY_DAY = '2027-01-20';
// A planned tempo run two weeks on that is not on the watch yet: it has "Send to watch".
const NEXT_TEMPO = '2027-02-02-tempo';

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
const has = async (page, id) => (await page.locator(`[data-testid="${id}"]`).count()) > 0;

/** Scroll every scrolling box on the page to its end (the page scrolls inside its own container). */
const scrollEnd = (page) => page.evaluate(() => {
  for (const e of document.querySelectorAll('*')) if (e.scrollHeight > e.clientHeight + 20 && /auto|scroll/.test(getComputedStyle(e).overflowY)) e.scrollTop = e.scrollHeight;
});

/** Hold a session row, drag it `rows` rows down (or up) and let go: Plan's move proposal (or its warning) appears. */
async function drag(page, id, rows) {
  const box = await page.locator(`[data-testid="${id}"]`).first().boundingBox();
  const x = box.x + 100, y = box.y + 20;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.waitForTimeout(700);
  const steps = 12, total = rows * (box.height + 4);
  for (let i = 1; i <= steps; i++) { await page.mouse.move(x, y + (total * i) / steps); await page.waitForTimeout(25); }
  await page.mouse.up();
  await page.waitForTimeout(500);
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  const written = [], skipped = [];
  const open = async (url, day, wait, optional = false, width = 390) => {
    const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: 'Europe/London' });
    await pinDay(page, day);
    await page.goto(`${base}${url}`);
    try {
      await page.waitForSelector(`[data-testid="${wait}"]`, { timeout: 20000 });
    } catch (e) {
      if (!optional) throw e;
      await page.close();
      return null;
    }
    await page.waitForTimeout(800);
    return page;
  };
  const shot = async (page, name) => {
    await page.screenshot({ path: path.join(OUT, `${PREFIX}-${name}.png`) });
    written.push(`${PREFIX}-${name}.png`);
  };
  const skip = (name, why) => { skipped.push(`${name} (${why})`); };

  // Today on an easy day: "Go as planned" is the one primary.
  let page = await open('/today', EASY_DAY, 'today');
  if (await has(page, 'button-Go as planned')) await shot(page, 'today'); else skip('today', 'no Go as planned');
  await page.close();

  // Plan · Week with a move waiting for its decision: the banner's button is the one primary ("Review and send"), and New workout
  // steps aside. Dragging Friday's intervals a day later; if Plan warns instead (a hard day next to another), the warning banner's
  // "Keep it on ..." is the primary.
  page = await open('/plan', MID_PLAN, 'week-title');
  await drag(page, 'row-2027-01-22-intervals', 1);
  if (await has(page, 'button-Review and send')) await shot(page, 'plan-week-move');
  else if (await has(page, 'drag-warning')) await shot(page, 'plan-week-move-warning');
  else skip('plan-week-move', 'the drag raised no banner');
  await page.close();

  // Plan · Week at rest: "New workout" (the FAB, Android's one primary) is unchanged by this PR and shown for the pair.
  page = await open('/plan', MID_PLAN, 'week-title');
  await shot(page, 'plan-week');
  await page.close();

  // A session not on the watch: "Send to watch" is the one primary; then the confirm sheet: "Confirm and send".
  page = await open(`/plan/session/${NEXT_TEMPO}`, MID_PLAN, 'session');
  await shot(page, 'session');
  if (await has(page, 'button-Send to watch')) {
    await click(page, 'button-Send to watch');
    await page.waitForTimeout(900);
    await shot(page, 'send-to-watch');
  } else skip('send-to-watch', 'no Send to watch');
  await page.close();

  // A session already on the watch: "Remove from watch" opens the one red confirm (destructive, so it stays red).
  page = await open('/plan/session/2027-01-27-tempo', MID_PLAN, 'session');
  if (await has(page, 'button-Remove from watch')) {
    await click(page, 'button-Remove from watch');
    await page.waitForTimeout(900);
    await shot(page, 'remove-from-watch');
  } else skip('remove-from-watch', 'no Remove from watch');
  await page.close();

  // Onboarding: the goal step's Continue.
  // The race name and date are filled in, so Continue (the step's one primary) is enabled, as it is for someone who has typed them.
  page = await open('/onboarding/goal', MID_PLAN, 'ob-goal');
  await page.locator('[data-testid="race-name"]').first().fill('London Marathon');
  await page.locator('[data-testid="race-date"]').first().fill('24 Apr 2027');
  await page.waitForTimeout(400);
  await shot(page, 'onboarding-goal');
  await page.close();

  // The paywall and the builder.
  page = await open('/plus?from=you', MID_PLAN, 'paywall');
  await shot(page, 'paywall');
  await page.close();
  page = await open('/plan/builder?start=intervals', MID_PLAN, 'builder');
  await scrollEnd(page);
  await page.waitForTimeout(400);
  await shot(page, 'builder');
  await page.close();

  // You, and Privacy with its Delete account row (a plain row that opens the system's alert: unchanged by this PR).
  page = await open('/you', MID_PLAN, 'you');
  await shot(page, 'you');
  await page.close();
  page = await open('/you/privacy', MID_PLAN, 'privacy');
  await shot(page, 'privacy');
  await page.close();

  // The Sign out sheet (accent: signing out is not destructive) and the Coach's Clear conversation (red: it cannot be undone).
  page = await open('/you/sign-out', MID_PLAN, 'sign-out-sheet');
  await shot(page, 'sign-out');
  await page.close();
  // (Reached through the Coach tab: a direct load of /coach is redirected to Today before the flags have arrived.)
  page = await open('/today', MID_PLAN, 'today');
  await page.getByText('Coach', { exact: true }).first().click();
  if (await page.waitForSelector('[data-testid="coach-more"]', { timeout: 10000 }).then(() => true, () => false)) {
    await page.waitForTimeout(600);
    await click(page, 'coach-more');
    await page.waitForTimeout(600);
    if (await has(page, 'menu-clear')) {
      await click(page, 'menu-clear');
      await page.waitForTimeout(900);
      await shot(page, 'coach-clear');
    } else skip('coach-clear', 'no Clear conversation in the menu');
    await page.close();
  } else { skip('coach-clear', 'the Coach tab is off in this build'); await page.close(); }

  // At 360 wide (the narrow phone), the screens whose buttons changed shape (a rect 48 high in place of the 44 high pill): the waiting move's
  // banner, the watch card on a session, and Today's readiness card. Each is checked for text cut off inside a button and for sideways scroll.
  const narrow = async (name, url, day, wait, steps) => {
    const pg = await open(url, day, wait, false, 360);
    if (steps) await steps(pg);
    const bad = await pg.evaluate(() => {
      const out = [];
      for (const b of document.querySelectorAll('[role="button"]')) {
        const r = b.getBoundingClientRect();
        if (r.right <= 0 || r.left >= innerWidth) continue; // another week of the pager, off screen by design
        if (r.width && r.height && (b.scrollWidth > b.clientWidth + 1 || r.right > innerWidth + 1 || r.left < -1)) out.push(`${(b.textContent || '').slice(0, 30)} ${Math.round(r.left)}..${Math.round(r.right)}`);
      }
      if (document.documentElement.scrollWidth > innerWidth + 1) out.push('page scrolls sideways');
      return out;
    });
    await shot(pg, `${name}-360`);
    if (bad.length) console.log(`accent-shots: ${name} at 360: ${bad.join('; ')}`);
    await pg.close();
  };
  await narrow('today', '/today', EASY_DAY, 'today');
  await narrow('plan-week-move', '/plan', MID_PLAN, 'week-title', (pg) => drag(pg, 'row-2027-01-22-intervals', 1));
  await narrow('session', `/plan/session/${NEXT_TEMPO}`, MID_PLAN, 'session');

  await browser.close();
  server.close();
  console.log(`accent-shots: wrote ${written.length} screenshots to ${OUT}: ${written.join(', ')}`);
  if (skipped.length) console.log(`accent-shots: skipped ${skipped.join('; ')}`);
})();
