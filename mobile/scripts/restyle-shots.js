#!/usr/bin/env node
// Screenshots of every screen the native restyle changed, from a web export of the app in fixture mode, for the pull
// request's before and after. Same method for both sides: build each commit from a `git archive` copy (outside .claude),
// then run this against each export with its prefix.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web-after
//   node scripts/restyle-shots.js /tmp/web-after docs/native-app/screenshots/native-restyle after
//
// Writes <prefix>-<name>-390.png (390x844) and <prefix>-<name>-360.png (360x800), dark, device scale 2, the page's date
// pinned (pin-day.js) so both sides show the same sample. Names follow the design boards in journey order (N01-today-on,
// N03-run-off, ... N09-you), then the shell screens the restyle touched (onboarding, builder, two sheets). The screen
// scrolls inside its own view, so the viewport is grown by what is hidden: one capture shows the whole screen, as the
// design boards do. The Block cases for 12, 20 and 26 weeks and the Garmin plan with no phase are shot at 360 only.
//
// These are web exports with sample data (synthetic, the browser's system font): not an Android device or an iPhone.
// The web build draws no SF Symbols or Material icons (SymbolView has no web renderer), so icon-only marks (tab icons,
// share, chevrons, the watch glyph) are empty space in these images. A state the build cannot reach (the "before" has no
// Progress tab, so its Progress is Plan · Trends; a state that has no switch in fixture mode) is skipped and said, never faked.

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, PLAN_STARTS_LATER, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'shots');
const PREFIX = process.argv[4] || 'after';
const ONLY = process.argv[5] ? new Set(process.argv[5].split(',')) : null;
const SIZES = { 390: 844, 360: 800 };
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

// Wed 20 Jan 2027: today's easy run is done (Done today on target), Friday's intervals next, a rest day and planned days in the strip.
const EASY_DAY = '2027-01-20';
// The run analyses in the sample are dated 1 Dec 2026 (the server's own dates).
const RUN_DAY = '2026-12-01';

const sel = (id) => `[data-testid="${id}"]`;
const exists = async (page, id) => (await page.locator(sel(id)).count()) > 0;
const tap = async (page, id) => { await page.locator(sel(id)).filter({ visible: true }).first().dispatchEvent('click'); await page.waitForTimeout(700); };

/** Open Plan · Block (its segmented control), if the build has it. */
const toBlock = async (page) => { if (!(await exists(page, 'plan-tab-Block'))) return 'no Block tab'; await tap(page, 'plan-tab-Block'); await page.waitForSelector(sel('block'), { timeout: 10000 }); return null; };

/** Open the Coach from its tab (a direct load of /coach is redirected to Today before the flags arrive), the whole thread open. */
async function toCoach(page) {
  const tab = page.getByRole('tab', { name: 'Coach' });
  if (!(await tab.count())) await page.getByText('Coach', { exact: true }).first().click({ timeout: 10000 });
  else await tab.first().click({ timeout: 10000 });
  const ok = await page.waitForSelector(sel('coach-send'), { timeout: 15000 }).then(() => true, () => false);
  if (!ok) return 'the Coach tab is off in this build';
  const earlier = page.locator(sel('coach-earlier'));
  if (await earlier.count()) await earlier.last().dispatchEvent('click');
  await page.waitForTimeout(500);
  return null;
}

/** Progress: its own tab on the restyle; on the "before" (no Progress tab) the nearest thing, Plan · Trends. */
async function toProgress(page, { open } = {}) {
  const shown = () => page.locator(sel('progress-screen')).filter({ visible: true }).count();
  if (await shown()) return null;
  // A direct load can land on another tab before the flags arrive: open Progress from its tab, as a runner does.
  const tab = page.getByRole('tab', { name: 'Progress' });
  if (await tab.count()) {
    await tab.first().click({ timeout: 10000 });
    if (await page.locator(sel('progress-screen')).filter({ visible: true }).first().waitFor({ timeout: 15000 }).then(() => true, () => false)) {
      await page.waitForTimeout(800);
      return null;
    }
  }
  if (open) return 'no Progress tab and no open-section state in this build';
  if (!(await exists(page, 'plan-tab-Trends'))) return 'no Progress tab and no Trends tab';
  await tap(page, 'plan-tab-Trends');
  await page.waitForTimeout(800);
  return null;
}

// name, url, day, the test id that says the screen is drawn (any of a list), an optional step, widths.
const BOTH = [390, 360];
const SCREENS = [
  { name: 'N01-today-on', url: '/today', day: EASY_DAY, wait: ['today'] },
  // N02 (Done today, slightly off): the sample's run today is on target and fixture mode has no switch for an off one.
  { name: 'N02-today-off', skip: 'the sample has no slightly-off run today (Jest renders that card: today.test.tsx)' },
  // N03: the board's run on target is a 4 x 1 km sharpener, which the sample has (every rep in target). The sample has no
  // quality run with a rep off target, so "off" is its nearest: the run that stopped short of the plan. Plus the easy run.
  { name: 'N03-run-on', url: '/plan/run/fixture-sharpener_4x1km', day: RUN_DAY, wait: ['verdict', 'run'], tz: 'UTC' },
  { name: 'N03-run-off', url: '/plan/run/fixture-missed_session', day: RUN_DAY, wait: ['verdict', 'run'], tz: 'UTC' },
  { name: 'N03-run-easy', url: '/plan/run/fixture-easy_run', day: RUN_DAY, wait: ['verdict', 'run'], tz: 'UTC' },
  { name: 'N04-session', url: '/plan/session/2027-01-27-tempo', day: MID_PLAN, wait: ['session'] },
  { name: 'N05-plan-week', url: '/plan', day: MID_PLAN, wait: ['week-title'] },
  { name: 'N06-plan-block', url: '/plan?weeks=25', day: MID_PLAN, wait: ['week-title'], step: toBlock },
  { name: 'N06-plan-block-12w', url: '/plan?weeks=12', day: '2027-03-05', wait: ['week-title'], step: toBlock, widths: [360] },
  { name: 'N06-plan-block-20w', url: '/plan', day: MID_PLAN, wait: ['week-title'], step: toBlock, widths: [360] },
  { name: 'N06-plan-block-26w', url: '/plan?weeks=26', day: MID_PLAN, wait: ['week-title'], step: toBlock, widths: [360] },
  { name: 'N06-plan-block-garmin', url: '/plan?plan=garmin&weeks=25', day: MID_PLAN, wait: ['week-title'], step: toBlock, widths: [360] },
  { name: 'N07-progress', url: '/progress', day: MID_PLAN, wait: ['progress-screen', 'week-title'], fallback: '/plan', step: (p) => toProgress(p) },
  { name: 'N07-progress-first', url: '/progress', day: PLAN_STARTS_LATER, wait: ['progress-screen', 'week-title'], fallback: '/plan', step: (p) => toProgress(p) },
  { name: 'N07-progress-long-open', url: '/progress?open=long', day: MID_PLAN, wait: ['progress-screen', 'today', 'week-title'], fallback: '/plan', step: (p) => toProgress(p, { open: true }) },
  { name: 'N07-progress-quality-open', url: '/progress?open=quality', day: MID_PLAN, wait: ['progress-screen', 'today', 'week-title'], fallback: '/plan', step: (p) => toProgress(p, { open: true }) },
  { name: 'N08-coach', url: '/today', day: MID_PLAN, wait: ['today'], step: toCoach, tz: 'UTC' },
  { name: 'N09-you', url: '/you', day: MID_PLAN, wait: ['you'] },
  // The shell screens the restyle touched (not designed: tokens and shared parts).
  {
    name: 'onboarding-goal', url: '/onboarding/goal', day: MID_PLAN, wait: ['ob-goal'],
    step: async (page) => {
      await page.locator(sel('race-name')).first().fill('Spring Marathon');
      await page.locator(sel('race-date')).first().fill('25 Apr 2027');
      await page.waitForTimeout(400);
      return null;
    },
  },
  { name: 'builder', url: '/plan/builder?start=intervals', day: MID_PLAN, wait: ['builder'] },
  {
    name: 'sheet-send-to-watch', url: '/plan/session/2027-02-02-tempo', day: MID_PLAN, wait: ['session'], grow: false,
    step: async (page) => { if (!(await exists(page, 'button-Send to watch'))) return 'no Send to watch'; await tap(page, 'button-Send to watch'); await page.waitForTimeout(500); return null; },
  },
  { name: 'sheet-sign-out', url: '/you/sign-out', day: MID_PLAN, wait: ['sign-out-sheet'], grow: false },
  // The share sheet and its image preview (the image's type on the app's four sizes, the owner's answer 9).
  { name: 'sheet-share', url: '/plan/share?id=2027-02-02-tempo', day: MID_PLAN, wait: ['share-sheet'] },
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

/** Grow the viewport by what the screen's own scroll views hide, so one capture holds the whole screen. Twice: growing can lay out more. */
async function grow(page) {
  for (let i = 0; i < 2; i++) {
    const hidden = await page.evaluate(() => {
      let most = 0;
      for (const e of document.querySelectorAll('*')) {
        const r = e.getBoundingClientRect();
        if (!r.width || r.right <= 0 || r.left >= innerWidth) continue; // a pager's other pages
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

async function waitAny(page, ids) {
  // The first of them on screen (a tab's hidden screens stay mounted, so a plain wait could pick a hidden one).
  await page.locator(ids.map(sel).join(', ')).filter({ visible: true }).first().waitFor({ timeout: 20000 });
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  const written = [], skipped = [], errors = [];
  for (const s of SCREENS) {
    if (ONLY && !ONLY.has(s.name)) continue;
    if (s.skip) { skipped.push(`${s.name} (${s.skip})`); continue; }
    for (const width of s.widths || BOTH) {
      const page = await browser.newPage({ viewport: { width, height: SIZES[width] }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: s.tz || 'Europe/London' });
      page.on('pageerror', (e) => errors.push(`${s.name}-${width}: ${e.message}`));
      await pinDay(page, s.day);
      try {
        await page.goto(`${base}${s.url}`);
        try {
          await waitAny(page, s.wait);
        } catch (e) {
          if (!s.fallback) throw e;
          await page.goto(`${base}${s.fallback}`);
          await waitAny(page, s.wait);
        }
        await page.waitForTimeout(900);
        const why = s.step ? await s.step(page) : null;
        if (why) { skipped.push(`${s.name}-${width} (${why})`); await page.close(); continue; }
        if (s.grow !== false) await grow(page);
        await page.waitForTimeout(400);
        const name = `${PREFIX}-${s.name}-${width}.png`;
        await page.screenshot({ path: path.join(OUT, name) });
        written.push(name);
      } catch (e) {
        skipped.push(`${s.name}-${width} (not reached: ${e.message.split('\n')[0]})`);
      }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(`restyle-shots: wrote ${written.length} screenshots to ${OUT}`);
  for (const w of written) console.log(`  ${w}`);
  if (skipped.length) console.log(`restyle-shots: skipped\n  ${skipped.join('\n  ')}`);
  if (errors.length) console.log(`restyle-shots: page errors\n  ${errors.join('\n  ')}`);
})();
