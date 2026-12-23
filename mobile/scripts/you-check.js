#!/usr/bin/env node
// You (the restyle, N09) in a real browser, on the web build of the app with sample data, at 360 and 390 pt
// wide, at the browser's own text size and twice that, dark only:
//   - the header (initial and name), the watch card with its last sync and Refresh, and the rows into its two pages are there;
//   - Training settings and Settings and account, those pages, hold to the same rules;
//   - every button and row on You is at least 44 tall;
//   - nothing on You is cut, clipped, ellipsised or off the screen, and the page does not scroll sideways;
//   - You has no accent fill (nothing needs a reconnect in the sample), and no Crew or assistant brand names.
//
// An approximation of a phone (the web uses the browser's system font), not a replacement for checking on one.
//
//   EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//   node scripts/you-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const ACCENT = 'rgb(221, 44, 37)';
// You and its two pages (Dec 23), and what each has to say.
const PAGES = [
  ['/you', 'you', ['Refresh', 'Synced', 'Activities', 'Notifications', 'Training settings', 'Settings and account']],
  ['/you/training', 'training', ['Heart rate zones', 'Threshold pace', 'Goal race', 'Units']],
  ['/you/account', 'account', ['Assistants', 'What Daash uses', 'Help', 'Sign out']],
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

/** In the page: what on You is cut, too small to tap, or filled with the accent. */
function measure({ accent, id, words }) {
  const roots = Array.from(document.querySelectorAll(`[data-testid="${id}"]`)).filter((el) => el.getBoundingClientRect().width > 0);
  const root = roots[roots.length - 1];
  if (!root) return { missing: true, problems: [] };
  const problems = [];
  const width = window.innerWidth;
  for (const el of root.querySelectorAll('*')) {
    const b = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    if (s.backgroundColor === accent && b.width > 0) problems.push(`an accent fill (${Math.round(b.width)} x ${Math.round(b.height)})`);
    if ((el.getAttribute('role') === 'button' || el.getAttribute('role') === 'switch') && !el.closest('[aria-hidden="true"]') && s.pointerEvents !== 'none') {
      if (b.height > 0 && b.height < 44 - 0.5) problems.push(`"${(el.getAttribute('aria-label') || el.textContent).slice(0, 40)}" is ${Math.round(b.height)} tall`);
    }
    if (el.children.length || !el.textContent.trim()) continue;
    const said = `"${el.textContent.trim().slice(0, 40)}"`;
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`${said} is clipped (${el.scrollWidth} in ${el.clientWidth})`);
    if (/(…|\.\.\.)$/.test(el.textContent.trim())) problems.push(`${said} ends with an ellipsis`);
    if (b.width > 0 && (b.right > width + 0.5 || b.left < -0.5)) problems.push(`${said} ends off the screen (${Math.round(b.left)} to ${Math.round(b.right)} of ${width})`);
  }
  if (document.documentElement.scrollWidth > width + 1) problems.push(`the page scrolls sideways (${document.documentElement.scrollWidth} of ${width})`);
  const text = root.innerText;
  for (const word of words) if (!text.toLowerCase().includes(word.toLowerCase())) problems.push(`no "${word}"`);
  if (/crew|claude|chatgpt|\bplus\b/i.test(text)) problems.push('Crew, Plus or an assistant brand name is on You');
  return { problems };
}

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  try {
    for (const width of [360, 390]) {
      for (const scale of [1, 2]) for (const [at, id, words] of PAGES) {
        const page = await browser.newPage({ viewport: { width, height: 844 }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1 });
        await pinDay(page);
        await page.goto(`${base}${at}`);
        await page.waitForSelector(`[data-testid="${id}"]`, { timeout: 30000 });
        await page.waitForTimeout(400);
        if (scale !== 1) {
          await page.evaluate(([size, root]) => {
            for (const el of document.querySelectorAll(`[data-testid="${root}"] [dir="auto"]`)) el.style.zoom = String(Math.min(size, Number(el.dataset.maxscale || size)));
          }, [scale, id]);
          await page.waitForTimeout(200);
        }
        const { problems, missing } = await page.evaluate(measure, { accent: ACCENT, id, words });
        const where = `${at}, ${width} pt, ${scale * 100}% text`;
        if (missing) { failed++; console.log(`  x ${where}: it did not draw`); }
        else if (problems.length) { failed++; console.log(`  x ${where}:\n${problems.map((p) => `      ${p}`).join('\n')}`); }
        else console.log(`  ok ${where}`);
        if (SHOTS) {
          fs.mkdirSync(SHOTS, { recursive: true });
          await page.screenshot({ path: path.join(SHOTS, `${id}-${width}-${scale * 100}.png`), fullPage: true });
        }
        await page.close();
      }
    }
  } finally {
    await browser.close();
    server.close();
  }
  console.log(failed ? `\n${failed} failed` : '\nYou holds at 360 and 390 pt, at 100% and 200% text: nothing cut or sideways, 44 pt targets, no accent fill');
  process.exit(failed ? 1 : 0);
})();
