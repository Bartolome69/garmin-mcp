// "Updating to today" (Dec 22), in a real browser: yesterday's saved Today opens under a bar that says so, the bar says
// when it's slow, goes when today's answer lands, and offers Try again when none comes. A request that hangs doesn't
// hold up a pull or coming back to the app. Run: node tests/app_updating_test.js  (needs playwright and Chromium)
// SHOTS=dir also writes screenshots there.

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const NOW = new Date("2026-12-22T07:44:00Z");
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const screenFor = (day, kicker, days, name) => ({ today: day, kicker, headline: `Spring marathon in ${days} days`, credit: "Garmin Forerunner 965", assistant: "Claude",
  next: { date: day, kicker: "NEXT · TODAY", name, type: "easy", type_label: "Easy", colour: "easy",
    stats: [{ v: "8", u: "km", l: "Distance" }, { v: "46", u: "min", l: "Time" }], segments: [{ w: 1, h: 10, colour: "easy", label: "Easy" }], on_watch: true, schedule_id: 7 },
  readiness: { score: 62, cells: [] }, ask: { claude: "https://claude.ai/new?q=x" } });
const OLD = screenFor("2026-12-21", "MON 21 DEC · WEEK 4 OF 20", 125, "Easy 8 km");
const NEW = screenFor("2026-12-22", "TUE 22 DEC · WEEK 4 OF 20", 124, "Easy 10 km");
delete OLD.readiness; delete NEW.readiness;

// today: what each ask for Today does, in order ("hang", "fail", or an answer); the last repeats.
async function open(browser, today, o = {}) {
  const ctx = await browser.newContext({ viewport: o.wide ? { width: 1280, height: 800 } : { width: 390, height: 844 }, serviceWorkers: "block",
    colorScheme: o.light ? "light" : "dark", timezoneId: "Europe/London", deviceScaleFactor: SHOTS ? 2 : 1, hasTouch: !o.wide, isMobile: !o.wide });
  await ctx.addInitScript(([saved]) => {
    localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y");
    localStorage.setItem("daash.c.today", JSON.stringify(saved)); localStorage.setItem("daash.c.#", "today");
  }, [o.saved || OLD]);
  let asks = 0;
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/today") {
      const does = today[Math.min(asks++, today.length - 1)];
      if (does === "hang") return;
      if (does === "fail") return r.abort("connectionfailed");
      return r.fulfill({ json: does });
    }
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.install({ time: NOW });
  await page.goto("http://localhost/app/#/today");
  await page.waitForSelector(".headline");
  await page.clock.runFor(400);
  return { ctx, page, errors, asks: () => asks,
    bar: () => page.evaluate(() => document.querySelector("#screen > .updating")?.innerText.replace(/\s+/g, " ") || null),
    stale: () => page.evaluate(() => document.getElementById("screen").classList.contains("stale")),
    text: () => page.evaluate(() => document.getElementById("screen").innerText),
    shot: async (name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, `${name}.png`) }); } } };
}
const settle = async (p) => { await p.page.waitForTimeout(150); await p.page.clock.runFor(1200); await p.page.waitForTimeout(100); };
async function pull(p) {
  await p.page.evaluate(() => {
    const at = (type, y) => { const t = new Touch({ identifier: 1, target: document.body, clientX: 190, clientY: y });
      window.dispatchEvent(new TouchEvent(type, { touches: type === "touchend" ? [] : [t], changedTouches: [t], cancelable: true, bubbles: true })); };
    at("touchstart", 120); for (let y = 160; y <= 520; y += 40) at("touchmove", y); at("touchend", 520);
  });
}
async function away(p, ms) {
  const hide = (h) => p.page.evaluate((h) => { Object.defineProperty(document, "hidden", { configurable: true, get: () => h }); document.dispatchEvent(new Event("visibilitychange")); }, h);
  await hide(true); await p.page.clock.runFor(ms); await hide(false);
}

(async () => {
  const browser = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : {});
  const cases = [
    async () => {
      const p = await open(browser, ["hang"]);
      check("yesterday's Today opens under the bar", await p.bar() === "Updating to today… Below is from yesterday. It changes by itself.", await p.bar());
      check("the screen under it is faded, the bar isn't", await p.page.evaluate(() => getComputedStyle(document.querySelector("#screen > .updating")).opacity === "1"
        && [...document.querySelectorAll("#screen > :not(.updating):not([hidden])")].every((e) => Number(getComputedStyle(e).opacity) < 1)));
      await p.shot("updating-dark");
      await p.page.evaluate(() => { document.getElementById("screen").style.minHeight = "2400px"; window.scrollTo(0, 500); });
      check("it stays in view as the page scrolls", await p.page.evaluate(() => { const b = document.querySelector("#screen > .updating").getBoundingClientRect(); return b.top >= 0 && b.bottom < 200; }));
      await p.page.evaluate(() => { document.getElementById("screen").style.minHeight = ""; window.scrollTo(0, 0); });
      await p.page.clock.runFor(8000);
      check("slow: it says so", /Taking longer than usual/.test(await p.bar()), await p.bar());
      await p.shot("slow-dark");
      await p.page.clock.runFor(23000);
      check("no answer in 30 seconds: it stops, with Try again", /Couldn't update to today.*Try again/.test(await p.bar()), await p.bar());
      check("no script errors", !p.errors.length, p.errors); await p.ctx.close();
    },
    async () => {
      const p = await open(browser, ["fail", NEW]); await settle(p);
      check("a failed fetch: the bar says it stopped, not that it's updating", /^Couldn't update to today Below is from yesterday/.test(await p.bar()), await p.bar());
      await p.shot("failed-dark");
      await p.page.click(".updating-retry"); await settle(p);
      check("Try again gets today, and the bar and fade go", await p.bar() === null && !(await p.stale()) && /Easy 10 km/.test(await p.text()), await p.text());
      await p.shot("updated-dark"); await p.ctx.close();
    },
    async () => {
      const p = await open(browser, ["hang", NEW]);
      await pull(p); await settle(p);
      check("a pull isn't held up by a request that hangs", p.asks() === 2 && await p.bar() === null && /Easy 10 km/.test(await p.text()), `${p.asks()} ${await p.bar()}`);
      await p.ctx.close();
    },
    async () => {
      const p = await open(browser, ["hang", NEW]);
      await away(p, 61000); await settle(p);
      check("nor is coming back to the app", p.asks() === 2 && await p.bar() === null && /Easy 10 km/.test(await p.text()), `${p.asks()} ${await p.bar()}`);
      await p.ctx.close();
    },
    async () => {
      const p = await open(browser, [OLD]); await settle(p);
      check("the same answer as the saved one still ends the bar", await p.stale() === false && await p.bar() === null, await p.bar());
      await p.ctx.close();
    },
    async () => {
      const p = await open(browser, ["hang"], { saved: NEW });
      check("today's own copy: no bar, no fade", await p.bar() === null && !(await p.stale())); await p.ctx.close();
    },
    async () => {
      const p = await open(browser, ["hang"], { saved: { ...OLD, today: "2026-12-18" }, light: true });
      check("an older copy names its day", /Below is from Fri,? 18 Dec/.test(await p.bar()), await p.bar());
      await p.shot("updating-light"); await p.ctx.close();
    },
    async () => {
      const p = await open(browser, ["hang"], { wide: true });
      check("on a computer too", /Updating to today/.test(await p.bar() || ""), await p.bar());
      await p.shot("updating-desktop"); await p.ctx.close();
    },
  ];
  await Promise.all(cases.map((run) => run()));
  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
