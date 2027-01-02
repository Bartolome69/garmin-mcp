// The web app in each Daash Pro state, from the server's own answers about one made-up runner (tests/fixtures/pro_parity.json and
// one_runner_screens.json, made by tests/pro_parity_test.py). The words it draws are kept in tests/fixtures/pro_parity_words.json.
// Also here: Today's cards and You's sections are in the server's order, and every screen is about the same race.
// Run: node tests/app_pro_parity_test.js  (WRITE=1 to bring the words up to date; needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const read = (f) => JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", f), "utf8"));
const STATES = read("pro_parity.json"), RUNNER = read("one_runner_screens.json");
const KIND = { "no-goal": "no-goal", "no-history": "new", "short-history": "short", "long-history": "long", "connection-stopped": "stopped" };
const WORDS = path.join(__dirname, "fixtures", "pro_parity_words.json");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + String(detail).slice(0, 600) : ""}`);
  if (!ok) failed += 1;
}

// What a part of the screen says, a line for each block of text, and nothing drawn inside a chart.
const lines = (page, selector) => page.evaluate((sel) => {
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    for (const d of el.querySelectorAll("details")) d.open = true;
    for (const line of el.innerText.split("\n")) if (line.trim()) out.push(line.trim());
  }
  return out;
}, selector);

(async () => {
  const browser = await chromium.launch();
  const words = {};
  try {
    for (const [state, a] of Object.entries(STATES)) {
      const SCREENS = RUNNER[KIND[state] || "steady"];
      const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block", colorScheme: "dark", timezoneId: "Europe/London", locale: "en-GB" });
      await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); localStorage.setItem("daash.pilot", "1"); });
      await ctx.route("**/*", (r) => {
        const u = new URL(r.request().url());
        if (u.hostname !== "localhost") return r.fulfill({ status: 200, contentType: "text/html", body: "" });
        const api = u.pathname.startsWith("/app/api/") ? u.pathname.slice("/app/api/".length) : null;
        if (api !== null) {
          const answers = { ...Object.fromEntries(["today", "plan", "you"].map((k) => [k, { ...SCREENS[k], pro: a.pro }])), progress: SCREENS.progress, activities: SCREENS.activities, pro: { pro: a.pro },
            confidence: u.searchParams.get("summary") ? a.summary : { ...a.confidence, pro: a.pro }, features: SCREENS.features,
            chat: { messages: [], ...SCREENS.chat, allowance: a.allowance, pro: a.pro }, event: { ok: true }, "pro/trial": { ok: true },
            "strength/sync": { owner: "me", rev: 0, more: false, workouts: [], deleted: [], refused: [] } };
          return r.fulfill({ json: answers[api] || { error: "not in this test" } });
        }
        const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
        if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
        return r.fulfill({ status: 404, body: "" });
      });
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      await page.clock.setFixedTime(new Date("2027-01-02T09:00:00Z"));
      await page.goto("http://localhost/app/#/today");
      await page.waitForSelector("#screen h1");
      await page.waitForTimeout(400);
      const go = async (to) => { await page.evaluate((h) => { location.hash = h; }, to); await page.waitForTimeout(400); };
      const said = {};
      said.today = await lines(page, "#pro-broken, #pro-trial, #pro-teaser");
      said.place = await page.evaluate(() => {
        const s = document.querySelector('#screen a[href*="session/"], #screen [data-act]');
        return Object.fromEntries(["pro-broken", "pro-trial", "pro-teaser"].map((id) => [id, document.getElementById(id)]).filter(([, el]) => el)
          .map(([id, el]) => [id, el.compareDocumentPosition(s) & 4 ? "above" : "below"]));
      });
      // One order, the server's, and the runner's own race and numbers.
      const top = (sels) => page.evaluate((all) => all.map((s) => { const el = document.querySelector(s); return el ? Math.round(el.getBoundingClientRect().top + window.scrollY) : null; }).filter((y) => y !== null), sels);
      const rising = (ys) => ys.length > 1 && ys.every((y, i) => !i || y > ys[i - 1]);
      const order = await top(['#screen [aria-label="Next session"]', '[data-conf-slot="today"] .conf-teaser', "#pro-teaser:not([hidden])", "#screen .coach-card", '#screen [aria-label="Readiness"]', '#screen [aria-label="This week"]']);
      const scored = a.confidence.state === "ok";
      check(`${state}: Today is the session, goal confidence, one coach card, readiness, this week`, order.length === (scored ? 5 : 4) + (scored && a.pro.teaser ? 1 : 0) - (state === "connection-stopped" ? 1 : 0) && rising(order) && (await page.locator("#screen .coach-card").count()) === 1, JSON.stringify(order));
      const names0 = await page.textContent("#screen");
      const ready = await lines(page, '#screen [aria-label="Readiness"] .l');
      check(`${state}: readiness has the same three metrics, or says why not`, state === "connection-stopped" ? !ready.length && names0.includes("Readiness needs a night of sleep data") : ready.map((x) => x.toLowerCase()).join() === "readiness,sleep,resting hr", ready.join());
      const names = { today: await page.textContent("#screen") };
      await go("#/you");
      names.you = await page.textContent("#screen");
      const you = await top(["#screen .watch-icon", "#membership", '#screen [data-row="goal_race"]', '[data-conf-slot="you"] .conf-teaser, #screen [data-row="goal_confidence"]', '#screen [data-row="activities"]', '#screen [data-row="back"]', '#screen [data-row="feedback"]', '#screen [data-row="coach"]', '#screen [data-row="training"]', '#screen [data-row="crew"]', '#screen [data-row="settings"]']);
      check(`${state}: You is in the server's order`, you.length === (state === "no-goal" ? 10 : 11) && rising(you), JSON.stringify(you));
      check(`${state}: and ends with who makes Daash`, /Daash is independent and not made or endorsed by Garmin\.$/.test(names.you.trim()), names.you.slice(-120));
      said.you = await lines(page, "#pro-broken, #membership");
      said.card = await lines(page, '[data-conf-slot="you"] .conf-teaser');
      await go("#/plan");
      names.plan = await page.textContent("#screen");
      said.plan_card = await lines(page, '[data-conf-slot="plan"] .conf-teaser');
      await go("#/confidence?from=you");
      await page.evaluate(() => document.querySelector("#screen .back").remove());  // the way back is the phone's own in the native app
      said.confidence = await lines(page, "#screen");
      names.confidence = said.confidence.join(" ");
      await go("#/progress");
      said.progress = await lines(page, "#pg-goal");
      // Opened straight onto Progress, with no other screen read first, its card still knows they have Pro.
      await page.reload();
      await page.waitForSelector("#pg-goal");
      await page.waitForTimeout(400);
      check(`${state}: Progress opened first says the same`, JSON.stringify(await lines(page, "#pg-goal")) === JSON.stringify(said.progress)
        && (await page.locator("#pg-goal.pro-edge").count()) === (["trial", "pro"].includes(a.pro.status) ? 1 : 0));
      await go("#/coach");
      said.coach = await lines(page, "#screen .pro-chip, #screen .pro-badge, #chat-left:not([hidden])");
      const raced = Object.entries(names).filter(([, t]) => t.includes("Riverside Marathon")).map(([k]) => k);
      check(`${state}: one race on every screen`, state === "no-goal" ? !raced.length : ["today", "you", "confidence"].every((k) => raced.includes(k)), raced.join());
      check(`${state}: drawn, with no page error`, !errors.length && said.you.length && said.confidence.length, errors.join("; "));
      check(`${state}: nothing left unfilled`, !/undefined|NaN|\[object/.test(JSON.stringify(said)), JSON.stringify(said));
      words[state] = said;
      await ctx.close();
    }
    const text = JSON.stringify(words, null, 1) + "\n";
    if (process.env.WRITE) fs.writeFileSync(WORDS, text);
    check("pro_parity_words.json is what the web app draws (else run this with WRITE=1)", fs.existsSync(WORDS) && fs.readFileSync(WORDS, "utf8") === text);
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
