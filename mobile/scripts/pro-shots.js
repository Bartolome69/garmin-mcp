#!/usr/bin/env node
// Daash Pro in each state, from a web export with sample data (see layout.js for the export): Goal confidence, You, Today's
// cards and the Coach header at 390 pt, and the same at 360 pt with 200% text, where no word may be cut or leave the screen.
//
//   node scripts/pro-shots.js <web-export-dir> <screenshots-dir>

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = path.resolve(process.argv[3] || 'pro-shots');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };

const CASES = [
  ...['free', 'trial', 'pro', 'ended'].flatMap((s) => [
    { name: `confidence-${s}`, url: `/progress/confidence?pro=${s}`, root: 'confidence-screen', want: s === 'free' || s === 'ended' ? 'confidence-locked' : 'pro-badge' },
    { name: `you-${s}`, url: `/you?pro=${s}`, root: 'you', want: 'you-membership' },
  ]),
  ...['started', 'ending', 'ended'].map((s) => ({ name: `today-${s}`, url: `/today?pro=${s}`, root: 'today', want: 'pro-trial' })),
  { name: 'you-broken', url: '/you?pro=broken', root: 'you', want: 'pro-broken' },
  { name: 'coach-trial', url: '/today?pro=trial', root: 'coach', want: 'pro-chip', screen: true, tab: 'Coach' },
  { name: 'coach-pro', url: '/today?pro=pro', root: 'coach', want: 'pro-badge', screen: true, tab: 'Coach' },
];

(async () => {
  fs.mkdirSync(SHOTS, { recursive: true });
  const server = await new Promise((ok) => {
    const s = http.createServer((req, res) => {
      let file = path.join(ROOT, decodeURIComponent(req.url.split('?')[0]));
      if (!file.startsWith(ROOT) || !fs.existsSync(file) || fs.statSync(file).isDirectory()) file = path.join(ROOT, 'index.html');
      res.writeHead(200, { 'content-type': TYPES[path.extname(file)] || 'application/octet-stream' });
      fs.createReadStream(file).pipe(res);
    });
    s.listen(0, () => ok(s));
  });
  const browser = await chromium.launch();
  let failed = 0;
  for (const c of CASES) {
    for (const [width, size] of [[390, 1], [360, 2]]) {
      const tall = c.screen ? 844 : size > 1 ? 7000 : 2600;
      const page = await browser.newPage({ viewport: { width, height: tall }, colorScheme: 'dark', deviceScaleFactor: size > 1 ? 1 : 2, timezoneId: 'UTC' });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, MID_PLAN);
      await page.goto(`http://localhost:${server.address().port}${c.url}`);
      // The Coach tab is there once the flags have answered, so it's opened from its tab.
      if (c.tab) await page.getByRole('tab', { name: c.tab }).click({ timeout: 20000 });
      const found = await page.waitForSelector(`[data-testid="${c.root}"] [data-testid="${c.want}"] >> visible=true`, { timeout: 20000 }).catch(() => null);
      await page.waitForTimeout(500);
      const bad = await page.evaluate(({ root, z }) => {
        const roots = [...document.querySelectorAll(`[data-testid="${root}"]`)].filter((el) => el.getBoundingClientRect().width > 0);
        const top = roots[roots.length - 1];
        if (!top) return ['no screen'];
        if (z > 1) for (const el of top.querySelectorAll('[dir="auto"]')) el.style.zoom = String(z);
        const edge = top.getBoundingClientRect();
        return [...top.querySelectorAll('[dir="auto"]')].filter((el) => el.textContent.trim()).filter((el) => {
          const b = el.getBoundingClientRect();
          return b.width && (el.scrollWidth > el.clientWidth + 1 || b.right > edge.right + 1);
        }).map((el) => el.textContent.trim().slice(0, 40));
      }, { root: c.root, z: size });
      const ok = !!found && !bad.length && !errors.length;
      if (!ok) failed++;
      console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${c.name} at ${width} pt, ${size * 100}% text${found ? '' : `: no ${c.want}`}${bad.length ? `: cut or outside: ${bad.join(' | ')}` : ''}${errors.length ? `: ${errors.join('; ')}` : ''}`);
      if (size === 1) {
        // A browser draws the tab bar over the top of the screen, where a phone has it at the bottom: left out of the picture.
        await page.evaluate(() => { for (const el of document.querySelectorAll('[role="tablist"]')) el.style.display = 'none'; });
        const height = c.screen ? tall : await page.evaluate((root) => {
          const el = [...document.querySelectorAll(`[data-testid="${root}"]`)].filter((e) => e.getBoundingClientRect().width > 0).pop();
          return el ? Math.min(2600, el.getBoundingClientRect().top + (el.firstElementChild || el).getBoundingClientRect().height + 90) : 844;
        }, c.root);
        await page.setViewportSize({ width, height: Math.ceil(Math.max(height, 844)) });
        await page.waitForTimeout(200);
        await page.screenshot({ path: path.join(SHOTS, `${c.name}.png`) });
      }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nall passed');
  process.exit(failed ? 1 : 0);
})();
