// Progress on the web app (#/progress): the server's own answers (tests/fixtures/progress_answers.json) drawn by the
// native app's calculations, bundled; the tab that replaced Crew; Crew as a page of You; the confidence screen's way back;
// loading, an error with a retry, no runs, no plan, a part missing; what is counted.
// Run: node tests/app_progress_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const ANSWERS = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "progress_answers.json"), "utf8"));
const FULL = ANSWERS["plan and history"];
const DEEPER = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "progress_deeper.json"), "utf8"));
const NEW_GOAL = JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", "confidence.json"), "utf8"))["marathon-330"];
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}

const GOAL = {
  state: "ok", race: { name: "London Marathon", date: "2027-06-06", date_said: "6 Jun", km: 42.195, distance: "Marathon", target: "3:10" },
  score: 74, score_said: "74", band: "building", band_said: "Building", headline: "Training is building toward your 3:10 goal.",
  honest: "This is a readiness score from your recent training, not a chance of hitting the time.",
  estimate: { seconds: 11640, low: 11300, high: 12000, said: "3:14", range_said: "3:08–3:20" }, garmin: null, factors: [],
  next_step: "Keep the next long run as planned.", how: "From your recent runs.", finish_only: false, set_target: null,
};
const YOU = { initial: "R", name: "Runner", watch: { name: "Forerunner 965", synced: "Synced 08:40", line: "Runs sync from Garmin Connect." }, privacy: "https://daash.run/privacy", groups: [{ title: "Training", rows: [{ l: "Units", v: "km" }] }, { title: "Crew", rows: [{ l: "Crew", v: "", sub: "Run with friends nearby", href: "#/crew", tone: "muted" }] },
  { title: "Account", rows: [] }], sections: [{ id: "connections", title: "Connections", rows: [] }, { id: "training", title: "Training", rows: [{ l: "Training settings", sub: "Zones, threshold pace, units and usual run time", href: "#/you/training", word: "training" }, { l: "Crew", sub: "Run with friends nearby", href: "#/crew", word: "crew" }] }, { id: "settings", title: "", rows: [{ l: "Settings and account", sub: "Assistants, theme, your data and sign out", href: "#/you/settings", word: "settings" }] }] };
const MEMBER = { ...YOU, groups: [], sections: [{ id: "connections", title: "Connections", rows: [] }, { id: "training", title: "Training", rows: [{ l: "Crew: Sunday crew", v: "4 people", sub: "They see days and times of your easy and long runs.", href: "#/crew", word: "crew" }] }] };
const NO_CREW = { none: true, connect_url: "http://localhost/app/", ask: "", assistant: "Claude" };
const DEVICE = { phone: { width: 390, height: 844 }, small: { width: 320, height: 700 }, desk: { width: 1280, height: 900 } };

/** A signed-in browser on the fixture's day. api: answers by path, each an object, or a function of how often it was asked. */
async function open(browser, hash, { api = {}, at = "phone", light = false, miles = false, chat = false, before } = {}) {
  const ctx = await browser.newContext({ viewport: DEVICE[at], serviceWorkers: "block", colorScheme: light ? "light" : "dark", deviceScaleFactor: 2, locale: "en-GB", timezoneId: "Europe/London", reducedMotion: "reduce" });
  await ctx.addInitScript((c) => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); if (c) localStorage.setItem("daash.pilot", "1"); }, chat);
  const asked = [], events = [], errors = [], ahead = {};
  const answers = { progress: FULL, confidence: GOAL, you: YOU, crew: NO_CREW, ...api };
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") { events.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat } });
    if (u.pathname.startsWith("/app/api/")) {
      const name = u.pathname.slice("/app/api/".length);
      asked.push(name);
      ahead[name] = r.request().headers()["x-daash-ahead"] || "";
      let a = answers[name];
      if (typeof a === "function") a = await a(asked.filter((n) => n === name).length);
      if (!a) return r.fulfill({ status: 502, json: { error: "not in this test" } });
      return r.fulfill({ status: a.error ? 502 : 200, json: a, headers: { "X-Daash-Units": miles ? "mi" : "km" } });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.setFixedTime(new Date("2026-12-17T09:00:00Z"));
  if (before) await before(page);
  await page.goto(`http://localhost/app/${hash}`);
  return { ctx, page, asked, events, errors, ahead };
}
const text = (page, sel) => page.locator(sel).innerText();
const shot = async (page, name) => { if (SHOTS) await page.addStyleTag({ content: "#tabs { position: static !important; }" }).then(() => page.evaluate(() => scrollTo(0, 0))); if (SHOTS) await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true }); };
const wide = (page) => page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);

/** Every week of every chart that can be tapped, one after another: what each says, and how far anything under it moved. */
async function tapAll(page) {
  const said = {}, moved = [];
  const top = (sel) => page.locator(sel).evaluate((el) => el.getBoundingClientRect().top + window.scrollY);
  const run = async (name, card, sel, left, n, y) => {
    said[name] = [];
    const was = await top(sel), foot = await top(`${card} > :last-child`), width = await page.locator(sel).evaluate((el) => el.clientWidth);
    for (let i = 0; i < n; i += 1) {
      await page.locator(sel).click({ position: { x: left + ((width - left) / n) * (i + 0.5), y } });
      said[name].push(await text(page, `#pg-${name}-read`));
      if (Math.abs(await top(sel) - was) > 0.5 || Math.abs(await top(`${card} > :last-child`) - foot) > 0.5) moved.push(`${name}: ${said[name][i]}`);
    }
  };
  const chart = (name) => `#screen .pg-chart[data-chart="${name}"]`;
  const plan = FULL.plan.plan.weeks;
  await run("plan", "#pg-plan", chart("plan"), 0, plan, 60);
  await run("volume", "#pg-volume", chart("volume"), 26, 12, 60);
  await run("load", "#pg-load", chart("load"), 30, FULL.plan.trends.load.weeks.length, 60);
  await run("easy", "#pg-fitness", chart("easy"), 40, 12, 40);
  await page.click('#pg-fitness [data-key="quality"]');
  await run("quality", "#pg-fitness", chart("quality"), 40, 8, 40);
  await page.click('#pg-fitness [data-key="long"]');
  await run("long", "#pg-fitness", chart("long"), 24, plan, 60);
  said.share = [];
  const tile = "#pg-tile-share", was = await top(`${tile} .pg-bars`), next = await top("#pg-volume");
  for (const col of await page.locator(`${tile} [data-pg="tile"]`).elementHandles().then((els) => els.map((_, i) => i))) {
    await page.locator(`${tile} [data-pg="tile"]`).nth(col).click();
    said.share.push((await page.locator(`${tile} > [aria-hidden]`).innerText()).replace(/\n+/g, " | "));
    if (Math.abs(await top(`${tile} .pg-bars`) - was) > 0.5 || Math.abs(await top("#pg-volume") - next) > 0.5) moved.push(`share: ${said.share[col]}`);
  }
  return { said, moved };
}

(async () => {
  const browser = await chromium.launch();

  for (const at of ["phone", "small"]) {
    const { ctx, page, errors } = await open(browser, "#/progress", { at });
    await page.waitForSelector("#pg-records");
    await page.waitForSelector("#pg-goal .confv1-n");
    const { said, moved } = await tapAll(page);
    check(`${at}: nothing moves under a tapped chart, whatever the line above it says`, !moved.length && !errors.length, [...moved, ...errors]);
    if (at === "phone") {
      check("the plan strip says each week's planned km and its longest run, weeks ahead too", said.plan[6] === "Week 7, 4 Jan · 58 km, longest 18 km" && said.plan[11] === "Week 12, 8 Feb · 47 km, race 21.1 km", said.plan);
      check("training load says the week's load and its band", said.load[1] === "Week 1, 23 Nov · load 322, in band 290 to 354" && said.load.some((x) => x.startsWith("This week · load ")) && said.load.at(-1).includes(" · plan "), said.load);
      check("the easy line says the week's pace", said.easy.every((x) => /^Week of \d+ \w+ · \d:\d\d \/km$/.test(x)), said.easy);
      check("the long run share tile becomes the tapped week", said.share.length === 4 && said.share.every((x) => /^Long run share \| \d+ % \| [\d.]+ km of [\d.]+ km, (race )?week of \d+ \w+ \| Tap again to clear/.test(x)), said.share);
      const href = () => page.locator("#pg-plan-open").getAttribute("href");
      check("the strip's link opens the tapped week in Plan", (await href()) === "#/plan?week=2027-02-08" && (await text(page, "#pg-plan-open")).trim() === "See week 12 in Plan", await href());
      await page.locator('#screen .pg-chart[data-chart="plan"]').click({ position: { x: 310, y: 60 } });
      check("tapped again, the link is this week's", (await text(page, "#pg-plan-open")).trim() === "See this week in Plan" && (await href()) === "#/plan?week=2026-12-14", await text(page, "#pg-plan-open"));
    }
    await ctx.close();
  }

  {
    const { ctx, page, asked, events, errors, ahead } = await open(browser, "#/progress");
    await page.waitForSelector("#pg-records");
    await page.waitForSelector("#pg-goal .confv1-n");
    check("the tabs are Today, Plan, Progress, You, with Progress on", (await page.locator("#tabs a").allInnerTexts()).join() === "Today,Plan,Progress,You"
      && (await text(page, '#tabs a[aria-current="page"]')) === "Progress" && await page.locator('#tabs a[href="#/progress"] svg').count() === 1);
    const order = await page.evaluate(() => [...document.querySelectorAll("#screen > *")].map((e) => e.id || e.className.split(" ").pop()));
    check("goal confidence, the plan, the tiles and recap, volume, fitness, load, records, in that order",
      order.join() === "stack-tight,pg-goal,pg-plan,pg-tiles,pg-recap,pg-week,pg-volume,pg-fitness,pg-load,pg-records", order);
    check("the label is the plan's week and race", (await text(page, "#screen header")).toLowerCase().includes("week 4 of 12 · half marathon 14 feb"), await text(page, "#screen header"));
    const card = await page.evaluate(() => { const c = document.querySelector("#pg-goal"); return { h: c.clientHeight, needs: c.scrollHeight, inside: c.lastElementChild.getBoundingClientRect().bottom <= c.getBoundingClientRect().bottom }; });
    check("the confidence card is as tall as what it holds", card.inside && card.needs <= card.h, card);
    check("the summary has the score, its word and the range", /74 of 100\s*Building/.test(await text(page, "#pg-goal")) && (await text(page, "#pg-goal")).includes("3:14 (3:08–3:20)"));
    check("goal confidence is the estimate: Garmin's isn't drawn beside it", await page.locator("#pg-garmin").count() === 0);
    check("one Progress read, and the confidence one says it is ahead, not that screen opened", asked.filter((n) => n === "progress").length === 1 && ahead.confidence === "1" && !ahead.progress, { asked, ahead });
    const charts = await page.evaluate(() => [...document.querySelectorAll(".pg-chart")].map((c) => ({ n: c.dataset.chart, role: c.getAttribute("role"), says: c.getAttribute("aria-label"), drawn: !!c.querySelector("svg *") })));
    check("every chart is an image with its numbers said", charts.length === 5 && charts.every((c) => c.role === "img" && c.says.length > 30 && c.drawn), charts);
    check("the volume chart has 12 weeks", /^Weekly kilometres, 12 weeks: /.test(charts.find((c) => c.n === "volume").says));
    check("the easy trend is at one heart rate", (await text(page, "#pg-fitness")).includes("Easy pace at 140 bpm is 21 s/km quicker than in September."), await text(page, "#pg-fitness"));
    check("it says how much of easy time was easy, and the target", (await text(page, "#pg-fitness")).includes("Easy days actually easy: 86% this week"));
    check("records say the window and never a PB", (await text(page, "#pg-records")).toLowerCase().includes("best of the last 12 weeks") && !/\bpb\b|personal/i.test(await text(page, "#screen")), await text(page, "#pg-records"));
    check("everything shows, so nothing is still to come", await page.locator("#pg-coming").count() === 0);
    check("no dead button: nothing to ask or trim without the Coach", await page.locator("#pg-volume a, #pg-volume [data-coach]").count() === 0);
    await shot(page, "progress-phone");

    await page.click('#pg-fitness [data-key="quality"]');
    check("Quality is reps, by kind, and says where they come from", (await text(page, "#pg-fitness")).includes("Threshold reps got") && await page.evaluate(() => document.activeElement.dataset.key) === "quality", await text(page, "#pg-fitness"));
    await page.click('#pg-fitness [data-pg="more"]');
    check("open, it says which sessions are there", (await text(page, "#pg-more-fitness")).includes("Your latest sessions are here, and older ones you have opened"));
    check("how to use the charts is said once, over the first", (await page.evaluate(() => [...document.querySelectorAll("[id$=-read]")].map((e) => e.textContent).filter(Boolean).join())) === "Tap any chart to see more"
      && (await text(page, "#pg-plan-read")) === "Tap any chart to see more");
    const tapOn = async (name, at) => { const c = page.locator(`#pg-fitness .pg-chart[data-chart="${name}"]`), b = await c.boundingBox(); await c.click({ position: { x: at(b.width), y: 60 } }); };
    await tapOn("quality", (w) => w - 4);
    check("a tapped dot says its day, pace and heart rate", /^\d+ Dec · \d:\d\d \/km at \d+ bpm$/.test(await text(page, "#pg-quality-read")) && await page.locator("#pg-fitness .pg-picked-dot").count() === 1, await text(page, "#pg-quality-read"));
    if (SHOTS) await page.locator("#pg-fitness").screenshot({ path: path.join(SHOTS, "quality-tapped.png") });
    await tapOn("quality", (w) => w - 4);
    check("and tapped again clears it", (await text(page, "#pg-quality-read")) === "");
    await page.click('#pg-fitness [data-key="long"]');
    const longWords = () => page.locator('#pg-fitness .pg-chart[data-chart="long"] text').allTextContents();
    check("Long runs names both axes", (await longWords()).includes("Longest run each week, km") && (await longWords()).includes("Week of your plan"), await longWords());
    await tapOn("long", (w) => 24 + (w - 24) * 1.5 / 12);
    check("a tapped long run bar says its week and km, run of planned", /^Week 2, 30 Nov · 13\.9 km run of 13 planned$/.test(await text(page, "#pg-long-read")) && await page.textContent("#pg-fitness .pg-picked") === "13.9", await text(page, "#pg-long-read"));
    await tapOn("long", (w) => w - 4);
    check("the race week is a bar of its own, not a gap", /^Week 12, 8 Feb · Half marathon, 21\.1 km$/.test(await text(page, "#pg-long-read")) && await page.locator("#pg-fitness .pg-plan.race").count() === 1, await text(page, "#pg-long-read"));
    if (SHOTS) await page.locator("#pg-fitness").screenshot({ path: path.join(SHOTS, "long-tapped.png") });
    check("Long runs: the plan's weeks, and the drift on steady ones", /Long runs are on plan: 14 km so far/.test(await text(page, "#pg-fitness")) && (await text(page, "#pg-drift")).startsWith("Cardiac drift: +4 bpm"), await text(page, "#pg-fitness"));
    // Clicked through the locator, which brings the chart into view first: the Fitness card below it was just in use.
    const bars = page.locator('.pg-chart[data-chart="volume"]');
    await bars.click({ position: { x: (await bars.boundingBox()).width / 2, y: 60 } });
    check("a tapped week says its km", /^Week of \d+ \w+ · [\d.]+ km run/.test(await text(page, "#pg-volume-read")), await text(page, "#pg-volume-read"));
    check("and shows it on top of its bar", (await text(page, "#pg-volume-read")).includes(` ${await page.textContent("#pg-volume .pg-picked")} km run`), await text(page, "#pg-volume-read"));
    if (SHOTS) await page.locator("#pg-volume").screenshot({ path: path.join(SHOTS, "bar-km-phone.png") });
    const wide1 = (await bars.boundingBox()).width;
    await bars.click({ position: { x: wide1 - 5, y: 60 } });
    check("this week keeps its planned km on top, not a second number", await page.locator("#pg-volume .pg-picked").count() === 0 && (await text(page, "#pg-volume-read")).startsWith("This week"), await text(page, "#pg-volume-read"));
    await page.click('[data-pg="recap"]');
    check("the month's recap opens", (await text(page, "#pg-recap-text")) === "202 km in 20 runs, longest 17 km. 49 km more than October.", await text(page, "#pg-recap-text"));

    const seen = events.filter((e) => e.name === "progress_seen").map((e) => e.properties);
    check("counted once as shown, with a yes or no for each section, and each Fitness tab by its word", seen.length === 3 && seen[0].action === "shown"
      && Object.entries(seen[0]).every(([k, v]) => k === "action" || (/^has_[a-z]+$/.test(k) && typeof v === "boolean")) && seen[0].has_confidence && !seen[0].has_estimate && !seen[0].has_strength
      && JSON.stringify(seen.slice(1)) === '[{"action":"fitness_tab","tab":"quality"},{"action":"fitness_tab","tab":"long"}]', seen);
    check("nothing is wider than the phone", !(await wide(page)));

    // The Longest run tile (Dec 30): the run's time and pace, a bar to the plan's longest long run, and a link to the run.
    const longest = await text(page, "#pg-tile-longest");
    const href = await page.getAttribute("#pg-tile-longest", "href");
    check("the longest run says its time and pace, and how far the plan builds", /\d+:\d\d(:\d\d)? · \d:\d\d\s\/km/.test(longest)
      && longest.includes(`Plan builds to ${FULL.plan.longRun.km} km in week ${FULL.plan.longRun.week}`) && await page.locator("#pg-tile-longest .pg-reach").count() === 1, longest);
    check("and opens its run, which goes back to Progress", /^#\/run\/\d+\?from=progress$/.test(href || ""), href);
    await page.click("#pg-tile-longest");
    await page.waitForFunction(() => location.hash.startsWith("#/run/"));
    check("with Progress still on", (await text(page, '#tabs a[aria-current="page"]')) === "Progress");
    await page.goto("http://localhost/app/#/progress");
    await page.waitForSelector("#pg-records");

    await page.click("#pg-goal");
    await page.waitForSelector(".confv1-how");
    check("its summary opens goal confidence, still under Progress", page.url().endsWith("#/confidence?from=progress") && (await text(page, '#tabs a[aria-current="page"]')) === "Progress");
    await page.click(".back");
    await page.waitForSelector("#pg-records");
    check("and back is Progress", page.url().endsWith("#/progress") && errors.length === 0, errors);
    await ctx.close();
  }

  for (const [at, light] of [["phone", true], ["desk", false], ["desk", true], ["small", false]]) {
    const { ctx, page, errors } = await open(browser, "#/progress?open=long", { at, light });
    await page.waitForSelector("#pg-records");
    await page.waitForSelector("#pg-goal .confv1-n");
    const name = `${at}${light ? ", light" : ""}`;
    check(`${name}: ?open=long opens the sections on Long runs`, await page.locator("#pg-more-volume").count() === 1 && await page.locator('#pg-fitness [data-key="long"][aria-pressed="true"]').count() === 1);
    check(`${name}: nothing runs off the side, and no error`, !(await wide(page)) && errors.length === 0, errors);
    if (at === "desk") check(`${name}: two columns, and Progress in the top bar`, await page.locator(".desk-plan > .pg-col").count() === 2 && (await page.locator("#topbar nav a").allInnerTexts()).join() === "Today,Plan,Progress,You"
      && (await text(page, '#topbar nav a[aria-current="page"]')) === "Progress");
    await shot(page, `progress-${at}${light ? "-light" : ""}`);
    if (at === "desk" && !light) {
      const before = await page.locator('[data-chart="volume"] svg').getAttribute("width");
      await page.setViewportSize({ width: 1100, height: 900 });
      await page.waitForFunction((w) => document.querySelector('[data-chart="volume"] svg').getAttribute("width") !== w, before);
      check("a window made narrower redraws the charts to fit", !(await wide(page)));
    }
    await ctx.close();
  }

  {
    const { ctx, page } = await open(browser, "#/progress", { miles: true, api: { progress: { ...FULL, week: DEEPER["pro, in miles, long history"].week } } });
    await page.waitForSelector("#pg-records");
    const said = await text(page, "#screen");
    check("miles: tiles, volume, records and headlines turn, and no km is left", said.includes("10.6 mi") && /s\/mi quicker/.test(said) && !/\d ?km\b|\/km\b/.test(said), said.match(/.{0,30}(\d ?km\b|\/km\b).{0,20}/));
    check("miles: the chart says so too", /^Weekly miles, /.test(await page.getAttribute('[data-chart="volume"]', "aria-label")));
    const bars = page.locator('.pg-chart[data-chart="volume"]');
    await bars.click({ position: { x: (await bars.boundingBox()).width / 2, y: 60 } });
    check("miles: so does the number on a tapped bar", (await text(page, "#pg-volume-read")).includes(` ${await page.textContent("#pg-volume .pg-picked")} mi run`), await text(page, "#pg-volume-read"));
    await ctx.close();
  }

  {
    const { ctx, page, events } = await open(browser, "#/progress", { api: { confidence: null } });
    await page.waitForSelector("#pg-garmin");
    check("no confidence answer: Garmin's own estimate stands in, named as Garmin's", (await text(page, "#pg-garmin")).includes("Garmin’s estimate") && await page.locator("#pg-goal").count() === 0);
    await page.waitForFunction(() => true);
    check("and it is counted so", events.some((e) => e.name === "progress_seen" && !e.properties.has_confidence && e.properties.has_estimate));
    await ctx.close();
  }

  {
    let let_go;
    const held = new Promise((r) => { let_go = r; });
    const { ctx, page } = await open(browser, "#/progress", { api: { progress: async (n) => { if (n === 1) { await held; return { error: "Garmin didn't answer. Try again in a moment." }; } return FULL; } } });
    await page.waitForSelector("#screen .skeleton");
    check("loading: the skeleton, under the Progress tab", (await text(page, '#tabs a[aria-current="page"]')) === "Progress");
    let_go();
    await page.waitForSelector("#retry");
    check("a failed read says why, with a way to try again", (await text(page, "#screen")).includes("Garmin didn't answer"));
    await page.click("#retry");
    await page.waitForSelector("#pg-records");
    check("and Try again draws it", true);
    await ctx.close();
  }

  {
    const none = { ...GOAL, state: "no_goal", race: null, score_said: null, band: "no_goal", band_said: "No goal race yet", estimate: null };
    const { ctx, page, errors } = await open(browser, "#/progress", { api: { progress: ANSWERS["nothing yet"], confidence: none } });
    await page.waitForSelector("#pg-empty");
    check("no runs yet says one line, and no chart", (await text(page, "#pg-empty")) === "Progress appears after your first synced runs." && await page.locator(".pg-chart").count() === 0 && !errors.length, errors);
    check("and lists what will appear, with nothing filled yet", (await page.locator("#pg-coming [data-coming]").evaluateAll((els) => els.map((e) => e.dataset.coming))).join() === "averages,easy,long,quality,recap"
      && await page.locator("#pg-coming i.on").count() === 0, await text(page, "#pg-coming"));
    await shot(page, "progress-empty");
    await ctx.close();
  }
  {
    const { ctx, page, errors } = await open(browser, "#/progress", { api: { progress: ANSWERS["three runs, no plan"] } });
    await page.waitForSelector("#pg-records");
    check("three runs: the longest one and this week, no trend, no plan strip, nothing invented", await page.locator("#pg-fitness, #pg-plan, #pg-load, #pg-recap").count() === 0 && await page.locator("#pg-volume").count() === 1 && !errors.length, errors);
    const soon = await text(page, "#pg-coming");
    check("and says what is still to come, how close it is, and what reps come from", soon.includes("1 of 4 weeks") && soon.includes("1 of 3 sessions of one kind") && soon.includes("from tempo and interval sessions")
      && soon.includes("January in a sentence, from 1 Feb.") && await page.locator("[data-coming=easy] i.on").count() === 1 && !(await wide(page)), soon);
    await shot(page, "progress-three-runs");
    await ctx.close();
  }
  {
    const { ctx, page, errors } = await open(browser, "#/progress?open=long", { api: { progress: ANSWERS["history, no plan"] } });
    await page.waitForSelector("#pg-records");
    check("no plan: the long runs go by date, with nothing said of a plan", (await text(page, "#pg-fitness")).includes("Your longest run in the last 12 weeks is 17 km.") && !/plan/i.test(await page.getAttribute('[data-chart="long"]', "aria-label")) && !errors.length, await text(page, "#pg-fitness"));
    await shot(page, "progress-no-plan");
    await ctx.close();
  }
  {
    // The new goal confidence answer (it has a version), which some accounts get: the same card in its own words, and its screen.
    const { ctx, page, errors } = await open(browser, "#/progress", { at: "small", api: { confidence: NEW_GOAL } });
    await page.waitForSelector("#pg-goal .conf-n");
    const said = await text(page, "#pg-goal");
    check("the new answer: the word, readiness, estimate, goal and gap", ["Building", "Readiness 56 of 100", "Estimate now", NEW_GOAL.estimate.said, "Your goal", "3:30", NEW_GOAL.gap.line].every((w) => said.includes(w)) && !(await wide(page)), said);
    await shot(page, "progress-new-goal");
    await page.click("#pg-goal");
    await page.waitForSelector("#conf-target, .conf-factors");
    check("its screen goes back to Progress, which stays on", (await text(page, "#screen .back")) === "Progress" && (await text(page, '#tabs a[aria-current="page"]')) === "Progress" && !errors.length, errors);
    await ctx.close();
  }
  {
    // The first look at a long history: past sessions are still being read, and what they add appears by itself.
    const done = ANSWERS["history, no plan"], early = JSON.parse(JSON.stringify(done));
    delete early.plan.progress.fitness.quality;
    Object.assign(early.plan.progress, { reading: 6, coming: [{ key: "quality", have: 0, need: 3, why: "reading" }] });
    const { ctx, page, asked, events, errors } = await open(browser, "#/progress", { api: { progress: (n) => (n === 1 ? early : done) } });
    await page.waitForSelector("#pg-coming");
    check("past sessions still being read: it says so", (await text(page, "#pg-coming")).includes("Reading your recent sessions now") && await page.locator("#pg-coming .pg-dots").count() === 0, await text(page, "#pg-coming"));
    await page.waitForSelector("#pg-coming", { state: "detached" });
    await page.waitForTimeout(9000);
    check("then they appear without a touch, it stops asking, and the visit is counted once", asked.filter((n) => n === "progress").length === 2 && /Quality/.test(await text(page, "#pg-fitness"))
      && events.filter((e) => JSON.stringify(e).includes("progress_seen")).length === 1 && !errors.length, { asked, errors });
    await ctx.close();
  }
  {
    const short = { ...FULL, runs: [], missing: ["runs"], plan: { ...FULL.plan, progress: {} } };
    const { ctx, page, errors } = await open(browser, "#/progress", { api: { progress: short } });
    await page.waitForSelector("#pg-problem");
    check("the runs not read: it says so, not that there are none, and the plan still shows", (await text(page, "#pg-problem")).startsWith("Your runs couldn’t be read") && await page.locator("#pg-plan").count() === 1 && await page.locator("#pg-empty").count() === 0 && !errors.length, errors);
    await ctx.close();
  }

  {
    // This week planned far over the last four: the warning, and with the Coach on, its question.
    const big = JSON.parse(JSON.stringify(FULL));
    big.plan.plan.calendar.find((w) => w.start === "2026-12-14").km = 90;
    const plain = await open(browser, "#/progress", { api: { progress: big } });
    await plain.page.waitForSelector("#pg-volume-line");
    check("a big step up is said in words, with no button when there is no Coach", /above your 4-week average/.test(await text(plain.page, "#pg-volume-line")) && await plain.page.locator("#pg-volume-line button").count() === 0, await text(plain.page, "#pg-volume-line"));
    await plain.ctx.close();
    const { ctx, page } = await open(browser, "#/progress", { api: { progress: big }, chat: true });
    await page.waitForSelector("#pg-volume-line [data-coach]");
    check("with the Coach: Ask the coach about this week, and Coach after Progress in the tabs", (await text(page, "#pg-volume-line [data-coach]")).includes("Ask the coach about this week") && (await page.locator("#tabs a").allInnerTexts()).join() === "Today,Plan,Progress,Coach,You");
    await ctx.close();
  }

  {
    const saved = [{ id: "w1", title: "Full body", date: "2026-12-15", startedAt: Date.parse("2026-12-15T18:00:00Z"), endedAt: Date.parse("2026-12-15T18:40:00Z"), elapsedMs: 2400000, feel: "right", note: "",
      exercises: [{ id: "e1", key: "goblet_squat", name: "Goblet Squat", load: "total", sets: [{ id: "s1", kg: 16, reps: 10, done: true }, { id: "s2", kg: 16, reps: 10, done: true }] }] }];
    const { ctx, page, errors } = await open(browser, "#/progress", { before: (p) => p.addInitScript((s) => localStorage.setItem("daash.strength.saved", JSON.stringify(s)), saved) });
    await page.waitForSelector("#screen .st-strength");
    const order = await page.evaluate(() => [...document.querySelectorAll("#screen > section")].map((e) => e.id || (e.querySelector("#pg-strength, .st-strength") || e.matches(".st-strength") ? "strength" : "tiles")));
    check("a strength workout logged here: the same card, between fitness and load", order.indexOf("strength") === order.indexOf("pg-fitness") + 1 && order.indexOf("strength") === order.indexOf("pg-load") - 1, order);
    await page.click('#screen .st-strength a[href*="workout"]');
    await page.waitForSelector(".back");
    check("a workout opened from it comes back to Progress", (await page.getAttribute(".back", "href")) === "#/progress" && (await text(page, '#tabs a[aria-current="page"]')) === "Progress" && !errors.length, errors);
    await ctx.close();
  }

  {
    const { ctx, page } = await open(browser, "#/you");
    await page.waitForSelector('[data-row="crew"]');
    const row = page.locator('[data-row="crew"]');
    check("not in a crew: a quiet Crew row", (await row.innerText()).replace(/\s+/g, " ") === "Crew Run with friends nearby" && await row.locator(".mini-btn").count() === 0, await row.innerText());
    await row.click();
    await page.waitForSelector("#screen .back");
    check("Crew is a page of You, with a way back", page.url().endsWith("#/crew") && (await text(page, '#tabs a[aria-current="page"]')) === "You" && (await page.getAttribute("#screen .back", "href")) === "#/you");
    await shot(page, "crew-under-you");
    await ctx.close();
    const next = await open(browser, "#/crew?week=next");
    await next.page.waitForSelector("#screen .back");
    check("an old link to next week's crew still opens it", next.asked.includes("crew") && (await text(next.page, '#tabs a[aria-current="page"]')) === "You");
    await next.ctx.close();
    const member = await open(browser, "#/you", { api: { you: MEMBER } });
    await member.page.waitForSelector('[data-row="crew"]');
    check("a member keeps their row", (await text(member.page, '[data-row="crew"]')).includes("Crew: Sunday crew") && (await text(member.page, '[data-row="crew"]')).includes("4 people"));
    await member.ctx.close();
  }

  {
    // Jan 1, on a Pixel: Progress drawn edge to edge under a lit Coach tab. Its answer came after Coach was tapped.
    let answer;
    const held = new Promise((ok) => { answer = ok; });
    const { ctx, page, errors } = await open(browser, "#/progress", { chat: true, api: {
      progress: async () => { await held; return FULL; }, chat: { messages: [], starters: ["Review my week"] } } });
    await page.waitForSelector("#screen .skeleton");
    await page.click("#tabs a[href='#/chat']");
    await page.waitForSelector("#chat-input");
    answer();
    await page.waitForTimeout(600);
    check("Coach tapped while Progress loads: Progress's late answer isn't drawn over it", await page.locator("#chat-input").count() === 1
      && (await text(page, "#screen h1")) === "Coach" && (await text(page, '#tabs a[aria-current="page"]')) === "Coach" && !errors.length, await text(page, "#screen"));
    await page.click("#tabs a[href='#/progress']");
    await page.waitForFunction(() => document.querySelector("#screen h1")?.innerText === "Progress");
    const left = await page.evaluate(() => document.querySelector("#screen h1").getBoundingClientRect().left);   // in one step: a redraw may replace it
    check("and back on Progress it's there, with its margins", left >= 16, String(left));
    await ctx.close();
  }

  await browser.close();
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
