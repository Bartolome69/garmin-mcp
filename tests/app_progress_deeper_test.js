// What Daash Pro adds to Progress on the web app, drawn from the server's own answers (tests/fixtures/progress_deeper.json):
// Free's locked rows and the one offer, the trial and Pro with everything open; a long history, a little and none; the range
// picker and the charts; miles; what is counted. That nobody loses anything that was on Progress before.
// Run: node tests/app_progress_deeper_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const read = (name) => JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures", name), "utf8"));
const { progress: ANSWERS, ...CASES } = read("progress_deeper.json");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? ` (${String(typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 500)})` : ""}`);
  if (!ok) failed += 1;
}
const answer = (name) => ({ ...ANSWERS[CASES[name].on], week: CASES[name].week, deeper: CASES[name].deeper, pro: CASES[name].pro });
const DEVICE = { phone: { width: 390, height: 844 }, small: { width: 320, height: 700 }, desk: { width: 1280, height: 900 } };

async function open(browser, name, { at = "phone", miles = false, progress = answer(name), light = false } = {}) {
  const ctx = await browser.newContext({ viewport: DEVICE[at], serviceWorkers: "block", colorScheme: light ? "light" : "dark", deviceScaleFactor: 2, locale: "en-GB", timezoneId: "Europe/London", reducedMotion: "reduce" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const events = [], errors = [];
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") { events.push(r.request().postDataJSON()); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: false } });
    const api = { "/app/api/progress": progress, "/app/api/confidence": CASES[name] && CASES[name].confidence }[u.pathname];
    if (u.pathname.startsWith("/app/api/")) return api ? r.fulfill({ json: api, headers: { "X-Daash-Units": miles ? "mi" : "km" } }) : r.fulfill({ status: 502, json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  page.setDefaultTimeout(8000);
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.setFixedTime(new Date("2027-01-02T09:00:00Z"));
  await page.goto("http://localhost/app/#/progress");
  await page.waitForSelector("#screen h1");
  await page.waitForTimeout(250);
  return { ctx, page, events, errors };
}
const text = (page, sel) => page.locator(sel).innerText();
const wide = (page) => page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
const ids = (page) => page.evaluate(() => [...document.querySelectorAll("#screen [id^=pg-], #screen .pg-tiles")].map((e) => e.id || "tiles").filter((id) => !/^pg-(pro|locked|steady|hint|[a-z]+-read)/.test(id)));
const shot = async (page, name) => {
  if (!SHOTS) return;
  await page.addStyleTag({ content: "#tabs { position: static !important; }" });
  await page.screenshot({ path: path.join(SHOTS, `${name}.png`), fullPage: true });
};
const through = async (page, sel) => { for (const el of await page.locator(sel).all()) { await el.scrollIntoViewIfNeeded(); await page.waitForTimeout(60); } };
const named = (events, name) => events.filter((e) => e.name === name).map((e) => e.properties);

(async () => {
  const browser = await chromium.launch();

  // -- every state: what is there, nothing off the side, no error
  let before;
  {
    const { ctx, page } = await open(browser, "free, long history", { progress: { ...ANSWERS["long history"], week: CASES["free, long history"].week } });
    before = await ids(page);
    check("someone Pro has nothing to do with: no section, badge or mention of it", await page.locator("[data-deeper], .pro-badge, #pg-pro").count() === 0 || await page.locator("[data-deeper], #pg-pro").count() === 0);
    check("this week against last week is there for everyone", /Distance\s*28\.1 km|Distance/.test(await text(page, "#pg-week")) && (await text(page, "#pg-week")).includes("last week"), await text(page, "#pg-week"));
    await ctx.close();
  }
  for (const name of Object.keys(CASES)) {
    const { ctx, page, errors } = await open(browser, name);
    const d = CASES[name].deeper, drawn = await page.locator("[data-deeper]").evaluateAll((els) => els.map((e) => e.dataset.deeper));
    check(`${name}: its sections, in order`, drawn.filter((k) => d.locked || k !== "fitness").join() === d.sections.map((s) => s.key).join() && !errors.length && !(await wide(page)), { drawn, errors });
    const free = name.startsWith("free"), left = before.filter((id) => !free || !["pg-recap", "pg-fitness", "pg-records"].includes(id)), now = await ids(page);
    if (name.endsWith("long history")) check(`${name}: ${free ? "what stays free is there, and fitness, the recap and the bests aren't" : "everything that was on Progress is still there"}`, now.join() === left.join(), { left, now });
    if (name.endsWith("long history")) check(`${name}: ${free ? 8 : 12} weeks of volume`, await page.locator('[data-chart="volume"] rect.pg-done').count() === (free ? 7 : 11) && await page.locator("#pg-tile-longest, #pg-tile-average").count() === 2, await page.locator('[data-chart="volume"] rect.pg-done').count());
    check(`${name}: how to use the charts is said once, over the first`, await page.evaluate(() => (document.querySelector("#screen").textContent.match(/(Tap|Click) (any|a|the) (chart|bar|line|dot)/g) || []).length <= 1
      && (!document.querySelector(".pg-read") || /Tap any chart/.test(document.querySelector(".pg-read").textContent))));
    check(`${name}: no chart without a line in it`, await page.evaluate(() => [...document.querySelectorAll(".pg-deeper .pg-chart")].every((c) => c.querySelector("rect.pg-done, circle"))));
    if (!name.includes("miles")) await shot(page, `web-${name.replace(", ", "-").replaceAll(" ", "-")}`);
    await ctx.close();
  }

  // -- Free
  {
    const { ctx, page, events } = await open(browser, "free, long history");
    const rows = await page.locator("#pg-locked-sections li").allInnerTexts(), locked = CASES["free, long history"].deeper.sections;
    check("Free: each row is its title, one line of their own and the badge", rows.length === 6 && rows.every((r, i) => r.includes(locked[i].title) && r.includes(locked[i].headline) && /pro/i.test(r)), rows);
    check("one lock each, and no grey bars", await page.locator("#pg-locked-sections .pro-lock svg").count() === 6 && await page.locator("#screen .skeleton").count() === 0);
    check("one offer under them, with the way to pay", await page.locator("#pg-pro").count() === 1 && (await text(page, "#pg-pro")).includes("See your full progress with Daash Pro") && await page.locator("#pg-pro [data-pro-plan]").count() === 1);
    await through(page, "[data-deeper], #pg-pro .pro-buy");
    await page.waitForTimeout(200);
    const seen = named(events, "progress_section_viewed");
    check("each row in view is counted once, as locked", seen.length === 6 && seen.every((e) => e.locked === true && Object.keys(e).length === 2), seen);
    check("the offer in view is a paywall seen on Progress", JSON.stringify(named(events, "pro_paywall_viewed")) === '[{"feature":"progress_all"}]', named(events, "pro_paywall_viewed"));
    await page.click('[data-deeper="records"]');
    await page.waitForSelector(".sheet .pro-card, [role=dialog] .pro-card");
    check("a tapped row opens the offer, counted with that section", named(events, "pro_paywall_viewed").at(-1).feature === "progress_records");
    const first = await page.evaluate(() => [...document.querySelectorAll(".pro-benefits li")].at(0).innerText);
    check("which starts with Progress", first.startsWith("Progress in full"), first);
    await ctx.close();
  }

  // -- Pro
  {
    const { ctx, page, events, errors } = await open(browser, "pro, long history");
    check("Pro: a badge on each section, no lock and no offer", await page.locator(".pg-deeper > section .pro-badge").count() === 5 && await page.locator(".pro-lock, #pg-pro").count() === 0);
    const trends = "#pg-pro-trends", bars = () => page.locator(`${trends} [data-chart="trend"] rect.pg-done, ${trends} [data-chart="trend"] rect.pg-now`).count();
    check("trends start at six months", (await text(page, `${trends} .pg-seg .on`)) === "6 months" && await bars() === 26, await bars());
    await page.click(`${trends} [data-key="12m"]`);
    check("twelve months is more of them", await bars() === 52, await bars());
    await page.click(`${trends} [data-key="all"]`);
    check("all time says what a bar is once they are more than a week each", (await text(page, trends)).includes("Each bar is the average of 2 weeks.") && await bars() === 28, await bars());
    check("a changed range is counted, by its word", JSON.stringify(named(events, "progress_range_changed")) === '[{"range":"12m"},{"range":"all"}]', named(events, "progress_range_changed"));
    await page.click(`${trends} [data-key="6m"]`);
    for (const [key, words] of [["long", "Your longest run was 21"], ["load", "Your load averaged"], ["km", "You averaged"]]) {
      await page.click(`${trends} [data-pg="trend"][data-key="${key}"]`);
      check(`${key}: its own headline and bars`, (await text(page, `${trends} .pg-say`)).startsWith(words) && await bars() === 26, await text(page, `${trends} .pg-say`));
    }
    const moved = [], top = (sel) => page.locator(sel).evaluate((el) => el.getBoundingClientRect().top + scrollY);
    for (const [name, card, want] of [["trend", trends, /^(Week of \d+ \w+|This week): [\d.]+ km$/], ["steady", trends, /^\w{3} \d{4}: \d:\d\d \/km$/], ["estimate", "#pg-pro-estimate", /^Week of \d+ \w+: \d:\d\d, score \d+$/]]) {
      const chart = page.locator(`${card} [data-chart="${name}"]`), was = await top(`${card} [data-chart="${name}"]`);
      for (const x of [60, 180, 300]) {
        await chart.click({ position: { x, y: 60 } });
        const said = await text(page, `#pg-${name === "estimate" ? "est" : name}-read`);
        if (!want.test(said) || Math.abs(await top(`${card} [data-chart="${name}"]`) - was) > 0.5) moved.push(`${name}: ${said}`);
      }
    }
    check("every chart can be tapped, and nothing moves", !moved.length, moved);
    check("the steady pace says at what heart rate", /at 140 bpm/.test(await text(page, "#pg-steady")));
    check("the estimate has the goal beside it", (await text(page, "#pg-pro-estimate")).includes("Goal 3:30") && await page.locator('#pg-pro-estimate .pg-target').count() === 1);
    const best = page.locator('[data-best="1k"]');
    check("a record links to its run, and a new one says so", (await best.getAttribute("href")) === "#/run/880032?from=progress" && /New/.test(await best.innerText()) && await page.locator(".pg-new").count() === 1, await best.innerText());
    check("three months of recaps, then all of them", await page.locator(".pg-month").count() === 3);
    await page.click('#pg-pro-recaps [data-pg="recaps"]');
    check("one for every finished month", await page.locator(".pg-month").count() === CASES["pro, long history"].deeper.sections.find((s) => s.key === "recaps").months.length);
    check("the balance of 4 and 12 weeks against the target", /Last 4 weeks[\s\S]*Easy \d+% · Long \d+% · Quality \d+%[\s\S]*Last 12 weeks[\s\S]*Target for a marathon/.test(await text(page, "#pg-pro-balance")), await text(page, "#pg-pro-balance"));
    await through(page, "[data-deeper]");
    const seen = named(events, "progress_section_viewed");
    check("counted once each, as open, however often it is redrawn", seen.length === 6 && new Set(seen.map((e) => e.section)).size === 6 && seen.every((e) => e.locked === false) && !named(events, "pro_paywall_viewed").length, seen);
    check("no gradient in it, and no error", await page.evaluate(() => [...document.querySelectorAll(".pg-deeper *")].every((e) => !getComputedStyle(e).backgroundImage.includes("gradient"))) && !errors.length, errors);
    await ctx.close();
  }
  for (const [at, light] of [["small", false], ["desk", false], ["desk", true]]) for (const name of ["pro, long history", "free, long history"]) {
    const { ctx, page, errors } = await open(browser, name, { at, light });
    check(`${name}, ${at}${light ? ", light" : ""}: nothing off the side`, !(await wide(page)) && !errors.length, errors);
    if (at === "desk" && !light) await shot(page, `web-desk-${name.replace(", ", "-").replaceAll(" ", "-")}`);
    await ctx.close();
  }
  {
    const { ctx, page } = await open(browser, "pro, in miles, long history", { miles: true });
    const said = await text(page, ".pg-deeper");
    check("miles: everywhere, and no km left", /\d mi\b/.test(said) && /s\/mi/.test(said) && !/\d ?km\b|\/km\b/.test(said), said.match(/.{0,30}(\d ?km\b|\/km\b).{0,20}/));
    await ctx.close();
    const free = await open(browser, "free, in miles, long history", { miles: true });
    check("miles on Free's lines too", /s\/mi faster/.test(await text(free.page, "#pg-locked-sections")));
    await free.ctx.close();
  }

  // -- nothing is worked out here: what is drawn is what was sent, word for word
  {
    const { ctx, page } = await open(browser, "pro, long history"), s = Object.fromEntries(CASES["pro, long history"].deeper.sections.map((x) => [x.key, x]));
    const said = (await page.locator(".pg-deeper").textContent()), sent = [s.trends.views["6m"].km.headline, s.trends.pace.line, s.trends.pace.note, s.estimate.line, s.records.note,
      ...s.records.rows.flatMap((r) => [r.value, r.when]), ...s.recaps.months.slice(0, 3).map((m) => m.text), ...[...s.balance.rows, s.balance.target].map((r) => r.words), s.balance.note];
    check("every line of it is the server's", sent.every((x) => said.includes(x)), sent.filter((x) => !said.includes(x)));
    await ctx.close();
  }

  // -- not enough of it yet, and a Garmin CSV
  {
    const d = answer("pro, little history");
    d.deeper = { ...d.deeper,
      hint: { text: "Your trends fill in as you run.", link: { label: "Import older runs with a Garmin CSV", href: "https://example.test/history" } } };
    const { ctx, page } = await open(browser, "pro, little history", { progress: d });
    check("fewer than three estimates: when it appears, and no chart", (await text(page, "#pg-pro-estimate")).includes("Your trend appears after 3 weeks of running.") && await page.locator("#pg-pro-estimate .pg-chart").count() === 0);
    check("little history: what fills it in, and the way to import", (await text(page, "#pg-hint")) === "Your trends fill in as you run. Import older runs with a Garmin CSV" && (await page.getAttribute("#pg-hint a", "href")) === "https://example.test/history", await text(page, "#pg-hint"));
    await ctx.close();
  }
  await browser.close();
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
