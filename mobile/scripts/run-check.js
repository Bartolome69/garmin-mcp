#!/usr/bin/env node
// Run Detail (restyle N03) and Session detail (N04) in the web build with sample data, at 360 and 390 pt, at 100% and
// 200% text, dark only:
//   - nothing scrolls sideways, no word is cut (its box narrower than its text), none leaves the screen's column;
//   - every button is at least 44 pt tall (the header's small share icon is drawn at 36 and reaches 44 through its hit
//     slop, which the web build does not apply: Jest asserts it);
//   - no two words overlap;
//   - Run Detail: the caps line, the status and verdict, the stats card, "Planned and run" with its chart and table,
//     the splits closed, "What it shows" and "Counts as done" are drawn; with the Coach on (the sample's), "Ask the coach"
//     is the one accent button;
//   - the page throws no errors.
// 200% text: as text-check.js, each word is zoomed by the text size up to its cap (ui/Text.tsx writes data-maxscale).
//
//   node scripts/run-check.js <web-build-dir> [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const SMALL = new Set(['run-share', 'share-session']);
// The run the server's analysis wrote for 1 Dec (its own dates), and the easy run.
const RUNS = [['run-sharpener', '/plan/run/fixture-sharpener_4x1km', '2026-12-01'], ['run-easy', '/plan/run/fixture-easy_run', '2026-12-01']];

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

async function measure(page, rootId, small) {
  return page.evaluate(([id, smallIds]) => {
    const root = [...document.querySelectorAll(`[data-testid="${id}"]`)].filter((e) => e.getBoundingClientRect().width > 0).pop();
    if (!root) return null;
    const box = (el) => el.getBoundingClientRect();
    const words = [...root.querySelectorAll('[dir="auto"]')].filter((el) => el.textContent.trim() && box(el).width > 0);
    const cut = words.filter((el) => el.scrollWidth > el.clientWidth + 1).map((el) => el.textContent.trim().slice(0, 40));
    const r = box(root);
    const outside = words.filter((el) => { const b = box(el); return b.left < r.left - 1 || b.right > r.right + 1; }).map((el) => el.textContent.trim().slice(0, 40));
    // Leaf words only (a word inside another word is the same line).
    const leaves = words.filter((el) => !words.some((o) => o !== el && el.contains(o)));
    const overlap = [];
    for (let i = 0; i < leaves.length; i++) for (let j = i + 1; j < leaves.length; j++) {
      const a = box(leaves[i]), b = box(leaves[j]);
      const x = Math.min(a.right, b.right) - Math.max(a.left, b.left), y = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (x > 2 && y > 2) overlap.push(`${leaves[i].textContent.trim().slice(0, 20)} / ${leaves[j].textContent.trim().slice(0, 20)}`);
    }
    const controls = [...document.querySelectorAll('[role="button"]')].filter((el) => box(el).width > 0 && (root.contains(el) || smallIds.includes(el.dataset.testid)));
    const short = controls.filter((el) => !smallIds.includes(el.dataset.testid) && box(el).height < 44 - 0.5)
      .map((el) => `${el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30)} ${Math.round(box(el).height)}`);
    const ids = new Set([...root.querySelectorAll('[data-testid]')].map((el) => el.dataset.testid));
    return { cut, outside, overlap, short, ids: [...ids], sideways: document.documentElement.scrollWidth > document.documentElement.clientWidth };
  }, [rootId, [...small]]);
}

async function zoom(page, rootId, size) {
  if (size <= 1) return;
  await page.evaluate(([id, s]) => {
    for (const el of document.querySelectorAll(`[data-testid="${id}"] [dir="auto"]`)) el.style.zoom = String(Math.min(s, Number(el.dataset.maxscale || s)));
  }, [rootId, size]);
  await page.waitForTimeout(300);
}

async function grow(page, rootId) {
  const hidden = await page.evaluate((id) => {
    const el = [...document.querySelectorAll(`[data-testid="${id}"]`)].filter((e) => e.getBoundingClientRect().width > 0).pop();
    return el ? Math.max(0, el.scrollHeight - el.clientHeight) : 0;
  }, rootId);
  const vp = page.viewportSize();
  await page.setViewportSize({ width: vp.width, height: vp.height + hidden });
  await page.waitForTimeout(300);
}

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  const check = (ok, words) => { console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${words}`); if (!ok) failed++; };
  const report = (where, r) => {
    check(!!r, `${where}: drawn`);
    if (!r) return;
    check(!r.sideways, `${where}: the page does not scroll sideways`);
    check(!r.cut.length, `${where}: no word is cut${r.cut.length ? `: ${r.cut.join(' | ')}` : ''}`);
    check(!r.outside.length, `${where}: every word stays inside the column${r.outside.length ? `: ${r.outside.join(' | ')}` : ''}`);
    check(!r.overlap.length, `${where}: no two words overlap${r.overlap.length ? `: ${r.overlap.slice(0, 6).join(' | ')}` : ''}`);
    check(!r.short.length, `${where}: every button is at least 44 pt tall${r.short.length ? `: ${r.short.join(' | ')}` : ''}`);
  };

  for (const width of [360, 390]) {
    for (const size of [1, 2]) {
      for (const [name, url, day] of RUNS) {
        const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await pinDay(page, day);
        await page.goto(`${base}${url}`);
        await page.waitForSelector('[data-testid="verdict"]', { timeout: 20000 });
        await page.waitForTimeout(600);
        await zoom(page, 'run', size);
        await grow(page, 'run');
        const where = `${name} at ${width} pt, ${size * 100}% text`;
        const r = await measure(page, 'run', SMALL);
        report(where, r);
        if (r && name === 'run-easy') check(['planned-and-run', 'km-chart', 'steps'].every((t) => r.ids.includes(t)), `${where}: planned and run is drawn km by km`);
        if (r && name === 'run-sharpener') {
          const want = ['run-header', 'run-status', 'verdict', 'stats-card', 'planned-and-run', 'planned-chart', 'steps', 'splits-toggle'];
          check(want.every((t) => r.ids.includes(t)) && !r.ids.includes('splits-table'), `${where}: every section is drawn, the splits closed`);
          const accents = await page.evaluate(() => [...document.querySelectorAll('[data-testid="run"] [role="button"]')]
            .filter((el) => getComputedStyle(el).backgroundColor === 'rgb(221, 44, 37)').map((el) => el.textContent.trim()));
          check(accents.length === 1 && accents[0] === 'Ask the coach', `${where}: "Ask the coach" is the one accent button (${accents.join(', ') || 'none'})`);
        }
        check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
        if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `${name}-${width}-${size * 100}.png`) }); }
        await page.close();
      }

      const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, MID_PLAN);
      await page.goto(`${base}/plan`);
      await page.waitForSelector('[data-testid="week-title"]', { timeout: 20000 });
      await page.locator(`[data-testid^="open-${MID_PLAN}-"]:not([data-testid*="-rest"])`).first().dispatchEvent('click');
      await page.waitForSelector('[data-testid="steps"]', { timeout: 20000 });
      await page.waitForTimeout(500);
      await zoom(page, 'session', size);
      await grow(page, 'session');
      const where = `session at ${width} pt, ${size * 100}% text`;
      report(where, await measure(page, 'session', SMALL));
      check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
      if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `session-${width}-${size * 100}.png`) });
      await page.close();
    }
  }

  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nRun Detail and Session detail: nothing cut, overlapping or sideways, every button at least 44 pt, at 360 and 390 pt, 100% and 200% text');
  process.exit(failed ? 1 : 0);
})();
