// A ride's screen in the web app (Jan 1), in a real browser: the answers the server's own code wrote for four made-up
// rides (tests/fixtures/ride_screens.json, held up to date by tests/ride_view_test.py), on a phone and on a desktop.
//
// Run: node tests/app_ride_test.js   (needs the playwright package and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const RIDES = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "ride_screens.json"), "utf8"));
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png" };

let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

async function open(browser, ride) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block", colorScheme: "dark" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname === `/app/api/run/${ride.activity_id}`) return r.fulfill({ json: ride });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://localhost/app/#/run/${ride.activity_id}?from=plan`);
  await page.waitForSelector(".verdict");
  const body = await page.textContent("body");
  check("nothing reads as NaN, undefined or null, and no error", !/NaN|undefined|null/.test(body) && !errors.length, errors.join("; "));
  check("nothing is wider than the phone", await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  return { page, body, close: () => ctx.close() };
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("indoors with power");
    const a = await open(browser, RIDES.indoor_power);
    check("power and heart rate over time, named for a screen reader", (await a.page.getAttribute(".ride-time svg", "aria-label")) === RIDES.indoor_power.chart.words
      && (await a.page.$$(".ride-power")).length > 0 && (await a.page.$$(".ride-hr")).length > 0);
    check("a row for each power zone, and the note", (await a.page.$$(".ride-zones .zone")).length === RIDES.indoor_power.zones.rows.length
      && a.body.includes("Endurance") && a.body.includes("Zone 1 includes 6:00 without pedalling."));
    check("no laps", !(await a.page.$("#splits-toggle")) && !a.body.includes("Lap by lap"));
    await a.close();

    console.log("indoors without power");
    const b = await open(browser, RIDES.indoor_hr);
    check("heart rate alone, and its zones", !(await b.page.$(".ride-power")) && (await b.page.$$(".ride-hr")).length > 0 && b.body.includes("Time in heart rate zones"));
    await b.close();

    console.log("intervals");
    const c = await open(browser, RIDES.intervals);
    check("a bar for each lap, with the intervals' watts on them", (await c.page.$$(".ride-laps rect")).length === RIDES.intervals.chart.parts.length
      && (await c.page.$$eval(".ride-laps text.v", (xs) => xs.map((x) => x.textContent).join())) === "245,245,245,245,245");
    await c.page.click("#splits-toggle");
    check("the laps in watts under it", (await c.page.$$eval("#splits .splits-row", (xs) => xs.slice(0, 3).map((x) => [...x.children].map((y) => y.textContent).join("|")).join(" / ")))
      .startsWith("LAP|POWER|HR / Warm-up · 10:00|130 W|126 / Interval 1 · 4:00|245 W|140"));
    await c.close();

    console.log("outdoors");
    const d = await open(browser, RIDES.outdoor);
    check("speed every 5 km, and no zones", d.body.includes("Speed every 5 km") && !(await d.page.$(".ride-zones")) && !(await d.page.$(".ride-time")));
    await d.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
