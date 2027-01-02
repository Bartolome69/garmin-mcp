// Daash Pro in the web app: what Free and Pro each see on Coach, Goal confidence, You, Today and Progress, that changing
// the plan is free, the trial and its cards (Jan 2), and that someone the offer doesn't reach isn't shown any of it.
// The screens' answers are the one made-up runner's (tests/fixtures/one_runner_screens.json); the pro object is set per case.
// Run: node tests/app_pro_pilot_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SCREENS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "one_runner_screens.json"), "utf8")).steady;
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const DAY = "2027-01-02";
const LINK = "https://buy.stripe.com/test_monthly?client_reference_id=abc", YEARLY = "https://buy.stripe.com/test_yearly?client_reference_id=abc";
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + String(detail).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}

const free = (more = {}) => ({ status: "free", left: 2, free: 3, plan: null, state: null, until: null, links: { monthly: LINK, yearly: YEARLY }, portal: null,
  source: "official", gates: ["confidence", "coach"], teaser: true, ...more });
// The yearly link not set.
const monthly = (more = {}) => free({ links: { monthly: LINK, yearly: null }, ...more });
const REFUND = "If Daash stops working with your watch, email support@daash.run and we'll refund the unused part of your subscription.";
// The trial, as pro._trial_view says it.
const HAS = ["Goal confidence in full", "Coach, up to 30 messages a day"];
const CARDS = {
  started: { kind: "started", place: "above", title: "Your 14-day Pro trial has started", body: "Goal confidence in full and up to 30 Coach messages a day are open to you until 11 January. Nothing to pay, and it ends by itself.", has: HAS, used: null },
  ending: { kind: "ending", place: "below", title: "Your Pro trial ends in 2 days", body: "After that you're on Free, and nothing is charged.", has: [], used: "So far you've asked Coach 14 times and checked goal confidence 5 times." },
  ended: { kind: "ended", place: "below", title: "Your Pro trial has ended. Here's what you had", body: null, has: HAS, used: "You asked Coach 14 times and checked goal confidence 5 times." } };
const trial = (days, card = null, more = {}) => free({ status: "trial", state: "trial", left: null, until: "11 January", gates: [], teaser: false,
  trial: { days_left: days, chip: `Pro trial · ${days} day${days === 1 ? "" : "s"} left`, ends: "11 January", card: card && CARDS[card] }, ...more });
const over = (more = {}) => free({ teaser: false, trial: { days_left: 0, card: CARDS.ended }, ...more });
const spent = (more = {}) => free({ left: 0, ...more });
const paid = (more = {}) => free({ status: "pro", left: null, plan: "monthly", state: "active", until: "30 January", gates: [], teaser: false, portal: "https://billing.stripe.com/p/login/x", ...more });
// Today's messages, as the server counts them beside the pro object.
const dayOf = (p) => (!p ? null : p.status !== "free" ? { cap: 30, used: 6, left: 24, free: false } : { cap: 3, used: 3 - p.left, left: p.left, free: true });

const SUMMARY = { state: "ok", race: { name: "Riverside Marathon", date_said: "7 Mar", distance: "Marathon", target: "3:30" }, score: 74, score_said: "74",
  band: "building", band_said: "Building", headline: "Training is building towards your 3:30 goal for Riverside Marathon.",
  honest: "This is a readiness score from your recent training, not a chance of hitting the time.", estimate: { said: "3:04", range_said: "2:59–3:11" }, finish_only: false,
  pro_line: { title: "You're 13 min off 3:30.", line: "Pro shows how to close it." } };
const LOCKED = { ...SUMMARY, locked: true, factors: [], how: "How.", teaser: { gap_line: null, first: null, first_title: "What would help most",
  hook: "See what would make your next race faster.", locked: [{ key: "pace", title: "Race pace", hook: "What your recent runs say about your race pace." }] } };
// The rebuilt answer (it has a version) as the server locks it (pro.confidence_locked, checked in pro_pilot_test.py).
const NEW = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "confidence.json"), "utf8"))["marathon-330"];
const LOCKED_NEW = { ...Object.fromEntries(["state", "version", "race", "goal", "score", "score_said", "band", "band_said", "honest", "today", "units", "feel"].map((k) => [k, NEW[k]])),
  can_target: true, headline: `You're building toward your ${NEW.goal.said} goal for ${NEW.race.phrase}.`, locked: true,
  estimate: { said: NEW.estimate.said, range_said: NEW.estimate.range_said }, factors: [], how: NEW.how,
  teaser: { gap_line: "You're 13 min off 3:30.", first_title: "What would help most", first: { text: NEW.actions[0].text, why: NEW.actions[0].why }, hook: "2 more changes would help close your gap.",
    locked: [{ key: "actions", title: "What else would help", hook: "The other changes worth making, in order." }, { key: "pace", title: "Race pace", hook: "Your recent tempos are 9 s/km slower than goal pace, warm-ups included." },
      { key: "endurance", title: "Endurance", hook: "Your longest run in 4 weeks is 21 km. 3:30 runners typically peak at 26 to 30 km." }] } };
// With no goal time and nothing to close.
const LOCKED_BARE = { ...LOCKED_NEW, goal: {}, teaser: { ...LOCKED_NEW.teaser, gap_line: null, hook: "See what would make your next race faster.", locked: LOCKED_NEW.teaser.locked.slice(1) } };
const WAIT = "Your trend appears after 3 weeks of running.";
const TREND = { line: "Your estimate is 4 minutes quicker than 5 weeks ago.", weeks: [0, 1, 2, 3, 4, 5].map((i) => ({ seconds: 13400 - i * 50, low: 13100 - i * 50, high: 13700 - i * 50 })) };
const PROGRESS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "progress_answers.json"), "utf8"))["plan and history"];
const WHOLE = { ...SUMMARY, estimate: { said: "3:04", range_said: "2:59–3:11" }, garmin: null, factors: [{ title: "Race pace", tone: "warn", line: "Recent efforts convert to about 3:04." }],
  next_step: "Keep Sunday's long run.", how: "How.", set_target: null };
const TALK = [["user", "How did last week go?"], ["assistant", "You ran 52 km of the 54 planned, and Thursday's repeats were on target. A good week."],
  ["user", "Should I run tomorrow?"], ["assistant", "Yes. It's an easy 8 km, and your sleep and resting heart rate are both normal."],
  ["user", "What pace for the long run?"], ["assistant", "Keep Sunday between 5:10 and 5:35 /km. If it feels hard to talk, slow down."]]
  .map(([role, text], i) => ({ id: i + 1, role, text, status: "done", at: 1798450000 + i * 60 }));

async function open(browser, hash, { pro = null, dark = true, wide = false, server = {}, messages = TALK, locked = LOCKED, whole = WHOLE, allowance = dayOf(pro) } = {}) {
  const state = { pro, allowance };
  const seen = { posts: [], events: [], cards: [] };
  const ctx = await browser.newContext({ viewport: wide ? { width: 1280, height: 860 } : { width: 390, height: 844 }, serviceWorkers: "block",
    colorScheme: dark ? "dark" : "light", deviceScaleFactor: 2, hasTouch: !wide, timezoneId: "Europe/London", locale: "en-GB" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); localStorage.setItem("daash.pilot", "1"); });
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, contentType: "text/html", body: "" });
    const api = u.pathname.startsWith("/app/api/") ? u.pathname.slice("/app/api/".length) : null;
    if (state.refused && (api !== null || u.pathname === "/token")) return r.fulfill({ status: u.pathname === "/token" ? 400 : 401, json: { error: "invalid_grant" } });
    if (api === "event") { seen.events.push(JSON.parse(r.request().postData() || "{}")); return r.fulfill({ json: { ok: true } }); }
    const withPro = (d) => (state.pro ? { ...d, pro: state.pro } : d);
    // The strength log syncs by itself, on every screen (Dec 28).
    if (api === "strength/sync") return r.fulfill({ json: { owner: "me", rev: 0, more: false, workouts: [], deleted: [], refused: [] } });
    if (api === "progress") return r.fulfill({ json: PROGRESS });
    if (api === "confidence/target") return r.fulfill({ json: withPro(locked) });
    if (api !== null && r.request().method() === "POST") {
      seen.posts.push(api);
      if (api === "pro/trial") seen.cards.push(Object.values(JSON.parse(r.request().postData())).join(" "));
      if (api === "pro/preview") { const to = JSON.parse(r.request().postData()).state; state.pro = { ...(to === "trial_start" ? trial(14, "started") : to === "trial_ended" ? over() : paid()), preview: to }; state.allowance = dayOf(state.pro); return r.fulfill({ json: { pro: state.pro } }); }
      if (server[api]) return r.fulfill(server[api]);
      return r.fulfill({ json: { ok: true, message: "Done." } });
    }
    if (api === "features") return r.fulfill({ json: { chat: true, coach_enabled: true, coach: { text: "How is training going?" } } });
    if (api === "today" || api === "plan" || api === "you") return r.fulfill({ json: withPro(SCREENS[api]) });
    if (api === `session/${DAY}`) return r.fulfill({ json: SCREENS.session });
    if (api === "chat") return r.fulfill({ json: withPro({ messages, starters: [], ...(state.allowance ? { allowance: state.allowance } : {}) }) });
    if (api === "confidence") {
      if (u.searchParams.get("summary")) return r.fulfill({ json: SUMMARY });
      return r.fulfill({ json: withPro(state.pro && (state.pro.gates || []).includes("confidence") ? locked : whole) });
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

// Is the trial's card above today's session?
const above = (page) => page.evaluate(() => { const c = document.getElementById("pro-trial"), s = document.querySelector('#screen a[href*="session/"], #screen [data-act]'); return Boolean(c.compareDocumentPosition(s) & 4); });

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("where the offer doesn't reach");
    {
      const o = await open(browser, "#/today");
      check("Today has no teaser, score or lock", !(await o.page.$("#pro-teaser, .conf-teaser")));
      await o.go("#/confidence?from=plan");
      check("Goal confidence is whole", (await o.page.textContent("#screen")).includes("Next step") && !(await o.page.$(".pro-card")));
      await o.go("#/you");
      check("You has no Membership", !(await o.page.$("#membership")));
      await o.go("#/coach");
      check("Coach has no count and no badge", await o.page.$eval("#chat-left", (e) => e.hidden) && !(await o.page.$(".pro-badge")));
      check("no Pro event is sent", !o.seen.events.some((e) => e.name.startsWith("pro_")));
      await o.end("outside");
    }

    {
      const o = await open(browser, "#/coach", { allowance: { cap: 3, used: 3, left: 0, free: true, resets: "at midnight UK time" } });
      const card = await o.page.textContent(".pro-card");
      check("none left and the offer couldn't be read: when they are back, and no broken card", card.includes("You've used today's 3 free Coach messages. They reset at midnight UK time.")
        && !(await o.page.$("[data-pro-plan]")) && o.viewed("coach") === 0, card);
      await o.end("Coach, no offer read");
    }

    console.log("Free: Today and the card");
    {
      const o = await open(browser, "#/today", { pro: free() });
      const teaser = await o.page.textContent("#pro-teaser");
      check("the teaser is about their own goal, and isn't a price", teaser.includes("You're 13 min off 3:30.") && teaser.includes("Pro shows how to close it.") && !/£|undefined/.test(teaser), teaser);
      const tops = await o.page.evaluate(() => ['#screen [aria-label="Next session"]', ".conf-teaser", "#pro-teaser", ".coach-card"].map((s) => document.querySelector(s)?.getBoundingClientRect().top));
      check("and sits right under the score", tops.every((y, i) => y !== undefined && (!i || y > tops[i - 1])), tops);
      check("the score is on Today", (await o.page.textContent(".conf-teaser")).includes("74 of 100"));
      await o.page.click('[data-teaser="open"]');
      const said = await sheetText(o.page);
      check("the card: what Pro adds, what stays free, the terms", said.includes("Coach, up to 30 messages a day") && said.includes("Goal confidence in full: why, and what to change")
        && said.includes("Daash in ChatGPT and Claude stays free") && said.includes("Cancel any time. Renews yearly.") && said.includes(REFUND), said);
      check("and never sells changing the plan", !/changing|your plan/i.test(said), said);
      const button = () => o.page.$eval(".sheet [data-pro-plan]", (x) => [x.dataset.proPlan, x.getAttribute("href"), x.textContent.trim()].join(" | "));
      check("annual is picked, 2 months free", (await o.page.$eval(".sheet .pro-tile input:checked", (i) => i.value)) === "yearly" && said.includes("2 months free")
        && (await button()) === `yearly | ${YEARLY} | Get Daash Pro · £49 a year`, await button());
      await o.page.click('.sheet .pro-tile:has-text("Monthly")');
      check("picking monthly changes the price and the link", (await button()) === `monthly | ${LINK} | Get Daash Pro · £4.99 a month`
        && (await sheetText(o.page)).includes("Cancel any time. Renews monthly."), await button());
      await o.page.keyboard.press("ArrowLeft");
      check("and the arrow keys pick too", (await button()).startsWith("yearly"));
      await o.page.click('.sheet .pro-tile:has-text("Monthly")');
      check("counted as opened from Today", o.viewed("today") === 1);
      await o.page.evaluate(() => document.querySelector(".sheet [data-pro-plan]").addEventListener("click", (e) => e.preventDefault()));
      await o.page.click(".sheet [data-pro-plan]");
      await o.page.waitForTimeout(100);
      check("the checkout tap says the plan picked and where", o.seen.events.some((e) => e.name === "paywall_cta_clicked" && e.properties.plan === "monthly" && e.properties.feature === "today"));
      await closeSheet(o.page);
      await o.page.click('[data-act="move"]');
      check("Move opens the days", (await o.page.$(".days-grid")) !== null);
      await o.page.click("#sheet-cancel");
      await o.page.click('[data-teaser="close"]');
      await o.page.waitForTimeout(150);
      check("closing the teaser hides it and tells the server", !(await o.page.$("#pro-teaser")) && o.seen.posts.includes("pro/teaser"));
      await o.end("Today");
    }

    console.log("Free: changing the plan is free");
    {
      const o = await open(browser, "#/plan", { pro: free() });
      const text = await o.page.textContent("#screen");
      check("the week says to hold a row, and nothing of Pro", text.includes("Hold a") && !text.includes("Daash Pro"));
      await o.go("#/plan/block");
      check("the block isn't read-only", !(await o.page.textContent("#screen")).includes("read-only"));
      await o.go("#/build?replace=1&from=coach");
      check("Change this plan opens the builder", o.page.url().includes("#/build") && !(await o.page.$(".pro-card")));
      await o.end("Plan");
      const w = await open(browser, "#/today", { pro: free(), wide: true });
      await w.page.locator('.cal-chip[draggable="true"]').first().dragTo(w.page.locator(".cal-day:not([data-past])").last());
      await w.page.waitForTimeout(200);
      check("dragging a session on a computer moves it", w.seen.posts.some((p) => p.endsWith("/move")) && !(await w.page.$(".pro-card")), JSON.stringify(w.seen.posts));
      await w.end("computer");
    }

    console.log("Free: Goal confidence");
    for (const [which, locked] of [["the old answer", LOCKED], ["the rebuilt one", LOCKED_NEW], ["no goal", LOCKED_BARE]]) {
      const o = await open(browser, "#/confidence?from=progress", { pro: free(), locked });
      const text = await o.page.textContent("#screen");
      check(`${which}: the score and the finish time show`, text.includes(locked.score_said) && text.includes(locked.estimate.said) && text.includes(locked.headline) && !text.includes("undefined"), text);
      check(`${which}: what Pro adds is named and not shown`, text.includes(locked.teaser.hook) && locked.teaser.locked.every((x) => text.includes(x.title) && text.includes(x.hook))
        && !(await o.page.$("#conf-change, .conf-trend, .conf-actions, .skeleton")) && !text.includes("Next step"));
      check(`${which}: each locked row has the gold lock and the badge`, (await o.page.$$(".conf-locked li .pro-lock")).length === locked.teaser.locked.length
        && (await o.page.$$(".conf-locked li .pro-badge")).length === locked.teaser.locked.length);
      if (locked === LOCKED_NEW) check("the gap and the first thing that would help are given whole", text.includes("You're 13 min off 3:30.") && text.includes(NEW.actions[0].text) && text.includes(NEW.actions[0].why), text);
      if (locked === LOCKED_BARE) check("no goal: the first thing that would help, and no gap", !(await o.page.$("#conf-gap")) && (await o.page.$("#conf-first")) !== null);
      const lockSeen = () => o.seen.events.filter((e) => e.name === "goal_confidence_locked_viewed").length;
      const scrollTo = async (sel) => { await o.page.evaluate((q) => (q ? document.querySelector(q).scrollIntoView({ block: "center" }) : scrollTo(0, 0)), sel); await o.page.waitForTimeout(200); };
      check(`${which}: the card is under it, and not counted before it is on the screen`, (await o.page.$(".pro-card [data-pro-plan]")) !== null && o.viewed("confidence") === 0, o.viewed("confidence"));
      const order = await o.page.evaluate(() => [".conf-locked", ".pro-buy", "#conf-feel"].map((q) => { const e = document.querySelector("#screen " + q); return e ? Math.round(e.getBoundingClientRect().top) : null; }));
      check(`${which}: the lock comes first, then the price, then the question about the estimate`, order[0] < order[1] && (order[2] === null || order[1] < order[2]), order);
      await scrollTo(".conf-locked");
      check(`${which}: the locked part is counted when it is`, lockSeen() === 1, lockSeen());
      await scrollTo("#screen .pro-card"); await scrollTo(null); await scrollTo("#screen .pro-card");
      check(`${which}: and the card, each once`, o.viewed("confidence") === 1 && lockSeen() === 1, `${o.viewed("confidence")} ${lockSeen()}`);
      check("back goes to Progress", (await o.page.getAttribute("a.back", "href")) === "#/progress");
      if (locked === LOCKED_NEW) {
        await o.page.click("#conf-target");
        await o.page.fill("#conf-time", "3:25");
        await o.page.click("#conf-form button[type=submit]");
        await o.page.waitForSelector("#conf-form", { state: "detached" });
        check("a new goal keeps the split", (await o.page.$(".conf-locked")) !== null && o.viewed("confidence") === 1);
      }
      await o.go("#/progress");
      await o.page.waitForSelector("#pg-goal");
      const said = await o.page.textContent("#pg-goal");
      check(`${which}: Progress has both too, and says where the rest is`, said.includes(locked.estimate.said) && said.includes(locked.teaser.hook) && !said.includes("undefined"), said);
      await o.end(`Goal confidence, ${which}`);
    }

    console.log("Coach");
    {
      const o = await open(browser, "#/coach", { pro: free() });
      check("Free: the count and See Pro", (await o.page.textContent("#chat-left")) === "2 of 3 free Coach messages left todaySee Pro");
      check("and no card yet", !(await o.page.$(".pro-card")));
      await o.page.click("#chat-left a");
      await o.page.waitForSelector("#membership");
      check("See Pro goes to Membership on You", o.page.url().endsWith("#/you"));
      await o.end("Coach, two left");
      const l = await open(browser, "#/coach", { pro: spent() });
      const card = await l.page.textContent(".pro-card");
      check("none left: the card is there on opening", card.includes("Keep the conversation going") && card.includes("You've used today's 3 free Coach messages. They reset tomorrow.")
        && card.includes("Your chat stays here, and Daash in ChatGPT and Claude stays free."), card);
      check("every earlier message still reads, and it is counted once", (await l.page.$$(".msg")).length === TALK.length && l.viewed("coach") === 1);
      await l.end("Coach, none left");
      const p = await open(browser, "#/coach", { pro: paid() });
      check("Pro: the badge, no count and no thank-you", (await p.page.textContent(".pro-badge")) === "PRO" && await p.page.$eval("#chat-left", (e) => e.hidden) && !(await p.page.$(".pro-thanks")));
      await p.end("Coach, Pro");
      for (const [used, line] of [[24, ""], [25, "25 of 30 messages used today"], [28, "28 of 30 messages used today"]]) {
        const n = await open(browser, "#/coach", { pro: paid(), allowance: { cap: 30, used, left: 30 - used, free: false } });
        check(`Pro, ${used} used: ${line || "nothing said"}`, (await n.page.$eval("#chat-left", (e) => (e.hidden ? "" : e.textContent))) === line);
        await n.page.context().close();
      }
      const t = await open(browser, "?pro=success#/coach", { pro: paid() });
      const thanks = await t.page.textContent(".pro-thanks");
      check("just paid: what is now open, and where to cancel", thanks.includes("You're on Daash Pro") && thanks.includes("Goal confidence now shows why, and what to change, and Coach answers up to 30 messages a day.") && thanks.includes("Manage or cancel any time on You."), thanks);
      await t.page.click(".pro-thanks a");
      await t.page.waitForTimeout(400);
      check("its way to Goal confidence opens it whole, and Back is to Coach", (await t.page.getAttribute("a.back", "href")) === "#/coach" && !(await t.page.$(".conf-locked")));
      await t.go("#/coach");
      check("and the thank-you is shown once", !(await t.page.$(".pro-thanks")) && (await t.page.$(".pro-badge")) !== null);
      await t.end("Coach, just paid");
    }

    console.log("You: Membership");
    {
      const text = (page) => page.evaluate(() => document.getElementById("membership").innerText);
      const o = await open(browser, "#/you", { pro: free() });
      const rows = await o.page.$$eval(".pro-table tbody tr", (t) => t.map((x) => [...x.children].map((c) => c.textContent).join(" | ")));
      check("Free: the table", JSON.stringify(rows) === JSON.stringify(["Coach messages | 3 a day | 30 a day",
        "Goal confidence | Score and finish time | In full: why, and what to change", "Progress | Your last 8 weeks | Long-range trends, fitness, records, recaps and balance"]), JSON.stringify(rows));
      const mine = await text(o.page);
      check("what stays free, how it renews and the refund, under it", mine.includes("Sending workouts and changing your plan stay free.") && mine.includes("Cancel any time. Renews yearly.") && mine.includes(REFUND), mine);
      await o.page.click('#membership .pro-tile:has-text("Monthly")');
      check("the line goes with the plan picked", (await text(o.page)).includes("Cancel any time. Renews monthly."));
      await o.page.click('#membership .pro-tile:has-text("Annual")');
      check("where they are today, and annual picked", (await text(o.page)).includes("2 of 3 free Coach messages left today") && (await o.page.$eval("#membership .pro-tile input:checked", (i) => i.value)) === "yearly");
      const down = async () => { await o.page.evaluate(() => document.getElementById("membership").scrollIntoView({ block: "center" })); await o.page.waitForTimeout(200); };
      await down();
      await o.go("#/today");
      await o.go("#/you");
      await down();
      check("counted once from You, however often it's opened", o.viewed("you") === 1, o.viewed("you"));
      check("no preview controls", !(await o.page.$('[data-you^="preview-"]')));
      await o.end("You, Free");
      const s = await open(browser, "#/you", { pro: free({ source: "suunto", gates: ["coach"] }) });
      check("an account without goal confidence in full isn't told of it", (await s.page.$$eval(".pro-table tbody th", (t) => t.map((x) => x.textContent))).join() === "Coach messages,Progress");
      await s.end("You, Coach only");
      const p = await open(browser, "#/you", { pro: paid({ plan: "yearly", until: "30 December 2027" }) });
      const said = await text(p.page);
      check("Pro: the price, when it renews, and Manage subscription", said.includes("£49 a year · renews 30 December 2027") && said.includes("Change your card or cancel.")
        && (await p.page.getAttribute("[data-pro-manage]", "href")) === "https://billing.stripe.com/p/login/x" && !(await p.page.$("#membership [data-pro-plan]")), said);
      await p.go("#/confidence?from=you");
      check("Goal confidence is whole", (await p.page.textContent("#screen")).includes("Next step") && !(await p.page.$(".pro-card")));
      await p.end("You, Pro");
      const u = await open(browser, "#/you", { pro: paid({ until: null }) });
      check("no date known: the price alone", (await text(u.page)).includes("£4.99 a month\n") && !(await text(u.page)).includes("renews"), await text(u.page));
      await u.end("You, no date");
      const c = await open(browser, "#/you", { pro: paid({ state: "cancelled" }) });
      const gone = await text(c.page);
      check("cancelled: until when, and Resubscribe on Stripe's page, where it is only turned back on", gone.includes("Daash Pro until 30 January") && gone.includes("You won't be charged again.")
        && (await c.page.textContent("[data-pro-manage]")) === "Resubscribe" && gone.includes("£4.99 a month or £49 a year."), gone);
      await c.end("You, cancelled");
      const e = await open(browser, "#/you", { pro: paid({ state: "ended" }) });
      await e.page.click('#membership [data-you="pro"]');
      check("already stopped at Stripe: Resubscribe opens the two ways to pay", (await e.page.$(".sheet [data-pro-plan]")) !== null);
      await closeSheet(e.page);
      await e.end("You, ended");
      const f = await open(browser, "#/you", { pro: paid({ state: "past_due" }) });
      const failedPay = await text(f.page);
      check("payment failed: still active, with the one thing to do", failedPay.includes("still active while we try again") && failedPay.includes("We couldn't take your payment. Update your card to keep Pro.")
        && (await f.page.textContent("[data-pro-manage]")) === "Update card", failedPay);
      await f.end("You, payment failed");
      const t = await open(browser, "#/you", { pro: free({ preview: "real", unsellable: "link", links: { monthly: null, yearly: null } }) });
      check("a tester has the switch, and is told why there's no checkout button", (await t.page.$$('[data-you^="preview-"]')).length === 12
        && (await text(t.page)).includes("DAASH_PRO_LINK_MONTHLY") && !(await t.page.$("[data-pro-plan]")));
      await t.page.click('[data-you="preview-pro"]');
      await t.page.waitForTimeout(400);
      check("switching redraws You in that state", (await text(t.page)).includes("You're on Daash Pro") && (await t.page.getAttribute('[data-you="preview-pro"]', "aria-pressed")) === "true");
      await t.page.click('[data-you="preview-thanks"]');
      await t.page.waitForTimeout(500);
      check("Just paid goes to Coach's thank-you", (await t.page.$(".pro-thanks")) !== null);
      await t.end("tester");
    }

    {
      const text = (page) => page.textContent("#screen");
      const n = await open(browser, "#/you", { pro: monthly() });
      const card = await text(n.page);
      check("no yearly link set: one price, and no tiles", !(await n.page.$(".pro-tiles")) && !card.includes("£49") && card.includes("Renews monthly.")
        && (await n.page.$eval("[data-pro-plan]", (a) => `${a.dataset.proPlan} | ${a.getAttribute("href")} | ${a.textContent}`)) === `monthly | ${LINK} | Get Daash Pro · £4.99 a month`, card);
      await n.end("You, monthly alone");
      const o = await open(browser, "#/today", { pro: monthly() });
      const small = await o.page.textContent("#pro-teaser");
      check("Today's teaser names no price", !small.includes("£"), small);
      await o.end("Today, monthly alone");
      const c = await open(browser, "#/you", { pro: paid({ ...monthly(), status: "pro", state: "cancelled", left: null }) });
      check("cancelled: the price to come back at is the monthly one", (await text(c.page)).includes("£4.99 a month.") && !(await text(c.page)).includes("£49"));
      await c.end("You, cancelled, monthly alone");
    }

    console.log("the trial");
    {
      const o = await open(browser, "#/today", { pro: trial(14, "started") });
      const card = await o.page.textContent("#pro-trial");
      check("its first day: a card that says what is open and until when, with the badge", card.includes("Your 14-day Pro trial has started") && card.includes("until 11 January") && (await o.page.$("#pro-trial .pro-badge")) !== null
        && !(await o.page.$("#pro-trial [data-pro-plan]")), card);
      check("the server is told it was seen", o.seen.cards.join() === "started seen", o.seen.cards);
      check("it is above today's session", await above(o.page), "below");
      // The server has put it away, and its answer is still on the way: the kept copy of Today doesn't bring it back.
      const put = o.state.pro;
      o.state.pro = trial(14);
      await o.page.addInitScript(() => { new MutationObserver(() => { if (document.getElementById("pro-trial")) window.flashed = true; }).observe(document, { childList: true, subtree: true }); });
      await o.page.reload(); await o.page.waitForSelector("#screen h1"); await o.page.waitForTimeout(400);
      check("a card put away elsewhere isn't flashed from the kept copy of Today", !(await o.page.evaluate(() => window.flashed)) && !(await o.page.$("#pro-trial")));
      o.state.pro = put;
      await o.page.reload(); await o.page.waitForSelector("#pro-trial");
      await o.page.click("[data-pro-card-close]");
      await o.page.waitForTimeout(150);
      check("closing it is kept", !(await o.page.$("#pro-trial")) && o.seen.cards.includes("started closed"));
      await o.go("#/confidence?from=today");
      check("Goal confidence is whole, with the badge", !(await o.page.$(".conf-locked")) && (await o.page.textContent("#screen")).includes("Next step"));
      await o.end("trial, first day");
      const y = await open(browser, "#/you", { pro: trial(9) });
      const mine = await y.page.evaluate(() => document.getElementById("membership").innerText);
      check("You: the chip, when it ends, the table and both prices", mine.includes("Pro trial · 9 days left") && mine.includes("until 11 January") && (await y.page.$$(".pro-table tbody tr")).length === 3
        && mine.includes("Your plan starts the day you pay.") && (await y.page.$$("#membership .pro-tile")).length === 2, mine);
      await y.go("#/coach");
      check("Coach: the chip, and no count of free messages", (await y.page.textContent("header .pro-chip")) === "Pro trial · 9 days left" && await y.page.$eval("#chat-left", (e) => e.hidden) && !(await y.page.$(".pro-card")));
      await y.go("#/you/settings");
      await y.page.click('[data-you="delete"]'); await y.page.waitForSelector("#delete-word");
      check("deleting the account: nothing to cancel", !(await y.page.$("#delete-pro")));
      await y.end("trial, 9 days left");
      const e = await open(browser, "#/today", { pro: trial(2, "ending") });
      const ending = await e.page.textContent("#pro-trial");
      check("two days left: what they've used", ending.includes("Your Pro trial ends in 2 days") && ending.includes("asked Coach 14 times and checked goal confidence 5 times"), ending);
      check("it is under today's session", !(await above(e.page)));
      await e.page.click("[data-pro-card-go]"); await e.page.waitForSelector("#membership");
      check("and the way to the prices, which puts it away", e.page.url().endsWith("#/you") && e.seen.cards.join() === "ending seen,ending closed", e.seen.cards);
      await e.end("trial, 2 days left");
      const d = await open(browser, "#/today", { pro: over() });
      const ended = await d.page.textContent("#pro-trial");
      check("ended: what they had, and both prices", ended.includes("Your Pro trial has ended. Here's what you had") && ended.includes("Goal confidence in full") && ended.includes("You asked Coach 14 times")
        && (await d.page.$$("#pro-trial .pro-tile")).length === 2 && ended.includes(REFUND), ended);
      check("under today's session too", !(await above(d.page)));
      check("no second offer on the screen, and the paywall is counted once", !(await d.page.$("#pro-teaser")) && d.viewed("today") === 1);
      await d.page.click("[data-pro-card-close]"); await d.page.waitForTimeout(150);
      await d.go("#/you"); await d.go("#/today");
      check("Stay on Free puts it away", d.seen.cards.includes("ended closed"));
      await d.end("trial ended");
    }

    console.log("Pro: the estimate over time");
    {
      const full = { ...NEW, trend: TREND, trend_wait: null }, short = { ...NEW, trend: null, trend_wait: WAIT };
      const o = await open(browser, "#/confidence?from=you", { pro: paid(), whole: full });
      const at = await o.page.evaluate(() => [".conf-trend", "#conf-feel"].map((q) => document.querySelector(q).getBoundingClientRect().top));
      check("the chart is drawn, above the question, and the title has the badge", at[0] < at[1] && (await o.page.$("header .pro-badge")) !== null, at);
      await o.end("Pro, trend");
      const w = await open(browser, "#/confidence?from=you", { pro: paid(), whole: short });
      check("before three weeks: when it comes", (await w.page.textContent("#conf-trend-wait")) === WAIT);
      check("what Pro added says so, in small gold letters", (await w.page.$$eval(".pro-word", (x) => x.map((e) => e.parentElement.textContent.replace(/\s+/g, " ").trim()))).length >= 3);
      await w.end("Pro, no trend yet");
      const i = await open(browser, "#/confidence?from=you", { pro: paid(), whole: { ...short, import_history: true } });
      check("with too little history: the way to add past runs, once", (await i.page.textContent("#conf-trend-wait")).includes("Add past runs") && (await i.page.$$('#screen a:has-text("Add past runs"), #screen button:has-text("Add past runs")')).length === 1);
      await i.end("Pro, short history");
      const n = await open(browser, "#/confidence?from=you", { whole: short });
      check("someone Pro doesn't reach isn't told of it", !(await n.page.$("#conf-trend-wait, .pro-badge, .pro-word")));
      await n.end("no Pro, no trend yet");
    }

    for (const [name, pro, gold] of [["Free", free(), false], ["trial", trial(9), true], ["Pro", paid(), true], ["before Pro", null, false]]) {
      const o = await open(browser, "#/you", { pro });
      const edge = async () => o.page.evaluate(() => { const c = document.querySelector(".conf-teaser"); return c && [c.classList.contains("pro-edge"), Boolean(c.querySelector(".pro-badge")), parseFloat(getComputedStyle(c).borderTopWidth)]; });
      const you = await edge();
      await o.go("#/plan");
      const plan = await edge();
      check(`${name}: the score card on You and Plan ${gold ? "has the gold top and the badge" : "has neither"}`, [you, plan].every((e) => gold ? e && e[0] && e[1] && e[2] === 2 : !e || (!e[0] && !e[1])), JSON.stringify([you, plan]));
      await o.end(`score card, ${name}`);
    }

    console.log("a subscriber whose watch has stopped connecting");
    {
      for (const at of ["#/today", "#/you"]) {
        const o = await open(browser, at, { pro: paid({ broken: true }) });
        const said = await o.page.textContent("#pro-broken");
        check(`${at}: what happened, the way back and the refund line, not how they signed in`, said.includes("Your watch has stopped connecting") && said.includes(REFUND) && (await o.page.$("[data-pro-reconnect]")) !== null && !/password/i.test(said), said);
        await o.end(`broken, ${at}`);
      }
      const o = await open(browser, "#/today", { pro: paid() });
      o.state.refused = true;
      await o.page.reload(); await o.page.waitForSelector(".signin");
      const said = await o.page.textContent("#screen");
      check("signed out without asking: their Pro is still active, and how to reconnect", said.includes("your Daash Pro is still active") && said.includes(REFUND), said);
      await o.page.context().close();
      const f = await open(browser, "#/today", { pro: free() });
      f.state.refused = true;
      await f.page.reload(); await f.page.waitForSelector(".signin");
      check("anyone else signs in as before", !(await f.page.$("#pro-signed-out")));
      await f.page.context().close();
    }

    // Stripe takes the payments, so deleting the account doesn't end a subscription: the sheet says so while one is running.
    for (const [name, pro, warned] of [["paying", paid(), true], ["payment failed", paid({ state: "past_due" }), true],
      ["cancelled", paid({ state: "cancelled" }), false], ["free", free(), false]]) {
      const o = await open(browser, "#/you/settings", { pro });
      await o.page.click('[data-you="delete"]'); await o.page.waitForSelector("#delete-word");
      const note = await o.page.$("#delete-pro");
      check(`Delete account, ${name}: ${warned ? "says to cancel Pro first, with the way to" : "nothing about Pro"}`, warned
        ? note && (await note.textContent()).includes("Cancel Daash Pro first.") && (await note.$("[data-pro-manage]")) !== null : !note);
      await o.end(`Delete account, ${name}`);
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
        const pulled = (sel) => (o) => o.page.evaluate((q) => document.querySelector(q).scrollIntoView({ block: "center" }), sel);
        const tall = (h, sel) => async (o) => { await o.page.setViewportSize({ width: 390, height: h }); if (sel) await pulled(sel)(o); };
        const full = { ...NEW, trend: TREND, trend_wait: null };
        await shot("confidence-free", "#/confidence?from=plan", { pro: free(), locked: LOCKED_NEW }, tall(1560));
        await shot("confidence-free-no-goal", "#/confidence?from=plan", { pro: free(), locked: LOCKED_BARE }, tall(1460));
        await shot("confidence-trial", "#/confidence?from=plan", { pro: trial(9), whole: { ...NEW, trend: null, trend_wait: WAIT } }, tall(1100));
        await shot("confidence-pro", "#/confidence?from=plan", { pro: paid(), whole: full }, tall(1100));
        await shot("you-free", "#/you", { pro: free() }, tall(1000, "#membership"));
        await shot("you-trial", "#/you", { pro: trial(9) }, tall(1000, "#membership"));
        await shot("you-pro", "#/you", { pro: paid() }, tall(1000, "#membership"));
        await shot("trial-start", "#/today", { pro: trial(14, "started") });
        await shot("trial-ending", "#/today", { pro: trial(2, "ending") });
        await shot("trial-ended", "#/today", { pro: over() });
        await shot("coach-trial", "#/coach", { pro: trial(9) });
        await shot("coach-pro", "#/coach", { pro: paid() });
        await shot("coach-limit", "#/coach", { pro: spent() });
        await shot("coach-just-paid", "?pro=success#/coach", { pro: paid() });
        await shot("broken", "#/today", { pro: paid({ broken: true }) });
        await shot("you-cancelled", "#/you", { pro: paid({ state: "cancelled" }) }, pulled("#membership"));
        await shot("today-teaser", "#/today", { pro: free() }, pulled("#pro-teaser"));
      }
    }
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
