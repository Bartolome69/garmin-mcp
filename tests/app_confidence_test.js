// Goal confidence on the web app: the server's score, estimate, factors, next step and how-it-works,
// drawn on #/confidence. Words come from the answer; the screen does not invent a probability.
// Run: node tests/app_confidence_test.js  (needs playwright and Chromium; SHOTS=dir to save screenshots)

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

const OK = {
  state: "ok",
  race: { name: "City Marathon", date: "2027-04-18", date_said: "18 Apr", km: 42.195, distance: "Marathon", target: "3:10", target_seconds: 11400 },
  score: 82, score_said: "82", band: "on_track", band_said: "On track",
  headline: "Training supports your 3:10 goal for City Marathon.",
  honest: "This is a readiness score from your recent training, not a chance of hitting the time.",
  estimate: { seconds: 11280, low: 10940, high: 11620, said: "3:08", range_said: "3:02–3:13" },
  garmin: { seconds: 11460, said: "3:11", line: "Garmin's own prediction is 3:11. Daash uses it only as a light check." },
  factors: [
    { key: "pace", title: "Race pace", tone: "good", line: "Recent efforts convert to about 3:08, inside your 3:10 target.", score: 86 },
    { key: "endurance", title: "Endurance", tone: "good", line: "Longest recent run 32 km, enough for this race's long-run need of about 30 km.", score: 100 },
    { key: "volume", title: "Volume", tone: "good", line: "About 62 km a week lately. This race usually wants around 55 km a week.", score: 100 },
  ],
  next_step: "Keep the next long run and quality session as planned.",
  how: "Daash reads your recent races and hard efforts, weekly volume, longest runs, whether planned sessions got done, pace at a given heart rate, and how those have moved.",
  finish_only: false, set_target: null,
};

const SPARSE = {
  state: "insufficient",
  race: OK.race,
  score: null, score_said: null, band: "insufficient", band_said: "Not enough data yet",
  headline: "There isn't enough recent training yet to judge this goal.",
  honest: OK.honest, estimate: null, garmin: null, factors: [],
  next_step: "Log a few more weeks of runs. Missing days are not treated as poor training.",
  how: OK.how, finish_only: false, set_target: null,
};

async function open(browser, answer, viewport = { width: 390, height: 844 }) {
  const ctx = await browser.newContext({ viewport, serviceWorkers: "block", colorScheme: "dark", deviceScaleFactor: 2 });
  await ctx.addInitScript(() => { localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y"); });
  await ctx.route("**/*", (r) => {
    const u = new URL(r.request().url());
    if (u.hostname !== "localhost") return r.fulfill({ status: 200, body: "" });
    if (u.pathname === "/app/api/confidence") return r.fulfill({ json: answer });
    if (u.pathname === "/app/api/event") return r.fulfill({ json: { ok: true } });
    if (u.pathname === "/app/api/features") return r.fulfill({ json: { chat: false } });
    if (u.pathname.startsWith("/app/api/")) return r.fulfill({ json: { error: "not in this test" } });
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto("http://localhost/app/#/confidence?from=plan");
  await page.waitForSelector("h1.headline");
  await page.waitForTimeout(300);
  return { ctx, page, errors };
}

(async () => {
  const browser = await chromium.launch();
  try {
    console.log("a scored goal");
    const p = await open(browser, OK);
    const got = await p.page.evaluate(() => ({
      head: document.querySelector("h1.headline")?.textContent,
      score: document.querySelector(".conf-n")?.textContent,
      band: document.querySelector(".conf-band")?.textContent,
      honest: document.body.innerText.includes("not a chance"),
      estimate: document.querySelector(".conf-est")?.textContent,
      range: document.body.innerText.includes("3:02–3:13"),
      factor: document.body.innerText.includes("Longest recent run 32 km"),
      next: document.body.innerText.includes("Keep the next long run"),
      how: document.querySelector(".conf-how")?.textContent || "",
      chance: /\b\d+\s*% chance\b/i.test(document.body.innerText),
      wide: document.documentElement.scrollWidth <= innerWidth,
    }));
    check("the headline, score and band are the server's", got.head === OK.headline && got.score === "82" && got.band === "On track", JSON.stringify(got));
    check("the screen says the score is not a chance", got.honest && !got.chance, JSON.stringify(got));
    check("the estimate range, a factor and the next step are shown", got.estimate === "3:08" && got.range && got.factor && got.next, JSON.stringify(got));
    check("how it is calculated is on the page", got.how.includes("How this is calculated") && got.how.includes("recent races"), got.how.slice(0, 120));
    check("the phone layout does not scroll sideways", got.wide);
    check("no page errors", p.errors.length === 0, p.errors.join("; "));
    if (SHOTS) {
      fs.mkdirSync(SHOTS, { recursive: true });
      await p.page.screenshot({ path: path.join(SHOTS, "confidence.png"), fullPage: true });
    }
    await p.ctx.close();

    console.log("not enough data");
    const s = await open(browser, SPARSE);
    const sparse = await s.page.evaluate(() => ({
      band: document.querySelector(".conf-band")?.textContent,
      score: document.querySelector(".conf-n"),
      next: document.body.innerText.includes("Missing days are not treated as poor training"),
    }));
    check("sparse data shows no score", sparse.band === "Not enough data yet" && !sparse.score, JSON.stringify(sparse));
    check("sparse data says missing days are not poor training", sparse.next);
    if (SHOTS) await s.page.screenshot({ path: path.join(SHOTS, "confidence-sparse.png"), fullPage: true });
    await s.ctx.close();
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall passed");
  process.exit(failed ? 1 : 0);
})();
