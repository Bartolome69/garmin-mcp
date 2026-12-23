// Today on a computer (Dec 22), in a real browser: the calendar stays put while the longer column of cards beside it
// scrolls, and in a window too short for it, it scrolls to its last row and stops there. The phone's Today has none of
// this. And the top bar stays on any long page, Coach's most of all (Dec 23).
// Run: node tests/app_desk_scroll_test.js  (needs playwright and Chromium)
// SHOTS=dir also writes screenshots there.

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + JSON.stringify(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const WEEK = [["Full body", "strength", "27 min"], ["10 km easy", "easy", "10 km"], ["Threshold 3 × 3 km", "hard", "15.4 km"], ["12 km easy", "easy", "12 km"],
  ["7 km easy", "easy", "7 km"], ["12 km easy", "easy", "12 km"], ["Long 23 km easy", "long", "23 km"]];
const calendar = [0, 1, 2].map((w) => ({ label: `Week ${7 + w}`, km: "79 km planned", current: w === 1, past: w === 0, days: WEEK.map(([name, colour, v], i) => {
  const date = new Date(Date.UTC(2026, 11, 14 + w * 7 + i)).toISOString().slice(0, 10);
  const done = date <= "2026-12-22";
  return { date, n: Number(date.slice(8)), today: date === "2026-12-22", past: date < "2026-12-22",
    chips: [{ name, colour, v, state: done ? "done" : "ahead", schedule_id: 100 + w * 7 + i, movable: !done }] };
}) }));
const stat = (v, u, l) => ({ v, u, l });
const TODAY = { today: "2026-12-22", kicker: "TUE 22 DEC · WEEK 8 OF 25", headline: "Spring marathon in 123 days", credit: "Garmin Forerunner 965", assistant: "Claude", calendar,
  next: { date: "2026-12-23", kicker: "NEXT · TOMORROW", name: "Threshold 3 × 3 km", type: "hard", type_label: "Quality", colour: "hard",
    stats: [stat("15.4", "km", "Total"), stat("~70", "min", "Time"), stat("4:00–4:10", "", "Repeat pace /km")],
    segments: [["easy", "3 km"], ["hard", "3 km"], ["hard", "3 km"], ["hard", "3 km"], ["easy", "2.5 km"]].map(([colour, label]) => ({ w: 3, h: colour === "hard" ? 24 : 12, colour, label })),
    on_watch: true, schedule_id: 109 },
  readiness: { head: "Steady today", source: "From Garmin", tiles: [["Readiness", "62", "Moderate"], ["Sleep", "7h 40", "Good"], ["HRV", "58", "Balanced"]].map(([l, v, note]) => ({ l, v, note })) },
  done_today: { activity_id: 1, colour: "easy", at: "06:35", line: "10 km easy · 10.1 km at 5:15 /km" } };

// A chat several windows long. Invented words only.
const CHAT = Array.from({ length: 30 }, (_, i) => ({ id: i + 1, role: i % 2 ? "assistant" : "user", status: "done", at: 1798000000 + i,
  text: i % 2 ? "An invented reply that takes a line or two on the page. ".repeat(6) : "An invented question" }));

async function open(browser, viewport) {
  const phone = viewport.width < 1024;
  const ctx = await browser.newContext({ viewport, serviceWorkers: "block", colorScheme: "dark", timezoneId: "Europe/London", isMobile: phone, hasTouch: phone });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: true } });
    if (u.pathname === "/app/api/chat") return r.fulfill({ json: { messages: CHAT, starters: [] } });
    if (u.pathname === "/app/api/today") return r.fulfill({ json: TODAY });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.install({ time: new Date("2026-12-22T09:00:00Z") });
  await page.goto("http://localhost/app/#/today");
  await page.waitForSelector(".headline", { timeout: 5000 }).catch(async (e) => { throw new Error(`Today did not draw: ${errors} ${await page.innerText("body")}`); });
  await page.clock.runFor(400);
  return { ctx, page, errors,
    // The cards grow past the window, as a day with a finished run and the crew makes them.
    longCards: () => page.evaluate(() => { const last = document.querySelector(".desk-side").lastElementChild; last.style.minHeight = "900px"; }),
    at: () => page.evaluate(() => { const b = (s) => { const r = document.querySelector(s)?.getBoundingClientRect(); return r && { top: Math.round(r.top), bottom: Math.round(r.bottom) }; };
      return { main: b(".desk-main"), side: b(".desk-side"), y: Math.round(window.scrollY), win: window.innerHeight }; }),
    scroll: async (y) => { await page.evaluate((y) => window.scrollTo(0, y), y); await page.waitForTimeout(100); },
    shot: async (name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `${name}.png`) }); } } };
}

(async () => {
  const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  for (const width of [1280, 1100]) {
    const p = await open(browser, { width, height: 900 });
    await p.longCards(); await p.scroll(0);
    const before = await p.at();
    await p.shot(`desktop-${width}-top`);
    await p.scroll(350);
    const after = await p.at();
    await p.shot(`desktop-${width}-scrolled`);
    check(`${width} wide: the cards scroll and the calendar stays put`, after.y === 350 && after.main.top === before.main.top && after.side.top === before.side.top - 350 && before.main.top === before.side.top, { before, after });
    check("no script errors", !p.errors.length, p.errors);
    await p.ctx.close();
  }
  {
    const p = await open(browser, { width: 1280, height: 520 });
    await p.longCards(); await p.scroll(300);
    const a = await p.at();
    await p.shot("desktop-short-window");
    check("a short window: the calendar's last row is in view", a.main.bottom <= a.win && a.main.bottom > a.win - 60, a);
    await p.scroll(500);
    const b = await p.at();
    check("and stays there as the cards scroll on", b.y === 500 && b.main.bottom === a.main.bottom, { a, b });
    await p.page.setViewportSize({ width: 1280, height: 900 }); await p.page.waitForTimeout(100);
    const c = await p.at();
    check("a window made taller puts it back under the bar", c.main.top === 84, c);
    await p.ctx.close();
  }
  {
    // Coach opens at its newest message, screens down a long page: the bar has to come along (Dec 23).
    const p = await open(browser, { width: 1280, height: 800 });
    const bar = () => p.page.evaluate(() => ({ top: Math.round(document.getElementById("topbar").getBoundingClientRect().top), y: Math.round(window.scrollY),
      seen: !!document.elementFromPoint(400, 30)?.closest("#topbar") }));
    await p.page.evaluate(() => { location.hash = "#/chat"; });
    await p.page.waitForSelector("#chat-log .msg");
    await p.page.clock.runFor(400);
    const c = await bar();
    await p.shot("desktop-coach");
    check("a long Coach chat keeps the top bar in view", c.y > 800 && c.top === 0 && c.seen, c);
    await p.page.click('.topbar-tabs a[href="#/today"]');
    await p.page.waitForSelector(".desk-today");
    check("and it leads back to Today", true);
    await p.longCards();
    await p.page.evaluate(() => { document.querySelector(".desk-side").lastElementChild.style.minHeight = "2600px"; });
    await p.scroll(1500);
    const t = await bar();
    check("any page longer than two windows keeps it", t.y === 1500 && t.top === 0 && t.seen, t);
    check("no script errors", !p.errors.length, p.errors);
    await p.ctx.close();
  }
  {
    const p = await open(browser, { width: 390, height: 600 });
    const top = () => p.page.evaluate(() => Math.round(document.querySelector(".headline").getBoundingClientRect().top));
    const t = await top();
    await p.scroll(120);
    const moved = await p.page.evaluate(() => Math.round(window.scrollY));
    await p.shot("phone");
    check("the phone's Today scrolls as one page", moved > 0 && await top() === t - moved && !(await p.at()).main, { t, moved, now: await top() });
    await p.ctx.close();
  }
  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
