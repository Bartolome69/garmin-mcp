#!/usr/bin/env node
// The tab bar (design brief): five tabs, Today / Plan / Progress / Coach / You, a 24 px icon and a 12 px label,
// the selected one in the text colour and the others muted, a pill indicator on Android in `line`. Drives the web
// build (the Android layout: Material 3 navigation bar) at 360 and 390 pt, at 100% and 200% text, dark only:
//   - the five labels, in that order, none cut or overlapping;
//   - the selected one in the text colour (244, 243, 238) and the others in muted (154, 152, 146);
//   - opening Progress selects it, and it draws the race estimate and the weekly volume (sample data);
//   - nothing scrolls sideways and the page throws no errors.
//
// The web export draws expo-router's web fallback for native tabs (a row at the top, 13 px labels, content-sized tabs), not the
// iOS/Android bar, so the 24 px icon, 12 px label, 44 pt target and `line` pill are asserted in shell.test.tsx on the layout's
// props and need a device to see. What the web can prove (names, order, selection, colours) is checked here.
//
//   node scripts/tabbar-check.js <web-build-dir> [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { MID_PLAN, pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const H = 800;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const LABELS = ['Today', 'Plan', 'Progress', 'Coach', 'You'];
const TEXT = 'rgb(244, 243, 238)', MUTED = 'rgb(154, 152, 146)';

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
    const page = await browser.newPage({ viewport: { width, height: H }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await pinDay(page, MID_PLAN);
    await page.goto(`${base}/today`);
    await page.waitForSelector('[data-testid="week"]', { timeout: 20000 });
    await page.waitForTimeout(600);
    const where = `Tab bar at ${width} pt`;

    const read = () => page.getByRole('tab').evaluateAll((els, labels) => els
      .filter((el) => el.getBoundingClientRect().width > 0 && labels.some((l) => el.textContent.includes(l)))
      .map((el) => {
        const b = el.getBoundingClientRect();
        const word = Array.from(el.querySelectorAll('*')).filter((n) => !n.children.length && n.textContent.trim()).pop() || el;
        const cs = getComputedStyle(word);
        return { text: el.textContent.trim(), left: b.left, right: b.right, top: b.top, width: b.width, height: b.height,
          size: cs.fontSize, colour: cs.color, scrollW: el.scrollWidth, clientW: el.clientWidth };
      }), LABELS);
    let tabs = await read();
    check(JSON.stringify(tabs.map((t) => t.text)) === JSON.stringify(LABELS), `${where}: the tabs are ${LABELS.join(' / ')} (${tabs.map((t) => t.text).join(' / ')})`);
    check(tabs.every((t, i) => !i || t.left >= tabs[i - 1].right - 0.5), `${where}: no tab overlaps the next`);
    check(tabs.every((t) => t.scrollW <= t.clientW + 1), `${where}: no label is cut`);
    check(tabs[0] && tabs[0].colour === TEXT && tabs.slice(1).every((t) => t.colour === MUTED), `${where}: Today (selected) is the text colour, the others muted (${tabs.map((t) => t.colour).join(' | ')})`);
    if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `tabbar-today-${width}.png`) }); }

    await page.getByRole('tab', { name: 'Progress' }).click({ timeout: 20000 });
    await page.waitForSelector('[data-testid="progress-screen"]', { timeout: 20000 });
    await page.waitForTimeout(400);
    tabs = await read();
    const prog = tabs.find((t) => t.text === 'Progress');
    check(!!prog && prog.colour === TEXT && tabs.filter((t) => t.text !== 'Progress').every((t) => t.colour === MUTED), `${where}: Progress is selected after opening it (${tabs.map((t) => `${t.text} ${t.colour}`).join(' | ')})`);
    // The restyled Progress (N07) with the sample's synthetic extras: Garmin's race estimate and the weekly volume are drawn.
    const drawn = await Promise.all(['garmin-estimate', 'volume'].map((id) => page.locator(`[data-testid="${id}"]`).count()));
    check(drawn.every((n) => n > 0), `${where}: Progress draws its race estimate and weekly volume`);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth);
    check(!sideways, `${where}: the page does not scroll sideways`);
    check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `tabbar-progress-${width}.png`) });
    await page.close();
  }

  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nthe tab bar: five tabs, selected in the text colour, others muted, at 360 and 390 pt');
  process.exit(failed ? 1 : 0);
})();
