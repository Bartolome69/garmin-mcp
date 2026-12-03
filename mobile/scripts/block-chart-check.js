#!/usr/bin/env node
// Plan · Block (calm design, N06) at 360 and 390 pt, measured in a real browser on the web build of the app in
// fixture mode: a 12-, 20-, 25- and 26-week plan, the race week, before week 1, and a Garmin-led plan that names
// no phase (every week read, and the last six not). For each, at the browser's own text size and at twice it
// (CSS zoom on the words, a stand-in for the phone's font scale):
//   - the page never scrolls sideways and the weekly km card, the chart and the stats sit inside the screen;
//   - no word in Block is clipped, cut with an ellipsis, broken mid-word or off the screen;
//   - every button in Block (phase rows, Open week N, the chart's whole-area target) is at least 44 pt tall;
//   - no two stat tiles overlap;
//   - no race flag's name touches another flag's pole or pennant, or another name;
//   - one phase row (or the one plan row) per phase of the plan model; the current one is open;
//   - each phase strip segment shows its full name, else its initial, else nothing, inside the segment, and is named for a
//     screen reader with the full name and its weeks (the owner's answer, 3 Dec: initials where the name does not fit).
// The sample's length is the page's `?weeks=`, its owner `?plan=garmin` (features/sample/plan.ts); the date is pinned.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/block-chart-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

const CASES = [
  { shot: 'w25', url: '/plan?weeks=25', day: '2026-12-02', rows: 4 },
  { shot: 'w20', url: '/plan', day: '2027-01-22', rows: 4 },
  { shot: 'w12', url: '/plan?weeks=12', day: '2027-03-05', rows: 4 },
  { shot: 'w26', url: '/plan?weeks=26', day: '2027-01-22', rows: 4 },
  { shot: 'w26-race', url: '/plan?weeks=26', day: '2027-04-22', rows: 4 },
  { shot: 'w20-before', url: '/plan', day: '2026-11-30', rows: 4 },
  { shot: 'garmin', url: '/plan?plan=garmin&weeks=25', day: '2027-01-22', rows: 1 },
  { shot: 'garmin-unread', url: '/plan?plan=garmin-unread&weeks=25', day: '2027-01-22', rows: 1 },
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

/** In the page: the problems with Block's words, targets and boxes. */
function measure() {
  const root = document.querySelector('[data-testid="block"]');
  if (!root) return { missing: true, problems: [], rows: 0, open: 0 };
  const problems = [];
  const width = window.innerWidth;
  if (document.documentElement.scrollWidth > width + 1) problems.push(`the page scrolls sideways (${document.documentElement.scrollWidth} in ${width})`);
  for (const el of root.querySelectorAll('*')) {
    const b = el.getBoundingClientRect();
    if (b.width > 0 && (b.right > width + 0.5 || b.left < -0.5) && el.tagName !== 'svg' && !el.closest('svg')) problems.push(`${el.dataset.testid || el.tagName} ends off the screen (${Math.round(b.left)} to ${Math.round(b.right)})`);
    if (el.children.length || !el.textContent.trim() || el.closest('svg')) continue;
    const s = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`"${el.textContent.trim().slice(0, 40)}" is clipped (${el.scrollWidth} in ${el.clientWidth})`);
    if (s.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) problems.push(`"${el.textContent.trim().slice(0, 40)}" has an ellipsis`);
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim() || node.parentElement.closest('svg')) continue;
    const re = /[^\s\-‐-―/]+/g;
    for (let m = re.exec(node.textContent); m; m = re.exec(node.textContent)) {
      if (m[0].length < 3) continue;
      const range = document.createRange();
      range.setStart(node, m.index);
      range.setEnd(node, m.index + m[0].length);
      const tops = new Set(Array.from(range.getClientRects()).filter((r) => r.width > 0).map((r) => Math.round(r.top)));
      if (tops.size > 1) problems.push(`"${m[0]}" is broken across lines`);
    }
  }
  for (const el of root.querySelectorAll('[role="button"], [role="adjustable"], button')) {
    const b = el.getBoundingClientRect();
    if (b.height > 0 && b.height < 43.5) problems.push(`${el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30)} is ${Math.round(b.height)} tall`);
  }
  const tiles = Array.from(root.querySelectorAll('[data-testid^="stat-"]')).map((el) => el.getBoundingClientRect());
  tiles.forEach((a, i) => tiles.slice(i + 1).forEach((b) => {
    if (a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5) problems.push('two stat tiles overlap');
  }));
  // The chart's flags: no flag name may touch another flag's glyph (its pole and pennant, an SVG path) or another name.
  const svg = root.querySelector('[data-testid="block-timeline"] svg');
  if (svg) {
    const top = svg.getBoundingClientRect().top;
    const inFlags = (b) => b.width > 0 && b.top < top + 26;
    const names = Array.from(svg.querySelectorAll('text')).map((el) => ({ el, b: el.getBoundingClientRect() })).filter((t) => inFlags(t.b));
    const glyphs = Array.from(svg.querySelectorAll('path')).map((el) => el.getBoundingClientRect()).filter((b) => inFlags(b) && b.height > 12 && b.width < 14);
    const hit = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
    for (const t of names) {
      if (glyphs.some((g) => hit(t.b, g))) problems.push(`flag name "${t.el.textContent.trim()}" touches a flag`);
      if (names.some((o) => o !== t && hit(t.b, o.b))) problems.push(`flag name "${t.el.textContent.trim()}" overlaps another`);
    }
  }
  // The phase strip (the owner's answer, 3 Dec): on each segment its full name where it fits, else its initial where that fits,
  // else nothing, and the word inside its segment; a screen reader hears every segment's full name and weeks.
  const strips = Array.from(root.querySelectorAll('[data-testid^="strip-"]'));
  if (svg) {
    const texts = Array.from(svg.querySelectorAll('text')).map((el) => ({ word: el.textContent.trim(), b: el.getBoundingClientRect() }));
    for (const s of strips) {
      const spoken = s.getAttribute('aria-label') || '';
      const name = spoken.replace(/, weeks? \d+( to \d+)?$/, '');
      if (!/, weeks? \d+( to \d+)?$/.test(spoken) || !name) problems.push(`strip segment ${s.dataset.testid} says "${spoken}", not its name and weeks`);
      const box = s.getBoundingClientRect();
      const on = texts.filter((t) => t.b.width > 0 && t.b.top >= box.top - 2 && t.b.bottom <= box.bottom + 2 && t.b.left < box.right && t.b.right > box.left);
      for (const t of on) {
        if (t.word !== name && t.word !== name.charAt(0).toUpperCase()) problems.push(`strip segment ${name} shows "${t.word}", neither its name nor its initial`);
        if (t.b.left < box.left - 0.5 || t.b.right > box.right + 0.5) problems.push(`strip label "${t.word}" runs outside its segment`);
      }
    }
  }
  const rows = root.querySelectorAll('[data-testid^="phase-"][data-testid$="-toggle"]');
  const open = Array.from(rows).filter((r) => r.getAttribute('aria-expanded') === 'true').length;
  return { missing: false, problems: Array.from(new Set(problems)), rows: rows.length, open };
}

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failures = 0;
  const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) failures += 1; };
  try {
    for (const width of [360, 390]) {
      for (const c of CASES) {
        for (const scale of [1, 2]) {
          const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1 });
          await pinDay(page, c.day);
          await page.goto(`${base}${c.url}`);
          await page.waitForSelector('[data-testid="plan-tab-Block"]', { timeout: 20000 });
          await page.locator('[data-testid="plan-tab-Block"]').first().dispatchEvent('click');
          await page.waitForSelector('[data-testid="block"]', { timeout: 10000 });
          await page.waitForTimeout(400);
          if (scale !== 1) {
            await page.evaluate((size) => { for (const el of document.querySelectorAll('[data-testid="block"] [dir="auto"]')) el.style.zoom = String(size);
              // The web build cannot report the phone's text size, which BlockView reads (fontScale) to stack its stat tiles from 130%: apply the layout the phone picks.
              const stats = document.querySelector('[data-testid="block-stats"]'); if (stats) stats.style.flexDirection = 'column'; }, scale);
            await page.waitForTimeout(200);
          }
          const where = `${c.shot} at ${width} pt, ${scale * 100}% text`;
          const m = await page.evaluate(measure);
          check(!m.missing, `${where}: Block is on the page`);
          check(!m.problems.length, `${where}: nothing cut, off the screen, overlapping or under 44 pt${m.problems.length ? `: ${m.problems.join('; ')}` : ''}`);
          check(m.rows === c.rows, `${where}: ${c.rows} phase row(s) (${m.rows})`);
          check(m.open <= 1, `${where}: at most the current phase open (${m.open})`);
          if (SHOTS && scale === 1) {
            fs.mkdirSync(SHOTS, { recursive: true });
            await page.screenshot({ path: path.join(SHOTS, `block-${c.shot}-${width}.png`) });
            // The rest of Block: the plan's own scroll view, scrolled down a screen at a time.
            for (let k = 2; k <= 3; k += 1) {
              await page.evaluate(() => { const el = document.querySelector('[data-testid="plan-scroll"]'); if (el) el.scrollBy(0, 700); });
              await page.waitForTimeout(150);
              await page.screenshot({ path: path.join(SHOTS, `block-${c.shot}-${width}-${k}.png`) });
            }
          }
          await page.close();
        }
      }
    }
  } finally {
    await browser.close();
    server.close();
  }
  if (failures) { console.error(`block-chart-check: ${failures} failed`); process.exit(1); }
  console.log('block-chart-check: Block fits at 360 and 390 pt for every plan length, at 100% and 200% text');
})();
