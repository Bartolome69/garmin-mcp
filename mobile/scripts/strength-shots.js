#!/usr/bin/env node
// Screenshots of the strength logger for a pull request, from a web export of the app in fixture mode (the sample
// runner, synthetic): one for each design, and a check that nothing on any of them is wider than the screen.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/strength-shots.js /tmp/web docs/native-app/screenshots/strength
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
const steps = (...all) => async (page) => { for (const s of all) await s(page); };
const press = (id) => (page) => tap(page, id);
const pressText = (text) => async (page) => { await page.getByText(text, { exact: true }).filter({ visible: true }).last().dispatchEvent('click'); await page.waitForTimeout(700); };
/** The nth control whose test id starts so (0 is the first). */
const pressNth = (start, n) => async (page) => { await page.locator(`[data-testid^="${start}"]`).filter({ visible: true }).nth(n).dispatchEvent('click'); await page.waitForTimeout(700); };

// `design` is the drawing it is built from.
const SHOTS = [
  { name: '00-today', design: 'WF00-Today', url: '/today?strength=planned', step: at('planned-lines') },
  { name: '01-planned', design: 'WF01-Planned', url: '/plan/session/sample-strength-a?strength=planned', step: at('planned-exercises') },
  { name: '02-started', design: 'WF02-Active-start', url: '/strength?strength=started', step: at('workout-list') },
  { name: '03-keypad', design: 'WF03-Keypad', url: '/strength?strength=started', step: steps(at('workout-list'), pressNth('weight-', 0), at('keypad')) },
  { name: '04-resting', design: 'WF04-Active-mid', url: '/strength?strength=mid', step: at('rest-bar') },
  { name: '05-rest-done', design: 'WF05-Rest-done', url: '/strength?strength=rested', step: at('rest-done') },
  { name: '06-exercise-menu', design: 'WF06-Menu', url: '/strength?strength=mid', step: steps(at('workout-list'), pressNth('menu-', 0), at('exercise-menu')) },
  { name: '07-add-exercise', design: 'WF07-Add-exercise', url: '/strength/add?strength=mid', step: at('add-exercise'), grow: true },
  { name: '08-exercise-added', design: 'WF08-Active-added', url: '/strength?strength=late', step: steps(at('workout-list'), press('button-Add exercise'), at('add-exercise'), pressNth('pick-', 0), at('workout-list')) },
  { name: '33-reorder', design: 'WF06-Menu', url: '/strength?strength=mid', step: steps(at('workout-list'), pressNth('menu-', 1), at('exercise-menu'), pressText('Reorder'), at('reorder'), async (page) => {
    const b = await page.locator('[data-testid^="grip-"]').nth(1).boundingBox(), x = b.x + b.width / 2, y = b.y + b.height / 2;
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x, y + 74, { steps: 6 }); await page.waitForTimeout(250);
  }) },
  { name: '34-equipment', design: 'WF06-Menu', url: '/strength?strength=mid', step: steps(at('workout-list'), pressNth('kit-', 0), at('exercise-kit')) },
  { name: '35-search', design: 'WF07-Add-exercise', url: '/strength/add?strength=mid', step: steps(at('add-exercise'), async (page) => { await page.locator('[data-testid="exercise-search"]').fill('calf raise'); await page.waitForTimeout(300); }), grow: true },
  { name: '09-unticked', design: 'WF09-Unticked', url: '/strength/unticked?strength=late', step: at('unticked') },
  { name: '10-finish', design: 'WF10-Finish', url: '/strength/finish?strength=late', step: steps(at('finish'), pressNth('feel-', 1)) },
  { name: '11-saved', design: 'WF11-Saved', url: '/today/strength/sample-today?strength=saved', step: at('saved-workout'), grow: true },
  { name: '12-history', design: 'WF12-History', url: '/today/exercise?key=goblet%20squat%7Cdumbbell&strength=saved', step: at('exercise-history'), grow: true },
  { name: '13-workout-menu', design: 'WF13-Workout-menu', url: '/strength/options?strength=mid', step: at('workout-menu') },
  { name: '14-discard', design: 'WF14-Discard', url: '/today?strength=paused', step: steps(at('strength-in-progress'), pressText('Discard workout'), at('discard-workout')) },
  { name: '20-first-ever', design: 'WS01-First', url: '/plan/session/sample-strength-a?strength=first', step: steps(at('planned-exercises'), press('button-Start workout'), at('workout-first')) },
  { name: '21-pounds', design: 'WS02-Pounds', url: '/strength?strength=mid&units=mi', step: at('workout-list') },
  { name: '22-minimised', design: 'WS03-Minimised', url: '/plan?strength=mid', step: at('return-bar') },
  { name: '23-offline', design: 'WS04-Offline', url: '/strength?strength=mid&offline=1', step: at('workout-offline') },
  { name: '24-resume', design: 'WS05-Resume', url: '/today?strength=paused', step: at('strength-in-progress') },
  { name: '25-new-workout', design: 'WS06-Plan-log', url: '/plan/new?strength=planned', step: at('new-workout') },
  { name: '26-rest-day', design: 'WS07-Today-rest', url: '/today?strength=rest', step: at('log-strength') },
  { name: '27-plan-week', design: 'WS08-Plan-week', url: '/plan?strength=planned', grow: true },
  { name: '28-plan-done', design: 'WS08b-Plan-after', url: '/plan?strength=saved', grow: true },
  { name: '29-progress', design: 'WS09-Progress-strength', url: '/progress?strength=saved', step: at('strength-card'), grow: true },
  { name: '30-exercises', design: 'WS10-Exercises', url: '/progress/exercises?strength=saved', step: at('exercises') },
  { name: '31-training', design: 'WS11-You-training', url: '/you/training?strength=planned', step: at('strength-settings'), grow: true },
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
  console.log(`strength-shots: wrote ${written.length} screenshots to ${OUT}`);
  for (const w of written) console.log(`  ${w}`);
  if (failed.length) { console.log(`strength-shots: not reached\n  ${failed.join('\n  ')}`); process.exitCode = 1; }
  if (errors.length) console.log(`strength-shots: page errors\n  ${errors.join('\n  ')}`);
})();
