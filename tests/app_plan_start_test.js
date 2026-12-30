// The plan builder's start date (Dec 25), in a real browser against a mocked API: the days step and the
// preview say when the plan starts, another Monday can be picked on either, the pick goes to the server with
// the answers (and is what's sent), and a pick the plan can no longer have goes back to the soonest.
// Invented examples only.  Run: node tests/app_plan_start_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const OPTIONS = [["2026-12-28", "Mon 28 Dec", "12 weeks, to 21 Mar"], ["2027-01-04", "Mon 4 Jan", "11 weeks, to 21 Mar"], ["2027-01-11", "Mon 11 Jan", "10 weeks, to 21 Mar"]]
  .map(([date, said, note]) => ({ date, said, note }));
const RACE = { id: "g0", key: "k", name: "Spring Half", date: "2027-03-21", km: 21.1, meta: "Half marathon", tier: "A" };
const INPUTS = { avg_km: 30, longest_km: 14, bars: [{ l: "30 NOV", v: 30 }], days: 4, level: "regular", level_line: "Most weeks", races: [RACE],
  usual_days: [1, 3, 5, 6], long_day: 6, starts: "2026-12-28", window: { from: "2026-12-28", to: "2027-07-23" }, today: "2026-12-25", assistant: "Claude" };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); localStorage.setItem("daash.adult", "yes"); });
  const seen = { asks: [], sends: [], events: [], drop: false, over: {}, inputs: {} };
  const preview = (o) => ({ title: "Your half plan", sub: `${o.note.replace(", to", " ·")}`, weeks: Array.from({ length: parseInt(o.note, 10) }, (_, k) => ({ n: k + 1, starts: o.date, phase: "Base", km: 30, dates: "", month: "JAN", race: null, sessions: [] })),
    peak_week: 1, peak_km: 30, start_km: 30, now_km: 30, phases: [{ label: "BASE", weeks: 1 }], whys: [], checks: [], count: 4 });
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url()), body = r.request().postData(), units = { "X-Daash-Units": "km" };
    if (u.pathname === "/app/api/build") return r.fulfill({ json: { ...INPUTS, ...seen.inputs }, headers: units });
    if (u.pathname === "/app/api/build/plan") {
      const b = JSON.parse(body); seen.asks.push(b);
      const o = (!seen.drop && OPTIONS.find((x) => x.date === b.answers.start)) || OPTIONS[0];
      return r.fulfill({ json: { faster_ok: true, start: { ...o, options: OPTIONS }, replacing: null, amounts: [{ id: "build", t: "Build steadily", d: "", peak: 45 }],
        ...(b.preview ? { preview: preview(o) } : {}), ...(b.preview ? seen.over : {}) }, headers: units });
    }
    if (u.pathname === "/app/api/build/send") {
      if (body) seen.sends.push(JSON.parse(body));
      return r.fulfill({ json: { state: "sending", sent: 0, total: 4, weeks: 11 }, headers: units });
    }
    if (u.pathname === "/app/api/event") { seen.events.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const card = page.locator('[data-b="start"]');
  const pick = async (said) => { await card.click(); await page.locator(".b-starts [data-start]", { hasText: said }).click(); };

  await page.goto("http://daash.test/app/#/build/3");
  await card.waitFor();
  check("the days step says when the plan starts", /Starts Mon 28 Dec/.test(await card.innerText()), await card.innerText());
  await card.click();
  const on = page.locator('.b-starts [aria-checked="true"]');
  check("the sheet offers each Monday, with the soonest chosen", await page.locator(".b-starts [data-start]").count() === 3 && /28 Dec/.test(await on.innerText()));
  check("and says which is soonest", /SOONEST/.test(await on.innerText()));
  await page.keyboard.press("Escape");
  await pick("Mon 4 Jan");
  await page.waitForFunction(() => /Mon 4 Jan/.test(document.querySelector('[data-b="start"]')?.innerText || ""));
  check("a picked Monday shows at once, with the weeks left", /11 weeks/.test(await card.innerText()), await card.innerText());
  await page.waitForTimeout(600);
  check("and goes to the server with the answers", seen.asks.at(-1).answers.start === "2027-01-04", JSON.stringify(seen.asks.at(-1).answers));

  await page.evaluate(() => { location.hash = "#/build/7"; });
  await page.locator(".b-chart").waitFor();
  check("the preview says it too", /Starts Mon 4 Jan/.test(await card.innerText()), await card.innerText());
  await pick("Mon 11 Jan");
  await page.locator(".b-chart").waitFor();
  check("and can change it", /Mon 11 Jan/.test(await card.innerText()) && seen.asks.some((x) => x.preview && x.answers.start === "2027-01-11"));
  const does = page.locator("#b-does");
  check("the last button says what it does: how long, where and from when", await does.innerText() === "This adds a 10-week plan to your Garmin from Mon 11 Jan.", await does.innerText());
  check("and a screen reader hears it with the button", await page.locator('[data-b="send"]').getAttribute("aria-describedby") === "b-does");
  check("someone who plans with an AI assistant is told they can stop here", /AI assistant.*don't need to finish this setup/s.test(await page.locator(".b-assist").innerText()));
  await page.locator('[data-b="send"]').click();
  await page.waitForTimeout(300);
  check("the plan is sent with the picked start", seen.sends[0]?.answers.start === "2027-01-11", JSON.stringify(seen.sends[0]));
  check("a pick is counted by how many weeks later, never the date",
    seen.events.some((e) => e.name === "build_action" && e.properties?.action === "start" && e.properties.weeks === 2) && !JSON.stringify(seen.events).includes("2027-"), JSON.stringify(seen.events));

  seen.drop = true;
  await page.goto("http://daash.test/app/?again#/build/3");
  await page.waitForFunction(() => /Mon 28 Dec/.test(document.querySelector('[data-b="start"]')?.innerText || ""));
  const kept = await page.evaluate(() => JSON.parse(localStorage.getItem("daash.build")).answers.start);
  check("a pick the plan can't have any more goes back to the soonest", kept === null, kept);
  await page.evaluate(() => { location.hash = "#/build/1"; });
  await page.locator('[data-b="next1"]').waitFor();
  check("the first step tells them too", await page.locator(".b-assist").count() === 1);

  // Dec 30: from "Change this plan", and with runs from another app on the same days.
  seen.drop = false;
  seen.over = { replacing: { count: 24, from: "Mon 4 Jan" } };
  await page.goto("http://daash.test/app/?replace#/build?replace=1");
  await page.locator('[data-b="next1"]').waitFor();
  await page.evaluate(() => { location.hash = "#/build/7"; });
  await does.waitFor();
  check("in place of a plan, it says so and from when", await does.innerText() === "This replaces your upcoming plan workouts from Mon 4 Jan with a 12-week plan.", await does.innerText());
  check("and the button says the same", /Replace my plan/.test(await page.locator('[data-b="send"]').innerText()));
  seen.over = { replacing: null, elsewhere: { count: 3, first: "Tue 5 Jan, Easy" } };
  await page.goto("http://daash.test/app/?other#/build/7");
  await does.waitFor();
  check("with none of its workouts left to take off, it adds", (await does.innerText()).startsWith("This adds a 12-week plan to your Garmin from "), await does.innerText());
  await page.locator('[data-b="existing"][data-v="replace"]').click();
  check("runs from elsewhere it will take off are in it", (await does.innerText()).endsWith("It also takes off the 3 runs already on those days."), await does.innerText());
  const fits = () => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
  if (process.env.SHOTS) await page.screenshot({ path: `${process.env.SHOTS}/send-line.png` });
  check("nothing runs off the side", await fits());
  await page.evaluate(() => localStorage.setItem("daash.src", "Intervals.icu"));
  seen.over = {};
  seen.inputs = { source_name: "Intervals.icu" };
  await page.goto("http://daash.test/app/?icu#/build/7");
  await does.waitFor();
  check("without a Garmin, it names the calendar it goes on", (await does.innerText()).includes("to your Intervals.icu calendar from "), await does.innerText());

  check("no page errors", !errors.length, errors.join(" | "));
  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
