// Daash Pro's app pilot on the web app (DAASH_PRO=pilot): what someone in it sees while they are free, that every
// way of changing the plan asks first, and that someone outside it sees the app as it was.
// The screens' answers are the demo runner's (tests/fixtures/pro_pilot_screens.json); the pro object is set per case.
// Run: node tests/app_pro_pilot_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SCREENS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "pro_pilot_screens.json"), "utf8"));
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const DAY = "2026-12-28";
const LINK = "https://buy.stripe.com/test_monthly?client_reference_id=abc";
const NOTE = "A private line for this account.";
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + String(detail).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}

const free = (more = {}) => ({ status: "taste", left: 3, free: 3, plan: null, links: { monthly: LINK, yearly: null }, portal: null, source: "official",
  pilot: true, gates: ["confidence", "plan_edit", "coach"], teaser: true, note: null, ...more });
const spent = (more = {}) => free({ status: "free", left: 0, ...more });
const paid = (more = {}) => free({ status: "pro", left: null, plan: "monthly", gates: [], teaser: false, portal: "https://billing.stripe.com/p/login/x", ...more });

const SUMMARY = { state: "ok", race: { name: "London Marathon", date_said: "20 Jun", distance: "Marathon", target: "3:00" }, score: 74, score_said: "74",
  band: "building", band_said: "Building", headline: "Training is building towards your 3:00 goal for London Marathon.",
  honest: "This is a readiness score from your recent training, not a chance of hitting the time.", finish_only: false };
const LOCKED = { ...SUMMARY, locked: true, behind: ["Race pace", "Endurance", "Volume", "Consistency"] };
// The rebuilt answer (it has a version) as the server locks it (pro.confidence_locked, checked in pro_pilot_test.py).
const NEW = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "confidence.json"), "utf8"))["marathon-330"];
const LOCKED_NEW = { ...Object.fromEntries(["state", "version", "race", "goal", "score", "score_said", "band", "band_said", "honest", "today", "units"].map((k) => [k, NEW[k]])),
  can_target: true, headline: `You're building toward your ${NEW.goal.said} goal for ${NEW.race.phrase}.`, locked: true, behind: NEW.factors.map((f) => f.title) };
const PROGRESS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "progress_answers.json"), "utf8"))["plan and history"];
const WHOLE = { ...SUMMARY, estimate: { said: "3:04", range_said: "2:59–3:11" }, garmin: null, factors: [{ title: "Race pace", tone: "warn", line: "Recent efforts convert to about 3:04." }],
  next_step: "Keep Sunday's long run.", how: "How.", set_target: null };
const TALK = [["user", "How did last week go?"], ["assistant", "You ran 52 km of the 54 planned, and Thursday's repeats were on target. A good week."],
  ["user", "Should I run tomorrow?"], ["assistant", "Yes. It's an easy 8 km, and your sleep and resting heart rate are both normal."],
  ["user", "What pace for the long run?"], ["assistant", "Keep Sunday between 5:10 and 5:35 /km. If it feels hard to talk, slow down."]]
  .map(([role, text], i) => ({ id: i + 1, role, text, status: "done", at: 1798450000 + i * 60 }));

async function open(browser, hash, { pro = null, dark = true, wide = false, server = {}, messages = TALK, locked = LOCKED } = {}) {
  const state = { pro };
  const seen = { posts: [], events: [] };
  const ctx = await browser.newContext({ viewport: wide ? { width: 1280, height: 860 } : { width: 390, height: 844 }, serviceWorkers: "block",
    colorScheme: dark ? "dark" : "light", deviceScaleFactor: 2, hasTouch: !wide, timezoneId: "Europe/London", locale: "en-GB" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); localStorage.setItem("daash.pilot", "1"); });
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, contentType: "text/html", body: "" });
    const api = u.pathname.startsWith("/app/api/") ? u.pathname.slice("/app/api/".length) : null;
    if (api === "event") { seen.events.push(JSON.parse(r.request().postData() || "{}")); return r.fulfill({ json: { ok: true } }); }
    const withPro = (d) => (state.pro ? { ...d, pro: state.pro } : d);
    // The strength log syncs by itself, on every screen (Dec 28).
    if (api === "strength/sync") return r.fulfill({ json: { owner: "me", rev: 0, more: false, workouts: [], deleted: [], refused: [] } });
    if (api === "progress") return r.fulfill({ json: PROGRESS });
    if (api === "confidence/target") return r.fulfill({ json: withPro(locked) });
    if (api !== null && r.request().method() === "POST") {
      seen.posts.push(api);
      if (api === "pro/preview") { state.pro = { ...paid(), preview: JSON.parse(r.request().postData()).state }; return r.fulfill({ json: { pro: state.pro } }); }
      if (server[api]) return r.fulfill(server[api]);
      return r.fulfill({ json: { ok: true, message: "Done." } });
    }
    if (api === "features") return r.fulfill({ json: { chat: true, coach_enabled: true, coach: { text: "How is training going?" } } });
    if (api === "today" || api === "plan" || api === "you") return r.fulfill({ json: withPro(SCREENS[api]) });
    if (api === `session/${DAY}`) return r.fulfill({ json: SCREENS.session });
    if (api === "chat") return r.fulfill({ json: withPro({ messages, starters: [] }) });
    if (api === "confidence") {
      if (u.searchParams.get("summary")) return r.fulfill({ json: SUMMARY });
      return r.fulfill({ json: withPro(state.pro && state.pro.gates.includes("confidence") ? locked : WHOLE) });
    }
    if (api !== null) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  await page.clock.setFixedTime(new Date(`${DAY}T09:00:00Z`));
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://localhost/app/${hash}`);
  await page.waitForSelector("#screen h1, #screen .chat-wrap");
  await page.waitForTimeout(500);
  const go = async (to) => { await page.evaluate((h) => { location.hash = h; }, to); await page.waitForTimeout(500); };
  const end = async (what) => { check(`${what}: no page error, nothing scrolls sideways`, !errors.length && await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), errors.join("; ")); await ctx.close(); };
  const viewed = (feature) => seen.events.filter((e) => e.name === "pro_paywall_viewed" && e.properties.feature === feature).length;
  return { page, seen, state, go, end, viewed };
}
const sheetText = (page) => page.evaluate(() => document.querySelector(".sheet .pro-card")?.innerText || "");
const closeSheet = async (page) => { await page.click(".sheet [data-close]"); await page.waitForTimeout(100); };

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("outside the pilot");
    {
      const o = await open(browser, "#/today");
      check("Today has no teaser, score or lock", !(await o.page.$("#pro-teaser, .conf-teaser")));
      await o.page.click('[data-act="move"]');
      check("Move opens the days, as before", (await o.page.$(".days-grid")) !== null);
      await o.page.click("#sheet-cancel");
      await o.go("#/confidence?from=plan");
      check("Goal confidence is whole", (await o.page.textContent("#screen")).includes("3:04") && !(await o.page.$(".pro-card")));
      await o.go("#/plan/block");
      check("the block has no read-only line", !(await o.page.$(".pro-line")));
      check("no Pro event is sent", !o.seen.events.some((e) => e.name.startsWith("pro_")));
      await o.end("outside");
    }

    console.log("in the pilot, free: Today");
    {
      const o = await open(browser, "#/today", { pro: free() });
      check("the teaser and the score are on Today", (await o.page.$("#pro-teaser")) !== null && (await o.page.textContent(".conf-teaser")).includes("74 of 100"));
      check("the session and its link are still there", (await o.page.$(`a[href*="#/session/${DAY}"]`)) !== null);
      await o.page.click('[data-teaser="open"]');
      const said = await sheetText(o.page);
      check("the card: what it opens, what stays free, the terms", said.includes("Goal confidence in full") && said.includes("your watch follows")
        && said.includes("no free-message limit") && said.includes("Daash in ChatGPT and Claude stays free") && said.includes("Renews monthly at £4.99. Cancel any time."), said);
      const buttons = await o.page.$$eval(".sheet [data-pro-plan]", (a) => a.map((x) => [x.dataset.proPlan, x.getAttribute("href"), x.textContent]));
      check("one button, monthly, with the person's link", JSON.stringify(buttons) === JSON.stringify([["monthly", LINK, "Get Daash Pro · £4.99/month"]]), JSON.stringify(buttons));
      check("no yearly and no private line", !said.includes("49/year") && !(await o.page.$(".sheet .pro-note")));
      check("counted as opened from Today", o.viewed("today") === 1);
      await o.page.evaluate(() => document.querySelector(".sheet [data-pro-plan]").addEventListener("click", (e) => e.preventDefault()));
      await o.page.click(".sheet [data-pro-plan]");
      await o.page.waitForTimeout(100);
      check("the checkout tap says plan and feature", o.seen.events.some((e) => e.name === "pro_checkout_started" && e.properties.plan === "monthly" && e.properties.feature === "today"));
      await closeSheet(o.page);
      for (const [what, sel] of [["Move", '[data-act="move"]'], ["Not feeling 100%", "[data-not100]"]]) {
        await o.page.click(sel);
        check(`${what} asks first`, (await sheetText(o.page)).startsWith("DAASH PRO") && !(await o.page.$(".days-grid, #n100")));
        await closeSheet(o.page);
      }
      check("each counted as plan_edit, and nothing was sent", o.viewed("plan_edit") === 2 && !o.seen.posts.length, JSON.stringify(o.seen.posts));
      await o.page.click('[data-teaser="close"]');
      await o.page.waitForTimeout(150);
      check("closing the teaser hides it and tells the server", !(await o.page.$("#pro-teaser")) && o.seen.posts.includes("pro/teaser"));
      await o.end("Today");
    }

    console.log("in the pilot, free: Goal confidence");
    {
      const o = await open(browser, "#/confidence?from=today", { pro: free({ source: "password", note: NOTE }) });
      const text = await o.page.textContent("#screen");
      check("the score, band and headline show", text.includes("74") && text.includes("Building") && text.includes(LOCKED.headline));
      check("what's behind it is named and not shown", text.includes("Race pace") && text.includes("Estimated finish time") && !text.includes("Next step") && !text.includes("undefined"));
      check("the card is under it, with this account's private line", (await o.page.textContent(".pro-card")).includes(NOTE));
      check("counted once", o.viewed("confidence") === 1, o.viewed("confidence"));
      check("back goes to Today", (await o.page.getAttribute("a.back", "href")) === "#/today");
      await o.end("Goal confidence");
    }

    console.log("in the pilot, free: the rebuilt Goal confidence");
    {
      const o = await open(browser, "#/confidence?from=progress", { pro: free(), locked: LOCKED_NEW });
      const text = await o.page.textContent("#screen");
      check("where they are and their goal show", text.includes(LOCKED_NEW.band_said) && text.includes(LOCKED_NEW.goal.said) && text.includes(LOCKED_NEW.headline));
      check("what's behind it is named and not shown", text.includes("Estimated finish time") && text.includes("What would help most")
        && !text.includes("Estimate now") && !(await o.page.$("#conf-feel, #conf-change, .conf-trend, .conf-actions")) && !text.includes("undefined"), text);
      check("the card is under it, counted once", (await o.page.$(".pro-card [data-pro-plan]")) !== null && o.viewed("confidence") === 1, o.viewed("confidence"));
      check("the goal can still be changed", (await o.page.$("#conf-target")) !== null);
      await o.page.click("#conf-target");
      await o.page.fill("#conf-time", "3:25");
      await o.page.click("#conf-form button[type=submit]");
      await o.page.waitForSelector("#conf-form", { state: "detached" });
      check("and the screen stays locked after it", (await o.page.$(".conf-locked")) !== null && o.viewed("confidence") === 1);
      check("back goes to Progress", (await o.page.getAttribute("a.back", "href")) === "#/progress");
      await o.end("the rebuilt Goal confidence");
    }

    console.log("in the pilot, free: Progress");
    for (const [which, locked] of [["the old answer", LOCKED], ["the rebuilt one", LOCKED_NEW]]) {
      const o = await open(browser, "#/progress", { pro: free(), locked });
      await o.page.waitForSelector("#pg-goal");
      const said = await o.page.textContent("#pg-goal");
      check(`${which}: the score, and where the finish time is`, said.includes(locked.score_said) && said.includes("part of Daash Pro") && !said.includes("Estimate now") && !said.includes("undefined"), said);
      check(`${which}: reading it there isn't opening the lock`, o.viewed("confidence") === 0);
      await o.end(`Progress, ${which}`);
    }

    console.log("in the pilot, free: Plan");
    {
      const o = await open(browser, "#/plan", { pro: free() });
      check("the week reads, with the score", (await o.page.$$(".plan-row")).length >= 7 && (await o.page.$(".conf-teaser")) !== null);
      check("and no longer says to hold a row", !(await o.page.textContent("#screen")).includes("Hold a"));
      const row = await o.page.locator(".plan-row[data-movable]").first().boundingBox();
      await o.page.mouse.move(row.x + 60, row.y + 20);
      await o.page.mouse.down();
      await o.page.waitForTimeout(700);
      await o.page.mouse.up();
      await o.page.waitForTimeout(200);
      check("holding one asks first, and the card stays when the finger lifts", (await sheetText(o.page)).includes("Change your plan here") && o.page.url().endsWith("#/plan"));
      await closeSheet(o.page);
      await o.go("#/plan/block");
      check("the block is there to read, and says it is read-only", (await o.page.$(".bars")) !== null && (await o.page.textContent(".pro-line")).includes("read-only"));
      await o.page.click(".plan-manage a.pill");
      await o.page.waitForTimeout(150);
      check("Change this plan asks first", (await sheetText(o.page)).includes("Change your plan here") && o.page.url().endsWith("#/plan/block"));
      await closeSheet(o.page);
      check("Remove this plan is still theirs", (await o.page.$("[data-remove-plan]")) !== null);
      await o.go("#/build?replace=1&from=coach");
      check("and so does the builder's own address", (await sheetText(o.page)).includes("Change your plan here") && o.page.url().endsWith("#/plan/block"), o.page.url());
      await closeSheet(o.page);
      await o.page.click("[data-new-workout]");
      await o.page.click('[data-st="run"]');
      await o.page.waitForTimeout(150);
      check("New workout is free: a run to build", (await o.page.$("#wb-send")) !== null);
      await o.go("#/today");
      await o.go("#/plan");
      await o.page.click("[data-new-workout]");
      await o.page.click('[data-st="log"]');
      await o.page.waitForTimeout(300);
      check("and strength to log", o.page.url().includes("#/strength") && !(await o.page.$(".pro-card, .sheet [data-pro-plan]")));
      await o.end("Plan");
    }

    console.log("a session opened before the page knows");
    {
      const o = await open(browser, `#/session/${DAY}`, { server: { [`session/${DAY}/move`]: { status: 402, json: { error: "Part of Daash Pro.", code: "pro_required", feature: "plan_edit", pro: free() } } } });
      await o.page.click('[data-act="move"]');
      await o.page.click(".days-grid [data-to]");
      await o.page.waitForTimeout(300);
      check("the server's refusal opens the card, with no error beside it", (await sheetText(o.page)).includes("Change your plan here")
        && await o.page.$eval("#toast", (t) => t.hidden));
      await o.end("session");
    }

    console.log("in the pilot: Coach");
    {
      const o = await open(browser, "#/coach", { pro: free({ left: 2 }) });
      check("the count shows from the first message", (await o.page.textContent("#chat-left")) === "2 free Coach messages left");
      check("and no card yet", !(await o.page.$(".pro-card")));
      await o.end("Coach, two left");
      const l = await open(browser, "#/coach", { pro: spent() });
      check("used up: the card is there on opening", (await l.page.textContent(".pro-card")).includes("You've used your 3 free Coach messages"));
      check("every earlier message still reads", (await l.page.$$(".msg")).length === TALK.length);
      check("Coach is first among what it opens, and it is counted once", (await l.page.textContent(".pro-benefits li")).startsWith("Coach chat") && l.viewed("coach") === 1);
      await l.end("Coach, used up");
    }

    console.log("You, subscribers and testers");
    {
      const o = await open(browser, "#/you", { pro: free({ source: "suunto", gates: ["coach"] }) });
      await o.page.click('[data-you="pro"]');
      const said = await o.page.$$eval(".sheet .pro-benefits li", (li) => li.map((x) => x.textContent));
      check("an account Pro only gives Coach is only told of Coach", said.length === 1 && said[0].startsWith("Coach"), JSON.stringify(said));
      check("counted from You", o.viewed("you") === 1);
      check("no preview controls", !(await o.page.$('[data-you^="preview-"]')));
      await o.end("You");
      const p = await open(browser, "#/you", { pro: paid({ plan: "yearly" }) });
      check("a yearly subscriber: their plan and Manage subscription", (await p.page.textContent(".pro-row")).includes("£49/year") && (await p.page.$("[data-pro-manage]")) !== null);
      await p.go("#/confidence?from=you");
      check("Goal confidence is whole", (await p.page.textContent("#screen")).includes("3:04") && !(await p.page.$(".pro-card")));
      await p.go("#/today");
      await p.page.click('[data-act="move"]');
      check("and Move moves", (await p.page.$(".days-grid")) !== null);
      await p.end("subscriber");
      const t = await open(browser, "#/you", { pro: free({ preview: "real", unsellable: "link", links: { monthly: null, yearly: null } }) });
      check("a tester has the switch", (await t.page.$$('[data-you^="preview-"]')).length === 4);
      await t.page.click('[data-you="pro"]');
      check("and is told why there's no checkout button", (await sheetText(t.page)).includes("DAASH_PRO_LINK_MONTHLY") && !(await t.page.$(".sheet [data-pro-plan]")));
      await closeSheet(t.page);
      await t.page.click('[data-you="preview-pro"]');
      await t.page.waitForTimeout(400);
      check("switching redraws You in that state", (await t.page.$(".pro-row")) !== null && (await t.page.getAttribute('[data-you="preview-pro"]', "aria-pressed")) === "true");
      await t.end("tester");
    }

    console.log("a computer");
    {
      const o = await open(browser, "#/today", { pro: free(), wide: true });
      const from = o.page.locator('.cal-chip[draggable="true"]').first();
      await from.dragTo(o.page.locator(".cal-day:not([data-past])").last());
      await o.page.waitForTimeout(200);
      check("dragging a session asks first and moves nothing", (await sheetText(o.page)).includes("Change your plan here") && !o.seen.posts.some((p) => p.endsWith("/move")));
      await o.end("computer");
    }

    if (SHOTS) {
      fs.mkdirSync(SHOTS, { recursive: true });
      for (const dark of [true, false]) {
        const shot = async (name, hash, options, before) => {
          const o = await open(browser, hash, { dark, ...options });
          if (before) { await before(o); await o.page.waitForTimeout(300); }
          await o.page.screenshot({ path: path.join(SHOTS, `${name}-${dark ? "dark" : "light"}.png`) });
          await o.page.context().close();
        };
        await shot("confidence-locked", "#/confidence?from=plan", { pro: free(), locked: LOCKED_NEW }, (o) => o.page.setViewportSize({ width: 390, height: 1240 }));
        await shot("plan-block-preview", "#/plan/block", { pro: free() });
        await shot("plan-edit-gate", "#/plan", { pro: free() }, async (o) => {
          const b = await o.page.locator(".plan-row[data-movable]").first().boundingBox();
          await o.page.mouse.move(b.x + 60, b.y + 20); await o.page.mouse.down(); await o.page.waitForTimeout(700); await o.page.mouse.up();
        });
        await shot("coach-limit", "#/coach", { pro: spent() });
        await shot("today-teaser", "#/today", { pro: free() }, (o) => o.page.evaluate(() => document.querySelector("#pro-teaser").scrollIntoView({ block: "center" })));
        await shot("you-row", "#/you", { pro: free() });
      }
    }
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
