#!/usr/bin/env node
// Today's tidy-up in a real browser, on the web build of the app with sample data (Jest does not lay text
// out), at 360 and 390 pt wide, in the browser's own text size and at twice that (the words are zoomed by
// text-check.js's mechanism), dark only, on a day with a done run, today, planned days and a rest day:
//   - the week card's title reads "This week" whole, on one line, clear of the figures, never cut or ellipsised;
//   - the share icon on the next-run card is a 20 pt glyph in a 44 x 44 square (Dec 7; it was 36 drawn with hit slop, which the web
//     build doesn't draw) making the target 44 x 44; at 100% text it sits in the card's top right; at every size it is clear
//     of the label, the watch status and the title, and there is no "Share" pill and no "Share tomorrow" button;
//   - every day of the week strip is a whole column at least 44 wide and 44 tall, none overlapping another, all inside the
//     card; a done day and a planned day are buttons, a rest day is not;
//   - "See the session" is the inverse pill (the screen's main action), not red;
//   - nothing on Today is cut, clipped, broken mid-word, ends in an ellipsis or off the screen, and the page does not scroll sideways
//     (at 200% the readiness columns are left out of the mid-word test: on a phone at that size the app stacks them, from the
//     system's font scale, which the zoomed web page can't report; Jest renders them stacked at 200%);
//   - tapping a done day opens its run, a planned day opens its session (the screen the Plan tab opens) and a rest day opens nothing.
//
// An approximation of a phone (the web uses the browser's system font), not a replacement for checking on one:
// docs/native-app/WALKTHROUGHS.md.
//
//   npm run layout   (exports the web build with sample data, then runs this with the others)
//   or: EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//       node scripts/today-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const H = 844;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
// "See the session" is the inverse pill (ink fill), the design system's other main action.
const ACCENT = { dark: 'rgb(244, 243, 238)' };
const BRAND = { dark: 'rgb(217, 58, 53)' };

// Wed 20 Jan 2027: Mon 18 done (no recorded run: opens its session), Tue 19 done (a run), Wed 20 today (easy, run this morning: Done today, Fri's intervals next), Thu 21 rest, Fri 22 intervals, Sat 23 rest, Sun 24 long.
const DAY = '2027-01-20';
const DAYS = ['2027-01-18', '2027-01-19', '2027-01-20', '2027-01-21', '2027-01-22', '2027-01-23', '2027-01-24'];
const BUTTONS = ['2027-01-18', '2027-01-19', '2027-01-20', '2027-01-22', '2027-01-24'];
const PLAIN = ['2027-01-21', '2027-01-23'];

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

/** In the page: everything under Today that is cut off sideways, broken mid-word, clamped, ellipsised, or ends outside the screen. */
function cutOff(skip) {
  const roots = Array.from(document.querySelectorAll('[data-testid="today"]')).filter((el) => el.getBoundingClientRect().width > 0);
  const root = roots[roots.length - 1];
  if (!root) return { missing: true, problems: [] };
  const problems = [];
  const width = window.innerWidth;
  for (const el of root.querySelectorAll('*')) {
    if (el.children.length || !el.textContent.trim()) continue;
    const s = getComputedStyle(el);
    const said = `"${el.textContent.trim().slice(0, 40)}"`;
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`${said} is clipped or cut (${el.scrollWidth} wide in ${el.clientWidth})`);
    if (s.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) problems.push(`${said} has an ellipsis`);
    if (/(…|\.\.\.)$/.test(el.textContent.trim())) problems.push(`${said} ends with an ellipsis`);
    const clamp = s.webkitLineClamp || s.getPropertyValue('-webkit-line-clamp');
    if (clamp && clamp !== 'none' && el.scrollHeight > el.clientHeight + 1) problems.push(`${said} is cut to ${clamp} lines`);
    const b = el.getBoundingClientRect();
    if (b.width > 0 && (b.right > width + 0.5 || b.left < -0.5)) problems.push(`${said} ends off the screen (${Math.round(b.left)} to ${Math.round(b.right)} of ${width})`);
  }
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    if (!node.textContent.trim()) continue;
    if (skip && node.parentElement && node.parentElement.closest(skip)) continue;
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
  return { missing: false, problems: Array.from(new Set(problems)) };
}

/** In the page: the boxes and roles of the elements with these ids (inside Today). */
function facts(ids) {
  const roots = Array.from(document.querySelectorAll('[data-testid="today"]')).filter((el) => el.getBoundingClientRect().width > 0);
  const root = roots[roots.length - 1];
  const box = (r) => ({ left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height });
  const one = (id) => {
    const el = root && root.querySelector(`[data-testid="${id}"]`);
    if (!el) return { id, missing: true };
    const lines = (() => { const range = document.createRange(); range.selectNodeContents(el); return new Set(Array.from(range.getClientRects()).filter((r) => r.width > 0).map((r) => Math.round(r.top))).size; })();
    return { id, ...box(el.getBoundingClientRect()), text: el.textContent.trim(), role: el.getAttribute('role'), label: el.getAttribute('aria-label'), bg: getComputedStyle(el).backgroundColor,
      scrollWidth: el.scrollWidth, clientWidth: el.clientWidth, lines, tabindex: el.getAttribute('tabindex') };
  };
  return { boxes: ids.map(one), page: document.documentElement.scrollWidth, body: document.body.scrollWidth, inner: window.innerWidth,
    pills: Array.from(root.querySelectorAll('[data-testid^="button-Share"], [data-testid="share-today"], [data-testid="share-tomorrow"]')).length,
    shareWords: Array.from(root.querySelectorAll('div, span')).filter((el) => !el.children.length && /^Share( tomorrow.*)?$/.test(el.textContent.trim())).length };
}

const intersects = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
const inside = (a, b) => a.left >= b.left - 0.5 && a.right <= b.right + 0.5 && a.top >= b.top - 0.5 && a.bottom <= b.bottom + 0.5;
const pick = (id) => `[data-testid="${id}"]`;

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  const check = (ok, words) => { console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${words}`); if (!ok) failed++; };

  const RUNS = [
    ...[360, 390].flatMap((w) => [1, 2].map((s) => ({ scheme: 'dark', width: w, scale: s }))),
  ];
  for (const run of RUNS) {
    const where = `Today at ${run.width} pt, ${run.scale * 100}% text, ${run.scheme}`;
    const page = await browser.newPage({ viewport: { width: run.width, height: H }, colorScheme: run.scheme, deviceScaleFactor: SHOTS ? 2 : 1 });
    const errors = [];
    page.on('pageerror', (e) => errors.push(e.message));
    await pinDay(page, DAY);
    try {
      await page.goto(`${base}/today`);
      await page.waitForSelector(pick('week-heading'), { timeout: 20000 });
      await page.waitForTimeout(500);
      if (run.scale !== 1) {
        await page.evaluate((size) => {
          for (const el of document.querySelectorAll('[data-testid="today"] [dir="auto"]')) el.style.zoom = String(Math.min(size, Number(el.dataset.maxscale || size)));
        }, run.scale);
        await page.waitForTimeout(200);
      }
      const ids = ['week', 'week-heading', 'week-km', 'session-card', 'share-run', 'session-open', 'button-See the session', ...DAYS.map((d) => `day-${d}`)];
      const f = await page.evaluate(facts, ids);
      const by = Object.fromEntries(f.boxes.map((b) => [b.id, b]));

      // -- the week card's title --------------------------------------------------------------
      const t = by['week-heading'];
      check(!t.missing && t.text === 'This week', `${where}: the week card's title says "${t.text}", expected "This week"`);
      check(t.scrollWidth <= t.clientWidth + 1 && t.right <= run.width + 0.5 && t.left >= -0.5, `${where}: "This week" is whole (${Math.round(t.scrollWidth)} wide in ${Math.round(t.clientWidth)}, ends at ${Math.round(t.right)} of ${run.width})`);
      check(t.lines === 1, `${where}: "This week" is on one line (${t.lines})`);
      check(!intersects(t, by['week-km']), `${where}: "This week" is clear of the figures`);
      check(inside(t, by.week) && inside(by['week-km'], by.week), `${where}: the title and the figures sit inside the card`);

      // -- the share icon ---------------------------------------------------------------------
      const s = by['share-run'];
      const card = by['session-card'];
      const SLOP = 0;   // IconButton's share variant (Dec 7): the whole 44 pt square is drawn as the target, with no hit slop
      check(!s.missing && s.width + 2 * SLOP >= 44 && s.height + 2 * SLOP >= 44, `${where}: the share icon's target is ${Math.round(s.width + 2 * SLOP)} x ${Math.round(s.height + 2 * SLOP)} (${Math.round(s.width)} drawn; at least 44 x 44)`);
      check(s.label === 'Share this session' && s.role === 'button', `${where}: it is a button named "${s.label}"`);
      check(s.text === '', `${where}: it has no label text ("${s.text}")`);
      if (run.scale === 1) check(s.right <= card.right + 0.5 && card.right - s.right <= 20 && s.top < card.top + 30, `${where}: it sits at the card's top right (${Math.round(card.right - s.right)} from the right edge, ${Math.round(s.top - card.top)} from the top)`);
      check(!intersects(s, by['session-open']), `${where}: it does not overlap the title`);
      const headerRow = await page.evaluate((id) => {
        const root = Array.from(document.querySelectorAll('[data-testid="today"]')).filter((el) => el.getBoundingClientRect().width > 0).pop();
        const icon = root.querySelector(`[data-testid="${id}"]`);
        const row = icon.parentElement;
        const r = (el) => { const b = el.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom }; };
        return Array.from(row.firstElementChild.querySelectorAll('*')).filter((el) => !el.children.length && el.textContent.trim()).map((el) => ({ text: el.textContent.trim(), ...r(el) }));
      }, 'share-run');
      check(headerRow.every((w) => !intersects(w, s)), `${where}: the label and the watch status, on the left, are clear of it (${headerRow.map((w) => w.text).join(', ')})`);
      check(f.pills === 0 && f.shareWords === 0, `${where}: no Share pill and no "Share tomorrow" button (${f.pills} buttons, ${f.shareWords} words)`);

      check(inside(s, card), `${where}: it sits inside the card`);

      // -- "See the session" ------------------------------------------------------------------
      const go = by['button-See the session'];
      check(!go.missing && go.bg === ACCENT[run.scheme], `${where}: "See the session" is the inverse pill (${go.bg}), not red`);
      check(go.bg !== BRAND.dark, `${where}: "See the session" is not red`);

      // -- the week strip ---------------------------------------------------------------------
      const days = DAYS.map((d) => by[`day-${d}`]);
      check(days.every((d) => !d.missing), `${where}: seven days`);
      check(days.every((d) => d.width >= 44 - 0.5 && d.height >= 44), `${where}: every day is at least 44 x 44 (narrowest ${Math.round(Math.min(...days.map((d) => d.width)) * 10) / 10}, shortest ${Math.round(Math.min(...days.map((d) => d.height)))})`);
      check(days.every((a, i) => days.every((b, j) => i === j || !intersects(a, b))), `${where}: no two days overlap`);
      check(days.every((d) => inside(d, by.week)), `${where}: every day sits inside the week card`);
      for (const d of BUTTONS) check(by[`day-${d}`].role === 'button' && /^[A-Z][a-z]+day \d+ [A-Z][a-z]+, .+, (done|planned)/.test(by[`day-${d}`].label), `${where}: ${d} is a button: "${by[`day-${d}`].label}"`);
      for (const d of PLAIN) check(by[`day-${d}`].role !== 'button', `${where}: ${d} is not a button: "${by[`day-${d}`].label}" (role ${by[`day-${d}`].role})`);
      check(by['day-2027-01-21'].label === 'Thursday 21 January, rest day', `${where}: a rest day says "${by['day-2027-01-21'].label}"`);

      // -- the screen as a whole --------------------------------------------------------------
      const cut = (await page.evaluate(cutOff, run.scale !== 1 ? '[data-testid="signals"]' : null)).problems;
      check(!cut.length, `${where}: nothing on Today is cut, clipped, broken mid-word or ellipsised${cut.length ? `: ${cut.join('; ')}` : ''}`);
      check(f.page <= f.inner && f.body <= f.inner, `${where}: the page does not scroll sideways (${f.page} in ${f.inner})`);
      if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `today-${run.width}-${run.scale * 100}-${run.scheme}.png`) }); }

      // -- what a tap does (once, at the usual size: the same code at every width) --------------
      if (run.scale === 1 && run.width === 360 && run.scheme === 'dark') {
        const here = page.url();
        await page.locator(pick('day-2027-01-23')).first().dispatchEvent('click');
        await page.waitForTimeout(500);
        check(page.url() === here && !(await page.locator(pick('run')).count()) && !(await page.locator(pick('session')).count()), `${where}: a rest day opens nothing`);
        await page.locator(pick('day-2027-01-24')).first().dispatchEvent('click');
        await page.waitForSelector(pick('session'), { timeout: 10000 });
        check(/Long/.test(await page.locator(pick('session')).first().textContent()), `${where}: a planned day opens its session (${page.url().replace(base, '')})`);
        await page.goto(`${base}/today`);
        await page.waitForSelector(pick('week-heading'), { timeout: 20000 });
        await page.locator(pick('day-2027-01-19')).first().dispatchEvent('click');
        await page.waitForSelector(pick('run'), { timeout: 10000 });
        check(true, `${where}: a done day opens its run (${page.url().replace(base, '')})`);
      }
      check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
    } catch (err) {
      console.log(`  FAIL  ${where}: ${err.message.split('\n')[0]}`);
      failed++;
    }
    await page.close();
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nToday holds at 360 and 390 pt, at 100% and 200% text: "This week" whole, a 44 pt share icon, 44 pt days, nothing overlaps, clips or scrolls sideways');
  process.exit(failed ? 1 : 0);
})();
