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

// The race-plan chart (BAR-111, whole miles in BAR-120): the server puts the week's
// total on the bar already in the person's unit, rounded once. 37 km is 23 mi, 51 km is 32 mi.
function racePlan(mi) {
  const bar = (n, planned, extra) => ({
    n, starts: extra.starts, planned, run: extra.run || 0,
    h: Math.round(planned / 51 * 1000) / 1000,
    rh: extra.run ? Math.round(extra.run / 51 * 1000) / 1000 : 0,
    past: !!extra.past, current: !!extra.current, label: extra.label || "", show_n: 1, phase: extra.phase,
  });
  return {
    today: "2026-12-08",
    week: {
      title: "Week 2", range: "8–14 Dec", current: true, starts: "2026-12-08", planned: 37, done: 20,
      days: [
        { date: "2026-12-08", dow: "MON", n: 8, today: true, sessions: [
          { name: "Easy run", type_label: "Easy", colour: "easy", state: "done", plan_km: "12", done_km: "11.2", schedule_id: 1, activity_id: 9 }] },
        { date: "2026-12-09", dow: "TUE", n: 9, sessions: [
          { name: "Hills", type_label: "Hills", colour: "hard", state: "ahead", plan_km: "25", schedule_id: 2 }] },
      ],
    },
    block: {
      title: "8 weeks to race day",
      bars: [
        bar(1, 30, { starts: "2026-12-01", past: true, run: 28, phase: "Base" }),
        bar(2, 37, { starts: "2026-12-08", current: true, run: 20, label: mi ? "23" : "37", phase: "Bridge" }),
        bar(3, 40, { starts: "2026-12-15", phase: "Bridge" }),
        bar(4, 51, { starts: "2026-12-22", label: mi ? "32" : "51", phase: "Bridge" }),
        bar(5, 22, { starts: "2026-12-29", phase: "Taper" }),
      ],
      phases: [{ label: "Base", weeks: 1 }, { label: "Bridge", weeks: 3, current: true }, { label: "Taper", weeks: 1 }],
      verdict: "Early days. Nothing to compare with the plan yet.",
      name: "Your plan", dates: "Started 1 Dec · race 25 Jan",
      ask: { claude: "https://claude.ai/new?q=x" },
    },
    assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x" },
  };
}

// A ride as the server sends it: miles and mph for a miles person, kilometres and km/h otherwise.
function RIDE(mi) {
  return {
    activity_id: 2222, ride: true, kicker: "MON 23 NOV · 07:12 · RIDE", name: "Morning ride", colour: "other",
    verdict: mi ? "23.5 mi in 1:21:24, at 17.4 mph, heart rate averaging 140 and 820 ft climbed."
      : "37.9 km in 1:21:24, at 28 km/h, heart rate averaging 140 and 250 m climbed.",
    stats: mi
      ? [{ v: "23.5", l: "mi" }, { v: "1:21:24", l: "time" }, { v: "17.4", l: "mph avg" }, { v: "820", l: "ft climbed" }]
      : [{ v: "37.9", l: "km" }, { v: "1:21:24", l: "time" }, { v: "28", l: "km/h avg" }, { v: "250", l: "m climbed" }],
    chart: { mode: "km", unit: "kmh", bar_label: "Speed", parts: [
      { k: "km", p: 130, h: 0.6, pace: mi ? "17.2" : "27.7", hr: 138, label: mi ? "0.6" : "1" },
      { k: "km", p: 127, h: 0.8, pace: mi ? "17.6" : "28.3", hr: 142, label: mi ? "1.2" : "2" }] },
    chart_title: "Lap by lap",
    splits: mi
      ? [{ km: "0.6", pace: "17.2 mph", hr: 138 }, { km: "1.2", pace: "17.6 mph", hr: 142 }]
      : [{ km: "1", pace: "27.7 km/h", hr: 138 }, { km: "2", pace: "28.3 km/h", hr: 142 }],
    km: mi ? 23.5 : 37.9,
    split_cols: mi ? ["MI", "SPEED", "HR"] : ["KM", "SPEED", "HR"],
    effect: { head: "Not on the plan", sub: mi
      ? "Rides don't count toward your running miles. Nothing on the plan changes."
      : "Rides don't count toward your running km. Nothing on the plan changes." },
    assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x" },
  };
}

async function open(browser, units, remembered, hash, planBody, opts = {}) {
  const ctx = await browser.newContext({
    viewport: { width: 390, height: 844 }, serviceWorkers: "block",
    ...(opts.timezoneId ? { timezoneId: opts.timezoneId } : {}),
  });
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
      if (key === "GET plan") return r.fulfill({ json: planBody || WEEK_SCREEN(units === "mi"), headers });
      if (key === "GET plan-choice/form") return r.fulfill({ json: {}, headers });
      if (key === "GET run/2222") return r.fulfill({ json: RIDE(units === "mi"), headers });
      if (key === "GET build") {
        const buildData = {
          avg_km: 42, longest_km: 15, longest_on: "12 Nov", level: "regular", level_line: "Most weeks, for over a year",
          days: 4, long_day: 6,
          bars: [{ l: "1 DEC", v: 38 }, { l: "8 DEC", v: 42 }, { l: "15 DEC", v: 45 }, { l: "22 DEC", v: 40 }],
          races: [], starts: "2026-12-01", today: TODAY,
          predictions: [{ l: "5K", v: "19:45" }, { l: "10K", v: "41:20" }],
          assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x" }
        };
        return r.fulfill({ json: buildData, headers });
      }
      const run = key.match(/^GET run\/(\d+)/);
      if (run) { const found = Object.values(RUNS).find((x) => String(x.activity_id) === run[1]); if (found) return r.fulfill({ json: found, headers }); }
      return r.fulfill({ json: { error: "not in this test" }, headers });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  await page.clock.install({ time: opts.time || new Date(`${TODAY}T08:30:00Z`) });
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

    console.log("the race-plan weekly chart (BAR-111): 37 km and 51 km on the bars, as whole miles");
    p = await open(browser, "mi", "", "/plan/block", racePlan(true));
    let labels = await p.page.$$eval(".bar-label", (xs) => xs.map((x) => x.textContent.trim()));
    let unit = await p.page.$eval(".block-card .section-head .meta", (x) => x.textContent.trim());
    let aria = await p.page.$$eval(".bar-col", (xs) => xs.map((x) => x.getAttribute("aria-label")));
    check("the heading says mi per week and the bar numbers are whole miles: 37 km is 23, 51 km is 32",
      unit === "mi per week" && JSON.stringify(labels) === JSON.stringify(["23", "32"]), `${unit} ${JSON.stringify(labels)}`);
    check("the week's name says the same miles, not the raw kilometres",
      aria[1] === "Week 2: 12.4 of 23 mi" && aria[3] === "Week 4: 32 mi planned", JSON.stringify(aria));
    await p.page.click('.bar-col[data-week="2026-12-08"]');
    await p.page.waitForFunction(() => /12\.4 of 23 mi/.test(document.body.innerText));
    let sheet = await p.page.$eval("#sheet", (x) => x.innerText.replace(/\s+/g, " "));
    check("tapping the week shows its total and its sessions in miles",
      /12\.4 of 23 mi/.test(sheet) && /7\.5 mi/.test(sheet) && /15\.5 mi/.test(sheet) && !/\bkm\b/.test(sheet), sheet.slice(0, 400));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();
    p = await open(browser, "km", "", "/plan/block", racePlan(false));
    labels = await p.page.$$eval(".bar-label", (xs) => xs.map((x) => x.textContent.trim()));
    unit = await p.page.$eval(".block-card .section-head .meta", (x) => x.textContent.trim());
    aria = await p.page.$$eval(".bar-col", (xs) => xs.map((x) => x.getAttribute("aria-label")));
    check("a km person's bars stay 37 and 51, and the heading says km per week",
      unit === "km per week" && JSON.stringify(labels) === JSON.stringify(["37", "51"])
      && aria[1] === "Week 2: 20 of 37 km" && aria[3] === "Week 4: 51 km planned", `${unit} ${JSON.stringify(labels)} ${aria[1]} | ${aria[3]}`);
    await p.page.click('.bar-col[data-week="2026-12-08"]');
    await p.page.waitForFunction(() => /20 of 37 km/.test(document.body.innerText));
    sheet = await p.page.$eval("#sheet", (x) => x.innerText.replace(/\s+/g, " "));
    check("and the tapped week stays in km", /20 of 37 km/.test(sheet) && /12 km/.test(sheet) && /25 km/.test(sheet), sheet.slice(0, 300));
    await p.ctx.close();

    // BAR-120: this week 48.3 km (30 mi) beside next week 50.7 km. The bar used to
    // say 31.5 and the line 31.7. Both now say the one whole total, in the same style,
    // and the two numbers do not sit on each other.
    console.log("neighbouring week totals (BAR-120) agree with the line and do not overlap");
    function reportedPlan(mi) {
      const bars = [];
      for (let n = 1; n <= 22; n++) {
        const planned = n === 4 ? 48.3 : n === 5 ? 50.7 : 32;
        const label = n === 4 ? (mi ? "30" : "48") : n === 5 ? (mi ? "32" : "51") : "";
        bars.push({
          n, starts: `2026-06-${String(n).padStart(2, "0")}`, planned, run: n < 4 ? 30 : n === 4 ? 18 : 0,
          h: Math.round(planned / 50.7 * 1000) / 1000, rh: n <= 4 ? Math.round((n === 4 ? 18 : 30) / 50.7 * 1000) / 1000 : 0,
          past: n < 4, current: n === 4, label, show_n: n === 1 || n === 4 || n === 22 ? 1 : null, phase: "Build",
        });
      }
      return {
        today: "2026-06-04",
        week: { title: "Week 4", range: "1–7 Jun", current: true, starts: "2026-06-04", days: [] },
        block: {
          title: "22 weeks to race day", bars,
          phases: [{ label: "Build", weeks: 22, current: true }],
          verdict: mi
            ? "On track. Three weeks done close to plan. Next week builds to 32 mi."
            : "On track. Three weeks done close to plan. Next week builds to 51 km.",
          name: "Your plan", dates: "Started 1 Jun · race 2 Nov",
          ask: { claude: "https://claude.ai/new?q=x" },
        },
        assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x" },
      };
    }
    async function totals(mi) {
      const opened = await open(browser, mi ? "mi" : "km", "", "/plan/block", reportedPlan(mi));
      await opened.page.evaluate(() => window.dispatchEvent(new Event("resize")));
      const drawn = await opened.page.$$eval(".bar-label", (xs) => xs.map((x) => {
        const r = x.getBoundingClientRect();
        const s = getComputedStyle(x);
        return { t: x.textContent.trim(), w: s.fontWeight, size: s.fontSize, left: r.left, right: r.right, top: r.top, bottom: r.bottom, color: s.color };
      }));
      const verdict = await opened.page.$eval(".block-verdict", (x) => x.textContent.replace(/\s+/g, " ").trim());
      const errors = opened.errors;
      await opened.ctx.close();
      return { drawn, verdict, errors };
    }
    let got = await totals(true);
    check("miles: both bars are whole numbers and the line says the same 32",
      JSON.stringify(got.drawn.map((x) => x.t)) === JSON.stringify(["30", "32"]) && /Next week builds to 32 mi/.test(got.verdict)
      && !/31\.5|31\.7/.test(got.verdict), `${JSON.stringify(got.drawn.map((x) => x.t))} ${got.verdict}`);
    check("miles: the two labels are the same size and weight, and this week stays the darker one",
      got.drawn.length === 2 && got.drawn[0].w === "700" && got.drawn[1].w === "700" && got.drawn[0].size === got.drawn[1].size
      && got.drawn[0].color !== got.drawn[1].color, JSON.stringify(got.drawn));
    check("miles: neighbouring totals do not overlap",
      got.drawn[0].right + 2 <= got.drawn[1].left, JSON.stringify(got.drawn.map((x) => [x.left, x.right])));
    check("no page threw an error", got.errors.length === 0, got.errors.join("; "));
    got = await totals(false);
    check("km: the bars stay 48 and 51 and the line says 51 km",
      JSON.stringify(got.drawn.map((x) => x.t)) === JSON.stringify(["48", "51"]) && /Next week builds to 51 km/.test(got.verdict),
      `${JSON.stringify(got.drawn.map((x) => x.t))} ${got.verdict}`);
    check("km: neighbouring totals do not overlap either",
      got.drawn[0].right + 2 <= got.drawn[1].left, JSON.stringify(got.drawn.map((x) => [x.left, x.right])));

    console.log("the Change Plan 'Your running lately' bar graph (BAR-124): 38 km, 42 km, 45 km, 40 km as whole miles");
    p = await open(browser, "mi", "", "/build");
    await p.page.waitForSelector(".b-weeks4", { timeout: 4000 }).catch(() => {});
    let barValues = await p.page.$$eval(".b-weeks4 > div > span", (xs) => xs.map((x) => x.textContent.trim()));
    let weeklyDistance = await p.page.$eval(".b-big", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("miles: bar values are whole miles (38 km → 24 mi, 42 km → 26 mi, 45 km → 28 mi, 40 km → 25 mi)",
      JSON.stringify(barValues) === JSON.stringify(["24", "26", "28", "25"]),
      `got ${JSON.stringify(barValues)}, expected ["24", "26", "28", "25"]`);
    check("miles: weekly distance is in miles", /26\.1 mi/.test(weeklyDistance), weeklyDistance);
    check("miles: nothing on the screen says km for bar values", !/\bkm\b/.test(barValues.join(" ")));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();
    p = await open(browser, "km", "", "/build");
    await p.page.waitForSelector(".b-weeks4", { timeout: 4000 }).catch(() => {});
    barValues = await p.page.$$eval(".b-weeks4 > div > span", (xs) => xs.map((x) => x.textContent.trim()));
    weeklyDistance = await p.page.$eval(".b-big", (x) => x.textContent.replace(/\s+/g, " ").trim());
    check("km: bar values stay as km", JSON.stringify(barValues) === JSON.stringify(["38", "42", "45", "40"]),
      `got ${JSON.stringify(barValues)}, expected ["38", "42", "45", "40"]`);
    check("km: weekly distance stays in km", /42 km/.test(weeklyDistance), weeklyDistance);
    await p.ctx.close();

    console.log("a ride, in miles: speed, climbing and the laps");
    p = await open(browser, "mi", "", "/run/2222");
    await p.page.click("#splits-toggle").catch(() => {});
    let ride = await p.page.evaluate(() => document.querySelector("#screen").innerText.replace(/\s+/g, " "));
    check("a miles ride says miles, mph and feet, and never km or km/h",
      /23\.5 mi/.test(ride) && /17\.4 mph/.test(ride) && /820 ft climbed/.test(ride)
      && /Not on the plan/.test(ride) && /MI SPEED HR/.test(ride) && !/\bkm\b|km\/h/.test(ride), ride.slice(0, 400));
    check("the speed chart's axis is in miles", /Mile 0\.6/.test(ride) && /Mile 1\.2/.test(ride), ride.slice(0, 400));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();
    p = await open(browser, "km", "", "/run/2222");
    ride = await p.page.evaluate(() => document.querySelector("#screen").innerText.replace(/\s+/g, " "));
    check("a km ride is unchanged: km, km/h and metres climbed",
      /37\.9 km/.test(ride) && /28 km\/h/.test(ride) && /250 m climbed/.test(ride) && /Not on the plan/.test(ride), ride.slice(0, 400));
    await p.ctx.close();

    // 2026-11-24 07:30 UTC is 23:30 on the 23rd in Los Angeles. The UTC date is already tomorrow.
    console.log("a Pacific evening still has today's date");
    p = await open(browser, "mi", "", "/plan-chat", null, {
      timezoneId: "America/Los_Angeles", time: new Date("2026-11-24T07:30:00Z"),
    });
    await p.page.click('[data-pc-race="5k"]');
    await p.page.waitForSelector("#pc-date", { timeout: 4000 });
    let min = await p.page.$eval("#pc-date", (x) => x.min);
    check("the race date can be today in Los Angeles, not tomorrow UTC", min === "2026-11-23", min);
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();
    p = await open(browser, "km", "", "/plan-chat", null, {
      timezoneId: "Europe/London", time: new Date(`${TODAY}T12:00:00Z`),
    });
    await p.page.click('[data-pc-race="5k"]');
    await p.page.waitForSelector("#pc-date", { timeout: 4000 });
    min = await p.page.$eval("#pc-date", (x) => x.min);
    check("a London daytime is the same day it always was", min === TODAY, min);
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
