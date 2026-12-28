// The web app's workout builder (Dec 9), in a real browser against a mocked API: Plan's New workout opens
// a step editor, Send to watch posts one add to /app/api/v1/watch/ops with the workout as daash.workout.v1,
// a problem is said before anything is sent, and a refusal from the server is said in the sheet. A workout
// the Coach proposed opens in the same editor from its card's Edit first, goes with what was changed, and
// the card is settled with chat/action {decision: "applied"} (never "confirm", which would send it twice).
// Distances and paces are typed in the person's unit and sent in km. Invented examples only.
// Run: node tests/app_builder_test.js  (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium, devices } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = path.join(__dirname, "..", "garmin-screens");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const pad = (n) => String(n).padStart(2, "0");
const day = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; };

const COACH_WORKOUT = { schema: "daash.workout.v1", name: "6 × 800 m", sport: "running", steps: [
  { type: "warmup", distance_meters: 2000, open: true },
  { type: "repeat", times: 6, steps: [{ type: "interval", distance_meters: 800, pace: ["3:50", "4:00"] }, { type: "recovery", duration_seconds: 90, note: "Walk" }] },
  { type: "cooldown", distance_meters: 1500, hr: { max: 150 } }] };

async function open(browser, { miles = false, plan = { empty: true, build: true }, history = [], ops = null } = {}) {
  const ctx = await browser.newContext({ ...devices["iPhone 13"], serviceWorkers: "block" });
  await ctx.addInitScript((mi) => {
    localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y");
    if (mi) localStorage.setItem("daash-miles", "1");
  }, miles);
  const seen = { ops: [], actions: [], events: [] };
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    const body = r.request().postData();
    const units = { "X-Daash-Units": miles ? "mi" : "km" };
    if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: true } });
    if (u.pathname === "/app/api/chat") return r.fulfill({ json: { messages: history, starters: [] } });
    if (u.pathname === "/app/api/plan") return r.fulfill({ json: plan, headers: units });
    if (u.pathname === "/app/api/v1/watch/ops") {
      const b = JSON.parse(body);
      seen.ops.push(b);
      return r.fulfill({ json: ops ? ops(seen.ops.length, b) : { synced: false }, headers: units });
    }
    if (u.pathname === "/app/api/chat/action") {
      const b = JSON.parse(body);
      seen.actions.push(b);
      return r.fulfill({ json: { id: b.id, status: "done", message: "Sent from the app: 6 × 800 m on Thursday.", refresh: true } });
    }
    if (u.pathname === "/app/api/event") { seen.events.push(JSON.parse(body)); return r.fulfill({ json: { ok: true } }); }
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message + " " + (e.stack || "").split("\n").slice(1, 3).join(" ")));
  return { ctx, page, seen, errors };
}

(async () => {
  const browser = await chromium.launch();
  fs.mkdirSync(SHOTS, { recursive: true });

  console.log("New workout from Plan");
  {
    let n = 0;
    const { ctx, page, seen, errors } = await open(browser, { ops: (i) => (i === 2 ? { refused: "Set a pace for the reps." } : { synced: false }) });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForSelector("[data-new-workout]");
    check("Plan with no plan offers one workout", (await page.textContent("#screen")).includes("Just one workout"));
    await page.click("[data-new-workout]");
    // Dec 28: strength or a run is asked first.
    await page.click('[data-st="run"]');
    await page.waitForSelector(".sheet.wb");
    check("the sheet is the builder", (await page.textContent("#sheet-title")).trim() === "New workout");
    const rows = await page.$$eval("#wb-steps [data-wb=type]", (s) => s.map((x) => x.value));
    check("it starts from a warm-up, five reps with recoveries, and a cool-down", rows.join(",") === "warmup,interval,recovery,cooldown"
      && (await page.inputValue("[data-wb=times]")) === "5", rows);
    check("the day is tomorrow", (await page.inputValue("#wb-date")) === day(1));
    await page.screenshot({ path: path.join(SHOTS, "builder-new.png") });

    // A pace target with no paces is said, and nothing is sent.
    await page.selectOption('[data-wb=target][data-path="1.0"]', "pace");
    check("Pace opens two boxes", (await page.$('[data-wb=pace0][data-path="1.0"]')) !== null);
    await page.click("#wb-send");
    await page.waitForTimeout(300);
    check("an empty pace is said before anything goes", (await page.textContent("#wb-problem")).includes("Set both paces") && seen.ops.length === 0,
      await page.textContent("#wb-problem"));
    await page.fill('[data-wb=pace0][data-path="1.0"]', "4:30");
    await page.fill('[data-wb=pace1][data-path="1.0"]', "4:40");
    await page.fill("#wb-name", "5 × 1 km");
    await page.fill('[data-wb=dist][data-path="0"]', "3");
    await page.selectOption('[data-wb=len][data-path="1.1"]', "time");
    await page.fill('[data-wb=time][data-path="1.1"]', "2:00");
    await page.selectOption('[data-wb=type][data-path="2"]', "recovery");
    await page.click('[data-wb=remove][data-path="2"]');
    await page.click("#wb-send");
    await page.waitForTimeout(600);
    const sent = seen.ops[0] || {};
    check("Send to watch posts one add, for a new session on the chosen day", sent.kind === "add" && /^web-[a-z0-9]+$/.test(sent.session_id)
      && sent.date === day(1) && /^web-build:web-[a-z0-9]+:\d{4}-\d{2}-\d{2}@[a-z0-9]+:0$/.test(sent.id), JSON.stringify(sent));
    check("the workout goes as daash.workout.v1, with what was changed", JSON.stringify(sent.workout) === JSON.stringify({ schema: "daash.workout.v1", name: "5 × 1 km", sport: "running", steps: [
      { type: "warmup", distance_meters: 3000, open: true },
      { type: "repeat", times: 5, steps: [{ type: "interval", distance_meters: 1000, pace: ["4:30", "4:40"] }, { type: "recovery", duration_seconds: 120 }] }] }), JSON.stringify(sent.workout));
    check("the sheet closes and says where it went", (await page.$(".sheet.wb")) === null && (await page.textContent("#toast")).includes("5 × 1 km is on your Garmin calendar"));
    check("counted as built from Plan, edited, and nothing else", seen.events.some((e) => e.name === "workout_built" && e.properties.source === "plan" && e.properties.edited === true
      && Object.keys(e.properties).length === 2), JSON.stringify(seen.events));

    // The server says no: said in the sheet, and the next try is a new operation.
    await page.click("[data-new-workout]");
    // Dec 28: strength or a run is asked first.
    await page.click('[data-st="run"]');
    await page.waitForSelector(".sheet.wb");
    await page.click("#wb-send");
    await page.waitForTimeout(500);
    check("a refusal is said in the sheet, which stays open", (await page.textContent("#wb-problem")) === "Set a pace for the reps." && (await page.$(".sheet.wb")) !== null);
    await page.click("#wb-send");
    await page.waitForTimeout(500);
    check("and the next send is a new operation", seen.ops.length === 3 && seen.ops[2].id !== seen.ops[1].id && (await page.$(".sheet.wb")) === null,
      JSON.stringify(seen.ops.map((o) => o.id)));
    check("Plan never tried the Coach", seen.actions.length === 0);
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("a workout the Coach proposed, edited first");
  {
    const thursday = day(3);
    const history = [
      { id: 21, role: "user", text: "Give me 800s on Thursday", status: "done" },
      { id: 22, role: "assistant", text: "I've proposed 6 × 800 m.", status: "done" },
      { id: 23, role: "action", tool: "create_workout", status: "pending", text: "Create the workout “6 × 800 m” and put it on Thursday.", workout: COACH_WORKOUT, date: thursday },
      { id: 24, role: "action", tool: "move_session", status: "pending", text: "Move the long run to Saturday." }];
    const { ctx, page, seen, errors } = await open(browser, { history });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForSelector("#tabs a[href='#/chat']");
    await page.click("#tabs a[href='#/chat']");
    await page.waitForSelector(".chat-action");
    const cards = await page.$$eval(".chat-action", (cs) => cs.map((c) => !!c.querySelector("[data-act=review]")));
    check("a proposed workout's card has Edit first; a move doesn't", cards.join(",") === "true,false", cards);
    await page.click("[data-act=review]");
    await page.waitForSelector(".sheet.wb");
    check("the Coach's workout opens in the builder, on its day", (await page.textContent("#sheet-title")).includes("Coach")
      && (await page.inputValue("#wb-name")) === "6 × 800 m" && (await page.inputValue("#wb-date")) === thursday);
    check("its paces show as set", (await page.inputValue('[data-wb=pace0][data-path="1.0"]')) === "3:50" && (await page.inputValue('[data-wb=pace1][data-path="1.0"]')) === "4:00");
    const kept = await page.$eval('[data-wb=target][data-path="2"]', (s) => s.selectedOptions[0].textContent);
    check("a target the builder doesn't edit is kept, and said", kept === "Heart rate under 150", kept);
    await page.screenshot({ path: path.join(SHOTS, "builder-coach.png") });
    await page.fill("[data-wb=times]", "8");
    await page.click("#wb-send");
    await page.waitForTimeout(800);
    const sent = seen.ops[0] || {};
    const want = JSON.parse(JSON.stringify(COACH_WORKOUT));
    want.steps[1].times = 8;
    check("it goes with the change and everything else as the Coach wrote it", JSON.stringify(sent.workout) === JSON.stringify(want) && sent.date === thursday,
      JSON.stringify(sent));
    check("the card is settled as applied, never confirmed", seen.actions.length === 1 && seen.actions[0].id === 23 && seen.actions[0].decision === "applied",
      JSON.stringify(seen.actions));
    const kicker = await page.$$eval(".chat-action .kicker", (k) => k.map((x) => x.textContent.trim()));
    check("the card says Done and the thread says it was sent", kicker[0] === "Done" && (await page.textContent("#chat-log")).includes("Sent from the app"), kicker);
    check("and it can't be sent again", (await page.$('[data-act=review]')) === null);
    check("counted as built from the Coach", seen.events.some((e) => e.name === "workout_built" && e.properties.source === "coach"));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  console.log("on miles");
  {
    const { ctx, page, seen, errors } = await open(browser, { miles: true });
    await page.goto("http://localhost/app/#/plan");
    await page.waitForSelector("[data-new-workout]");
    await page.click("[data-new-workout]");
    // Dec 28: strength or a run is asked first.
    await page.click('[data-st="run"]');
    await page.waitForSelector(".sheet.wb");
    check("distances are in miles", (await page.inputValue('[data-wb=dist][data-path="0"]')) === "1"
      && (await page.$eval('[data-wb=len][data-path="0"]', (s) => s.selectedOptions[0].textContent)) === "mi");
    await page.selectOption('[data-wb=target][data-path="1.0"]', "pace");
    await page.fill('[data-wb=pace0][data-path="1.0"]', "7:00");
    await page.fill('[data-wb=pace1][data-path="1.0"]', "7:15");
    await page.fill('[data-wb=dist][data-path="1.0"]', "0.25");
    await page.click("#wb-send");
    await page.waitForTimeout(600);
    const rep = ((seen.ops[0] || {}).workout || { steps: [] }).steps[1];
    check("and go in km: a quarter mile is 402 m, 7:00–7:15 /mi is 4:21–4:30 /km", rep && rep.steps[0].distance_meters === 402
      && JSON.stringify(rep.steps[0].pace) === JSON.stringify(["4:21", "4:30"]), JSON.stringify(rep));
    check("no page threw an error", !errors.length, errors);
    await ctx.close();
  }

  await browser.close();
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
