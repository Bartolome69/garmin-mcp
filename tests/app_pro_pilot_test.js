// Daash Pro in the web app: what Free and Pro each see on Coach, Goal confidence, You, Today and Progress, that changing
// the plan is free, and that someone the offer doesn't reach, or can't be sold to, isn't shown any of it.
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
const LINK = "https://buy.stripe.com/test_monthly?client_reference_id=abc", YEARLY = "https://buy.stripe.com/test_yearly?client_reference_id=abc";
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + String(detail).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}

const free = (more = {}) => ({ status: "free", left: 2, free: 3, plan: null, state: null, until: null, links: { monthly: LINK, yearly: YEARLY }, portal: null,
  source: "official", gates: ["confidence", "coach"], teaser: true, ...more });
// An account that can only pay by the month, with a line above the button.
const NOTE = "A line <b>of text</b> above the button, long enough to wrap on a phone screen.";
const noted = (more = {}) => free({ links: { monthly: LINK, yearly: null }, note: NOTE, ...more });
const spent = (more = {}) => free({ left: 0, ...more });
const paid = (more = {}) => free({ status: "pro", left: null, plan: "monthly", state: "active", until: "30 January", gates: [], teaser: false, portal: "https://billing.stripe.com/p/login/x", ...more });
// Today's messages, as the server counts them beside the pro object.
const dayOf = (p) => (!p ? null : p.status === "pro" ? { cap: 30, used: 6, left: 24, free: false } : p.status === "free" ? { cap: 3, used: 3 - p.left, left: p.left, free: true } : null);

const SUMMARY = { state: "ok", race: { name: "London Marathon", date_said: "20 Jun", distance: "Marathon", target: "3:00" }, score: 74, score_said: "74",
  band: "building", band_said: "Building", headline: "Training is building towards your 3:00 goal for London Marathon.",
  honest: "This is a readiness score from your recent training, not a chance of hitting the time.", estimate: { said: "3:04", range_said: "2:59–3:11" }, finish_only: false };
const LOCKED = { ...SUMMARY, locked: true, behind: ["Your gap to your goal", "What would help most", "Race pace", "Endurance", "Volume", "Consistency"] };
// The rebuilt answer (it has a version) as the server locks it (pro.confidence_locked, checked in pro_pilot_test.py).
const NEW = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "confidence.json"), "utf8"))["marathon-330"];
const LOCKED_NEW = { ...Object.fromEntries(["state", "version", "race", "goal", "score", "score_said", "band", "band_said", "honest", "today", "units", "feel"].map((k) => [k, NEW[k]])),
  can_target: true, headline: `You're building toward your ${NEW.goal.said} goal for ${NEW.race.phrase}.`, locked: true,
  estimate: { said: NEW.estimate.said, range_said: NEW.estimate.range_said }, behind: ["Your gap to your goal", "What would help most", ...NEW.factors.map((f) => f.title)] };
// The same for an account nothing can be sold to: no lock, and no names of what is behind one.
const BARE = (({ locked, behind, ...rest }) => ({ ...rest, factors: [], how: NEW.how }))(LOCKED_NEW);
const PROGRESS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "progress_answers.json"), "utf8"))["plan and history"];
const WHOLE = { ...SUMMARY, estimate: { said: "3:04", range_said: "2:59–3:11" }, garmin: null, factors: [{ title: "Race pace", tone: "warn", line: "Recent efforts convert to about 3:04." }],
  next_step: "Keep Sunday's long run.", how: "How.", set_target: null };
const TALK = [["user", "How did last week go?"], ["assistant", "You ran 52 km of the 54 planned, and Thursday's repeats were on target. A good week."],
  ["user", "Should I run tomorrow?"], ["assistant", "Yes. It's an easy 8 km, and your sleep and resting heart rate are both normal."],
  ["user", "What pace for the long run?"], ["assistant", "Keep Sunday between 5:10 and 5:35 /km. If it feels hard to talk, slow down."]]
  .map(([role, text], i) => ({ id: i + 1, role, text, status: "done", at: 1798450000 + i * 60 }));

async function open(browser, hash, { pro = null, dark = true, wide = false, server = {}, messages = TALK, locked = LOCKED, allowance = dayOf(pro) } = {}) {
  const state = { pro, allowance };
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
      if (api === "pro/preview") { state.pro = { ...paid(), preview: JSON.parse(r.request().postData()).state }; state.allowance = dayOf(state.pro); return r.fulfill({ json: { pro: state.pro } }); }
      if (server[api]) return r.fulfill(server[api]);
      return r.fulfill({ json: { ok: true, message: "Done." } });
    }
    if (api === "features") return r.fulfill({ json: { chat: true, coach_enabled: true, coach: { text: "How is training going?" } } });
    if (api === "today" || api === "plan" || api === "you") return r.fulfill({ json: withPro(SCREENS[api]) });
    if (api === `session/${DAY}`) return r.fulfill({ json: SCREENS.session });
    if (api === "chat") return r.fulfill({ json: withPro({ messages, starters: [], ...(state.allowance ? { allowance: state.allowance } : {}) }) });
    if (api === "confidence") {
      if (u.searchParams.get("summary")) return r.fulfill({ json: SUMMARY });
      return r.fulfill({ json: withPro(locked === BARE || (state.pro && (state.pro.gates || []).includes("confidence")) ? locked : WHOLE) });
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

    console.log("an account that can't be sold to");
    {
      const o = await open(browser, "#/coach", { allowance: { cap: 3, used: 1, left: 2, free: true }, locked: BARE });
      check("Coach says what it has, with no way to Pro", (await o.page.textContent("#chat-left")).trim() === "3 free messages a day" && !(await o.page.$("#chat-left a")));
      await o.go("#/confidence?from=you");
      const text = await o.page.textContent("#screen");
      check("Goal confidence is the score and the finish time, with nothing said to be missing", text.includes(NEW.estimate.said) && !text.includes("Pro") && !text.includes("undefined")
        && !(await o.page.$(".conf-locked, .pro-card")), text);
      await o.go("#/you");
      check("and no Membership on You", !(await o.page.$("#membership")));
      await o.end("no offer");
      const l = await open(browser, "#/coach", { allowance: { cap: 3, used: 3, left: 0, free: true } });
      const card = await l.page.textContent("#coach-out");
      check("none left: when they are back, and nothing for sale", card.includes("You've used today's 3 free Coach messages. They reset tomorrow.") && !card.includes("Pro") && !(await l.page.$("[data-pro-plan]")), card);
      check("and no paywall is counted", l.viewed("coach") === 0);
      const far = await open(browser, "#/coach", { allowance: { cap: 3, used: 3, left: 0, free: true, resets: "at midnight UK time" } });
      check("where the runner's day isn't London's, it says when", (await far.page.textContent("#coach-out")).includes("They reset at midnight UK time."));
      await far.page.context().close();
      await l.end("no offer, none left");
    }

    console.log("Free: Today and the card");
    {
      const o = await open(browser, "#/today", { pro: free() });
      const teaser = await o.page.textContent("#pro-teaser");
      check("the teaser names both prices and no plan changes", teaser.includes("£4.99 a month or £49 a year") && !/plan change/i.test(teaser), teaser);
      check("the score is on Today", (await o.page.textContent(".conf-teaser")).includes("74 of 100"));
      await o.page.click('[data-teaser="open"]');
      const said = await sheetText(o.page);
      check("the card: what Pro adds, what stays free, the terms", said.includes("Coach, up to 30 messages a day") && said.includes("why your score is what it is, and how to close the gap to your goal")
        && said.includes("Daash in ChatGPT and Claude stays free") && said.includes("Renews until you cancel"), said);
      check("and never sells changing the plan", !/chang/i.test(said), said);
      const button = () => o.page.$eval(".sheet [data-pro-plan]", (x) => [x.dataset.proPlan, x.getAttribute("href"), x.textContent.trim()].join(" | "));
      check("annual is picked, 2 months free", (await o.page.$eval(".sheet .pro-tile input:checked", (i) => i.value)) === "yearly" && said.includes("2 months free")
        && (await button()) === `yearly | ${YEARLY} | Get Daash Pro · £49 a year`, await button());
      await o.page.click('.sheet .pro-tile:has-text("Monthly")');
      check("picking monthly changes the price and the link", (await button()) === `monthly | ${LINK} | Get Daash Pro · £4.99 a month`, await button());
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
    for (const [which, locked] of [["the old answer", LOCKED], ["the rebuilt one", LOCKED_NEW]]) {
      const o = await open(browser, "#/confidence?from=progress", { pro: free(), locked });
      const text = await o.page.textContent("#screen");
      check(`${which}: the score and the finish time show`, text.includes(locked.score_said) && text.includes(locked.estimate.said) && text.includes(locked.headline) && !text.includes("undefined"), text);
      check(`${which}: what Pro adds is named and not shown`, text.includes("Your gap to your goal") && text.includes("What would help most")
        && !(await o.page.$("#conf-change, .conf-trend, .conf-actions")) && !text.includes("Next step"));
      const lockSeen = () => o.seen.events.filter((e) => e.name === "goal_confidence_locked_viewed").length;
      const scrollTo = async (sel) => { await o.page.evaluate((q) => (q ? document.querySelector(q).scrollIntoView({ block: "center" }) : scrollTo(0, 0)), sel); await o.page.waitForTimeout(200); };
      check(`${which}: the card is under it, and not counted before it is on the screen`, (await o.page.$(".pro-card [data-pro-plan]")) !== null && o.viewed("confidence") === 0, o.viewed("confidence"));
      const order = await o.page.evaluate(() => [".conf-locked", ".pro-buy", "#conf-feel"].map((q) => { const e = document.querySelector("#screen " + q); return e ? Math.round(e.getBoundingClientRect().top) : null; }));
      check(`${which}: the lock comes first, then the price, then the question about the estimate`, order[0] < order[1] && (order[2] === null || order[1] < order[2]), order);
      if (locked === LOCKED_NEW) check("and the lock is on a phone's first screen, without scrolling", order[0] < 700, order[0]);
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
      check(`${which}: Progress has both too, and says where the rest is`, said.includes(locked.estimate.said) && said.includes("part of Daash Pro") && !said.includes("undefined"), said);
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
      check("just paid: what is now open, and where to cancel", thanks.includes("You're on Daash Pro") && thanks.includes("Up to 30 messages a day") && thanks.includes("Manage or cancel any time on You."), thanks);
      await t.page.click(".pro-thanks a");
      await t.page.waitForTimeout(400);
      check("its Goal confidence row opens it whole, and Back is to Coach", (await t.page.getAttribute("a.back", "href")) === "#/coach" && !(await t.page.$(".conf-locked")));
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
        "Goal confidence | Score and finish time | Plus the reasons, your gap to goal and how to close it", "Changing your plan | Included | Included", "Workouts to your watch | Included | Included"]), JSON.stringify(rows));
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
      check("an account Pro only gives Coach is only told of Coach", (await s.page.$$(".pro-table tbody tr")).length === 1);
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
      check("a tester has the switch, and is told why there's no checkout button", (await t.page.$$('[data-you^="preview-"]')).length === 9
        && (await text(t.page)).includes("DAASH_PRO_LINK_MONTHLY") && !(await t.page.$("[data-pro-plan]")));
      await t.page.click('[data-you="preview-pro"]');
      await t.page.waitForTimeout(400);
      check("switching redraws You in that state", (await text(t.page)).includes("You're on Daash Pro") && (await t.page.getAttribute('[data-you="preview-pro"]', "aria-pressed")) === "true");
      await t.page.click('[data-you="preview-thanks"]');
      await t.page.waitForTimeout(500);
      check("Just paid goes to Coach's thank-you", (await t.page.$(".pro-thanks")) !== null);
      await t.end("tester");
      const x = await open(browser, "#/you", { pro: { status: "none", preview: "unoffered", unsellable: null } });
      check("can't get Pro, as a tester: no Membership, and the switch is still there", !(await x.page.$("#membership")) && (await x.page.$$('[data-you^="preview-"]')).length === 9);
      await x.end("tester, can't get Pro");
    }

    {
      const text = (page) => page.textContent("#screen");
      const n = await open(browser, "#/you", { pro: noted() });
      const card = await text(n.page);
      check("monthly alone, with a note: one price, the note before the button, as text", !(await n.page.$(".pro-tiles")) && !card.includes("£49")
        && (await n.page.$eval("[data-pro-plan]", (a) => `${a.dataset.proPlan} | ${a.getAttribute("href")} | ${a.textContent}`)) === `monthly | ${LINK} | Get Daash Pro · £4.99 a month`
        && (await n.page.$eval("#membership .pro-buy", (b) => b.firstElementChild.textContent)) === NOTE, card);
      await n.end("You, monthly alone");
      const m = await open(browser, "#/coach", { pro: noted({ left: 0 }) });
      check("and on Coach's card", (await m.page.textContent(".pro-buy .pro-note")) === NOTE);
      await m.end("Coach, monthly alone");
      const o = await open(browser, "#/today", { pro: noted() });
      const small = await o.page.textContent("#pro-teaser");
      check("Today's teaser names the monthly price alone", small.includes("£4.99 a month") && !small.includes("£49"), small);
      await o.end("Today, monthly alone");
      const c = await open(browser, "#/you", { pro: paid({ ...noted(), status: "pro", state: "cancelled", left: null }) });
      check("cancelled: the price to come back at is the monthly one", (await text(c.page)).includes("£4.99 a month.") && !(await text(c.page)).includes("£49"));
      await c.end("You, cancelled, monthly alone");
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
        await shot("coach-free", "#/coach", { pro: free() });
        await shot("coach-limit", "#/coach", { pro: spent() });
        await shot("coach-limit-no-offer", "#/coach", { allowance: { cap: 3, used: 3, left: 0, free: true } });
        await shot("coach-pro", "#/coach", { pro: paid() });
        await shot("coach-pro-near", "#/coach", { pro: paid(), allowance: { cap: 30, used: 28, left: 2, free: false } });
        await shot("coach-just-paid", "?pro=success#/coach", { pro: paid() });
        await shot("you-free", "#/you", { pro: free() }, pulled("#membership"));
        await shot("you-monthly-note", "#/you", { pro: noted({ note: process.env.NOTE || NOTE }) }, pulled("#membership"));
        await shot("coach-monthly-note", "#/coach", { pro: noted({ left: 0, note: process.env.NOTE || NOTE }) });
        await shot("you-pro", "#/you", { pro: paid() }, pulled("#membership"));
        await shot("you-cancelled", "#/you", { pro: paid({ state: "cancelled" }) }, pulled("#membership"));
        await shot("you-payment-failed", "#/you", { pro: paid({ state: "past_due" }) }, pulled("#membership"));
        await shot("confidence-free", "#/confidence?from=plan", { pro: free(), locked: LOCKED_NEW }, (o) => o.page.setViewportSize({ width: 390, height: 1500 }));
        await shot("today-teaser", "#/today", { pro: free() }, pulled("#pro-teaser"));
      }
    }
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
