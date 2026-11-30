#!/usr/bin/env node
// Nothing cut off mid-word (milestone 14), measured in a browser on the web build of the
// app, where text is really laid out (Jest's renderer doesn't measure text):
//
//   - the Coach's suggestion chips: every chip ends inside the screen, and none of its
//     words is wider than its chip (they wrap; before, the row scrolled sideways and the
//     chip at the edge was always cut);
//   - "Try it": the line that says where the paces come from ("Threshold from a 10K of
//     45:00 until a watch is connected") is as wide as its card and not clipped.
//
// At 360 and 390 pt wide (a small Android phone and the boards' iPhone), in the browser's
// own text size and at twice that. An approximation of a phone (the web uses the browser's
// system font), not a replacement for checking on one: docs/native-app/WALKTHROUGHS.md.
//
//   npm run layout   (exports the web build with sample data, then runs the three checks)
//   or: EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//       node scripts/text-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const H = 844;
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

/** In the page: everything under `root` that is cut off sideways, or ends outside the screen. */
function cutOff(rootId, itemPrefix) {
  // The screen the runner is on: the web build keeps the other tabs' screens mounted beside it.
  const roots = Array.from(document.querySelectorAll(`[data-testid="${rootId}"]`)).filter((el) => el.getBoundingClientRect().width > 0);
  const root = roots[roots.length - 1];
  if (!root) return { missing: true, problems: [], items: 0 };
  const problems = [];
  const width = window.innerWidth;
  const items = itemPrefix ? Array.from(root.querySelectorAll(`[data-testid^="${itemPrefix}"]`)) : [root];
  for (const el of items) {
    const b = el.getBoundingClientRect();
    const name = el.getAttribute('data-testid');
    if (b.right > width + 0.5 || b.left < -0.5) problems.push(`${name} runs off the screen (${Math.round(b.left)} to ${Math.round(b.right)} of ${width})`);
  }
  for (const el of root.querySelectorAll('*')) {
    // Leaves that hold words.
    if (el.children.length || !el.textContent.trim()) continue;
    const s = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`"${el.textContent.trim().slice(0, 40)}" is clipped (${el.scrollWidth} wide in ${el.clientWidth})`);
    if (s.textOverflow === 'ellipsis' && s.whiteSpace === 'nowrap') problems.push(`"${el.textContent.trim().slice(0, 40)}" is cut to one line`);
    const b = el.getBoundingClientRect();
    if (b.width > 0 && b.right > width + 0.5) problems.push(`"${el.textContent.trim().slice(0, 40)}" ends off the screen (${Math.round(b.right)} of ${width})`);
  }
  return { missing: false, problems: Array.from(new Set(problems)), items: items.length };
}

const CASES = [
  // The Coach tab is there once the flags have answered, so it's opened from its tab, as a runner does.
  { name: 'Coach chips', url: '/today', tab: 'Coach', wait: 'coach-chips', root: 'coach-chips', items: 'chip-', shot: 'coach-chips' },
  { name: 'Try it: where the paces come from', url: '/onboarding/try', wait: 'adjust-source', root: 'adjust', items: null, shot: 'try-paces' },
];

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  for (const width of [360, 390]) {
    for (const scale of [1, 2]) {
      const page = await browser.newPage({ viewport: { width, height: H }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1 });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      for (const c of CASES) {
        const where = `${c.name} at ${width} pt, ${scale * 100}% text`;
        try {
          await page.goto(`${base}${c.url}`);
          if (c.tab) await page.getByRole('tab', { name: c.tab }).click({ timeout: 20000 });
          await page.waitForSelector(`[data-testid="${c.wait}"]`, { timeout: 20000 });
          // Twice the text size: the words themselves are zoomed (React Native Web sets their sizes in px,
          // so the browser's own text-size setting doesn't reach them), and the layout flows around them.
          if (scale !== 1) await page.addStyleTag({ content: `[data-testid="${c.root}"] [dir="auto"] { zoom: ${scale}; }` });
          await page.waitForTimeout(400);
          const r = await page.evaluate(cutOffIn, [cutOff.toString(), c.root, c.items]);
          if (r.missing) { console.log(`  FAIL  ${where}: nothing drawn`); failed++; continue; }
          if (r.problems.length) { console.log(`  FAIL  ${where}: ${r.problems.join('; ')}`); failed++; }
          else console.log(`  PASS  ${where}${c.items ? `: ${r.items} chips, each inside the screen, no word cut` : ': on a line of its own, not clipped'}`);
          if (SHOTS) {
            fs.mkdirSync(SHOTS, { recursive: true });
            await page.screenshot({ path: path.join(SHOTS, `${c.shot}-${width}-${scale * 100}.png`) });
          }
        } catch (err) {
          console.log(`  FAIL  ${where}: ${err.message.split('\n')[0]}`);
          failed++;
        }
      }
      if (errors.length) { console.log(`  FAIL  ${width} pt: page errors: ${errors.join('; ')}`); failed++; }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nno chip or pace line is cut off at 360 or 390 pt, at 100% or 200% text');
  process.exit(failed ? 1 : 0);
})();

/** Runs cutOff in the page from its source (the function isn't in the page's scope). */
function cutOffIn([source, root, items]) {
  // eslint-disable-next-line no-new-func
  return new Function(`return (${source})`)()(root, items);
}
