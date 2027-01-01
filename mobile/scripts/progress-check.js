#!/usr/bin/env node
// Progress at 360 and 390 pt, 100% and 200% text (design N07): the normal screen, the first connect
// (the sample before week 1, 12 weeks imported), and every section open with the Long runs and the
// Quality tab. Nothing cut, broken mid-word or ending off the screen, no sideways scroll, every button
// and tab at least 44 pt (the recap's small share icon has a 44 pt hit slop), and each section drawn.
// Every chart that can be tapped is, week by week, and nothing under it may move.
// With a screenshots directory: one full-length shot per state and width at 100% text (2x).
//
//   node scripts/progress-check.js <web-export-dir> [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, PLAN_STARTS_LATER, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const SMALL = new Set(['recap-share']);

const STATES = [
  { name: 'N07-progress', url: '/progress', day: MID_PLAN, want: ['goal-confidence', 'snapshot', 'fitness', 'volume', 'records'],
    still: [['plan-weeks', 20], ['tile-viz-bars', 4], ['volume-weeks', 12], ['easy-points', 12], ['load-weeks', 16]] },
  { name: 'N07-progress-first', url: '/progress', day: PLAN_STARTS_LATER, want: ['progress-sync', 'snapshot', 'fitness', 'volume', 'records'] },
  { name: 'N07-progress-long-open', url: '/progress?open=long', day: MID_PLAN, want: ['long-chart', 'long-detail', 'volume-detail'], still: [['long-weeks', 20]] },
  { name: 'N07-progress-quality-open', url: '/progress?open=quality', day: MID_PLAN, want: ['quality-chart-threshold', 'quality-detail', 'volume-detail'], still: [['quality-points', 8]] },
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
  const check = (ok, words) => { console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${words}`); if (!ok) failed++; };

  for (const s of STATES) {
    for (const width of [360, 390]) {
      for (const size of [1, 2]) {
        // Tall enough that the whole scroll view is laid out and in the shot.
        const page = await browser.newPage({ viewport: { width, height: size > 1 ? 9000 : 5200 }, colorScheme: 'dark', deviceScaleFactor: SHOTS && size === 1 ? 2 : 1, timezoneId: 'UTC' });
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await pinDay(page, s.day);
        await page.goto(`${base}${s.url}`);
        await page.waitForSelector('[data-testid="progress-screen"]', { timeout: 20000 });
        await page.waitForTimeout(800);
        if (size > 1) {
          await page.evaluate((z) => {
            for (const el of document.querySelectorAll('[data-testid="progress-screen"] [dir="auto"]')) el.style.zoom = String(z);
          }, size);
          await page.waitForTimeout(300);
        }
        const where = `${s.name} at ${width} pt, ${size * 100}% text`;
        const r = await page.evaluate(({ small, want }) => {
          const roots = [...document.querySelectorAll('[data-testid="progress-screen"]')].filter((el) => el.getBoundingClientRect().width > 0);
          const root = roots[roots.length - 1];
          const box = (el) => el.getBoundingClientRect();
          const words = [...root.querySelectorAll('[dir="auto"]')].filter((el) => el.textContent.trim());
          const cut = words.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent.trim().slice(0, 40));
          const rootBox = box(root);
          const outside = words.filter((el) => { const b = box(el); return b.width && (b.left < rootBox.left - 1 || b.right > rootBox.right + 1); }).map((el) => el.textContent.trim().slice(0, 40));
          const controls = [...root.querySelectorAll('[role="button"], [role="tab"]')].filter((el) => box(el).width > 0);
          const inTrack = (el) => !!el.closest('[role="tablist"]');
          const short = controls.filter((el) => !small.includes(el.dataset.testid) && !inTrack(el) && box(el).height < 44 - 0.5)
            .map((el) => `${el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30)} ${Math.round(box(el).height)}`);
          const missing = want.filter((id) => ![...root.querySelectorAll(`[data-testid="${id}"]`)].some((el) => box(el).width > 0));
          const ellipsis = words.filter((el) => /(…|\.\.\.)$/.test(el.textContent.trim())).map((el) => el.textContent.trim().slice(0, 40));
          return { cut, outside, short, missing, ellipsis, sideways: document.documentElement.scrollWidth > document.documentElement.clientWidth };
        }, { small: [...SMALL], want: s.want });
        check(!r.missing.length, `${where}: every section is drawn${r.missing.length ? `; missing ${r.missing.join(', ')}` : ''}`);
        check(!r.sideways, `${where}: the page does not scroll sideways`);
        check(!r.cut.length && !r.ellipsis.length, `${where}: no word is cut${r.cut.length || r.ellipsis.length ? `: ${[...r.cut, ...r.ellipsis].join(' | ')}` : ''}`);
        check(!r.outside.length, `${where}: every word stays inside the column${r.outside.length ? `: ${r.outside.join(' | ')}` : ''}`);
        check(!r.short.length, `${where}: every button and tab is at least 44 pt tall${r.short.length ? `: ${r.short.join(' | ')}` : ''}`);
        check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
        if (SHOTS && size === 1) {
          fs.mkdirSync(SHOTS, { recursive: true });
          const content = await page.evaluate(() => {
            const roots = [...document.querySelectorAll('[data-testid="progress-screen"]')].filter((el) => el.getBoundingClientRect().width > 0);
            const inner = roots[roots.length - 1].firstElementChild;
            return Math.ceil(inner.getBoundingClientRect().bottom) + 90;
          });
          await page.screenshot({ path: path.join(SHOTS, `${s.name}-${width}.png`), clip: { x: 0, y: 0, width, height: Math.min(content, 5200) } });
        }
        if (s.still && size === 1) {
          // Every week of every chart that can be tapped: nothing under it moves, however long the line above it is.
          const tops = () => page.evaluate(() => ['plan-open-week', 'tile-viz-bars', 'volume', 'volume-chart', 'fitness', 'easy-chart', 'long-chart', 'quality-chart-threshold', 'load-chart', 'records'].map((id) => {
            const el = [...document.querySelectorAll(`[data-testid="${id}"]`)].find((e) => e.getBoundingClientRect().width > 0);
            return `${id} ${el ? Math.round(el.getBoundingClientRect().top + window.scrollY) : 'gone'}`; }).join());
          const was = await tops(), moved = [];
          let taps = 0;
          for (const [id, n] of s.still) {
            const b = await page.locator(`[data-testid="${id}"]:visible`).first().boundingBox();
            for (let i = 0; i < n; i++) {
              await page.mouse.click(b.x + ((i + 0.5) / n) * b.width, b.y + b.height / 2);
              taps++;
              const now = await tops();
              if (now !== was) moved.push(`${id} ${i + 1}: ${now}`);
            }
          }
          check(!moved.length, `${where}: nothing moves over ${taps} taps${moved.length ? `: was ${was}; ${moved.slice(0, 3).join(' | ')}` : ''}`);
        }
        await page.close();
      }
    }
  }

  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nProgress: every section drawn, nothing cut or sideways, every control at least 44 pt, at 360 and 390 pt, 100% and 200% text');
  process.exit(failed ? 1 : 0);
})();
