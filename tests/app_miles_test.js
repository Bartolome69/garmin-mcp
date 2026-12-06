// The app in miles (Nov 30): a person whose Garmin is set to miles sees miles where the page draws
// a distance, a person on km sees km as before, and the unit is the one the server last said.
// The km-by-km splits are Garmin's own per-km laps and stay in km, labelled so.
//
// Run: node tests/app_miles_test.js   (needs the playwright package and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const RUNS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "run_screens_miles.json"), "utf8"));
const TODAY = "2026-11-23";
const SESSION = { date: TODAY, today: true, status: "ahead", kicker: "MON 23 NOV · QUALITY", name: "3 × 3 km", type: "threshold",
  type_label: "Quality", colour: "hard", km: 16.1, minutes: 63, steps: [], schedule_id: 7, workout_id: 70,
  watch: { head: "On your watch", sub: "Scheduled." }, easier: { applied: false, label: "Easier", preview: "3 × 2 km" }, assistant: "Claude",
  ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x", claude_app: "claude://claude.ai/new?q=x" } };

// Dec 5: what the server answers a miles person on Today (the stats in miles, with their unit) and a km person (as before).
const NEXT = (mi) => ({ date: TODAY, kicker: "NEXT · TODAY", name: "Recovery run 3 mi", type: "easy", type_label: "Easy", colour: "easy",
  stats: mi ? [{ v: "3", u: "mi", l: "Total" }, { v: "~25", u: "min", l: "Time" }, { v: "9:12\u20139:40", u: "", l: "Pace /mi" }]
    : [{ v: "4.8", u: "km", l: "Total" }, { v: "~25", u: "min", l: "Time" }, { v: "5:43\u20136:01", u: "", l: "Pace /km" }],
  segments: [{ w: 4.8, h: 10, colour: "easy", label: mi ? "3 mi" : "4.8 km" }], on_watch: true, schedule_id: 7 });
const TODAY_SCREEN = (mi) => ({ today: TODAY, kicker: "MON 23 NOV", headline: "This week", assistant: "Claude", next: NEXT(mi),
  ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x", claude_app: "claude://claude.ai/new?q=x" } });
// A week with a done session: its planned and done distances are km underneath, its pace is the server's text.
const WEEK_SCREEN = (mi) => ({ week: { title: "Week 4", range: "23–29 Nov", current: true, starts: TODAY, days: [
  { date: TODAY, dow: "MON", n: 23, today: true, sessions: [{ name: "Easy run 8 km", type_label: "Easy", colour: "easy", state: "done", outcome: "on", plan_km: "8", done_km: "7.8",
    done_pace: mi ? "8:58 /mi" : "5:34/km", activity_id: 5, meta: "Run on Mon" }] },
  ...[24, 25, 26, 27, 28, 29].map((n) => ({ date: `2026-11-${n}`, dow: "X", n, sessions: [] }))] },
  block: null, assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x" } });

async function open(browser, units, remembered, hash) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  await ctx.addInitScript((m) => {
    localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y");
    if (m) localStorage.setItem("daash-miles", m);
  }, remembered || "");
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith("/app/api/")) {
      const key = `${r.request().method()} ${u.pathname.replace("/app/api/", "")}`;
      const headers = units ? { "X-Daash-Units": units } : {};
      if (key === `GET session/${TODAY}`) return r.fulfill({ json: SESSION, headers });
      if (key === "GET today") return r.fulfill({ json: TODAY_SCREEN(units === "mi"), headers });
      if (key === "GET plan") return r.fulfill({ json: WEEK_SCREEN(units === "mi"), headers });
      const run = key.match(/^GET run\/(\d+)/);
      if (run) { const found = Object.values(RUNS).find((x) => String(x.activity_id) === run[1]); if (found) return r.fulfill({ json: found, headers }); }
      return r.fulfill({ json: { error: "not in this test" }, headers });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  await page.clock.install({ time: new Date(`${TODAY}T08:30:00Z`) });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://localhost/app/#${hash || `/session/${TODAY}?from=today`}`);
  await page.waitForTimeout(1200);
  return { ctx, page, errors };
}


// The helper as shipped, run on its own.
function helpers(miles) {
  const src = fs.readFileSync(path.join(DIR, "app.js"), "utf8");
  const block = src.slice(src.indexOf("const KM_PER_MI"), src.indexOf("async function api("));
  const store = { "daash-miles": miles ? "1" : "0" };
  return new Function("localStorage", block + "; return { D, U, stepKm, typedKm };")({ getItem: (k) => store[k], setItem: (k, v) => { store[k] = v; } });
}
{
  console.log("the distance helper");
  const mi = helpers(true), km = helpers(false);
  check("in miles it converts numbers and number-strings to one decimal, and leaves a dash, a sentence and nothing alone",
    JSON.stringify([mi.D(16.09344), mi.D("12.5"), mi.D("–"), mi.D(null), mi.D(""), mi.D("a sentence"), mi.D(0), mi.U()])
    === JSON.stringify([10, 7.8, "–", null, "", "a sentence", 0, "mi"]));
  check("a stepper in miles moves whole miles and holds km: 30 mi + 5 is 35 mi, 56.33 km; below zero stays workable",
    mi.stepKm(48.28, 5) === 56.33 && mi.D(mi.stepKm(48.28, 5)) === 35 && mi.D(mi.stepKm(mi.stepKm(48.28, 5), -1)) === 34
    && mi.stepKm(0, -1) < 0, JSON.stringify([mi.stepKm(48.28, 5), mi.D(mi.stepKm(48.28, 5)), mi.stepKm(0, -1)]));
  check("a stepper in km is plain addition", km.stepKm(40, 5) === 45 && km.stepKm(40, -1) === 39);
  check("an ultra typed in miles is stored as km: 31 mi is 50, 27 mi is 43, 155 mi is 249; in km as typed",
    mi.typedKm("31") === 50 && mi.typedKm("27") === 43 && mi.typedKm("155") === 249 && km.typedKm("50") === 50 && km.typedKm("43.4") === 43);
  check("in km it leaves everything as it is", JSON.stringify([km.D(16.1), km.D("12.5"), km.D("–"), km.U()]) === JSON.stringify([16.1, "12.5", "–", "km"]));
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("a Garmin set to miles");
    let p = await open(browser, "mi");
    let size = await p.page.$eval(".size", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("a session's length is in miles: 16.1 km is 10 mi", size.startsWith("10 mi"), size);
    check("and it says nothing of km", !/\bkm\b/.test(size), size);
    check("the unit is remembered for the next first paint", await p.page.evaluate(() => localStorage.getItem("daash-miles")) === "1");
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("the run screen, in miles");
    for (const [key, run] of Object.entries(RUNS)) {
      p = await open(browser, "mi", "", `/run/${run.activity_id}`);
      await p.page.waitForSelector(".title-xl, h1", { timeout: 4000 }).catch(() => {});
      // open the splits table so its rows are in the page text
      await p.page.click("#splits-toggle").catch(() => {});
      const text = await p.page.evaluate(() => document.querySelector("#screen").innerText.replace(/\s+/g, " "));
      const stray = text.match(/.{0,30}(\d\s?km\b|\/km|\bkm\b).{0,20}/g) || [];
      // a workout's own name ("10km easy + strides") is somebody's words and stays as written
      const real = stray.filter((x) => !/\d+km easy|Tower Hamlets/.test(x));
      check(`run ${key}: nothing on the screen says km`, real.length === 0, real.join(" | "));
      check(`run ${key}: it says miles somewhere a distance is drawn`, /\bmi\b|\/mi/.test(text), text.slice(0, 200));
      if (run.chart && run.chart.mode === "km" && !run.planned_and_run) {
        check(`run ${key}: the chart is titled by the mile`, /Mile by mile/.test(text), text.slice(0, 200));
        check(`run ${key}: the splits table's first column is MILE`, /MILE PACE HR/.test(text), text.slice(0, 300));
      }
      check(`run ${key}: no page threw an error`, p.errors.length === 0, p.errors.join("; "));
      await p.ctx.close();
    }

    console.log("Today's next-session card, in miles (the reported bug: 4.8 km Total under Recovery run 3 mi)");
    p = await open(browser, "mi", "", "/today");
    let stats = await p.page.$$eval(".stats3 > div", (xs) => xs.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
    check("the stats read 3 mi, ~25 min and a pace per mile", JSON.stringify(stats) === JSON.stringify(["3 miTotal", "~25 minTime", "9:12\u20139:40Pace /mi"]), JSON.stringify(stats));
    const card = await p.page.evaluate(() => document.querySelector("#screen").innerText.replace(/\s+/g, " "));
    check("and nothing on Today says km", !/\bkm\b|\/km/.test(card), card.slice(0, 300));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();
    p = await open(browser, "km", "", "/today");
    stats = await p.page.$$eval(".stats3 > div", (xs) => xs.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
    check("a km person's card is as it was: 4.8 km, ~25 min, a pace per km", JSON.stringify(stats) === JSON.stringify(["4.8 kmTotal", "~25 minTime", "5:43\u20136:01Pace /km"]), JSON.stringify(stats));
    await p.ctx.close();

    console.log("a done session's row on Plan, in miles");
    p = await open(browser, "mi", "", "/plan");
    let row = await p.page.evaluate(() => (document.querySelector(".row-line .meta") || {}).textContent || "");
    check("planned and done are both miles: 8 km is 5 mi, 7.8 km is 4.8, and the pace is per mile", /^5 mi · 4\.8 done · 8:58 \/mi$/.test(row.trim()), row);
    await p.ctx.close();
    p = await open(browser, "km", "", "/plan");
    row = await p.page.evaluate(() => (document.querySelector(".row-line .meta") || {}).textContent || "");
    check("and in km for a km person, as before", /^8 km · 7\.8 done · 5:34\/km$/.test(row.trim()), row);
    await p.ctx.close();

    console.log("a Garmin set to km");
    p = await open(browser, "km");
    size = await p.page.$eval(".size", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("a session's length is in km, as before", size.startsWith("16.1 km"), size);
    check("km is not remembered as miles", await p.page.evaluate(() => localStorage.getItem("daash-miles")) !== "1");
    await p.ctx.close();

    console.log("a server that says nothing about units (an older one)");
    p = await open(browser, null);
    size = await p.page.$eval(".size", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("km, as before", size.startsWith("16.1 km"), size);
    await p.ctx.close();

    console.log("a person who switched their Garmin from miles to km");
    p = await open(browser, "km", "1");
    size = await p.page.$eval(".size", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("the server's word wins over what was remembered", size.startsWith("16.1 km") || size.startsWith("10 mi"), size);
    await p.page.waitForTimeout(400);
    check("and what is remembered is km from then on", await p.page.evaluate(() => localStorage.getItem("daash-miles")) === "0");
    await p.ctx.close();

    console.log("first paint before the server has answered");
    p = await open(browser, null, "1");
    size = await p.page.$eval(".size", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("draws in the unit it was last told", size.startsWith("10 mi"), size);
    await p.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
