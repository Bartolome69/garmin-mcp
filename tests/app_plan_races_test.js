// The plan builder's races step (Dec 30), in a real browser against a mocked API: a race can be taken out of the
// plan (and put back), the plan is then asked for without it, and the same race can't be added twice.
// Invented examples only.  Run: node tests/app_plan_races_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const RACES = [{ id: "g0", key: "k0", name: "Spring Half", date: "2027-03-21", km: 21.1, meta: "Half marathon", tier: "A" },
  { id: "g1", key: "k1", name: "Autumn Marathon", date: "2027-10-10", km: 42.2, meta: "Marathon", tier: "C" }];
const INPUTS = { avg_km: 30, longest_km: 14, bars: [{ l: "30 NOV", v: 30 }], days: 4, level: "regular", level_line: "Most weeks", races: RACES,
  usual_days: [1, 3, 5, 6], long_day: 6, starts: "2026-12-28", window: { from: "2026-12-28", to: "2027-07-23" }, today: "2026-12-25", assistant: "Claude" };

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const seen = { asks: [], events: [] };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url()), body = r.request().postData(), units = { "X-Daash-Units": "km" };
    if (u.pathname === "/app/api/build") return r.fulfill({ json: INPUTS, headers: units });
    if (u.pathname === "/app/api/build/plan") { seen.asks.push(JSON.parse(body)); return r.fulfill({ json: { faster_ok: true, chips: ["1:35", "1:40"], start: null, replacing: null }, headers: units }); }
    if (u.pathname === "/app/api/event") { seen.events.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const shot = (name) => (SHOTS ? page.screenshot({ path: path.join(SHOTS, `${name}.png`) }) : null);
  const names = () => page.locator(".b-race-name").allInnerTexts();
  const add = async (name, date) => {
    await page.locator('[data-b="addRace"]').click();
    await page.locator("#race-name").fill(name);
    await page.locator("#race-date").fill(date);
    await page.locator("[data-save]").click();
  };

  await page.goto("http://daash.test/app/#/build/2");
  await page.locator(".b-race").first().waitFor();
  await add("City 10K", "2027-02-07");
  await page.waitForFunction(() => document.querySelectorAll(".b-race").length === 3);
  await shot("web-races");
  const fits = await page.evaluate(() => [...document.querySelectorAll(".b-race")].every((row) => {
    const box = row.getBoundingClientRect();
    return box.right <= innerWidth && [...row.querySelectorAll("button")].every((b) => { const x = b.getBoundingClientRect(); return x.right <= box.right + 6 && x.width >= 40 && x.height >= 40; })
      && row.querySelector(".b-race-name").getBoundingClientRect().width > 60;
  }));
  check("every race has a cross that fits beside its name, on a phone", fits && await page.locator(".b-race-x").count() === 3);

  await add("  city  10k ", "2027-02-07");
  await page.waitForTimeout(200);
  check("the same race again is refused, however it's typed", /already in your races/.test(await page.locator("body").innerText()) && await page.locator("#race-name").count() === 1);
  await page.locator("#race-date").fill("2027-02-14");
  await page.locator("[data-save]").click();
  await page.waitForFunction(() => document.querySelectorAll(".b-race").length === 4);
  check("the same name on another day is another race", (await names()).length === 4, String(await names()));
  await page.getByRole("button", { name: "Remove city 10k, 14 Feb" }).click();

  check("a race made a fun run for sitting too close to it is a B race again", await page.locator('.b-race [data-b="tier"][data-v="B"][aria-checked="true"]').count() === 1);

  await page.locator('[data-b="goal"][data-v="1:35"]').click();
  await page.getByRole("button", { name: "Remove Spring Half, 21 Mar" }).click();
  await page.waitForTimeout(500);
  await shot("web-race-removed");
  check("a race taken out leaves the list, and it says the calendar keeps it", !(await names()).includes("Spring Half")
    && /Spring Half is out of this plan\. It stays on/.test(await page.locator(".b-removed").innerText()), await page.locator(".b-removed").innerText());
  const without = seen.asks.at(-1).answers;
  check("the plan is asked for without it or its goal time", !JSON.stringify(without.races).includes("Spring Half") && without.goal_time === null, JSON.stringify(without));
  await page.locator('[data-b="restoreRace"]').click();
  await page.waitForTimeout(500);
  // From what is kept on the phone: these answers were asked about before, so the server isn't asked again.
  const back = await page.evaluate(() => JSON.parse(localStorage.getItem("daash.build")).answers);
  check("Put it back brings it back as the goal, with its time", back.races.some((r) => r.name === "Spring Half" && r.tier === "A") && back.goal_time === "1:35", JSON.stringify(back));
  check("a race out of reach can be taken out too", await page.getByRole("button", { name: "Remove Autumn Marathon, 10 Oct" }).count() === 1);

  await page.getByRole("button", { name: "Remove Spring Half, 21 Mar" }).click();
  await page.reload();
  await page.locator(".b-race").first().waitFor();
  check("a race taken out stays out when the setup is picked up again", !(await names()).includes("Spring Half"), String(await names()));
  check("what's counted never names a race", seen.events.some((e) => e.properties?.action === "remove race") && !/City 10K|Spring Half/i.test(JSON.stringify(seen.events)), JSON.stringify(seen.events));
  check("no page errors", !errors.length, errors.join(" | "));
  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
