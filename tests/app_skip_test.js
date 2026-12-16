// Skip on the web app (Dec 16): a planned session's screen can take it off the Garmin calendar,
// with Undo, and the week flags the same hard workout on two days. The app's files are served
// as they ship; its API is stubbed with answers shaped like the server's (app_test.py checks those).
//
// Run: node tests/app_skip_test.js   (needs the playwright package and Chromium)
// SHOTS=dir node tests/app_skip_test.js also saves screenshots there.

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png" };
const SHOTS = process.env.SHOTS || "";

let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const TODAY = "2026-11-23";
const TUE = "2026-11-24";
const session = (date, extra) => ({
  date, today: date === TODAY, status: "ahead", kicker: "TUE 24 NOV · QUALITY", name: "Threshold 4 × 2 km", type: "threshold",
  type_label: "Quality", colour: "hard", km: 14.3, minutes: 64, steps: [], schedule_id: 7, workout_id: 70,
  watch: { head: "On your watch", sub: "Scheduled. Arrives at its next sync." }, assistant: "Claude",
  ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x", claude_app: "claude://claude.ai/new?q=x" },
  ...extra,
});
const row = (name, extra) => ({ name, type_label: "Quality", colour: "hard", state: "ahead", watch: true, movable: true, ...extra });
const WEEK = { week: { title: "Week 7 · Base", range: "23–29 Nov", current: true, starts: TODAY, days: [
  { date: TODAY, dow: "MON", n: 23, today: true, sessions: [] },
  { date: TUE, dow: "TUE", n: 24, sessions: [row("Threshold 4 × 2 km", { schedule_id: 7, twin: "Wed 25" })] },
  { date: "2026-11-25", dow: "WED", n: 25, sessions: [row("Threshold 4 × 2 km", { schedule_id: 8, twin: "Tue 24" })] },
  { date: "2026-11-26", dow: "THU", n: 26, sessions: [row("Easy run 12 km", { type_label: "Easy", colour: "easy", schedule_id: 9 })] },
  ...[27, 28, 29].map((n) => ({ date: `2026-11-${n}`, dow: "X", n, sessions: [] }))] },
  block: null, assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x" } };

async function open(browser, hash, answers) {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: "block" });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  const posts = [];
  await ctx.route("**/*", async (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname.startsWith("/app/api/")) {
      const key = `${r.request().method()} ${u.pathname.replace("/app/api/", "")}`;
      if (r.request().method() === "POST") posts.push({ key, body: JSON.parse(r.request().postData() || "{}") });
      const found = answers(key, posts);
      if (found) return r.fulfill({ status: found.status || 200, json: found.json });
      return r.fulfill({ json: { error: "not in this test" } });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  await page.clock.install({ time: new Date(`${TODAY}T08:30:00Z`) });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://localhost/app/#${hash}`);
  await page.waitForTimeout(1200);
  return { ctx, page, posts, errors };
}

const shot = async (page, name) => { if (SHOTS) { fs.mkdirSync(SHOTS, { recursive: true }); await page.screenshot({ path: path.join(SHOTS, name), fullPage: true }); } };

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("the week flags a hard session on two days");
    let p = await open(browser, "/plan", (key) => (key === "GET plan" ? { json: WEEK } : null));
    await p.page.waitForSelector(".plan-row");
    const rows = await p.page.$$eval(".plan-row", (xs) => xs.map((x) => x.textContent.replace(/\s+/g, " ").trim()));
    check("each copy says where the other is, and how to clear it",
      rows.filter((t) => /Threshold 4 × 2 km/.test(t)).length === 2
      && rows.some((t) => /Also on Wed 25\. Open one to skip it\./.test(t)) && rows.some((t) => /Also on Tue 24\. Open one to skip it\./.test(t)),
      JSON.stringify(rows));
    check("a session with no twin says nothing of the kind", rows.some((t) => /Easy run 12 km/.test(t) && !/Also on/.test(t)), JSON.stringify(rows));
    await shot(p.page, "week-duplicate.png");
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("Skip on the session screen, then Undo");
    let skipped = false;
    p = await open(browser, `/session/${TUE}?sid=7&from=plan`, (key) => {
      if (key === `GET session/${TUE}`) return { json: session(TUE) };
      if (key === `POST session/${TUE}/skip`) {
        skipped = true;
        return { json: { message: "Skipped Threshold 4 × 2 km.", watch_said: "Removed from your watch.", undo: [{ put: { workout_id: 70, date: TUE } }] } };
      }
      if (key === "POST not100-undo") return { json: { message: "Back as it was.", watch_said: "Updated on your watch. Arrives at next sync." } };
      if (key === "GET plan") return { json: WEEK };
      return null;
    });
    const link = await p.page.$(".skip-link");
    check("a session still to come offers Skip this session, under the buttons",
      link && (await link.textContent()) === "Skip this session", link ? await link.textContent() : "none");
    const box = link ? await link.boundingBox() : null;
    check("it's a full-size touch target", box && box.height >= 44, JSON.stringify(box));
    await shot(p.page, "session-skip.png");
    await link.click();
    await p.page.waitForSelector(".toast-action");
    const sent = p.posts.find((x) => x.key === `POST session/${TUE}/skip`);
    check("it sends Skip for that session", skipped && sent && sent.body.schedule_id === 7, JSON.stringify(p.posts));
    check("says it's off the watch, with Undo", /Skipped Threshold 4 × 2 km\. Removed from your watch\./.test(await p.page.textContent("#toast"))
      && (await p.page.textContent(".toast-action")) === "Undo", await p.page.textContent("#toast"));
    check("and goes back to the week it came from", p.page.url().endsWith("#/plan"), p.page.url());
    await shot(p.page, "skipped-toast.png");
    await p.page.click(".toast-action");
    await p.page.waitForTimeout(600);
    const undo = p.posts.find((x) => x.key === "POST not100-undo");
    check("Undo puts the same workout back on its day", undo && JSON.stringify(undo.body.undo) === JSON.stringify([{ put: { workout_id: 70, date: TUE } }]),
      JSON.stringify(undo));
    check("no page threw an error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("not offered where it can't apply");
    for (const [what, d, extra] of [["a missed session", "2026-11-20", { status: "missed", missed: true }],
      ["a run already done", TODAY, { done: true }], ["a rest day", TUE, { rest: true }]]) {
      p = await open(browser, `/session/${d}?from=plan`, (key) => (key === `GET session/${d}` ? { json: session(d, extra) } : null));
      check(`${what}: no Skip`, !(await p.page.$(".skip-link")));
      await p.ctx.close();
    }

    console.log("Garmin refuses");
    p = await open(browser, `/session/${TUE}?from=plan`, (key) => {
      if (key === `GET session/${TUE}`) return { json: session(TUE) };
      if (key === `POST session/${TUE}/skip`) return { status: 409, json: { error: "Nothing is planned on 2026-11-24." } };
      return null;
    });
    await p.page.click(".skip-link");
    await p.page.waitForTimeout(600);
    check("it says why, stays on the session, and Skip can be tried again",
      /Nothing is planned/.test(await p.page.textContent("#toast")) && p.page.url().includes(`#/session/${TUE}`)
      && !(await p.page.$eval(".skip-link", (b) => b.disabled)), p.page.url());
    await p.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
