#!/usr/bin/env node
// The Coach tab (design N08) in the web build at 360 and 390 pt, 100% and 200% text:
//   - the header (pilot label, Coach title, "New conversation" pill, More), the thread, the
//     links under a reply, the thumbs and the composer are all inside the screen, nothing
//     clipped, cut with an ellipsis, clamped or broken mid-word, and nothing scrolls sideways;
//   - the header's pill and the title never sit on each other;
//   - every control in the Coach (buttons, links, thumbs, Send) is at least 44 pt tall;
//   - Send is the one accent fill (a pill) while nothing is typed.
// Opens the Coach from its tab with the sample data (the persona's thread, Coach on).
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/coach-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const HEIGHTS = { 360: 800, 390: 844 };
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

/** In the page: what is wrong with the Coach as drawn. */
function problemsIn() {
  const visible = (el) => { const b = el.getBoundingClientRect(); return b.width > 0 && b.height > 0; };
  const root = Array.from(document.querySelectorAll('[data-testid="coach"]')).filter(visible).pop();
  if (!root) return { missing: true, problems: [] };
  const problems = [];
  const width = window.innerWidth;
  if (document.scrollingElement.scrollWidth > width + 1) problems.push(`the page scrolls sideways (${document.scrollingElement.scrollWidth} of ${width})`);
  for (const el of root.querySelectorAll('*')) {
    if (el.children.length || !el.textContent.trim()) continue;
    const s = getComputedStyle(el);
    const words = el.textContent.trim().slice(0, 40);
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`"${words}" is clipped or cut with an ellipsis`);
    const clamp = s.webkitLineClamp || s.getPropertyValue('-webkit-line-clamp');
    if (clamp && clamp !== 'none' && el.scrollHeight > el.clientHeight + 1) problems.push(`"${words}" is cut to ${clamp} lines`);
    const b = el.getBoundingClientRect();
    if (b.width > 0 && (b.right > width + 0.5 || b.left < -0.5)) problems.push(`"${words}" ends off the screen (${Math.round(b.left)} to ${Math.round(b.right)} of ${width})`);
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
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
  // The header: the pill and More beside (or under) the title, never on it.
  const box = (id) => { const el = Array.from(root.querySelectorAll(`[data-testid="${id}"]`)).filter(visible).pop(); return el && el.getBoundingClientRect(); };
  const overlap = (a, b) => a && b && a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
  const title = Array.from(root.querySelectorAll('[role="heading"]')).filter(visible).find((el) => el.textContent.trim() === 'Coach');
  const pill = box('coach-new'), more = box('coach-more');
  if (!title || !pill || !more) problems.push('the header is missing a part');
  if (box('coach-pilot')) problems.push('a label sits over the title: the header is "Coach" alone');
  else {
    const t = title.getBoundingClientRect();
    for (const [name, b] of [['the title', t]]) {
      if (overlap(b, pill)) problems.push(`"New conversation" sits on ${name}`);
      if (overlap(b, more)) problems.push(`More sits on ${name}`);
    }
  }
  // Every control a full target. (Chips and links are 44 tall; the web build draws the iOS sizes.)
  for (const el of root.querySelectorAll('[role="button"], button, [role="link"]')) {
    if (!visible(el)) continue;
    const b = el.getBoundingClientRect();
    if (b.height < 43.5) problems.push(`${el.getAttribute('data-testid') || el.getAttribute('aria-label') || el.textContent.trim().slice(0, 30)} is ${Math.round(b.height)} pt tall`);
  }
  // Send: the one main-action fill (the inverse pill, ink), while nothing is typed.
  const send = box('coach-send');
  const fills = Array.from(root.querySelectorAll('*')).filter((el) => visible(el) && el.getAttribute('role') === 'button' && ['rgb(244, 243, 238)', 'rgb(221, 44, 37)'].includes(getComputedStyle(el).backgroundColor));
  if (!send) problems.push('no Send');
  if (fills.length !== 1) problems.push(`${fills.length} main-action fills, expected 1 (Send)`);
  return { missing: false, problems: Array.from(new Set(problems)) };
}

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  for (const width of [360, 390]) {
    for (const scale of [1, 2]) {
      const page = await browser.newPage({ viewport: { width, height: HEIGHTS[width] }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, MID_PLAN);
      const where = `Coach at ${width} pt, ${scale * 100}% text`;
      try {
        await page.goto(`${base}/today`);
        // The Coach tab is there once the flags have answered, so it's opened from its tab, as a runner does.
        await page.getByRole('tab', { name: 'Coach' }).click({ timeout: 20000 });
        await page.waitForSelector('[data-testid="coach-send"]', { timeout: 20000 });
        // The sample thread holds no times, so it sits under "Earlier": open it, so the whole thread is drawn.
        const earlier = page.locator('[data-testid="coach-earlier"]');
        if (await earlier.count()) await earlier.last().dispatchEvent('click');
        if (scale !== 1) {
          await page.evaluate((size) => {
            for (const el of document.querySelectorAll('[data-testid="coach"] [dir="auto"]')) el.style.zoom = String(Math.min(size, Number(el.dataset.maxscale || size)));
          }, scale);
        }
        await page.waitForTimeout(500);
        const r = await page.evaluate(problemsIn);
        if (r.missing) { console.log(`  FAIL  ${where}: nothing drawn`); failed++; }
        else if (r.problems.length) { console.log(`  FAIL  ${where}: ${r.problems.join('; ')}`); failed++; }
        else console.log(`  PASS  ${where}: header, thread, links, thumbs and composer whole; controls 44 pt; Send the one fill`);
        if (errors.length) { console.log(`  FAIL  ${where}: page errors: ${errors.join('; ')}`); failed++; }
        if (SHOTS) {
          fs.mkdirSync(SHOTS, { recursive: true });
          await page.screenshot({ path: path.join(SHOTS, `coach-${width}-${scale * 100}.png`) });
        }
      } catch (err) {
        console.log(`  FAIL  ${where}: ${err.message.split('\n')[0]}`);
        failed++;
      }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nthe Coach is whole at 360 and 390 pt, at 100% and 200% text');
  process.exit(failed ? 1 : 0);
})();
