#!/usr/bin/env node
// Nothing cut off mid-word (milestone 14), measured in a browser on the web build of the
// app, where text is really laid out (Jest's renderer doesn't measure text):
//
//   - the Coach's suggestion chips (on an empty conversation): every chip ends inside the screen, and none of its
//     words is wider than its chip (they wrap; before, the row scrolled sideways and the
//     chip at the edge was always cut);
//   - the workout editor (Try it, and Plan's New workout): every chip ends inside the screen,
//     and nothing in it is clipped or cut to one line, with a picker open and without one
//     (the line that says where the paces come from wraps, like the rest);
//   - Today (mid-plan, and the day before week 1): the readiness card, the Coach line and the
//     week strip;
//   - onboarding's result (the import) and the plan reveal;
//   - the send toast, the one a Swap from a session's screen ends on;
//   - Not feeling 100% from Today's card (its days off open) and the toast its change ends on.
//
// On every screen: no word is broken across lines (a word wider than its box), nothing is
// clipped or cut to one line with an ellipsis or a line clamp, and nothing ends outside the
// screen. The sample is dated from the device, so the page's date is pinned (pin-day.js).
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
const { MID_PLAN, PLAN_STARTS_LATER, pinDay } = require('./pin-day');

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

/** In the page: everything under `root` that is cut off sideways, broken mid-word, clamped, or ends outside the screen. */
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
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`"${el.textContent.trim().slice(0, 40)}" is clipped or cut with an ellipsis (${el.scrollWidth} wide in ${el.clientWidth})`);
    const clamp = s.webkitLineClamp || s.getPropertyValue('-webkit-line-clamp');
    if (clamp && clamp !== 'none' && el.scrollHeight > el.clientHeight + 1) problems.push(`"${el.textContent.trim().slice(0, 40)}" is cut to ${clamp} lines`);
    const b = el.getBoundingClientRect();
    if (b.width > 0 && b.right > width + 0.5) problems.push(`"${el.textContent.trim().slice(0, 40)}" ends off the screen (${Math.round(b.right)} of ${width})`);
  }
  // A word drawn across two lines: its box was narrower than the word. (A break at a hyphen, a dash or a slash is a place to break.)
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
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
  return { missing: false, problems: Array.from(new Set(problems)), items: items.length };
}

const pick = (id) => `[data-testid="${id}"]`;
// dispatchEvent rather than a pointer click, as plan-check.js: the web build stacks screens, and a pointer can land on one above.
const tapId = (page, id) => page.locator(pick(id)).last().dispatchEvent('click', undefined, { timeout: 20000 });
const tapStarting = (page, prefix) => page.locator(`[data-testid^="${prefix}"]`).last().dispatchEvent('click', undefined, { timeout: 20000 });

/** A date about five months out, as the goal field reads it ("21 Jun 2027"). */
function raceDateText(today) {
  const d = new Date(Date.parse(`${today}T00:00:00Z`) + 150 * 86400000);
  return `${d.getUTCDate()} ${['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

/** Welcome to the import: Set up my plan, the goal, the paces, Import my runs. Leaves the import's result on the screen. */
async function toResult(page, base) {
  await page.goto(`${base}/onboarding`);
  await tapId(page, 'button-Set up my plan');
  await page.waitForSelector(pick('ob-goal'), { timeout: 20000 });
  await tapId(page, 'distance-Marathon');
  await page.locator(pick('race-name')).fill('London Marathon');
  await page.locator(pick('race-date')).fill(raceDateText(MID_PLAN));
  await page.locator(pick('race-target')).fill('3:15');
  await tapId(page, 'button-Continue');
  await page.waitForSelector(pick('ob-paces'), { timeout: 20000 });
  await tapId(page, 'button-Import my runs');
  await page.waitForSelector(pick('ob-result'), { timeout: 20000 });
}

async function toReveal(page, base) {
  await toResult(page, base);
  await tapId(page, 'button-Looks right');
  await page.waitForSelector(pick('ob-reveal'), { timeout: 20000 });
}

/** A session's Swap, a day picked, the new week, the watch confirm, Confirm and send: the toast the send ends on. */
async function toToast(page, base) {
  await page.goto(`${base}/plan/session/2027-01-27-tempo`);
  await page.waitForSelector(pick('session'), { timeout: 20000 });
  await tapId(page, 'button-Swap');
  await page.waitForSelector(pick('move-sheet'), { timeout: 20000 });
  // The first day that has a session to trade with (the others are disabled).
  await page.locator('[data-testid^="button-"][data-testid*=" · "]:not([aria-disabled="true"])').first().dispatchEvent('click', undefined, { timeout: 20000 });
  await tapId(page, 'button-Review watch changes');
  await tapStarting(page, 'button-Confirm and send');
  await page.waitForSelector(pick('send-toast'), { timeout: 30000 });
}

/** Today, Not feeling 100%: the server's choices for the next session, then the quiet link's days off, 3 picked. */
async function toNot100(page, base) {
  await page.goto(`${base}/today`);
  await page.waitForSelector(pick('week'), { timeout: 20000 });
  await tapId(page, 'button-Not feeling 100%');
  await page.waitForSelector(pick('not100-choices'), { timeout: 20000 });
  await tapId(page, 'not100-more');
  await tapId(page, 'not100-days-3');
  await page.waitForSelector(pick('not100-span'), { timeout: 20000 });
}

/** Today, Not feeling 100%, Lighter run, Change my week: the toast with the watch's words and Undo. */
async function toNot100Toast(page, base) {
  await page.goto(`${base}/today`);
  await page.waitForSelector(pick('week'), { timeout: 20000 });
  await tapId(page, 'button-Not feeling 100%');
  await page.waitForSelector(pick('not100-choices'), { timeout: 20000 });
  await tapId(page, 'not100-lighter');
  await tapId(page, 'button-Change my week');
  await page.waitForSelector(pick('not100-toast'), { timeout: 30000 });
}

/** The Coach on an empty conversation (chips show on an empty thread only): More, then Clear conversation, and its confirm. */
async function toEmptyCoach(page, base) {
  await page.goto(`${base}/today`);
  await page.getByRole('tab', { name: 'Coach' }).click({ timeout: 20000 });
  await page.waitForSelector(pick('coach-more'), { timeout: 20000 });
  await tapId(page, 'coach-more');
  await tapId(page, 'menu-clear');
  await tapId(page, 'button-Clear conversation');
  await page.waitForSelector(pick('coach-chips'), { timeout: 20000 });
}

/** The onboarding landing: week 1 sent. */
async function toLanded(page, base) {
  await toReveal(page, base);
  await tapStarting(page, 'button-Send week 1');
  await tapStarting(page, 'button-Confirm and send');
  await page.waitForSelector(pick('ob-landed'), { timeout: 30000 });
  await page.waitForSelector(pick('landed-list'), { timeout: 30000 });
}

const CASES = [
  // The Coach tab is there once the flags have answered, so it's opened from its tab, as a runner does; chips show on an empty conversation only.
  { name: 'Coach chips', go: toEmptyCoach, root: 'coach-chips', items: 'chip-', shot: 'coach-chips' },
  { name: 'Try it: the workout editor', url: '/onboarding/try', wait: 'paces', root: 'builder', items: 'chip-', shot: 'try-editor' },
  { name: 'Workout editor', url: '/plan/builder?start=intervals', wait: 'paces', root: 'builder', items: 'chip-', shot: 'workout-editor' },
  // A picker open under its row: the target list with the pace under each word.
  { name: 'Workout editor, target picker open', url: '/plan/builder?start=intervals', wait: 'paces', root: 'builder', items: 'chip-', click: 'chip-rep.target', shot: 'workout-editor-target' },
  // Today: the readiness card, the Coach line, the week strip.
  { name: 'Today', url: '/today', wait: 'week', root: 'today', shot: 'today' },
  { name: 'Today, before the plan starts', day: PLAN_STARTS_LATER, url: '/today', wait: 'plan-start', root: 'today', shot: 'today-later' },
  { name: 'Onboarding: the import', go: toResult, root: 'ob-result', shot: 'ob-result' },
  { name: 'Onboarding: the plan reveal', go: toReveal, root: 'ob-reveal', shot: 'ob-reveal' },
  { name: 'Onboarding: week 1 sent', go: toLanded, root: 'ob-landed', shot: 'ob-landed' },
  { name: 'Send toast', go: toToast, root: 'send-toast', shot: 'send-toast' },
  { name: 'Not feeling 100%, days off', go: toNot100, root: 'not100-sheet', shot: 'not100' },
  { name: 'Not feeling 100% toast', go: toNot100Toast, root: 'not100-toast', shot: 'not100-toast' },
];

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  for (const width of [360, 390]) {
    for (const scale of [1, 2]) {
      for (const c of CASES) {
        // A page of its own for each case: the web build keeps what a flow sent, and the date is pinned before anything loads.
        const page = await browser.newPage({ viewport: { width, height: H }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'UTC' });
        const errors = [];
        page.on('pageerror', (e) => errors.push(e.message));
        await pinDay(page, c.day || MID_PLAN);
        const where = `${c.name} at ${width} pt, ${scale * 100}% text`;
        try {
          if (c.go) await c.go(page, base);
          else {
            await page.goto(`${base}${c.url}`);
            if (c.tab) await page.getByRole('tab', { name: c.tab }).click({ timeout: 20000 });
            await page.waitForSelector(pick(c.wait), { timeout: 20000 });
            if (c.click) await tapId(page, c.click);
          }
          // Twice the text size: the words themselves are zoomed (React Native Web sets their sizes in px,
          // so the browser's own text-size setting doesn't reach them), and the layout flows around them.
          // Each word is zoomed by the text size, up to the cap it has (maxFontSizeMultiplier, which ui/Text.tsx writes as data-maxscale on the web).
          if (scale !== 1) {
            await page.evaluate(([root, size]) => {
              for (const el of document.querySelectorAll(`[data-testid="${root}"] [dir="auto"]`)) el.style.zoom = String(Math.min(size, Number(el.dataset.maxscale || size)));
              // Today stacks its readiness columns from font scale 1.5 (TodayView reads the system font scale, which a zoomed web
              // page cannot report; Jest renders them stacked): the check applies the layout the phone picks, as block-check.js does.
              const signals = document.querySelector(`[data-testid="${root}"] [data-testid="signals"]`);
              if (signals) { signals.style.flexDirection = 'column'; for (const col of signals.children) { col.style.width = 'auto'; col.style.flexBasis = 'auto'; } }
            }, [c.root, scale]);
          }
          await page.waitForTimeout(400);
          const r = await page.evaluate(cutOffIn, [cutOff.toString(), c.root, c.items]);
          if (r.missing) { console.log(`  FAIL  ${where}: nothing drawn`); failed++; }
          else if (r.problems.length) { console.log(`  FAIL  ${where}: ${r.problems.join('; ')}`); failed++; }
          else console.log(`  PASS  ${where}${c.items ? `: ${r.items} chips, each inside the screen, no word cut` : ': nothing cut, clipped or broken mid-word'}`);
          if (errors.length) { console.log(`  FAIL  ${where}: page errors: ${errors.join('; ')}`); failed++; }
          if (SHOTS) {
            fs.mkdirSync(SHOTS, { recursive: true });
            await page.screenshot({ path: path.join(SHOTS, `${c.shot}-${width}-${scale * 100}.png`) });
          }
        } catch (err) {
          console.log(`  FAIL  ${where}: ${err.message.split('\n')[0]}`);
          failed++;
        }
        await page.close();
      }
    }
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nnothing is cut off, clipped or broken mid-word on Today, onboarding, the send toast, the Coach chips or the workout editor, at 360 or 390 pt, at 100% or 200% text');
  process.exit(failed ? 1 : 0);
})();

/** Runs cutOff in the page from its source (the function isn't in the page's scope). */
function cutOffIn([source, root, items]) {
  // eslint-disable-next-line no-new-func
  return new Function(`return (${source})`)()(root, items);
}
