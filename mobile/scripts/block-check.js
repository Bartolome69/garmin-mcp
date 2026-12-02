#!/usr/bin/env node
// Plan · Week's header and Plan · Block at 360 and 390 pt, measured in a real browser on the web build of the
// app (Jest does not lay text out), for a 12-, 20-, 25- and 26-week plan, the race week, the day before
// the plan starts, and a Garmin-led plan whose workouts name no phase (every week read, and the last six not).
// The sample plan's length is the page's `?weeks=`, its owner the page's `?plan=garmin` (features/sample/plan.ts),
// and the page's date is pinned (pin-day.js). Then the Week tab on week 19 of the 26-week plan, a week outside the
// window of five that the server sends with the plan, so fetched on demand: loaded, loading (`?weekdelay=`), failed
// with Retry (`?weekfail=1`), offline (`?weekoffline=1`) and from a server with no such route (`?weekold=1`).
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

// rows: the legend's rows (4 phases, or 1 for a plan that names no phase); peak: the peak marks; race: the race day's line;
// scale2: also at twice the text size (CSS zoom on the text, a stand-in for the phone's font scale: the real one is the
// Jest 200% matrix). Every plan length has one, and the longest titles (the race weeks) do.
const SUN = 'Race day · Sun 25 Apr';
const CASES = [
  { name: '20 weeks, week 7', url: '/plan', day: '2027-01-22', weeks: 20, now: 7, title: 'Week 7 of 20 · Build', next: 'Week 8 of 20 · Build', scale2: true },
  { name: '25 weeks, week 12', url: '/plan?weeks=25', day: '2027-01-22', weeks: 25, now: 12, title: 'Week 12 of 25 · Build', next: 'Week 13 of 25 · Build', scale2: true },
  { name: '12 weeks, week 5', url: '/plan?weeks=12', day: '2027-03-05', weeks: 12, now: 5, title: 'Week 5 of 12 · Build', next: 'Week 6 of 12 · Build', scale2: true },
  { name: '25 weeks, race week', url: '/plan?weeks=25', day: '2027-04-22', weeks: 25, now: 25, title: 'Week 25 of 25 · Race week', next: 'After your plan', scale2: true },
  { name: '20 weeks, before week 1', url: '/plan', day: '2026-11-30', weeks: 20, now: 0, title: 'Before your plan', next: 'Week 1 of 20 · Base' },
  // The longest plan Daash makes: 26 weeks, this week (13) and the race week.
  { name: '26 weeks, week 13', url: '/plan?weeks=26', day: '2027-01-22', weeks: 26, now: 13, title: 'Week 13 of 26 · Build', next: 'Week 14 of 26 · Build', scale2: true },
  { name: '26 weeks, race week', url: '/plan?weeks=26', day: '2027-04-22', weeks: 26, now: 26, title: 'Week 26 of 26 · Race week', next: 'After your plan', scale2: true },
  // London 2027 on its Saturday (24 Apr, the two-day edition): the race day printed is exactly the Saturday, in every zone.
  { name: '25 weeks, Saturday race, week 12', shot: 'saturday', url: '/plan?weeks=25&race=sat', day: '2027-01-22', weeks: 25, now: 12, title: 'Week 12 of 25 · Build', next: 'Week 13 of 25 · Build', race: 'Race day · Sat 24 Apr' },
  // A Garmin-led plan whose workouts name no phase: the timeline as ever, one legend row, no peak. With every week read, and with the last six not.
  { name: 'Garmin plan with no phase, week 12', shot: 'garmin', url: '/plan?plan=garmin&weeks=25', day: '2027-01-22', weeks: 25, now: 12, title: 'Week 12 of 25', next: 'Week 13 of 25', rows: 1, peak: 0, scale2: true },
  { name: 'Garmin plan with no phase, last weeks not read', shot: 'garmin-unread', url: '/plan?plan=garmin-unread&weeks=25', day: '2027-01-22', weeks: 25, now: 12, title: 'Week 12 of 25', next: 'Week 13 of 25', rows: 1, peak: 0, scale2: true },
];

// The Week tab on a far week (week 19 of the 26-week plan, outside the window of five weeks) in each state its page can be in. The
// header is the plan model's whatever the page says; `page` is the testID of the state page on screen.
const FAR = '2027-03-01';
const STATES = [
  { name: 'a far week loaded on demand', url: '/plan?weeks=26&week=19', page: `week-${FAR}`, summary: /^1 to 7 Mar · \d+ of \d+ km · \d+ of \d+ done$/ },
  { name: 'a far week while it loads', url: '/plan?weeks=26&week=19&weekdelay=60000', page: 'week-loading', summary: /^1 to 7 Mar( · \d+ km planned)?$/ },
  { name: 'a far week that failed, with Retry', url: '/plan?weeks=26&week=19&weekfail=1', page: 'week-error', retry: 'Retry', summary: /^1 to 7 Mar( · \d+ km planned)?$/ },
  { name: 'a far week offline and not on the phone', url: '/plan?weeks=26&week=19&weekoffline=1', page: 'week-offline', retry: 'Try again', summary: /^1 to 7 Mar( · \d+ km planned)?$/ },
  { name: 'a far week from a server that has no such route', url: '/plan?weeks=26&week=19&weekold=1', page: 'week-unavailable', summary: /^1 to 7 Mar( · \d+ km planned)?$/ },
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
function cutOff(arg) {
  const { rootId, onScreen } = typeof arg === 'string' ? { rootId: arg, onScreen: false } : arg;
  // onScreen: of several pages with the same id (the Week tab holds a page for every week, side by side), the one in the window.
  const roots = Array.from(document.querySelectorAll(`[data-testid="${rootId}"]`)).filter((el) => {
    const r = el.getBoundingClientRect();
    return r.width > 0 && (!onScreen || (r.left >= -1 && r.right <= window.innerWidth + 1));
  });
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
    for (const c of CASES.filter((x) => run.scale === 1 || x.scale2)) {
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
        if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `week-${c.shot ?? `${c.weeks}w-${c.now}`}-${run.width}-${run.scale * 100}-${run.scheme}.png`) }); }

        // Next week: what it is said, and the way back.
        await page.locator(pick('week-next')).first().dispatchEvent('click');
        await page.waitForTimeout(500);
        const [t2, s2, b2] = await page.evaluate(boxesOf, ['week-title', 'week-summary', 'week-this']);
        check(t2.text === c.next, `${where}: next week's title is "${t2.text}", expected "${c.next}"`);
        check(/^Next week · /.test(s2.text), `${where}: its second line starts "Next week · " ("${s2.text.slice(0, 30)}")`);
        check(b2.text === 'Back to this week', `${where}: the target says "${b2.text}"`);
        check(b2.width >= 44 && b2.height >= 44, `${where}: "Back to this week" is ${Math.round(b2.width)} x ${Math.round(b2.height)} (at least 44 x 44)`);
        check(!intersects(b2, s2), `${where}: the target does not sit on the summary`);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `week-${c.shot ?? `${c.weeks}w-${c.now}`}-next-${run.width}-${run.scale * 100}-${run.scheme}.png`) });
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
          check(t.peak.length === (c.peak ?? 1), `${where}: ${t.peak.length} peak mark(s), expected ${c.peak ?? 1}`);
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
        check(byId['block-race'].text === (c.race ?? SUN), `${where}: the race day says "${byId['block-race'].text}"`);
        const stats = ['block-now', 'block-km', 'block-peak'].map((id) => byId[id]).filter((b) => !b.missing);
        check(stats.every((a, i) => stats.every((b, j) => i === j || !intersects(a, b))), `${where}: the facts do not overlap each other`);
        check(stats.every((s) => s.right <= run.width + 0.5), `${where}: the facts end inside the screen`);
        const rows = await page.evaluate(() => Array.from(document.querySelectorAll('[data-testid^="phase-"]')).filter((el) => !/-(now|swatch)$/.test(el.getAttribute('data-testid')) && !/^phase-rule-/.test(el.getAttribute('data-testid'))).map((el) => {
          const r = el.getBoundingClientRect();
          return { id: el.getAttribute('data-testid'), left: r.left, right: r.right, top: r.top, bottom: r.bottom, now: !!el.querySelector('[data-testid$="-now"]'), swatch: !!el.querySelector('[data-testid$="-swatch"]') };
        }));
        check(rows.length === (c.rows ?? 4), `${where}: ${rows.length} phase row(s), expected ${c.rows ?? 4}`);
        check(rows.every((a, i) => rows.every((b, j) => i === j || !intersects(a, b))), `${where}: no two phase rows overlap`);
        check(rows.every((r) => r.swatch), `${where}: every phase row has its swatch`);
        check(rows.filter((r) => r.now).length === (c.now ? 1 : 0), `${where}: ${rows.filter((r) => r.now).length} row says Now`);
        if (c.rows === 1) {
          // A plan that names no phase: one row saying what the plan is, with the weeks and days, the weekly distance only when every week was read, and no peak.
          const row = await page.evaluate(() => { const el = document.querySelector('[data-testid="phase-0"]'); return el ? el.textContent : null; });
          check(!!row && row.startsWith('Plan from Garmin Coach'), `${where}: the one row says "Plan from Garmin Coach" ("${(row || '').slice(0, 40)}")`);
          check(!!row && /Weeks 1 to 25 · /.test(row), `${where}: it says its weeks and days`);
          check(!!row && (/\d+ to \d+\skm\/week/.test(row) === (c.url.includes('plan=garmin&'))), `${where}: its weekly distance is there only when every week was read`);
          check(byId['block-peak'].missing, `${where}: no peak week fact`);
        }
        const problems = (await page.evaluate(cutOff, 'block')).problems;
        check(!problems.length, `${where}: nothing in Block is cut, clipped or broken mid-word${problems.length ? `: ${problems.join('; ')}` : ''}`);
        if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `block-${c.shot ?? `${c.weeks}w-${c.now}`}-${run.width}-${run.scale * 100}-${run.scheme}.png`), fullPage: true });
        check(!errors.length, `${where}: no page errors${errors.length ? `: ${errors.join('; ')}` : ''}`);
      } catch (err) {
        console.log(`  FAIL  ${where}: ${err.message.split('\n')[0]}`);
        failed++;
      }
      await page.close();
    }
  }
  // -- the Week tab on a far week, in each state its page can be in ---------------------------------------
  // Week 19 of the 26-week plan is outside the window of five weeks the server sends with the plan, so it is fetched on demand
  // (or says why not). The header is the plan model's whatever the page says: the same title as Block's "Week 19 of 26 · Peak",
  // its range with the planned distance before the sessions are here, "Back to this week", and chevrons that are real targets.
  for (const [width, scale] of [[360, 1], [390, 1], [360, 2]]) {
    for (const st of STATES) {
      const where = `${st.name} at ${width} pt, ${scale * 100}% text`;
      const page = await browser.newPage({ viewport: { width, height: H }, colorScheme: 'dark', deviceScaleFactor: SHOTS ? 2 : 1, timezoneId: 'Europe/London' });
      const errors = [];
      page.on('pageerror', (e) => errors.push(e.message));
      await pinDay(page, '2027-01-22');
      try {
        await page.goto(`${base}${st.url}`);
        await page.waitForSelector(pick('week-title'), { timeout: 20000 });
        await page.waitForSelector(pick(st.page), { timeout: 20000 });
        await page.waitForTimeout(500);
        if (scale !== 1) await page.evaluate((size) => { for (const el of document.querySelectorAll('[data-testid="week"] [dir="auto"]')) el.style.zoom = String(Math.min(size, Number(el.dataset.maxscale || size))); }, scale);
        await page.waitForTimeout(200);
        const [title, summary, back, prev, next] = await page.evaluate(boxesOf, ['week-title', 'week-summary', 'week-this', 'week-prev', 'week-next']);
        check(title.text === 'Week 19 of 26 · Peak', `${where}: the header says "${title.text}", the plan's own title for week 19`);
        check(st.summary.test(summary.text), `${where}: the second line is "${summary.text}"`);
        check(back.text === 'Back to this week' && back.width >= 44 && back.height >= 44, `${where}: "${back.text}" is ${Math.round(back.width)} x ${Math.round(back.height)} (at least 44 x 44)`);
        check(prev.width >= 44 && prev.height >= 44 && next.width >= 44 && next.height >= 44, `${where}: the chevrons are ${Math.round(prev.width)} x ${Math.round(prev.height)} and ${Math.round(next.width)} x ${Math.round(next.height)} (at least 44 x 44)`);
        check(!intersects(title, prev) && !intersects(title, next) && !intersects(back, summary) && !intersects(back, title) && !intersects(summary, title), `${where}: the header's title, summary, way back and chevrons do not overlap`);
        // The state's own page: the skeleton, or the words and the one control, whole and on the screen.
        const shown = await page.evaluate((id) => {
          const el = Array.from(document.querySelectorAll(`[data-testid="${id}"]`)).find((e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.left >= -1 && r.right <= window.innerWidth + 1; });
          if (!el) return null;
          const r = el.getBoundingClientRect();
          return { width: r.width, height: r.height, text: el.textContent.trim(), label: el.getAttribute('aria-label') };
        }, st.page);
        check(!!shown, `${where}: the page "${st.page}" is on screen`);
        if (shown && st.page === 'week-loading') check(shown.label === 'Loading this week' && shown.height >= 7 * 56 - 1, `${where}: seven skeleton rows, never a blank (${Math.round(shown.height)} high)`);
        if (shown && !['week-loading', `week-${FAR}`].includes(st.page)) check(shown.text.length > 10, `${where}: it says what happened ("${shown.text.slice(0, 50)}")`);
        const retry = await page.evaluate(boxesOf, ['week-retry']);
        if (st.retry) {
          check(!retry[0].missing && retry[0].text === st.retry && retry[0].width >= 44 && retry[0].height >= 44, `${where}: "${st.retry}" is a target ${Math.round(retry[0].width || 0)} x ${Math.round(retry[0].height || 0)}`);
          check(!retry[0].missing && !intersects(retry[0], summary), `${where}: "${st.retry}" is clear of the header`);
        } else {
          check(retry[0].missing, `${where}: no Retry where there is nothing to retry`);
        }
        // A week's own session rows are the day rows plan-check.js and the snapshot matrix hold (a long title wraps to two lines there); here the header and the new pages are.
        const problems = st.page === `week-${FAR}` ? [] : (await page.evaluate(cutOff, { rootId: st.page, onScreen: true })).problems;
        const header = (await page.evaluate(cutOff, { rootId: 'week', onScreen: true })).problems.filter((p) => /Week \d+|Next week|Back to/.test(p));
        check(!problems.length && !header.length, `${where}: nothing on the page or in the header is cut, clipped or broken mid-word${[...problems, ...header].length ? `: ${[...problems, ...header].join('; ')}` : ''}`);
        const sideways = await page.evaluate(() => ({ page: document.documentElement.scrollWidth, body: document.body.scrollWidth, inner: window.innerWidth }));
        check(sideways.page <= sideways.inner && sideways.body <= sideways.inner, `${where}: the page does not scroll sideways (${sideways.page} in ${sideways.inner})`);
        if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `week-state-${st.page.replace(/^week-/, '').replace(/^\d.*/, 'far')}-${width}-${scale * 100}.png`) }); }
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
  console.log(failed ? `\n${failed} failed` : '\nthe Week header and Block hold at 360 and 390 pt for 12, 20, 25 and 26 weeks, a Garmin plan with no phase, and a far week in each of its states: nothing overlaps, clips or scrolls sideways');
  process.exit(failed ? 1 : 0);
})();
