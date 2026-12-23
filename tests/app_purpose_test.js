// What a planned run is for (Dec 23), on the web app's session screen: a headline and a line under the title, set as a
// finished run's verdict and take are, on a phone and in the desktop panel. Words from the server (garmin_mcp/purpose.py).
// Run: node tests/app_purpose_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const SHOTS = process.env.SHOTS;
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const TODAY = "2026-11-23";
const session = (extra) => ({
  date: TODAY, today: true, status: "today", kicker: "TODAY · MON 23 NOV · EASY", name: "10km easy", type: "easy", type_label: "Easy", colour: "easy",
  km: 10, minutes: 55, segments: [{ w: 10, h: 10, colour: "easy", label: "10 km" }], structure_title: "Structure",
  steps: [{ label: "Run", target: "up to 140 bpm", right: "10 km", colour: "easy" }],
  purpose: { kind: "easy", head: "Build your base while you recover.",
    text: "Easy running grows your aerobic base and weekly mileage with little fatigue, so your body recovers and you’re fresh for the harder days." },
  workout_id: 1, schedule_id: 7, credit: "Garmin Forerunner 265", watch: { head: "On your watch", sub: "Scheduled. Arrives at its next sync." },
  assistant: "Claude", ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x", claude_app: "claude://claude.ai/new?q=x" },
  ...extra,
});
const THRESHOLD = {
  kicker: "TODAY · MON 23 NOV · QUALITY", name: "Threshold 3 × 3km", type: "threshold", type_label: "Quality", colour: "hard", km: 15.4, minutes: 70, why: "Keep the last rep as smooth as the first.",
  segments: [{ w: 3, h: 10, colour: "easy" }, ...[1, 2, 3].flatMap(() => [{ w: 3, h: 20, colour: "hard" }, { w: 0.29, h: 5, colour: "rec" }]), { w: 2.5, h: 10, colour: "easy" }],
  steps: [{ label: "Warm up", right: "3 km", colour: "easy" }, { label: "3 ×", sub: "Repeats", head: true }, { label: "Run", target: "4:20–4:30 /km", right: "3 km", colour: "hard", indent: 16 },
    { label: "Recover", sub: "Easy, recover", right: "90 s", colour: "rec", indent: 16 }, { label: "Cool down", right: "2.5 km", colour: "easy" }],
  purpose: { kind: "sub_threshold", head: "Build fitness just under threshold.",
    text: "Sub-threshold running, as in Norwegian singles, grows your aerobic engine with lactate kept low. You fit in more quality work and still recover quickly." },
};

async function open(browser, answer, viewport = { width: 390, height: 844 }) {
  const counted = [];
  const ctx = await browser.newContext({ viewport, serviceWorkers: "block", colorScheme: "dark", deviceScaleFactor: 2 });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === `/app/api/session/${TODAY}`) return r.fulfill({ json: answer });
    if (u.pathname === "/app/api/event") {
      const e = r.request().postDataJSON();
      if (e.name === "run_purpose_seen") counted.push(e.properties);
      return r.fulfill({ json: { ok: true } });
    }
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.install({ time: new Date(`${TODAY}T08:30:00Z`) });
  await page.goto(`http://localhost/app/#/session/${TODAY}?from=today`);
  await page.waitForSelector("h1.title-xl");
  await page.waitForTimeout(400);
  return { ctx, page, errors, counted };
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const [key, extra] of [["easy", {}], ["threshold", THRESHOLD]]) {
      console.log(`the ${key} session`);
      const want = session(extra);
      const p = await open(browser, want);
      const got = await p.page.evaluate(() => {
        const at = (sel) => { const e = document.querySelector(sel); return e ? { text: e.textContent, top: e.getBoundingClientRect().top, size: getComputedStyle(e).fontSize } : null; };
        return { size: at(".size"), head: at(".purpose .verdict"), text: at(".purpose .take-text"), why: at(".why"), steps: at(".steps"),
          wide: document.documentElement.scrollWidth <= innerWidth };
      });
      check("the headline and the line are the server's", got.head?.text === want.purpose.head && got.text?.text === want.purpose.text, JSON.stringify(got));
      check("set as a finished run's verdict and take", got.head?.size === "20px" && got.text?.size === "15px", JSON.stringify(got));
      check("under the distance, over the structure", got.size.top < got.head.top && got.head.top < got.text.top && got.text.top < got.steps.top);
      if (want.why) check("the session's own note stays, after it", got.why?.text === want.why && got.why.top > got.text.top, JSON.stringify(got.why));
      check("nothing scrolls sideways and nothing threw", got.wide && !p.errors.length, p.errors.join("; "));
      if (SHOTS) await p.page.screenshot({ path: `${SHOTS}/web-${key}.png` });
      await p.ctx.close();
    }
    console.log("without one");
    const s = await open(browser, session({ purpose_label: "easy" }));
    check("opening it counts it once, by its word alone", JSON.stringify(s.counted) === '[{"kind":"easy"}]', JSON.stringify(s.counted));
    await s.ctx.close();
    const w = await open(browser, session({ purpose_label: "easy" }), { width: 1280, height: 800 });
    check("once in the desktop panel too", w.counted.length === 1, JSON.stringify(w.counted));
    await w.ctx.close();
    const n = await open(browser, session({ purpose: undefined, purpose_label: "none" }));
    check("and one shown nothing as none", JSON.stringify(n.counted) === '[{"kind":"none"}]', JSON.stringify(n.counted));
    await n.ctx.close();
    const p = await open(browser, session({ purpose: undefined }));
    check("a session that isn't a run isn't counted", p.counted.length === 0);
    check("a session with no purpose draws nothing for it", (await p.page.$(".purpose")) === null && !p.errors.length);
    await p.ctx.close();
    console.log("words are escaped");
    const q = await open(browser, session({ purpose: { kind: "easy", head: "<i>x</i>", text: "<b>y</b>" } }));
    check("as text, not markup", (await q.page.textContent(".purpose .verdict")) === "<i>x</i>" && (await q.page.$(".purpose i, .purpose b")) === null);
    await q.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
