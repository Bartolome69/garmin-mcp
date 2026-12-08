#!/usr/bin/env node
// Screenshots at a Pixel 10's size and safe area, for the Pixel fixes' before and after: 411x923 dp, device scale 2,
// dark, the sample (25 weeks to London on Saturday 24 Apr, `?weeks=25&race=sat`), the page's date pinned to Fri 4 Dec 2026
// (week 5 of 25, Base). A browser's safe area is 0, so the page is opened with `?insets=pixel` (ui/simInsets.ts: sample data
// on the web only): the app lays out under a 48 dp status bar and over a 24 dp gesture bar, as on the phone. On top of each
// shot this script draws where the phone's status bar and gesture bar are (a clock, a dashed edge, the gesture pill), so
// anything the app leaves under them shows. The web build's tab strip (a pill row at the top, not the phone's bottom bar) is
// hidden. Same method for both sides: export each commit from a `git archive` copy outside the worktree, then run this
// against each export. A "before" from a commit without ui/simInsets.ts needs that file and ui/SessionGate.tsx's use of it
// copied into the archive (the insets only; none of the fixes).
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 CI=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/pixel-shots.js /tmp/web <out-dir> [prefix] [name,name,...]
//
// Writes <prefix>-<name>.png (prefix "after" when not given): today, plan-week-top, plan-week-scrolled, plan-block-top,
// plan-block-scrolled ("Weekly km" scrolled up to the status bar), progress-top, session-long, session-race, run-splits
// (the 4 x 1 km sharpener with its splits open), and week-block-side-by-side (Week and Block next to each other, with lines
// at Week's title and first content block). Prints where each tab's title and first block start, in dp.
// Pull to refresh cannot be shot here: react-native-web draws no RefreshControl spinner.
// These are web exports with sample data (the browser's system font, no Material icons): not an Android device.

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const OUT = path.resolve(process.argv[3] || 'pixel-shots');
const PREFIX = process.argv[4] || 'after';
const ONLY = process.argv[5] ? new Set(process.argv[5].split(',')) : null;
const W = 411, H = 923, TOP = 48, BOTTOM = 24;
const DAY = '2026-12-04';
const Q = 'weeks=25&race=sat&insets=pixel';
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

// The phone's status bar and gesture bar, drawn over the page (not part of the app), and the web tab strip hidden.
const CHROME = `
  [role="tablist"][aria-label="Main"] { display: none !important; }
  #pixel-status, #pixel-gesture { position: fixed; left: 0; right: 0; z-index: 2147483647; pointer-events: none;
    font: 600 14px/1 system-ui, sans-serif; color: #fff; }
  #pixel-status { top: 0; height: ${TOP}px; border-bottom: 1px dashed rgba(255, 255, 255, 0.45); }
  #pixel-status .clock { position: absolute; left: 24px; top: 17px; }
  #pixel-status .icons { position: absolute; right: 24px; top: 17px; letter-spacing: 3px; }
  #pixel-status .cam { position: absolute; left: 50%; top: 14px; width: 20px; height: 20px; margin-left: -10px; border-radius: 10px; background: #000; }
  #pixel-gesture { bottom: 0; height: ${BOTTOM}px; border-top: 1px dashed rgba(255, 255, 255, 0.45); }
  #pixel-gesture .pill { position: absolute; left: 50%; top: 10px; width: 108px; height: 4px; margin-left: -54px; border-radius: 2px; background: #fff; }
`;
async function addChrome(page) {
  await page.addStyleTag({ content: CHROME });
  await page.evaluate(() => {
    if (document.getElementById('pixel-status')) return;
    const s = document.createElement('div');
    s.id = 'pixel-status';
    s.innerHTML = '<span class="clock">10:00</span><span class="cam"></span><span class="icons">▴ ◂ ▮</span>';
    const g = document.createElement('div');
    g.id = 'pixel-gesture';
    g.innerHTML = '<span class="pill"></span>';
    document.body.append(s, g);
  });
}

const sel = (id) => `[data-testid="${id}"]`;
const visible = (page, id) => page.locator(sel(id)).filter({ visible: true }).first();
const tap = async (page, id) => { await visible(page, id).dispatchEvent('click'); await page.waitForTimeout(700); };

/** The top of the first visible element with this test id, in dp from the top of the window; null if none. */
const topOf = (page, id) => page.evaluate((s) => {
  const el = [...document.querySelectorAll(s)].find((e) => e.getBoundingClientRect().width > 0);
  return el ? Math.round(el.getBoundingClientRect().top * 10) / 10 : null;
}, sel(id));

/** The top of the first visible element whose own text is exactly `words`. */
const topOfText = (page, words) => page.evaluate((w) => {
  const el = [...document.querySelectorAll('[dir="auto"]')].find((e) => e.textContent.trim() === w && e.getBoundingClientRect().width > 0);
  return el ? el.getBoundingClientRect().top : null;
}, words);

/** Scroll the visible scroll view with this test id by `dy` dp. */
const scrollBy = async (page, id, dy) => {
  await page.evaluate(({ s, dy: d }) => {
    const el = [...document.querySelectorAll(s)].find((e) => e.getBoundingClientRect().width > 0);
    if (el) el.scrollTop += d;
  }, { s: sel(id), dy });
  await page.waitForTimeout(500);
};

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  const written = [];
  const notes = [];
  const want = (name) => !ONLY || ONLY.has(name);
  const file = (name) => path.join(OUT, `${PREFIX}-${name}.png`);
  const shot = async (page, name) => {
    await page.screenshot({ path: file(name) });
    written.push(path.basename(file(name)));
  };
  const open = async (url, waitFor) => {
    const page = await browser.newPage({ viewport: { width: W, height: H }, colorScheme: 'dark', deviceScaleFactor: 2, timezoneId: 'Europe/London' });
    page.on('pageerror', (e) => notes.push(`page error on ${url}: ${e.message}`));
    await pinDay(page, DAY);
    await page.goto(`${base}${url}${url.includes('?') ? '&' : '?'}${Q}`);
    await addChrome(page);
    if (waitFor) await visible(page, waitFor).waitFor({ timeout: 20000 });
    await page.waitForTimeout(900);
    return page;
  };

  try {
    if (want('today')) {
      const page = await open('/today', 'today');
      await shot(page, 'today');
      await page.close();
    }

    const plan = await open('/plan', 'week-title');
    const at = {};
    at.weekTitle = await topOf(plan, 'week-title');
    at.weekFirst = await topOf(plan, 'week-progress');
    if (want('plan-week-top') || want('week-block-side-by-side')) await shot(plan, 'plan-week-top');
    if (want('plan-week-scrolled')) {
      // "25.5 of 60 km / 1 of 2 hard" scrolled up to the status bar.
      if (at.weekFirst != null) await scrollBy(plan, 'plan-scroll', at.weekFirst - 20);
      await shot(plan, 'plan-week-scrolled');
      await scrollBy(plan, 'plan-scroll', -5000);
    }
    await tap(plan, 'plan-tab-Block');
    await visible(plan, 'block').waitFor({ timeout: 20000 });
    await plan.waitForTimeout(600);
    at.blockTitle = await topOf(plan, 'block-title');
    at.blockFirst = await topOf(plan, 'block-card');
    if (want('plan-block-top') || want('week-block-side-by-side')) await shot(plan, 'plan-block-top');
    if (want('plan-block-scrolled')) {
      // "Weekly km" scrolled up to sit under the status bar.
      const y = await topOfText(plan, 'Weekly km');
      if (y != null) await scrollBy(plan, 'plan-scroll', y - 20);
      await shot(plan, 'plan-block-scrolled');
    }
    await plan.close();
    console.log(`pixel-shots: Week title at ${at.weekTitle} dp, its first block ("This week" progress) at ${at.weekFirst} dp`);
    console.log(`pixel-shots: Block title at ${at.blockTitle} dp, its first block ("Weekly km" card) at ${at.blockFirst} dp`);

    if (want('week-block-side-by-side')) {
      // Week | Block, with a line across both at Week's title and at Week's first content block.
      const img = (name) => `data:image/png;base64,${fs.readFileSync(file(name)).toString('base64')}`;
      const page = await browser.newPage({ viewport: { width: 2 * W + 12, height: H }, deviceScaleFactor: 2 });
      await page.setContent(`<body style="margin:0;background:#000">
        <div style="position:relative;display:flex;gap:12px;width:${2 * W + 12}px">
          <img src="${img('plan-week-top')}" style="width:${W}px;height:${H}px"><img src="${img('plan-block-top')}" style="width:${W}px;height:${H}px">
          ${[[at.weekTitle, 'title'], [at.weekFirst, 'first block']].filter(([y]) => y != null).map(([y, what]) => `
            <div style="position:absolute;left:0;right:0;top:${y}px;border-top:1px solid #FF6B66"></div>
            <div style="position:absolute;right:4px;top:${y + 2}px;font:600 10px system-ui;color:#FF6B66">Week ${what}</div>`).join('')}
        </div></body>`);
      await page.waitForTimeout(300);
      await shot(page, 'week-block-side-by-side');
      await page.close();
    }

    if (want('progress-top')) {
      const page = await open('/progress');
      if (!(await page.locator(sel('progress-screen')).filter({ visible: true }).count())) {
        await page.getByRole('tab', { name: 'Progress' }).first().dispatchEvent('click').catch(() => {});
      }
      await visible(page, 'progress-screen').waitFor({ timeout: 20000 });
      await page.waitForTimeout(600);
      await shot(page, 'progress-top');
      await page.close();
    }

    // A session's detail: this week's long run (Sun 6 Dec), and the race (week 25, opened from its week as a runner does).
    for (const [name, url, row] of [['session-long', '/plan', 'open-2026-12-06-long'], ['session-race', '/plan?week=25', null]]) {
      if (!want(name)) continue;
      const page = await open(url, 'week-title');
      await page.waitForTimeout(800);
      const rows = row ? page.locator(sel(row)) : page.locator('[data-testid^="open-"][data-testid$="-race"]');
      if (!(await rows.count())) { notes.push(`${name}: no such session on the week shown`); await page.close(); continue; }
      await rows.first().dispatchEvent('click');
      const found = await visible(page, 'session').waitFor({ timeout: 20000 }).then(() => true, () => false);
      if (!found) { notes.push(`${name}: the session did not open`); await page.close(); continue; }
      await page.waitForTimeout(700);
      await shot(page, name);
      await page.close();
    }

    if (want('run-splits')) {
      const page = await open('/plan/run/fixture-sharpener_4x1km', 'verdict');
      await tap(page, 'splits-toggle');
      const y = await topOf(page, 'splits');
      if (y != null) await scrollBy(page, 'run', y - 320);  // the steps card above the splits, scrolled up to the header
      await shot(page, 'run-splits');
      await page.close();
    }
  } finally {
    await browser.close();
    server.close();
  }
  notes.forEach((n) => console.log(`  NOTE  ${n}`));
  console.log(`pixel-shots: wrote ${written.length} screenshots to ${OUT}: ${written.join(', ')}`);
})();
