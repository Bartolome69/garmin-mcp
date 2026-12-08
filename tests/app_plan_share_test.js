// Sharing a session from its row in Plan (Dec 7), now that Today has no "Share tomorrow's run".
// A row still to come carries the small share icon; a done or missed one does not. The icon opens the
// same share sheet, without following the row's link, and is counted as share_session, source plan_row.
//
// The app is the real server with the marketing screenshots' made-up athlete (scripts/marketing-shots),
// on its fixed Wednesday: Monday missed, Tuesday done, today and three more sessions ahead.
//
// Run: node tests/app_plan_share_test.js   (needs the playwright package, Chromium, and time-machine in .venv)

const fs = require("fs");
const path = require("path");
const { spawn } = require("child_process");
const { chromium } = require("playwright");

const ROOT = path.join(__dirname, "..");
const PYTHON = process.env.PYTHON || (fs.existsSync(path.join(ROOT, ".venv", "bin", "python")) ? path.join(ROOT, ".venv", "bin", "python") : "python3");
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

function startServer() {
  return new Promise((resolve, reject) => {
    const child = spawn(PYTHON, [path.join(ROOT, "scripts", "marketing-shots", "server.py")], { cwd: ROOT, env: { ...process.env, PORT: "8793" } });
    let seen = "";
    const timer = setTimeout(() => reject(new Error("the server did not start:\n" + seen)), 60000);
    const read = (chunk) => { seen += chunk; const found = seen.match(/READY (\S+)/); if (found) { clearTimeout(timer); resolve({ child, url: found[1] }); } };
    child.stdout.on("data", read); child.stderr.on("data", read);
  });
}

// "READY" is printed just before the server starts listening, so wait until it answers.
async function listening(url) {
  for (let i = 0; i < 100; i += 1) {
    try { await fetch(url.split("#")[0]); return; } catch (e) { await new Promise((r) => setTimeout(r, 200)); }
  }
  throw new Error("the server never answered at " + url);
}

(async () => {
  const { child, url } = await startServer();
  await listening(url);
  const browser = await chromium.launch();
  try {
    const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, serviceWorkers: "block", timezoneId: "Europe/London" });
    const page = await ctx.newPage();
    const errors = [], events = [];
    page.on("pageerror", (e) => errors.push(e.message));
    page.on("request", (r) => { if (r.method() === "POST" && r.url().endsWith("/app/api/event")) events.push(JSON.parse(r.postData() || "{}")); });
    await page.clock.install({ time: new Date("2027-02-03T07:40:00Z") });
    await page.goto(url);
    await page.waitForTimeout(1500);
    await page.goto(url.split("#")[0] + "#/plan");
    await page.reload();
    await page.waitForSelector(".plan-row", { timeout: 15000 });
    await page.waitForTimeout(1200);

    const rows = await page.$$eval(".plan-row", (xs) => xs.map((x) => ({ date: x.dataset.date, name: x.dataset.name, icon: !!x.querySelector('[data-share="plan_row"]') })));
    const by = Object.fromEntries(rows.map((r) => [r.date, r]));
    check("this week's six sessions are all there", rows.filter((r) => r.name).length === 6, JSON.stringify(rows));
    check("a missed session and a finished run have no share icon", by["2027-02-01"].icon === false && by["2027-02-02"].icon === false, JSON.stringify(rows));
    check("today's session and each one still to come has it, tomorrow's among them",
      ["2027-02-03", "2027-02-04", "2027-02-06", "2027-02-07"].every((d) => by[d] && by[d].icon), JSON.stringify(rows));
    const icon = page.locator('.plan-row[data-date="2027-02-04"] [data-share="plan_row"]');
    check("it is named Share this session", (await icon.getAttribute("aria-label")) === "Share this session" && (await icon.getAttribute("role")) === "button");
    const box = await icon.boundingBox(), glyph = await icon.locator("svg").boundingBox();
    check("a 20 px glyph in a 44 px target", box.width >= 44 && box.height >= 44 && Math.round(glyph.width) === 20, JSON.stringify([box, glyph]));
    check("nothing scrolls sideways", await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await icon.click();
    await page.waitForSelector("#share-img", { timeout: 15000 });
    check("tapping it opens the share sheet for that session, and does not open the session",
      /Share this session/.test(await page.textContent("#sheet")) && /#\/plan$/.test(page.url()), page.url());
    await page.waitForSelector("#share-go", { timeout: 15000 });
    await page.click("#share-go");
    await page.waitForTimeout(800);
    const shared = events.filter((e) => e.name === "share_session").map((e) => e.properties);
    check("it is counted as share_session with source plan_row",
      shared.length === 1 && shared[0].source === "plan_row" && !("where" in shared[0]), JSON.stringify(shared));
    check("no page threw an error", errors.length === 0, errors.join("; "));
    await ctx.close();
  } finally {
    await browser.close();
    child.kill();
  }
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
