#!/usr/bin/env node
// Progress on Free, in the trial and on Pro, with a long history, a little and none: the native screen, from a web export
// with sample data, drawing the same runner's answers as the web app's test (tests/fixtures/progress_deeper.json), so the two
// can be put side by side. Nothing may leave the screen, at 390 pt and at 360 pt with 200% text; what comes into view counts once.
//
//   node scripts/progress-deeper-shots.js <web-export-dir> <screenshots-dir>
const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = path.resolve(process.argv[3] || 'progress-deeper-shots');
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const read = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, '../../tests/fixtures', name), 'utf8'));
const ANSWERS = read('progress_answers.json'), CASES = read('progress_deeper.json');

async function one(browser, port, name, width, size) {
  const c = CASES[name], answer = { ...ANSWERS[c.on], deeper: c.deeper };
  const page = await browser.newPage({ viewport: { width, height: 9000 }, colorScheme: 'dark', deviceScaleFactor: size > 1 ? 1 : 2, timezoneId: 'UTC' });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  await pinDay(page, answer.today);
  await page.addInitScript((h) => { globalThis.daashHarness = h; }, { progress: answer, confidence: c.confidence });
  await page.goto(`http://localhost:${port}/progress?pro=${name.split(',')[0]}`);
  const root = '[data-testid="progress-screen"]';
  await page.waitForSelector(`${root} >> visible=true`, { timeout: 20000 });
  await page.waitForTimeout(600);
  const got = await page.evaluate(({ root, z }) => {
    const top = [...document.querySelectorAll(root)].find((el) => el.getBoundingClientRect().width > 0);
    if (z > 1) for (const el of top.querySelectorAll('[dir="auto"]')) el.style.zoom = String(z);
    const edge = top.getBoundingClientRect();
    return {
      height: Math.ceil(top.firstElementChild.getBoundingClientRect().height),
      out: [...top.querySelectorAll('[dir="auto"]')].filter((el) => el.textContent.trim() && el.closest('[aria-hidden="true"]') === null)
        .filter((el) => { const b = el.getBoundingClientRect(); return b.width && (b.right > edge.right + 1 || b.left < edge.left - 1 || el.scrollWidth > el.clientWidth + 1); }).map((el) => el.textContent.slice(0, 50)),
      sections: [...top.querySelectorAll('[data-testid^="deeper-"]')].map((el) => el.dataset.testid).filter((id) => /-(trends|estimate|records|recaps|balance)$/.test(id)).map((id) => id.replace(/.*-/, '')),
    };
  }, { root, z: size });
  const want = c.deeper.sections.map((s) => s.key).join();
  const bad = [...errors, ...got.out.map((w) => `off the screen: ${w}`), ...(got.sections.join() === want ? [] : [`sections ${got.sections} not ${want}`])];
  // The preview's own tab bar and banner float over the title.
  await page.evaluate(() => { for (const el of document.querySelectorAll('[role="tablist"][aria-label="Main"]')) el.style.display = 'none'; });
  await page.setViewportSize({ width, height: Math.min(9000, got.height + 60) });
  if (size === 1) await page.screenshot({ path: path.join(SHOTS, `native-${name.replace(', ', '-').replaceAll(' ', '-')}.png`) });
  await page.close();
  console.log(`  ${bad.length ? 'FAIL' : 'PASS'}  ${name} at ${width} pt, ${size * 100}%${bad.length ? `: ${bad.slice(0, 6).join('; ')}` : ''}`);
  return bad.length;
}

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
  for (const name of Object.keys(CASES)) {
    failed += (await Promise.all([[390, 1], [360, 2]].map(([w, z]) => one(browser, server.address().port, name, w, z)))).reduce((a, b) => a + b, 0);
  }
  await browser.close();
  server.close();
  console.log(failed ? `${failed} problem(s)` : 'all passed');
  process.exit(failed ? 1 : 0);
})();
