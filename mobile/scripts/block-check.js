#!/usr/bin/env node
// Plan · Week's header and Plan · Block at 360 pt, measured in a real browser on the web build of the
// app (Jest does not lay text out), for a 12-, 20- and 25-week plan, the race week, and the day before
// the plan starts. The sample plan's length is the page's `?weeks=` (features/sample/plan.ts), and the
// page's date is pinned (pin-day.js).
//
// Block:
//   - the timeline has one segment for every week, each at least 6 px wide, none overlapping another,
//     all inside its card, and the page does not scroll sideways;
//   - exactly one segment is the accent (this week's), one peak mark sits over the peak week and one
//     now caret under this week's, and there is no text in the timeline;
//   - the title, the race day ("Race day · Sun 25 Apr", the same in London and in Auckland), the three
//     facts and every phase row: no word wider than its box, nothing clipped, cut to a line or with an
//     ellipsis, nothing off the screen, no two facts on top of each other; one row says Now.
// Week:
//   - the title ("Week 25 of 25 · Race week") shows whole, in full and wrapped, never cut, clear of the
//     chevrons; "This week" on this week is a status; next week says so and offers a Back to this
//     week target at least 44 px square that returns to this week.
//
// At 360 and 390 pt wide, in the browser's own text size and at twice that (the words are zoomed by
// text-check.js's mechanism), in dark and light. An approximation of a phone (the web uses the
// browser's system font), not a replacement for checking on one: docs/native-app/WALKTHROUGHS.md.
//
//   npm run layout:block   (exports the web build with sample data, then runs this)
//   or: EXPO_PUBLIC_DAASH_FIXTURE=1 npx expo export --platform web --output-dir /tmp/web
//       node scripts/block-check.js /tmp/web [screenshots-dir]

const fs = require('fs');
const http = require('http');
const path = require('path');
const { chromium } = require('playwright');
const { pinDay } = require('./pin-day');

const ROOT = path.resolve(process.argv[2] || 'dist');
const SHOTS = process.argv[3];
const H = 844;
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.png': 'image/png', '.ttf': 'font/ttf', '.json': 'application/json' };
const ACCENT = { dark: 'rgb(255, 138, 61)', light: 'rgb(176, 79, 10)' };

const CASES = [
  { name: '20 weeks, week 7', url: '/plan', day: '2027-01-22', weeks: 20, now: 7, title: 'Week 7 of 20 · Build', next: 'Week 8 of 20 · Build' },
  { name: '25 weeks, week 12', url: '/plan?weeks=25', day: '2027-01-22', weeks: 25, now: 12, title: 'Week 12 of 25 · Build', next: 'Week 13 of 25 · Build' },
  { name: '12 weeks, week 5', url: '/plan?weeks=12', day: '2027-03-05', weeks: 12, now: 5, title: 'Week 5 of 12 · Build', next: 'Week 6 of 12 · Build' },
  { name: '25 weeks, race week', url: '/plan?weeks=25', day: '2027-04-22', weeks: 25, now: 25, title: 'Week 25 of 25 · Race week', next: 'After your plan' },
  { name: '20 weeks, before week 1', url: '/plan', day: '2026-11-30', weeks: 20, now: 0, title: 'Before your plan', next: 'Week 1 of 20 · Base' },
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

/** In the page: everything under the screen's root that is cut off sideways, broken mid-word, clamped, or ends outside the screen. */
function cutOff(rootId) {
  const roots = Array.from(document.querySelectorAll(`[data-testid="${rootId}"]`)).filter((el) => el.getBoundingClientRect().width > 0);
  const root = roots[roots.length - 1];
  if (!root) return { missing: true, problems: [] };
  const problems = [];
  const width = window.innerWidth;
  for (const el of root.querySelectorAll('*')) {
    if (el.children.length || !el.textContent.trim()) continue;
    const s = getComputedStyle(el);
    if (el.scrollWidth > el.clientWidth + 1 && s.overflow !== 'visible') problems.push(`"${el.textContent.trim().slice(0, 40)}" is clipped or cut with an ellipsis (${el.scrollWidth} wide in ${el.clientWidth})`);
    if (s.textOverflow === 'ellipsis' && el.scrollWidth > el.clientWidth + 1) problems.push(`"${el.textContent.trim().slice(0, 40)}" has an ellipsis`);
    const clamp = s.webkitLineClamp || s.getPropertyValue('-webkit-line-clamp');
    if (clamp && clamp !== 'none' && el.scrollHeight > el.clientHeight + 1) problems.push(`"${el.textContent.trim().slice(0, 40)}" is cut to ${clamp} lines`);
    const b = el.getBoundingClientRect();
    if (b.width > 0 && (b.right > width + 0.5 || b.left < -0.5)) problems.push(`"${el.textContent.trim().slice(0, 40)}" ends off the screen (${Math.round(b.left)} to ${Math.round(b.right)} of ${width})`);
  }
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
  return { missing: false, problems: Array.from(new Set(problems)) };
}

/** In the page: the timeline's geometry and marks. */
function timelineFacts() {
  const box = (el) => { const r = el.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height }; };
  const timeline = document.querySelector('[data-testid="block-timeline"]');
  if (!timeline) return { missing: true };
  const segments = Array.from(timeline.querySelectorAll('[data-testid^="timeline-week-"]')).map((el) => ({
    n: Number(el.getAttribute('data-testid').replace('timeline-week-', '')), ...box(el), fill: getComputedStyle(el).backgroundColor,
  }));
  const peak = Array.from(timeline.querySelectorAll('[data-testid="timeline-peak"]')).map(box);
  const now = Array.from(timeline.querySelectorAll('[data-testid="timeline-now"]')).map(box);
  const card = timeline.parentElement.getBoundingClientRect();
  return {
    missing: false, segments, peak, now, text: timeline.textContent.trim(), timeline: box(timeline), card: { left: card.left, right: card.right },
    pageWidth: document.documentElement.scrollWidth, bodyWidth: document.body.scrollWidth, innerWidth: window.innerWidth,
  };
}

/** In the page: the boxes of the elements with these ids, and the first line's words. */
function boxesOf(ids) {
  return ids.map((id) => {
    const el = document.querySelector(`[data-testid="${id}"]`);
    if (!el) return { id, missing: true };
    const r = el.getBoundingClientRect();
    return { id, left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height, text: el.textContent.trim(), scrollWidth: el.scrollWidth, clientWidth: el.clientWidth,
      disabled: el.getAttribute('aria-disabled') };
  });
}

const intersects = (a, b) => a.left < b.right - 0.5 && b.left < a.right - 0.5 && a.top < b.bottom - 0.5 && b.top < a.bottom - 0.5;
const pick = (id) => `[data-testid="${id}"]`;

(async () => {
  const server = await serve();
  const base = `http://localhost:${server.address().port}`;
  const browser = await chromium.launch();
  let failed = 0;
  const check = (ok, words) => { console.log(`  ${ok ? 'PASS' : 'FAIL'}  ${words}`); if (!ok) failed++; };

  // [zone, scheme, width, scale]: London at both widths and both sizes in dark; light, and Auckland, at the narrow phone.
  const RUNS = [
    ...[360, 390].flatMap((w) => [1, 2].map((s) => ({ zone: 'Europe/London', scheme: 'dark', width: w, scale: s }))),
    { zone: 'Europe/London', scheme: 'light', width: 360, scale: 1 },
    { zone: 'Pacific/Auckland', scheme: 'dark', width: 360, scale: 1 },
  ];
  for (const run of RUNS) {
    for (const c of CASES) {
      const where = `${c.name} at ${run.width} pt, ${run.scale * 100}% text, ${run.scheme}, ${run.zone}`;
      const page = await browser.newPage({ viewport: { width: run.width, height: H }, colorScheme: run.scheme, deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: run.zone });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, c.day);
      const zoom = (root) => run.scale === 1 ? null : page.evaluate(([id, size]) => {
        for (const el of document.querySelectorAll(`[data-testid="${id}"] [dir="auto"]`)) el.style.zoom = String(Math.min(size, Number(el.dataset.maxscale || size)));
      }, [root, run.scale]);
      try {
        await page.goto(`${base}${c.url}`);
        await page.waitForSelector(pick('week-title'), { timeout: 20000 });
        await page.waitForTimeout(500);

        // -- the Week header ------------------------------------------------------------------
        await zoom('week');
        await page.waitForTimeout(200);
        const [title, summary, back, prev, next] = await page.evaluate(boxesOf, ['week-title', 'week-summary', 'week-this', 'week-prev', 'week-next']);
        check(title.text === c.title, `${where}: the title says "${title.text}", expected "${c.title}"`);
        check(title.scrollWidth <= title.clientWidth + 1 && title.right <= run.width + 0.5 && title.left >= -0.5, `${where}: the title shows whole (${Math.round(title.scrollWidth)} wide in ${Math.round(title.clientWidth)}, ends at ${Math.round(title.right)} of ${run.width})`);
        check(!intersects(title, prev) && !intersects(title, next), `${where}: the title is clear of the chevrons`);
        check(!intersects(back, summary) && !intersects(back, title), `${where}: "${back.text}" does not overlap the title or the summary`);
        check(back.text === 'This week' && back.disabled === 'true', `${where}: on this week the control is the status "This week", disabled (says "${back.text}", aria-disabled ${back.disabled})`);
        const weekProblems = (await page.evaluate(cutOff, 'week')).problems.filter((p) => /Week \d+|Before|After|This week|Next week|Back to/.test(p));
        check(!weekProblems.length, `${where}: nothing in the header is cut${weekProblems.length ? `: ${weekProblems.join('; ')}` : ''}`);
        if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `week-${c.weeks}w-${c.now}-${run.width}-${run.scale * 100}-${run.scheme}.png`) }); }

        // Next week: what it is said, and the way back.
        await page.locator(pick('week-next')).first().dispatchEvent('click');
        await page.waitForTimeout(500);
        const [t2, s2, b2] = await page.evaluate(boxesOf, ['week-title', 'week-summary', 'week-this']);
        check(t2.text === c.next, `${where}: next week's title is "${t2.text}", expected "${c.next}"`);
        check(/^Next week · /.test(s2.text), `${where}: its second line starts "Next week · " ("${s2.text.slice(0, 30)}")`);
        check(b2.text === 'Back to this week', `${where}: the target says "${b2.text}"`);
        check(b2.width >= 44 && b2.height >= 44, `${where}: "Back to this week" is ${Math.round(b2.width)} x ${Math.round(b2.height)} (at least 44 x 44)`);
        check(!intersects(b2, s2), `${where}: the target does not sit on the summary`);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `week-${c.weeks}w-${c.now}-next-${run.width}-${run.scale * 100}-${run.scheme}.png`) });
        await page.locator(pick('week-this')).first().dispatchEvent('click');
        await page.waitForTimeout(500);
        const [t3, , b3] = await page.evaluate(boxesOf, ['week-title', 'week-summary', 'week-this']);
        check(t3.text === c.title && b3.text === 'This week', `${where}: Back to this week returns to "${t3.text}" with "${b3.text}"`);

        // -- Block -------------------------------------------------------------------------------
        await page.locator(pick('plan-tab-Block')).first().dispatchEvent('click');
        await page.waitForSelector(pick('block'), { timeout: 20000 });
        await page.waitForTimeout(300);
        await zoom('block');
        // The web build cannot report the phone's text size, which BlockView reads (useWindowDimensions().fontScale) to stack its three
        // facts from 130%: at twice the text the check applies the layout the phone picks, as it applies the zoom the phone applies.
        if (run.scale >= 1.3) await page.evaluate(() => { const el = document.querySelector('[data-testid="block-stats"]'); if (el) el.style.flexDirection = 'column'; });
        await page.waitForTimeout(200);
        const t = await page.evaluate(timelineFacts);
        check(!t.missing, `${where}: the timeline is drawn`);
        if (!t.missing) {
          check(t.segments.length === c.weeks, `${where}: ${t.segments.length} segments for ${c.weeks} weeks`);
          const narrow = t.segments.filter((s) => s.width < 6);
          check(!narrow.length, `${where}: every segment is at least 6 px wide (the narrowest is ${Math.round(Math.min(...t.segments.map((s) => s.width)) * 100) / 100} px)`);
          const sorted = [...t.segments].sort((a, b) => a.left - b.left);
          check(sorted.every((s, i) => !i || s.left >= sorted[i - 1].right - 0.01), `${where}: no two segments overlap`);
          check(sorted[0].left >= t.card.left - 0.5 && sorted[sorted.length - 1].right <= t.card.right + 0.5, `${where}: the segments sit inside their card (${Math.round(sorted[0].left)} to ${Math.round(sorted[sorted.length - 1].right)} in ${Math.round(t.card.left)} to ${Math.round(t.card.right)})`);
          check(t.pageWidth <= t.innerWidth && t.bodyWidth <= t.innerWidth, `${where}: the page does not scroll sideways (${t.pageWidth} in ${t.innerWidth})`);
          const accents = t.segments.filter((s) => s.fill === ACCENT[run.scheme]);
          check(accents.length === (c.now ? 1 : 0) && (!c.now || accents[0].n === c.now), `${where}: ${c.now ? `one accent segment, week ${accents[0] && accents[0].n}` : 'no accent segment before the plan'}`);
          const tallest = [...t.segments].sort((a, b) => b.height - a.height)[0];
          check(!c.now || tallest.n === c.now, `${where}: this week's segment is the tallest`);
          check(t.peak.length === 1, `${where}: one peak mark`);
          check(t.now.length === (c.now ? 1 : 0), `${where}: ${c.now ? 'one now caret' : 'no now caret'}`);
          check(t.text === '', `${where}: no text in the timeline ("${t.text.slice(0, 30)}")`);
          const centre = (b) => (b.left + b.right) / 2;
          const over = (mark, week) => { const s = t.segments.find((x) => x.n === week); return !!s && Math.abs(centre(mark) - centre(s)) <= s.width / 2 + 0.5; };
          if (t.now.length && c.now) check(over(t.now[0], c.now), `${where}: the now caret sits under week ${c.now}`);
          if (t.peak.length) {
            const above = t.segments.find((s) => Math.abs(centre(t.peak[0]) - centre(s)) <= s.width / 2 + 0.5);
            check(!!above && t.peak[0].bottom <= above.top + 0.5, `${where}: the peak mark sits above week ${above && above.n} (above the segment)`);
          }
        }
        const heads = await page.evaluate(boxesOf, ['block-title', 'block-race', 'block-now', 'block-km', 'block-peak']);
        const byId = Object.fromEntries(heads.map((h) => [h.id, h]));
        check(byId['block-race'].text === 'Race day · Sun 25 Apr', `${where}: the race day says "${byId['block-race'].text}"`);
        const stats = ['block-now', 'block-km', 'block-peak'].map((id) => byId[id]).filter((b) => !b.missing);
        check(stats.every((a, i) => stats.every((b, j) => i === j || !intersects(a, b))), `${where}: the facts do not overlap each other`);
        check(stats.every((s) => s.right <= run.width + 0.5), `${where}: the facts end inside the screen`);
        const rows = await page.evaluate(() => Array.from(document.querySelectorAll('[data-testid^="phase-"]')).filter((el) => !/-(now|swatch)$/.test(el.getAttribute('data-testid')) && !/^phase-rule-/.test(el.getAttribute('data-testid'))).map((el) => {
          const r = el.getBoundingClientRect();
          return { id: el.getAttribute('data-testid'), left: r.left, right: r.right, top: r.top, bottom: r.bottom, now: !!el.querySelector('[data-testid$="-now"]'), swatch: !!el.querySelector('[data-testid$="-swatch"]') };
        }));
        check(rows.length === 4, `${where}: ${rows.length} phase rows`);
        check(rows.every((a, i) => rows.every((b, j) => i === j || !intersects(a, b))), `${where}: no two phase rows overlap`);
        check(rows.every((r) => r.swatch), `${where}: every phase row has its swatch`);
        check(rows.filter((r) => r.now).length === (c.now ? 1 : 0), `${where}: ${rows.filter((r) => r.now).length} row says Now`);
        const problems = (await page.evaluate(cutOff, 'block')).problems;
        check(!problems.length, `${where}: nothing in Block is cut, clipped or broken mid-word${problems.length ? `: ${problems.join('; ')}` : ''}`);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `block-${c.weeks}w-${c.now}-${run.width}-${run.scale * 100}-${run.scheme}.png`), fullPage: true });
        check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
      } catch (err) {
        console.log(`  FAIL  ${where}: ${err.message.split('\n')[0]}`);
        failed++;
      }
      await page.close();
    }
  }
  await browser.close();
  server.close();
  console.log(failed ? `\n${failed} failed` : '\nthe Week header and Block hold at 360 and 390 pt for 12, 20 and 25 weeks: nothing overlaps, clips or scrolls sideways');
  process.exit(failed ? 1 : 0);
})();
