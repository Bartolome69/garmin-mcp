// The coach's take on a run in the PWA (Dec 18), in a real browser against a mocked API: inside Today's Done today
// card (the run's row, then the take led by "Coach’s take", no heading of its own, How did that feel? and Ask the coach about this run, one
// card), and at the top of the run's page with the same words. Coach on only. The words are the server's for every
// run-detail fixture (tests/fixtures/run_detail/takes.json, from garmin_mcp/run_take.py), the same the native app draws.
// Run: node tests/app_run_take_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const FIX = path.join(__dirname, "fixtures", "run_detail");
const TAKES = JSON.parse(fs.readFileSync(path.join(FIX, "takes.json"), "utf8"));
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}
const said = (t) => (t || "").trim().replace(/^Coach’s take · /, "");
const runOf = (name) => {
  const d = JSON.parse(fs.readFileSync(path.join(FIX, `${name}.expected.json`), "utf8"));
  return { ...d, take: TAKES[name], coach: { text: `How did my run (${d.name}) go against the plan?`, context: { activity_id: d.activity_id } } };
};
const TODAY = (run) => ({
  today: "2026-12-17", kicker: "THU 17 DEC · WEEK 7 OF 25 · BASE", headline: "London in 128 days",
  done_today: { activity_id: run.activity_id, colour: "easy", at: "06:30", line: "12km easy · 12.0 km at 5:06 /km" },
  next: { date: "2026-12-18", kicker: "NEXT · TOMORROW", colour: "easy", type_label: "Easy", name: "9km run club easy", on_watch: true, schedule_id: 7,
    stats: [{ v: "9", u: "km", l: "distance" }, { v: "47", u: "min", l: "about" }], segments: [{ w: 1, h: 10, colour: "easy", label: "Easy" }] },
});

async function open(browser, { chat = true, run }) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block", colorScheme: "dark" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const seen = { feels: [] };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/features") return r.fulfill({ json: chat ? { chat: true } : {} });
    if (u.pathname === "/app/api/today") return r.fulfill({ json: TODAY(run) });
    if (u.pathname === `/app/api/run/${run.activity_id}`) return r.fulfill({ json: chat ? run : { ...run, coach: undefined, take: undefined } });
    if (u.pathname === "/app/api/chat/feel" && r.request().method() === "GET") return r.fulfill({ json: { feel: { activity_id: run.activity_id, level: null, note: null } } });
    if (u.pathname === "/app/api/chat/feel") {
      const b = JSON.parse(r.request().postData());
      seen.feels.push(b);
      return r.fulfill({ json: { ok: true, feel: { activity_id: b.activity_id, level: b.level, note: b.note || null } } });
    }
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  return { ctx, page, seen, errors };
}

(async () => {
  const browser = await chromium.launch();

  console.log("the take on Today, inside the Done today card");
  {
    const run = runOf("easy_run");
    const { ctx, page, seen, errors } = await open(browser, { run });
    await page.goto("http://localhost/app/#/today");
    await page.waitForSelector(".done-unit .take-text", { timeout: 15000 });
    await page.waitForTimeout(400);
    check("the take is the server's words", said(await page.textContent(".done-unit .take-text")) === TAKES.easy_run, await page.textContent(".done-unit .take-text"));
    check("one card: the run's row, then the take", await page.evaluate(() => {
      const unit = document.querySelector(".done-unit");
      return !!unit.querySelector("a.row-button[href^='#/run/']") && !!unit.querySelector("[data-take]") && document.querySelectorAll(".done-unit").length === 1;
    }));
    check("led by Coach’s take, with no heading of its own", (await page.textContent(".done-unit .take-text b")) === "Coach’s take" && !/how it went/i.test(await page.textContent(".done-unit")));
    check("never the distance and pace the row already shows", !/12\.0 km|5:06/.test(await page.textContent(".done-unit .take-text")));
    check("Ask the coach about this run is in the card, with the run's question",
      (await page.getAttribute(".done-unit [data-coach]", "data-coach")) === run.coach.text && /Ask the coach about this run/.test(await page.textContent(".done-unit [data-coach]")));
    check("the card comes before the next session", await page.evaluate(() => !!(document.querySelector(".done-unit").compareDocumentPosition(document.querySelector("[aria-label='Next session']")) & Node.DOCUMENT_POSITION_FOLLOWING)));
    check("How did that feel? is in the card", (await page.$(".done-unit [data-feel-level]")) !== null);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "pwa-today-after.png") });
    await page.click('.done-unit [data-feel-level="ok"]');
    await page.waitForSelector(".done-unit [data-feel-change]");
    check("one tap folds the question to a line, with no box and no Save", /Felt OK/.test(await page.textContent(".done-unit .feel"))
      && (await page.$(".done-unit [data-feel-level], .done-unit [data-feel-note], .done-unit [data-feel-save]")) === null);
    if (SHOTS) await page.screenshot({ path: path.join(SHOTS, "pwa-today-felt.png") });
    check("choosing a level keeps the take's words", said(await page.textContent(".done-unit .take-text")) === TAKES.easy_run);
    check("saved with the run, where run", JSON.stringify(seen.feels[0]) === JSON.stringify({ activity_id: run.activity_id, level: "ok", where: "run" }), JSON.stringify(seen.feels));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("Today with nothing worth saying, and after a swim or a ride");
  for (const [what, extra] of [["run", {}], ["swim", { sport: "swim" }], ["session", { sport: "yoga" }], ["ride", { ride: true }]]) {
    const { ctx, page, errors } = await open(browser, { run: { ...runOf("easy_run"), take: undefined, ...extra } });
    await page.goto("http://localhost/app/#/today");
    await page.waitForSelector(".done-unit [data-coach]", { timeout: 15000 });
    const called = what === "run" ? "run" : "activity";
    check(`${what}: no take line, and Ask the coach about this ${called}`, (await page.$(".take-text")) === null
      && (await page.textContent(".done-unit [data-coach]")).includes(`Ask the coach about this ${called}`), await page.textContent(".done-unit"));
    check(`${what}: no page threw an error`, !errors.length, errors);
    await ctx.close();
  }

  console.log("Today with the Coach off");
  {
    const run = runOf("easy_run");
    const { ctx, page, errors } = await open(browser, { chat: false, run });
    await page.goto("http://localhost/app/#/today");
    await page.waitForSelector("a.row-button[href^='#/run/']", { timeout: 15000 });
    await page.waitForTimeout(400);
    check("the Done today row as before, no take", (await page.$(".done-unit")) === null && (await page.$("[data-take]")) === null);
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("the take at the top of the run's page, the same words for every fixture");
  for (const name of Object.keys(TAKES)) {
    if (!fs.existsSync(path.join(FIX, `${name}.expected.json`))) continue;
    const run = runOf(name);
    const { ctx, page, errors } = await open(browser, { run });
    await page.goto(`http://localhost/app/#/run/${run.activity_id}?from=today`);
    await page.waitForSelector(".verdict", { timeout: 15000 });
    await page.waitForTimeout(300);
    // Option C (Dec 19): the take is the verdict's second line, no label; #run-feel holds How did that feel? and the button.
    const text = await page.$eval(".run-take-line", (el) => el.textContent).catch(() => "(no take)");
    check(`${name}: the server's words`, said(text) === TAKES[name], text);
    check(`${name}: the verdict\'s second line, then Ask the coach, before the stats`, await page.evaluate(() => {
      const take = document.querySelector("#run-feel");
      const verdict = document.querySelector(".verdict");
      if (!(verdict.nextElementSibling && verdict.nextElementSibling.matches(".run-take-line"))) return false;
      const after = (a, b) => !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
      return after(verdict, take) && !!take.querySelector("[data-coach]") && document.querySelectorAll("[data-coach]").length === 1;
    }));
    // Dec 19: Open in Claude sits beside Ask the coach (or, wrapped, starts at the button's left edge), never centred under it.
    const lined = await page.evaluate(() => {
      const b = document.querySelector("#run-feel [data-coach]")?.getBoundingClientRect();
      const o = document.querySelector("#run-feel .ask-open")?.getBoundingClientRect();
      if (!b || !o) return "no open link";
      const beside = o.left >= b.right && Math.abs((o.top + o.bottom) / 2 - (b.top + b.bottom) / 2) < 2;
      const under = o.top >= b.bottom && Math.abs(o.left - b.left) < 1;
      return beside || under ? true : JSON.stringify({ b, o });
    });
    check(`${name}: Open in Claude lines up with Ask the coach`, lined === true, lined);
    if (SHOTS && name === "sharpener_4x1km") await page.screenshot({ path: path.join(SHOTS, "pwa-run-after.png") });
    check(`${name}: no page threw an error`, !errors.length, errors);
    await ctx.close();
  }

  console.log("the run's page with the Coach off");
  {
    const run = runOf("easy_run");
    const { ctx, page } = await open(browser, { chat: false, run });
    await page.goto(`http://localhost/app/#/run/${run.activity_id}?from=today`);
    await page.waitForSelector(".verdict", { timeout: 15000 });
    check("no take and no feel form", (await page.$("[data-take]")) === null && (await page.$("#run-feel")) === null);
    await ctx.close();
  }

  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
