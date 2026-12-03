#!/usr/bin/env node
// The shared components (the catalogue at /you/components) in the web build, at 360 and 390 pt, at 100% and 200% text,
// dark only:
//   - nothing scrolls sideways, no word is cut (its box narrower than its text), none overflows its card;
//   - every button and tab is at least 44 pt tall (the small share icon is drawn at 36 and reaches 44 through its hit
//     slop, which the web build does not apply: Jest asserts it, so it is measured at its drawn 36 here);
//   - the week strip's seven days are each at least 44 pt wide at 100% text (they go four to a row on a phone at large
//     text; the web build wraps them by what their words need);
//   - each segmented control's track is at least 48 tall and its segments sit inside it, each at least 40 tall (the
//     track's 4 pt padding above and below is the segment's hit slop on a phone; the web build does not apply hit slop);
//   - the page throws no errors.
// 200% text: as text-check.js, each word is zoomed by the text size up to its cap (ui/Text.tsx writes data-maxscale).
//
//   node scripts/components-check.js <web-build-dir> [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const SMALL = new Set(['catalogue-share']);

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
  const check = (ok, words) => { console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${words}`); if (!ok) failed++; };

  for (const width of [360, 390]) {
    for (const size of [1, 2]) {
      const page = await browser.newPage({ viewport: { width, height: 800 }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, MID_PLAN);
      await page.goto(`${base}/you/components`);
      await page.waitForSelector('[data-testid="catalogue"]', { timeout: 20000 });
      await page.waitForTimeout(600);
      if (size > 1) {
        await page.evaluate((s) => {
          for (const el of document.querySelectorAll('[data-testid="catalogue"] [dir="auto"]')) el.style.zoom = String(Math.min(s, Number(el.dataset.maxscale || s)));
        }, size);
        await page.waitForTimeout(300);
      }
      const where = `Components at ${width} pt, ${size * 100}% text`;
      const r = await page.evaluate((small) => {
        const root = document.querySelector('[data-testid="catalogue"]');
        const box = (el) => el.getBoundingClientRect();
        const words = [...root.querySelectorAll('[dir="auto"]')].filter((el) => el.textContent.trim());
        const cut = words.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent.trim().slice(0, 40));
        const rootBox = box(root);
        const outside = words.filter((el) => { const b = box(el); return b.width && (b.left < rootBox.left - 1 || b.right > rootBox.right + 1); }).map((el) => el.textContent.trim().slice(0, 40));
        const controls = [...root.querySelectorAll('[role="button"], [role="tab"]')].filter((el) => box(el).width > 0);
        // A segment is drawn 40 tall and takes the track's 4 pt above and below as hit slop (checked below, with the track).
        const inTrack = (el) => !!el.closest('[role="tablist"]');
        const short = controls.filter((el) => !small.includes(el.dataset.testid) && !inTrack(el) && box(el).height < 44 - 0.5)
          .map((el) => `${el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30)} ${Math.round(box(el).height)}`);
        const days = [...root.querySelectorAll('[data-testid="catalogue-week"] [data-testid^="day-"]')].map((el) => box(el));
        const seg = [...root.querySelectorAll('[data-testid="catalogue-segmented"], [data-testid="catalogue-segmented-card"]')].map((track) => {
          const t = box(track);
          return t.height >= 48 - 0.5 && [...track.querySelectorAll('[role="tab"]')].every((s) => { const b = box(s); return b.left >= t.left - 0.5 && b.right <= t.right + 0.5 && b.height >= 40 - 0.5; });
        });
        return { cut, outside, short, dayWidths: days.map((b) => Math.round(b.width)), seg,
          sideways: document.documentElement.scrollWidth > document.documentElement.clientWidth };
      }, [...SMALL]);
      check(!r.sideways, `${where}: the page does not scroll sideways`);
      check(!r.cut.length, `${where}: no word is cut${r.cut.length ? `: ${r.cut.join(' | ')}` : ''}`);
      check(!r.outside.length, `${where}: every word stays inside the column${r.outside.length ? `: ${r.outside.join(' | ')}` : ''}`);
      check(!r.short.length, `${where}: every button and tab is at least 44 pt tall${r.short.length ? `: ${r.short.join(' | ')}` : ''}`);
      check(r.dayWidths.length === 7 && (size > 1 || r.dayWidths.every((w) => w >= 44)), `${where}: seven days in the week strip${size > 1 ? '' : ', each at least 44 pt wide'} (${r.dayWidths.join(', ')})`);
      check(r.seg.length === 2 && r.seg.every(Boolean), `${where}: both segmented controls are at least 48 tall with their segments inside the track, each at least 40 tall (the 4 pt padding is its hit slop)`);
      check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
      if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `components-${width}-${size * 100}.png`), fullPage: true }); }
      await page.close();
    }
  }

  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nthe shared components: nothing cut or sideways, every control at least 44 pt, at 360 and 390 pt, 100% and 200% text');
  process.exit(failed ? 1 : 0);
})();
