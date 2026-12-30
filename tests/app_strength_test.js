#!/usr/bin/env node
// The strength logger in the web app, in a real browser: from Start on Today to a saved workout that counts in the plan, the
// keypad, the rest, leaving and coming back, no connection, two devices of one runner, another runner on the same browser,
// and signing out. The rules themselves are the native app's (mobile/src/features/strength, tested there).
//   node tests/app_strength_test.js

const { chromium } = require("playwright");
const { open, account, api, SID } = require("./strength_fixture.js");

let failed = 0;
const check = (name, ok, more) => { console.log(`${ok ? "ok" : "FAIL"}  ${name}${ok || more === undefined ? "" : `  ${JSON.stringify(more)}`}`); if (!ok) failed += 1; };
const st = (p, a, n = 0) => p.locator(`[data-st="${a}"]:visible`).nth(n);
const text = (p, sel = "body") => p.locator(sel).first().innerText();
const has = async (p, words) => (await text(p)).includes(words);
const kept = (p, k) => p.evaluate((x) => JSON.parse(localStorage.getItem(`daash.strength.${x}`)), k);
const hash = (p, h) => p.waitForFunction((x) => location.hash.startsWith(x), h, { timeout: 5000 }).then(() => settle(p));
const settle = (p) => p.waitForTimeout(300);

const parts = {
  async "a workout from Today to the plan"(browser) {
    const { ctx, page: p, acct, unexpected } = await open(browser, { scene: "planned" });
    await p.route("https://**", (r) => r.abort());
    await st(p, "start").click();
    await hash(p, "#/strength");
    check("Start opens the workout, filled from last time", (await has(p, "0 of 15 sets")) && (await has(p, "20 × 10")));
    check("the tabs are out of the way", !(await p.locator("nav.tabs").isVisible()));
    await st(p, "tick").click();
    check("one tap logs a set and starts the rest", (await has(p, "1 of 15 sets")) && (await st(p, "rest-end").isVisible()));
    await st(p, "rest-more").click();
    const left = (await kept(p, "active")).workout.rest.endsAt - await p.evaluate(() => Date.now());
    check("+15 s makes the rest longer", left > 95000 && left <= 105000, left);
    await st(p, "rest-end").click();
    check("Skip ends it", !(await st(p, "rest-end").isVisible()));
    await st(p, "tick").click();
    check("a second tap takes the tick back", await has(p, "0 of 15 sets"));

    await st(p, "edit").click();
    for (const n of ["2", "2", ".", "5"]) await p.locator(`[data-st="key"][data-n="${n}"]`).click();
    await st(p, "pad-next").click();
    await st(p, "pad-next").click();
    const sets = (await kept(p, "active")).workout.exercises[0].sets;
    check("the keypad's weight carries to the sets after it", sets.every((s) => s.kg === 22.5), sets.map((s) => s.kg));
    await st(p, "edit").click();
    await st(p, "nudge", 0).click();
    check("−2.5 takes one step off", (await kept(p, "active")).workout.exercises[0].sets[0].kg === 20);
    await p.keyboard.press("Escape");
    await settle(p);
    check("Escape shuts the keypad and not the workout", !(await p.locator('[data-st="key"]').first().isVisible().catch(() => false)) && await has(p, "of 15 sets"));

    await st(p, "minimise").click();
    await hash(p, "#/today");
    await p.locator('nav.tabs a[href="#/plan"]').click();
    await hash(p, "#/plan");
    check("minimised, the way back is on every tab", await p.locator(".st-bar-wrap").isVisible());
    const before = JSON.stringify((await kept(p, "active")).workout.exercises);
    await p.reload();
    await p.waitForFunction(() => document.querySelector(".st-bar-wrap") && !document.querySelector(".st-bar-wrap").hidden);
    check("a reload keeps it", JSON.stringify((await kept(p, "active")).workout.exercises) === before);
    await p.locator(".st-bar-wrap button, .st-bar-wrap a").first().click();
    await hash(p, "#/strength");

    const n = await p.locator('[data-st="tick"]').count();
    for (let i = 0; i < n - 1; i += 1) await p.locator('[data-st="tick"]').nth(i).click();
    await st(p, "finish").click();
    check("a set without a tick is asked about", await has(p, "1 set isn’t ticked"));
    await p.locator('[role="dialog"] [data-st="to-finish"], [data-st="to-finish"]').last().click();
    await hash(p, "#/strength/finish");
    await st(p, "feel", 1).click();
    await st(p, "save").click();
    await hash(p, "#/strength/workout/");
    await settle(p);
    check("saved, and counted in the plan", (await has(p, "Done · counts in your plan")) && (await has(p, "Felt about right")));
    check("sent to the account once, and only that workout", [...acct.log.keys()].length >= 1 && (await kept(p, "active")) === null);
    await p.goBack();
    await settle(p);
    check("Back doesn't open the finished workout again", !(await p.evaluate(() => document.body.classList.contains("st-on"))));
    await p.evaluate(() => { location.hash = "#/plan"; });
    await settle(p);
    check("the plan shows it done, with its sets", await has(p, "14 sets"));
    await p.evaluate(() => { location.hash = "#/today"; });
    await settle(p);
    check("Today doesn't offer it again", (await p.locator('[data-st="start"]:visible').count()) === 0);
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "the list stays where it was put"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "supersets" });
    await st(p, "start").click();
    await hash(p, "#/strength");
    const y = () => p.evaluate(() => Math.round(document.getElementById("st-scroll").scrollTop));
    const put = async (n) => { await p.evaluate((i) => { const b = document.getElementById("st-scroll"), c = document.querySelectorAll(".st-ex")[i]; b.scrollTop = c.offsetTop - 80; }, n); await settle(p); return y(); };
    const tick = (n, i) => p.locator(".st-ex").nth(n).locator('[data-st="tick"]').nth(i).click();
    const at = await put(5);
    for (const i of [0, 1, 2]) {
      await tick(5, i);
      await p.waitForTimeout(700);
      check(`set ${i + 1} ticked: it hasn't moved`, (await y()) === at, [at, await y()]);
    }
    await st(p, "rest-end").click();
    await p.waitForTimeout(500);
    check("nor when the rest is over", (await y()) === at, [at, await y()]);
    const end = await p.evaluate(() => { const b = document.getElementById("st-scroll"); b.scrollTop = b.scrollHeight; return Math.round(b.scrollTop); });
    await tick(7, 2);
    await st(p, "rest-end").click();
    await p.waitForTimeout(500);
    check("nor at the end of the list", (await y()) === end, [end, await y()]);
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "a set swiped away"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "supersets" });
    await st(p, "start").click();
    await hash(p, "#/strength");
    const sets = async (n = 0) => (await kept(p, "active")).workout.exercises[n].sets.length;
    const row = (i) => p.locator(".st-swipe").nth(i);
    const swipe = async (i, dx, dy = 0) => {
      const b = await row(i).boundingBox(), x = b.x + b.width - 20, y = b.y + b.height / 2;
      await p.mouse.move(x, y);
      await p.mouse.down();
      for (const k of [0.1, 0.4, 0.7, 1]) await p.mouse.move(x + dx * k, y + dy * k);
      await p.mouse.up();
      await settle(p);
    };
    const wide = (i) => row(i).locator(".st-del").evaluate((el) => el.offsetWidth);
    await swipe(1, -90);
    check("a short swipe shows Delete, and ticks nothing", (await wide(1)) === 88 && (await sets()) === 3 && await has(p, "0 of 24 sets"), await wide(1));
    await swipe(2, -90);
    check("one at a time", (await wide(1)) === 0 && (await wide(2)) === 88, [await wide(1), await wide(2)]);
    await row(2).locator('[data-f="amount"]').click();
    await settle(p);
    check("a press on the set puts it away", (await wide(2)) === 0 && !(await p.locator('[role="dialog"]').count()));
    await swipe(1, -90);
    await row(1).locator(".st-del").click();
    await settle(p);
    check("Delete takes that set out", (await sets()) === 2 && await has(p, "0 of 23 sets"), await sets());
    await swipe(0, -260);
    check("so does a long swipe", (await sets()) === 1, await sets());
    await swipe(0, -260);
    check("the only set stays", (await sets()) === 1 && !(await row(0).locator(".st-del").count()));
    await swipe(1, 0, 60);
    check("up and down is no swipe", (await wide(1)) === 0 && (await sets(1)) === 3);
    await row(1).locator('[data-st="tick"]').click();
    check("and a press is still a press", await has(p, "1 of 22 sets") || await p.locator('[role="dialog"]').isVisible());
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "changing and discarding"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "mid", hash: "#/strength" });
    const names = async () => (await kept(p, "active")).workout.exercises.map((e) => e.name);
    await st(p, "add").click();
    await st(p, "pick").click();
    await settle(p);
    check("an exercise is added at the end", (await names()).length === 6 && await has(p, "of 18 sets"), await names());
    await st(p, "ex-menu", 1).click();
    await st(p, "swap").click();
    await p.locator("input[type=search], .st-full input").first().fill("hip thrust");
    await st(p, "pick").click();
    await settle(p);
    check("another takes its place", /hip thrust/i.test((await names())[1]) && (await names()).length === 6, await names());
    await st(p, "ex-menu", 1).click();
    await st(p, "ex-remove").click();
    await settle(p);
    check("one is removed", (await names()).length === 5);
    await st(p, "menu").click();
    await st(p, "name").click();
    await p.locator("#st-words").fill('Legs <b>& "core"</b>');
    await st(p, "name-save").click();
    check("a name is shown as typed", (await text(p, ".st-title")) === 'Legs <b>& "core"</b>', await text(p, ".st-title"));
    await st(p, "menu").click();
    await st(p, "ask-discard").click();
    await st(p, "shut").click();
    check("Keep going keeps it", (await kept(p, "active")) !== null);
    await st(p, "menu").click();
    await st(p, "ask-discard").click();
    await st(p, "discard").click();
    await hash(p, "#/today");
    check("discarded, and Today offers the session again", (await kept(p, "active")) === null && await st(p, "start").isVisible());
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "order, equipment and the exercise list"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "mid", hash: "#/strength" });
    const all = async () => (await kept(p, "active")).workout.exercises, names = async () => (await all()).map((e) => e.name);
    const was = await names();
    await st(p, "ex-menu", 1).click();
    await st(p, "order").click();
    const grips = p.locator("[data-grip]"), middle = async (i) => { const b = await grips.nth(i).boundingBox(); return [b.x + b.width / 2, b.y + b.height / 2]; };
    const drag = async (from, to, up = true) => { const a = await middle(from), b = await middle(to); await p.mouse.move(...a); await p.mouse.down(); await p.mouse.move(a[0], (a[1] + b[1]) / 2, { steps: 4 }); await p.mouse.move(...b, { steps: 4 }); if (up) await p.mouse.up(); };
    await drag(0, 2);
    check("dragged down two places", JSON.stringify(await names()) === JSON.stringify([was[1], was[2], was[0], ...was.slice(3)]), await names());
    await drag(2, 0);
    check("and back up", JSON.stringify(await names()) === JSON.stringify(was), await names());
    await grips.nth(0).focus();
    await p.keyboard.press("ArrowDown");
    check("the arrow keys move it, and the handle keeps the focus", (await names())[1] === was[0] && await p.evaluate((n) => (document.activeElement.getAttribute("aria-label") || "").startsWith(n), was[0]));
    await p.keyboard.press("ArrowUp");
    await st(p, "shut").click();

    const body = (await all()).findIndex((e) => e.load === "body"), left = async () => p.locator('[data-st="kit"]').count();
    const had = await left();
    await st(p, "kit").click();
    await p.locator('[data-st="ex-kit-set"][data-n="dumbbells"]').click();
    const now = (await all())[body];
    check("BW gives a bodyweight exercise a weight", now.load === "each" && now.equipment === "dumbbells" && (await left()) === had - now.sets.length, [now.load, now.equipment, await left(), had]);
    await st(p, "ex-menu", body).click();
    check("the menu says what it is done with", /Equipment\s*Two dumbbells/.test(await text(p, "#sheet")));
    await st(p, "ex-kit").click();
    await p.locator('[data-st="ex-kit-set"][data-n="body"]').click();
    check("and back to bodyweight", (await all())[body].load === "body" && (await left()) === had);

    await st(p, "add").click();
    await p.locator("#st-search").fill("hollow rock");
    check("a search finds Garmin's exercises", (await has(p, "More exercises".toUpperCase()) || await has(p, "More exercises")) && await has(p, "Hollow rock") && !/your own/i.test(await text(p, "#st-picks")), await text(p, "#st-picks"));
    await p.locator("#st-search").fill("squat");
    check("a long answer says how many there are", /30 of \d+/.test(await text(p, "#st-picks")));
    await p.locator("#st-search").fill("hollow rock");
    await st(p, "pick").click();
    await settle(p);
    check("one of them is added", (await names()).at(-1) === "Hollow rock", await names());
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "logged here and recorded on the watch"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "saved", hash: "#/today" });
    // The watch's own strength recording arrives: Garmin's plan has the session done, with an activity and no sets.
    const got = { state: "done", activity_id: 9001, movable: false, watch: false };
    await p.route(/\/app\/api\/(today|plan|session)/, async (route) => {
      const url = new URL(route.request().url()).pathname, d = api(url);
      if (/today$/.test(url)) { d.done_today = { activity_id: 9001, name: "Runner strength A", line: "Runner strength A", at: "11:20", colour: "strength" }; d.next = { ...d.next, strength: undefined, date: "2026-12-29", name: "8km easy", colour: "easy", schedule_id: 502 }; }
      else if (/plan/.test(url)) Object.assign(d.week.days[0].sessions[0], got);
      else Object.assign(d, { done: true, activity_id: 9001 });
      return route.fulfill({ json: d });
    });
    await p.reload();
    await settle(p);
    check("Today has it once, with its sets", (await p.locator('a[href*="#/strength/workout/today"]').count()) === 1 && !(await p.locator('a[href*="#/run/9001"]').count()), await text(p));
    await p.evaluate(() => { location.hash = "#/plan"; });
    await settle(p);
    const row = p.locator(".plan-row.is-today");
    check("its row in Plan opens the sets, not the watch's recording", (await row.getAttribute("href")).startsWith("#/strength/workout/today"), await row.getAttribute("href"));
    check("and says how many", (await row.innerText()).includes("sets"), await row.innerText());
    await p.evaluate((sid) => { location.hash = `#/session/2026-12-28?sid=${sid}&from=plan`; }, SID);
    await hash(p, "#/strength/workout/today");
    check("so does the session's own link", true);
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "without a connection, then on another device"(browser) {
    const acct = account();
    acct.up = false;
    const one = await open(browser, { scene: "late", hash: "#/strength/finish", acct }), p = one.page;
    await st(p, "save").click();
    await hash(p, "#/strength/workout/");
    await settle(p);
    check("saved on the phone, and says so", await has(p, "It syncs when you’re back online"), await text(p));
    const id = (await kept(p, "saved"))[0].id;
    await p.evaluate(() => { location.hash = "#/you/settings"; });
    await settle(p);
    const out = p.locator('[data-you="signout"]').first();
    await out.click();
    // It tries to send it first, for a few seconds.
    await p.clock.runFor(5000);
    await p.waitForSelector("#signout-go");
    const lost = await text(p, "#signout-lost");
    check("signing out says what it would lose", lost.includes("Signing out deletes"), lost);
    await p.locator("[data-close]:visible").first().click();
    acct.up = true;
    await p.evaluate(() => window.dispatchEvent(new Event("online")));
    await settle(p);
    check("sent once there is a connection", acct.log.has(id) && acct.log.size === 11, acct.log.size);

    const two = await open(browser, { scene: "first", hash: "#/plan", acct }), q = two.page;
    await settle(q);
    check("another device has it", (await kept(q, "saved")).some((w) => w.id === id) && await has(q, "14 sets"));
    await q.evaluate((x) => { location.hash = `#/strength/edit/${x}`; }, id);
    await q.locator(".st-page input").first().fill("Renamed on the web");
    await st(q, "edit-save").click();
    await settle(q);
    await p.evaluate(() => window.dispatchEvent(new Event("online")));
    await settle(p);
    check("a correction comes back to the first", (await kept(p, "saved")).find((w) => w.id === id).title === "Renamed on the web");
    await q.evaluate((x) => { location.hash = `#/strength/edit/${x}`; }, id);
    await st(q, "ask-delete").click();
    await st(q, "delete").click();
    await settle(q);
    await p.evaluate(() => window.dispatchEvent(new Event("online")));
    await settle(p);
    check("and so does a delete", !(await kept(p, "saved")).some((w) => w.id === id));
    check("nothing broke", !one.unexpected.length && !two.unexpected.length, [one.unexpected, two.unexpected]);
    await one.ctx.close();
    await two.ctx.close();
  },

  async "another runner on the same browser"(browser) {
    const { ctx, page: p, acct, unexpected } = await open(browser, { scene: "mid", hash: "#/plan" });
    await settle(p);
    const sent = acct.log.size;
    acct.owner = "someone else";
    acct.log.clear();
    await p.evaluate(() => window.dispatchEvent(new Event("online")));
    await settle(p);
    check("the first runner's log had been kept", sent === 10, sent);
    check("the next one sees none of it, and none is sent as theirs", !(await kept(p, "saved")).length && !acct.log.size);
    check("nor the workout in progress", (await kept(p, "active")) === null && !(await p.locator(".st-bar-wrap").isVisible()));
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "signing out"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "mid", hash: "#/you/settings" });
    await p.locator('[data-you="signout"]').first().click();
    await p.locator("#signout-go").click();
    await p.waitForFunction(() => !localStorage.getItem("daash.access"));
    await settle(p);
    check("leaves nothing of the log behind", !(await p.evaluate(() => Object.keys(localStorage).some((k) => k.startsWith("daash.strength.") && k !== "daash.strength.settings"))), await p.evaluate(() => Object.keys(localStorage)));
    check("nor the way back to it", !(await p.locator(".st-bar-wrap").isVisible()));
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "supersets"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "supersets" });
    check("24 written-out sets are 8 lines in 4 supersets", await p.locator(".st-lines .st-super").count() === 4 && await p.locator(".st-super > div").count() === 8
      && await has(p, "3 × 8 each") && await has(p, "8 exercises, 4 supersets"), await text(p, ".st-lines"));
    await st(p, "start").click();
    await hash(p, "#/strength");
    check("and 8 cards in the workout, each saying what it goes with", await p.locator(".st-ex").count() === 8 && await has(p, "Superset with Pull up") && await has(p, "0 of 24 sets"));
    const w = (await kept(p, "active")).workout;
    check("each keeps its own rest", w.exercises[0].rest === 15 && w.exercises[1].rest === 60 && w.exercises[0].superset === w.exercises[1].superset, w.exercises.slice(0, 2));
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "a plan week with no days"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "planned" });
    await p.route("**/app/api/plan*", (r) => r.fulfill({ json: { assistant: "Claude", ask: {}, today: "2026-12-28", block: null,
      week: { title: "Empty week", range: "28 Dec to 3 Jan", current: true, starts: "2026-12-28", days: [] } } }));
    await p.evaluate(() => { location.hash = "#/plan"; });
    await p.reload();
    await settle(p);
    check("Plan still opens, with the Strength card", (await has(p, "Empty week")) && await p.locator(".st-card").isVisible(), (await text(p)).slice(0, 300));
    check("nothing broke", !unexpected.length, unexpected);
    await ctx.close();
  },

  async "a watch beside it, a watch with the sets, and a watch alone"(browser) {
    const run = "#/run/9001?from=today", bad = [];
    const at = async (o) => { const x = await open(browser, o); await settle(x.page); bad.push(x.unexpected); return x; };
    const beside = await at({ scene: "saved", hash: "#/strength/workout/today?from=today", watch: "free" }), b = beside.page;
    check("a workout logged here has the watch's heart rate and calories", (await b.locator("#st-watch").innerText()).replace(/\s+/g, " ").includes("Avg heart rate 93 Max heart rate 145 Calories 262"), await text(b, ".st-page"));
    check("and its own sets and time", (await has(b, "36:20")) && (await has(b, "Goblet squat")));
    await b.evaluate((h) => { location.hash = h; }, run);
    await hash(b, "#/strength/workout/today");
    check("the watch's recording opens that workout: the app's sets win", await has(b, "Goblet squat"));
    await beside.ctx.close();
    const older = await at({ scene: "saved", hash: "#/strength/workout/a1?from=today", watch: "free" });
    check("another day's workout doesn't take it", !(await older.page.locator("#st-watch").count()));
    await older.ctx.close();

    const sets = await at({ scene: "planned", hash: run, watch: "sets" }), s = sets.page;
    check("the watch's sets read as a finished workout", (await has(s, "Goblet squat (dumbbell)")) && (await has(s, "3 × 45 s")) === false && (await has(s, "2 × 45 s")) && (await has(s, "Garmin Forerunner 965")), await text(s, ".st-page"));
    await st(s, "add-sets").click();
    await hash(s, "#/strength");
    check("correcting them starts from what the watch had, ticked", await has(s, "7 of 7 sets"), (await text(s, ".st-full")).slice(0, 200));
    await sets.ctx.close();

    const free = await at({ scene: "planned", hash: run, watch: "free" }), f = free.page;
    check("a free activity has its time and heart rate, and no made-up sets", (await has(f, "37:40")) && (await has(f, "93")) && (await has(f, "No sets recorded")));
    await st(f, "add-sets").click();
    await hash(f, "#/strength");
    check("Add your sets starts from the plan, ticked, at last time's weights", (await has(f, "15 of 15 sets")) && (await has(f, "37:40")), (await text(f, ".st-full")).slice(0, 200));
    await st(f, "tick").click();
    await st(f, "tick").click();
    check("a tick there starts no rest, and the clock stands still", !(await st(f, "rest-end").isVisible()) && !(await kept(f, "active")).workout.rest && (await has(f, "37:40")));
    await st(f, "finish").click();
    await hash(f, "#/strength/finish");
    await st(f, "save").click();
    await hash(f, "#/strength/workout/");
    const w = (await kept(f, "saved"))[0];
    check("saved, it is the watch's own time and the plan's session", w.clock === 2260 && w.endedAt - w.startedAt === 2260000 && w.sessionId === `g${SID}` && !("past" in w), w);
    check("and has the watch's heart rate", await f.locator("#st-watch").isVisible());
    check("it reached the account", free.acct.log.has(w.id));
    await free.ctx.close();

    const extra = await at({ scene: "first", hash: run, watch: "extra", width: 1280, height: 860 }), e = extra.page;
    check("on a computer it opens in the side panel", await has(e, "No sets recorded"));
    await st(e, "add-sets").click();
    await hash(e, "#/strength");
    check("with no plan the list starts empty", (await has(e, "No exercises yet")) && (await has(e, "Your watch has the time")));
    await extra.ctx.close();
    check("nothing broke", !bad.flat().length, bad.flat());
  },

  async "time away, on a computer, in pounds"(browser) {
    const { ctx, page: p, unexpected } = await open(browser, { scene: "mid", hash: "#/strength" });
    check("the rest counts down", await has(p, "0:5"));
    await p.clock.runFor(60000);
    check("and says when it is over", await has(p, "Rest done"));
    await ctx.close();
    const d = await open(browser, { scene: "planned", hash: "#/session/2026-12-28?from=today", width: 1280, height: 860 });
    const box = await d.page.locator('[data-st="start"]:visible').last().boundingBox();
    check("the side panel's Start is a whole button", box.height >= 40, box);
    await d.ctx.close();
    const lb = await open(browser, { scene: "started", hash: "#/strength", miles: true });
    await st(lb.page, "edit").click();
    await st(lb.page, "nudge", 1).click();
    check("pounds go up in pounds", await has(lb.page, "49"), await text(lb.page, '[role="dialog"]').catch(() => ""));
    check("nothing broke", ![...unexpected, ...d.unexpected, ...lb.unexpected].length);
    await lb.ctx.close();
  },
};

(async () => {
  const browser = await chromium.launch();
  const only = process.argv[2];
  // Each has its own browser context, so they run side by side.
  await Promise.all(Object.entries(parts).filter(([n]) => !only || n.includes(only)).map(async ([name, f]) => {
    try { await f(browser); } catch (e) { check(name, false, String(e.message).slice(0, 400)); }
  }));
  await browser.close();
  console.log(failed ? `${failed} failed` : "all passed");
  process.exit(failed ? 1 : 0);
})();
