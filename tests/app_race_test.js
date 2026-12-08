// The web race result (Dec 5), in a real browser: the race worlds' answers
// (tests/fixtures/run_detail/race_*.expected.json, proved against the real route by
// tests/run_detail_test.py) are served as the API's answer and the page is read back. The page does no
// analysis of its own: the headline, the Goal vs actual card, the story and the recovery note are the
// server's sentences; the goal-pace rows are folded until asked for; a race with no goal has no Goal card;
// a run that is not a race has none of it; and race_result_viewed fires once per view with two booleans
// and no text.
//
// Run: node tests/app_race_test.js   (needs the playwright package and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const FIX = path.join(__dirname, "fixtures", "run_detail");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png" };
const answer = (name) => JSON.parse(fs.readFileSync(path.join(FIX, `${name}.expected.json`), "utf8"));

let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

async function open(browser, run, look = {}) {
  const ctx = await browser.newContext({ viewport: { width: 411, height: 923 }, serviceWorkers: "block", deviceScaleFactor: look.scale || 1,
    colorScheme: look.dark ? "dark" : "light" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const events = [];
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") {
      try { events.push(JSON.parse(r.request().postData() || "{}")); } catch (e) { /* ignore */ }
      return r.fulfill({ json: { ok: true } });
    }
    if (u.pathname.startsWith("/app/api/")) {
      if (u.pathname === `/app/api/run/${run.activity_id}`) return r.fulfill({ json: run });
      return r.fulfill({ json: { error: "not in this test" } });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  await page.clock.install({ time: new Date("2026-12-07T08:30:00Z") });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(`http://localhost/app/#/run/${run.activity_id}`);
  await page.waitForSelector(".verdict");
  return { ctx, page, errors, events };
}

const texts = (page, sel) => page.$$eval(sel, (xs) => xs.map((x) => (x.children.length > 1 ? [...x.children].map((c) => c.textContent.trim()).join(" ") : x.textContent).replace(/\s+/g, " ").trim()));
const seen = (p) => p.events.filter((e) => e.name === "race_result_viewed");

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("Battersea Half with a 1:25 goal");
    const B = answer("race_battersea_half");
    const p = await open(browser, B);
    check("the headline is the server's sentence", (await p.page.textContent(".verdict")) === "Battersea Half done in 1:21:33, 3:27 under your 1:25 goal and a negative split.");
    const goal = await texts(p.page, ".race-goal .splits-row");
    check("Goal vs actual: time, average pace, then the difference",
      goal.length === 4 && goal[1] === "Time 1:25 1:21:33" && goal[2] === "Avg pace 3:59 /km 3:50 /km" && goal[3] === "Difference 3:27 under goal · 10 s/km quicker", JSON.stringify(goal));
    check("the section is titled Goal vs actual", (await texts(p.page, ".race-goal .section-title"))[0] === "Goal vs actual");
    check("How it unfolded is the server's story, with the real numbers",
      (await p.page.textContent(".race-story .insight")).includes("first half at 3:54 /km and the second at 3:45") && (await p.page.textContent(".race-story .insight")).includes("158 to 184 bpm"));
    check("the recovery note is there under its heading", (await texts(p.page, ".race-recovery .section-title"))[0] === "Recovery next few days"
      && (await p.page.textContent(".race-recovery .insight")).length > 40);
    check("the goal-pace rows are folded until asked for", (await p.page.getAttribute("#race-rows-toggle", "aria-expanded")) === "false" && (await p.page.isHidden("#race-rows")));
    await p.page.click("#race-rows-toggle");
    const rows = await texts(p.page, "#race-rows .race-row:not(.head)");
    check("opening them shows each km against the goal pace with a small ahead or behind", (await p.page.getAttribute("#race-rows-toggle", "aria-expanded")) === "true"
      && rows.length === 22 && /^1 3:59 3:57 2 s ahead$/.test(rows[0]) && rows[21].startsWith("0.3 km"), JSON.stringify(rows.slice(0, 2).concat(rows.slice(-1))));
    const asks = await texts(p.page, "a, button");
    check("a link to Ask the coach about the race", asks.some((t) => /Ask Claude about the race/.test(t)) || asks.some((t) => /about the race/i.test(t)), JSON.stringify(asks.slice(-8)));
    const body = await p.page.textContent("body");
    check("nothing reads as NaN, undefined or null, and no exclamation marks in the race card", !/NaN|undefined|null/.test(body)
      && !(await p.page.textContent(".verdict")).includes("!"), body.match(/.{20}(NaN|undefined|null).{20}/));
    await p.page.waitForTimeout(200);
    const ev = seen(p);
    check("race_result_viewed fired once, with beat_goal and has_goal true and nothing else",
      ev.length === 1 && JSON.stringify(ev[0].properties) === JSON.stringify({ beat_goal: true, has_goal: true }), JSON.stringify(ev));
    check("no text in any event", !JSON.stringify(p.events).includes("Battersea") && !JSON.stringify(p.events).includes("1:21"), JSON.stringify(p.events));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("a race with no goal");
    const N = answer("race_no_goal");
    const n = await open(browser, N);
    check("a congratulation with the pace and no goal words", (await n.page.textContent(".verdict")) === N.race.headline
      && !/goal/i.test(await n.page.textContent(".verdict")));
    check("no Goal vs actual card and no goal-pace rows", (await n.page.$(".race-goal")) === null && (await n.page.$("#race-rows-toggle")) === null);
    check("the story and recovery are still there", (await n.page.$(".race-story")) !== null && (await n.page.$(".race-recovery")) !== null);
    await n.page.waitForTimeout(200);
    check("the event says has_goal false and beat_goal false", JSON.stringify(seen(n).map((e) => e.properties)) === JSON.stringify([{ beat_goal: false, has_goal: false }]), JSON.stringify(seen(n)));
    await n.ctx.close();

    console.log("a race that faded");
    const F = answer("race_blowup");
    const f = await open(browser, F);
    const fs_ = await f.page.textContent(".race-story .insight");
    check("it is told kindly: the numbers and what usually helps, no blame", /Starting a touch easier/.test(fs_) && !/!|blew|collapse|mistake|fail/i.test(await f.page.textContent("body")), fs_);
    await f.ctx.close();

    console.log("dark mode");
    const d = await open(browser, B, { dark: true });
    const bg = await d.page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    check("the race card draws in dark mode, on a dark page", (await d.page.$(".race-goal")) !== null && /^rgb\((\d+), (\d+), (\d+)\)$/.test(bg) && Math.max(...bg.match(/\d+/g).map(Number)) < 90, bg);
    await d.ctx.close();

    console.log("a run that is not a race");
    const E = answer("easy_run");
    const e = await open(browser, E);
    check("none of the race card, and no race event", (await e.page.$(".race-goal")) === null && (await e.page.$(".race-story")) === null && (await e.page.$(".race-recovery")) === null
      && seen(e).length === 0 && (await e.page.textContent(".verdict")) === E.verdict, JSON.stringify(seen(e)));
    await e.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
