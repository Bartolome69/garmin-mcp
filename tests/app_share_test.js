// Sharing an upcoming session as an image, in a real browser.
//
// The picture is drawn on a canvas on the phone from the session the screen already
// holds: no server draws it and nothing is sent to make it. This serves the app's
// files with its API stubbed, records every word the canvas draws, and stubs the
// browser's share to catch the file that would be sent.
//
// Checks: the picture is a 1080 x 1350 PNG; the words match the shared golden
// examples with paces on and off (no pace, no heart rate once off); Today and
// Tomorrow read right; miles; the Web Share path and the download fallback; a
// cancelled or failed share; no request carries the session out; the three entry
// points show only where a session can still be shared; every control has a name
// and a 44 px target; nothing scrolls sideways; the palette matches app.css.
//
// Set SHARE_IMAGES_DIR to also write sample PNGs of the real canvas output.
//
// Run: NODE_PATH=$(npm root -g) node tests/app_share_test.js   (needs playwright and Chromium)

const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json",
  ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const SAMPLES = process.env.SHARE_IMAGES_DIR || "";

let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail !== undefined ? " — " + (typeof detail === "string" ? detail : JSON.stringify(detail)).slice(0, 400) : ""}`);
  if (!ok) failed += 1;
}
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// -- the sessions, shaped as the server sends them (app_test.py checks those) ----

const TODAY = "2026-11-30"; // a Monday
const step = (label, right, o = {}) => ({ label, right, colour: "easy", kind: "interval", ...o });
const wu = (right) => step("Warm up", right, { kind: "warmup" });
const cd = (right) => step("Cool down", right, { kind: "cooldown" });
const head = (times) => ({ label: `${times} ×`, sub: "Repeats", head: true, times });
const inRep = (s) => ({ ...s, indent: 16 });
const rec = (right) => inRep(step("Recover", right, { colour: "rec", kind: "recovery", sub: "Easy, recover" }));
const seg = (w, colour, h) => ({ w, h, colour, label: "" });
const base = (date, o) => ({
  date, today: date === TODAY, status: "ahead", kicker: "X", why: "A note that never appears in the picture.",
  watch: { head: "On your watch", sub: "Scheduled. Arrives at its next sync." }, readiness: null, assistant: "Claude",
  ask: { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x", claude_app: "claude://claude.ai/new?q=x" },
  schedule_id: 11, workout_id: 110, credit: "Garmin Forerunner 265", ...o,
});
const quality = { type_label: "Quality", colour: "hard" };
const INTERVALS = (date, o) => base(date, { name: "Intervals 5 × 1 km", type: "intervals", ...quality, km: 11, minutes: 56,
  segments: [seg(15, "easy", 10), seg(5, "hard", 20), seg(2, "rec", 5), seg(5, "hard", 20), seg(2, "rec", 5), seg(5, "hard", 20), seg(10, "easy", 10)],
  steps: [wu("15 min"), head(5), inRep(step("Run", "1 km", { target: "4:05–4:15 /km", colour: "hard" })), rec("2 min"), cd("10 min")], ...o });
const TEN = Array.from({ length: 10 }, (_, i) => step("Run", `${i + 1} km`, { colour: "hard" }));
const SESSIONS = {
  "2026-11-29": INTERVALS("2026-11-29"),
  [TODAY]: base(TODAY, { name: "Easy run 8 km", type: "easy", type_label: "Easy", colour: "easy", km: 8, minutes: 44,
    steps: [step("Run", "8 km", { target: "5:10–5:20 /km" })] }),
  "2026-12-01": INTERVALS("2026-12-01"),
  "2026-12-02": base("2026-12-02", { name: "Marathon pace 3 × 2 km", type: "threshold", ...quality, km: 11.8, minutes: 62,
    segments: [seg(15, "easy", 10), seg(6, "hard", 20), seg(3, "rec", 5), seg(6, "hard", 20), seg(3, "rec", 5), seg(6, "hard", 20), seg(10, "easy", 10)],
    steps: [wu("15 min"), head(3), inRep(step("Run", "2 km", { target: "4:27–4:47 /km", colour: "hard" })), rec("3 min"), cd("10 min")] }),
  "2026-12-03": base("2026-12-03", { name: "Long run 17 km", type: "long", type_label: "Long", colour: "long", km: 17, minutes: 93,
    steps: [step("Run", "17 km", { colour: "long" })] }),
  "2026-12-04": base("2026-12-04", { name: "Strength 40 min", type: "strength", type_label: "Strength", colour: "strength", minutes: 40,
    steps: [step("Goblet squat", "10 reps", { colour: "strength" }), step("Plank", "45 s", { colour: "strength", kind: "other" })] }),
  // As the server writes it for a Garmin set to miles: the words in miles, the name as the person wrote it, km in km.
  "2026-12-05": INTERVALS("2026-12-05", { steps: [wu("15 min"), head(5), inRep(step("Run", "0.6 mi", { target: "6:34\u20136:50 /mi", colour: "hard" })), rec("2 min"), cd("10 min")] }),
  "2026-12-06": base("2026-12-06", { name: "Easy 8 km @ 5:30", type: "easy", type_label: "Easy", colour: "easy", km: 8, minutes: 44,
    steps: [step("Run", "8 km", { target: "5:25–5:35 /km" })] }),
  "2026-12-07": base("2026-12-07", { name: "Fartlek", type: "other", type_label: "Other", colour: "rec", km: 55, minutes: 300, steps: TEN }),
  "2026-12-08": { date: "2026-12-08", rest: true, kicker: "TUE 8 DEC", next: { date: "2026-12-09", name: "Easy run" } },
  "2026-12-09": { date: "2026-12-09", done: true, activity_id: 5 },
  "2026-12-10": base("2026-12-10", { name: "Easy run 6 km", type: "easy", type_label: "Easy", colour: "easy", km: 6, minutes: 33, missed: true,
    steps: [step("Run", "6 km")] }),
  "2027-04-25": base("2027-04-25", { name: "Race: London Marathon", type: "race", type_label: "Race", colour: "race", km: 42.2, minutes: 211,
    steps: [step("Run", "42.2 km", { colour: "race" })] }),
  "2026-12-11": INTERVALS("2026-12-11", { name: "Heart rate 5 × 1 km @ 150–160 bpm", steps: [wu("15 min"), head(5),
    inRep(step("Run", "1 km", { target: "150–160 bpm", colour: "hard" })), rec("90 s"), cd("10 min")] }),
  "2026-12-12": INTERVALS("2026-12-12", { name: "Hills", steps: [wu("10 min"), head(4), inRep(step("Run", "90 s", { target: "210–230 W", colour: "hard" })),
    inRep(step("Walk", "", { colour: "rec", kind: "rest" })), cd("10 min")] }),
};
const rep = (right, o = {}) => inRep(step("Run", right, { colour: "hard", ...o }));
const rest = (right) => inRep(step("Rest", right, { colour: "rec", kind: "rest" }));
// Titles a person might type, with what paces off must leave; and a longer set.
const TITLES = [
  ["Tempo 6 km at 4:30/km", "Tempo 6 km"], ["Easy run at 5:30 /km", "Easy run"], ["Steady 10 km at 5:10 min/km", "Steady 10 km"],
  ["Tempo 5 km @ 4:30 per km", "Tempo 5 km"], ["Tempo 5 km at 4:30/km then strides", "Tempo 5 km then strides"],
  ["Tempo 250 W", "Tempo"], ["Easy run 165 HR", "Easy run"], ["Sub 3:30 marathon pace", "Sub 3:30 marathon pace"],
];
const TITLE_DAY = (i) => `2027-01-${String(10 + i).padStart(2, "0")}`;
const TITLE_SESSIONS = Object.fromEntries(TITLES.map(([name], i) => [TITLE_DAY(i), base(TITLE_DAY(i), { name, type: "easy", type_label: "Easy", colour: "easy", km: 6, minutes: 33,
  steps: [step("Run", "6 km")] })]));
SESSIONS["2026-12-13"] = base("2026-12-13", { name: "Easy 8 km @ 5:30", type: "easy", type_label: "Easy", colour: "easy", km: 8, minutes: 44,
  steps: [step("Run", "5 mi")] });
SESSIONS["2026-12-14"] = INTERVALS("2026-12-14", { name: "Short reps", km: 9, minutes: 50,
  steps: [wu("10 min"), head(5), rep("400 m", { target: "3:40–3:50 /km" }), rec("200 m"), rep("200 m"), rest("1 min"), cd("10 min")] });
SESSIONS["2026-12-15"] = INTERVALS("2026-12-15", { name: "Long set", km: 9, minutes: 50,
  steps: [wu("10 min"), head(4), rep("400 m"), rec("200 m"), rep("200 m"), rest("1 min"), rep("100 m"), rec("100 m"), cd("10 min")] });
Object.assign(SESSIONS, TITLE_SESSIONS);
const SESSION_LINES = {
  "2026-12-01": ["Warm-up 15 min easy", "5 × 1 km hard · 4:05–4:15 /km", "2 min jog between", "Cool-down 10 min easy"],
};

// Three weeks of Today's calendar around a day, one session on each date given.
function calendar(today, sessions) {
  const [y, m, d] = today.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const monday = new Date(dt.getTime() - ((dt.getUTCDay() + 6) % 7) * 86400000 - 7 * 86400000);
  const iso = (t) => t.toISOString().slice(0, 10);
  return [0, 1, 2].map((w) => ({ label: `Week ${w}`, current: w === 1 || undefined, days: Array.from({ length: 7 }, (_, i) => {
    const date = iso(new Date(monday.getTime() + (w * 7 + i) * 86400000));
    const s = sessions[date];
    return { date, n: Number(date.slice(8)), today: date === today || undefined, chips: s ? [{ name: s.name, colour: s.colour, state: s.state || "ahead",
      schedule_id: 11, type: s.type, v: "8 km" }] : [] };
  }) }));
}
function todayScreen(today, next, sessions) {
  const n = SESSIONS[next] || sessions[next];
  return { today, kicker: "MON 30 NOV", headline: "This week", assistant: "Claude", credit: "Garmin Forerunner 265",
    next: { date: next, kicker: "NEXT", name: n.name, type: n.type, type_label: n.type_label, colour: n.colour, stats: [], segments: [],
      on_watch: true, schedule_id: 11 },
    readiness: null, calendar: calendar(today, sessions) };
}
const STUBS = { "2026-11-30": SESSIONS[TODAY], "2026-12-01": SESSIONS["2026-12-01"], "2026-12-02": SESSIONS["2026-12-02"] };

// -- the browser ------------------------------------------------------------------

// units: "mi" is a Garmin set to miles. The server says so on every answer (X-Daash-Units) and writes the
// words in miles itself, so a miles session below arrives already as "0.6 mi" and "6:34 /mi" (app_test.py
// checks the server's side); its km figure stays in km for the page's own D().
async function open(browser, { hash, today = TODAY, todayPayload, sessions = SESSIONS, canShare = true, viewport = { width: 390, height: 844 }, scale = 1, units = "km" }) {
  const ctx = await browser.newContext({ viewport, deviceScaleFactor: scale, serviceWorkers: "block", timezoneId: "Europe/London", acceptDownloads: true });
  await ctx.addInitScript(({ can }) => {
    localStorage.setItem("daash.access", "x"); localStorage.setItem("daash.refresh", "y");
    // Every string the canvas draws, with where and in what font; a new picture starts a new list.
    window.__drawn = [];
    const fill = CanvasRenderingContext2D.prototype.fillText;
    CanvasRenderingContext2D.prototype.fillText = function (t, x, y) { window.__drawn.push({ t: String(t), x, y, font: this.font }); return fill.apply(this, arguments); };
    const rect = CanvasRenderingContext2D.prototype.fillRect;
    CanvasRenderingContext2D.prototype.fillRect = function (x, y, w, h) { if (w === 1080 && h === 1350) window.__drawn = []; return rect.apply(this, arguments); };
    // The browser's share, caught: the files it was given, or a refusal named by window.__shareError.
    window.__shared = []; window.__shareError = null;
    Object.defineProperty(navigator, "canShare", { configurable: true, value: can ? (data) => !!(data && data.files && data.files.length === 1) : undefined });
    if (can) Object.defineProperty(navigator, "share", { configurable: true, value: async (data) => {
      if (window.__shareError) { const e = new Error("x"); e.name = window.__shareError; throw e; }
      const f = data.files[0], bytes = new Uint8Array(await f.arrayBuffer());
      let bin = ""; for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
      window.__shared.push({ count: data.files.length, keys: Object.keys(data), name: f.name, type: f.type, size: f.size, b64: btoa(bin) });
    } });
  }, { can: canShare });
  const seen = [], outside = [];
  await ctx.route("**/*", (r) => {
    const req = r.request(), u = new URL(req.url());
    if (u.hostname !== "localhost") { outside.push(req.url()); return r.fulfill({ status: 200, body: "" }); }
    if (u.pathname.startsWith("/app/api/")) {
      const key = u.pathname.replace("/app/api/", "");
      seen.push({ method: req.method(), key, body: req.postData() || "", at: Date.now() });
      const headers = { "X-Daash-Units": units };
      if (key === "event") return r.fulfill({ json: { ok: true }, headers });
      if (key === "today" && todayPayload) return r.fulfill({ json: todayPayload, headers });
      const m = key.match(/^session\/(.+)$/);
      if (m && sessions[m[1]]) return r.fulfill({ json: sessions[m[1]], headers });
      return r.fulfill({ json: { error: "not in this test" }, headers });
    }
    const fp = path.join(DIR, u.pathname.replace(/^\/app\/?/, "") || "index.html");
    if (fs.existsSync(fp) && fs.statSync(fp).isFile()) return r.fulfill({ body: fs.readFileSync(fp), contentType: TYPES[path.extname(fp)] || "application/octet-stream" });
    return r.fulfill({ status: 404, body: "" });
  });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.clock.install({ time: new Date(`${today}T09:00:00Z`) });
  await page.goto(`http://localhost/app/${hash}`);
  await page.waitForTimeout(700);
  return { ctx, page, seen, errors, outside };
}

const picture = (page) => page.waitForFunction(() => { const i = document.getElementById("share-img"); return i && i.src.startsWith("blob:") && !document.getElementById("share-go").disabled; });
async function redrawn(page, act) {
  const before = await page.evaluate(() => document.getElementById("share-img").src);
  await act();
  await page.waitForFunction((b) => { const i = document.getElementById("share-img"); return i && i.src !== b && i.src.startsWith("blob:") && !document.getElementById("share-go").disabled; }, before);
}
const sheetOf = async (page) => {
  const drawn = await page.evaluate(() => window.__drawn);
  return {
    kicker: (drawn.find((r) => r.font.includes("600 30px") && r.x === 84) || {}).t,
    title: drawn.filter((r) => /(700|bold) 80px/.test(r.font)).map((r) => r.t),
    chip: (drawn.find((r) => r.font.includes("600 30px") && r.x === 144) || {}).t,
    facts: drawn.filter((r) => (/(700|bold) 72px/.test(r.font) || (r.font.includes("500 36px") && r.x !== 152))).map((r) => r.t),
    lines: drawn.filter((r) => r.font.includes("500 36px") && r.x === 152).map((r) => r.t),
    wordmark: drawn.filter((r) => r.font.includes("italic 800 44px")).map((r) => r.t),
    all: drawn.map((r) => r.t),
    alt: await page.evaluate(() => document.getElementById("share-img").alt),
  };
};
// Opens a session's share sheet from its own screen.
async function sessionSheet(browser, date, o = {}) {
  const p = await open(browser, { hash: `#/session/${date}?from=today`, ...o });
  await p.page.click('[data-share="session"]');
  await picture(p.page);
  return p;
}
const pngSize = (b64) => {
  const b = Buffer.from(b64, "base64");
  return { sig: b.subarray(0, 8).toString("hex"), w: b.readUInt32BE(16), h: b.readUInt32BE(20) };
};
const PACE = /\d:\d{2}|bpm|\bHR\b|\d+ W\b/;

(async () => {
  const browser = await chromium.launch();
  try {
    // -- the words -------------------------------------------------------------
    console.log("an intervals session, tomorrow");
    let p = await sessionSheet(browser, "2026-12-01");
    let s = await sheetOf(p.page);
    check("the day reads Tomorrow", s.kicker === "TOMORROW · TUE 1 DEC", s.kicker);
    check("the title is the session's own", same(s.title, ["Intervals 5 × 1 km"]), s.title);
    check("the kind is named, not only coloured", s.chip === "Quality", s.chip);
    check("distance and time", same(s.facts, ["11 km", "about 56 min"]), s.facts);
    check("paces on: the structure in plain words, the target on the work line", same(s.lines, SESSION_LINES["2026-12-01"]), s.lines);
    check("a quiet wordmark and nothing else at the foot", same(s.wordmark, ["Daash"]), s.wordmark);
    check("the alt text says what the picture shows", s.alt === "Tomorrow, Tue 1 Dec. Intervals 5 × 1 km. Quality. 11 km. About 56 min. Warm-up 15 min easy. 5 × 1 km hard · 4:05–4:15 /km. 2 min jog between. Cool-down 10 min easy.", s.alt);
    check("the note, the watch and the readiness are not drawn", !s.all.some((t) => /note that never|watch|readiness|Garmin/i.test(t)), s.all);
    const off = await p.page.locator("#share-paces");
    check("Include paces is on to start", (await off.getAttribute("aria-pressed")) === "true");
    await redrawn(p.page, () => off.click());
    s = await sheetOf(p.page);
    check("paces off: the same structure with no target", same(s.lines, ["Warm-up 15 min easy", "5 × 1 km hard", "2 min jog between", "Cool-down 10 min easy"]), s.lines);
    check("paces off: no pace, heart rate or power anywhere drawn or described", !s.all.some((t) => PACE.test(t)) && !PACE.test(s.alt), s.all);
    check("paces off: the toggle says so", (await off.getAttribute("aria-pressed")) === "false");
    check("the note under the toggle", /Off hides every pace and heart-rate number\./.test(await p.page.textContent("#sheet")));
    check("no page error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("a threshold session, a later day");
    p = await sessionSheet(browser, "2026-12-02");
    s = await sheetOf(p.page);
    check("a later day is just the date", s.kicker === "WED 2 DEC", s.kicker);
    check("distance and an hour's time", same(s.facts, ["11.8 km", "about 1 h 02 min"]), s.facts);
    check("no effort word on a threshold rep, the pace on it", same(s.lines, ["Warm-up 15 min easy", "3 × 2 km · 4:27–4:47 /km", "3 min jog between", "Cool-down 10 min easy"]), s.lines);
    await p.ctx.close();

    console.log("an easy run, today");
    p = await sessionSheet(browser, TODAY);
    s = await sheetOf(p.page);
    check("the day reads Today", s.kicker === "TODAY · MON 30 NOV", s.kicker);
    check("easy says easy, with its pace", same(s.lines, ["8 km easy · 5:10–5:20 /km"]), s.lines);
    await redrawn(p.page, () => p.page.click("#share-paces"));
    s = await sheetOf(p.page);
    check("paces off, still says easy", same(s.lines, ["8 km easy"]), s.lines);
    await p.ctx.close();

    console.log("a long run, a race and strength");
    p = await sessionSheet(browser, "2026-12-03");
    s = await sheetOf(p.page);
    check("a long run that is one step says nothing twice: no lines", s.lines.length === 0 && same(s.facts, ["17 km", "about 1 h 33 min"]), s);
    check("and no toggle when there is nothing to hide", (await p.page.locator("#share-paces").count()) === 0);
    await p.ctx.close();
    p = await sessionSheet(browser, "2027-04-25");
    s = await sheetOf(p.page);
    check("a race is the race: no Race: prefix, the date is the day", same(s.title, ["London Marathon"]) && s.kicker === "SUN 25 APR", s);
    check("the race has its kind word", s.chip === "Race", s.chip);
    check("no steps card for a race", s.lines.length === 0 && same(s.facts, ["42.2 km", "about 3 h 31 min"]), s);
    await p.ctx.close();
    p = await sessionSheet(browser, "2026-12-04");
    s = await sheetOf(p.page);
    check("strength: time only, exercises as lines", same(s.facts, ["about 40 min"]) && same(s.lines, ["Goblet squat · 10 reps", "Plank · 45 s"]), s);
    await p.ctx.close();

    console.log("miles");
    p = await sessionSheet(browser, "2026-12-05", { units: "mi" });
    s = await sheetOf(p.page);
    check("the units header sets the page's MILES flag", (await p.page.evaluate(() => localStorage.getItem("daash-miles"))) === "1");
    check("distance in miles, the screen's own D(): 11 km is 6.8 mi", same(s.facts, ["6.8 mi", "about 56 min"]), s.facts);
    check("amounts and paces as the server wrote them, per mile", same(s.lines, ["Warm-up 15 min easy", "5 × 0.6 mi hard · 6:34–6:50 /mi", "2 min jog between", "Cool-down 10 min easy"]), s.lines);
    check("no kilometre left but the session's own name", !s.all.some((t) => /\bkm\b/.test(t) && !s.title.includes(t)), s.all);
    check("the alt text reads miles too", /6\.8 mi\./.test(s.alt) && /6:34–6:50 \/mi/.test(s.alt) && !/\d km\b/.test(s.alt.replace("Intervals 5 × 1 km", "")), s.alt);
    await redrawn(p.page, () => p.page.click("#share-paces"));
    s = await sheetOf(p.page);
    check("paces off in miles: no pace per mile left", same(s.lines, ["Warm-up 15 min easy", "5 × 0.6 mi hard", "2 min jog between", "Cool-down 10 min easy"]) && !s.all.some((t) => PACE.test(t) || /\/mi/.test(t)), s.lines);
    await p.ctx.close();
    p = await sessionSheet(browser, "2026-12-05");
    s = await sheetOf(p.page);
    check("the same session answered without the miles header reads km (nothing converts the page's own text)", same(s.facts, ["11 km", "about 56 min"]) && s.lines.includes("5 × 0.6 mi hard · 6:34–6:50 /mi"), s);
    await p.ctx.close();

    console.log("a pace in the title, heart rate and power");
    p = await sessionSheet(browser, "2026-12-06");
    s = await sheetOf(p.page);
    check("paces on: the title as named", same(s.title, ["Easy 8 km @ 5:30"]), s.title);
    check("the toggle is there for a pace in the title", (await p.page.locator("#share-paces").count()) === 1);
    await redrawn(p.page, () => p.page.click("#share-paces"));
    s = await sheetOf(p.page);
    check("paces off: the title loses its pace", same(s.title, ["Easy 8 km"]), s.title);
    check("and nothing drawn has a pace", !s.all.some((t) => PACE.test(t)), s.all);
    await p.ctx.close();
    p = await sessionSheet(browser, "2026-12-11");
    s = await sheetOf(p.page);
    check("heart rate on a rep, on", s.lines.includes("5 × 1 km hard · 150–160 bpm") && s.lines.includes("90 s jog between"), s.lines);
    await redrawn(p.page, () => p.page.click("#share-paces"));
    s = await sheetOf(p.page);
    check("heart rate off, in the title too", same(s.title, ["Heart rate 5 × 1 km"]) && !s.all.some((t) => PACE.test(t)) && !PACE.test(s.alt), s);
    await p.ctx.close();
    p = await sessionSheet(browser, "2026-12-12");
    s = await sheetOf(p.page);
    check("power on a rep and a rest between", s.lines.includes("4 × 90 s hard · 210–230 W") && s.lines.includes("Rest between"), s.lines);
    await p.ctx.close();

    console.log("titles a person types: paces off leaves a clean title");
    for (const [i, [name, want]] of TITLES.entries()) {
      p = await sessionSheet(browser, TITLE_DAY(i));
      s = await sheetOf(p.page);
      check(`paces on keeps "${name}"`, s.title.join(" ") === name, s.title);
      if (want === name) {
        check(`"${name}" has no pace, so no toggle and no change`, (await p.page.locator("#share-paces").count()) === 0);
      } else {
        await redrawn(p.page, () => p.page.click("#share-paces"));
        s = await sheetOf(p.page);
        check(`paces off: "${name}" reads "${want}"`, s.title.join(" ") === want && s.alt.includes(`. ${want}.`) && !s.all.some((t) => PACE.test(t)), [s.title, s.alt]);
      }
      await p.ctx.close();
    }
    p = await sessionSheet(browser, "2026-12-13", { units: "mi" });
    s = await sheetOf(p.page);
    check("miles: the title stays the person's own words, as the screen shows it", same(s.title, ["Easy 8 km @ 5:30"]) && same(s.facts, ["5 mi", "about 44 min"]), [s.title, s.facts]);
    await redrawn(p.page, () => p.page.click("#share-paces"));
    s = await sheetOf(p.page);
    check("miles, paces off: no pace left", same(s.title, ["Easy 8 km"]) && !s.all.some((t) => PACE.test(t)), s.title);
    await p.ctx.close();

    console.log("a repeat of more than two steps");
    p = await sessionSheet(browser, "2026-12-14");
    s = await sheetOf(p.page);
    check("one line per step, the target kept, nothing cut", same(s.lines, ["Warm-up 10 min easy", "5 × 400 m hard · 3:40–3:50 /km", "Then 200 m jog", "Then 200 m hard", "Then 1 min rest", "Cool-down 10 min easy"]), s.lines);
    await p.ctx.close();
    p = await sessionSheet(browser, "2026-12-15");
    s = await sheetOf(p.page);
    check("too long for six lines: it folds back into one", s.lines.length === 3 && s.lines[1].startsWith("4 × 400 m hard, 200 m jog"), s.lines);
    await p.ctx.close();

    console.log("a session with ten steps");
    p = await sessionSheet(browser, "2026-12-07");
    s = await sheetOf(p.page);
    check("five lines and how many more", s.lines.length === 6 && same(s.lines.slice(0, 5), ["1 km", "2 km", "3 km", "4 km", "5 km"]) && s.lines[5] === "+ 5 more steps", s.lines);
    check("the alt text has the same lines", s.alt.endsWith("5 km. + 5 more steps."), s.alt);
    await p.ctx.close();

    // -- the picture and the way out -----------------------------------------------
    console.log("sharing the file");
    p = await sessionSheet(browser, "2026-12-01");
    check("the button says Share", (await p.page.textContent("#share-go")).trim() === "Share");
    await p.page.click("#share-go");
    await p.page.waitForTimeout(300);
    let shared = await p.page.evaluate(() => window.__shared);
    check("one image file went to the share", shared.length === 1 && shared[0].count === 1 && same(shared[0].keys, ["files"]) && shared[0].type === "image/png"
      && shared[0].name === "daash-session-2026-12-01.png" && shared[0].size > 5000, shared.map((x) => ({ ...x, b64: "" })));
    const dims = pngSize(shared[0].b64);
    check("a PNG, 1080 x 1350", dims.sig === "89504e470d0a1a0a" && dims.w === 1080 && dims.h === 1350, dims);
    const corner = (look) => p.page.evaluate(async () => {
      const bmp = await createImageBitmap(await (await fetch(document.getElementById("share-img").src)).blob());
      const c = document.createElement("canvas"); c.width = 1; c.height = 1;
      const x = c.getContext("2d"); x.drawImage(bmp, 2, 2, 1, 1, 0, 0, 1, 1);
      return [...x.getImageData(0, 0, 1, 1).data].slice(0, 3);
    });
    check("dark by default", same(await corner(), [0x16, 0x16, 0x14]), await corner());
    await redrawn(p.page, () => p.page.click('[data-look="light"]'));
    check("Light is the other look", same(await corner(), [0xF5, 0xF4, 0xF0]) && (await p.page.getAttribute('[data-look="light"]', "aria-checked")) === "true", await corner());
    const events = p.seen.filter((r) => r.key === "event" && JSON.parse(r.body).name === "share_session");
    check("share_session was counted once, with only source and include_targets", events.length === 1
      && same(JSON.parse(events[0].body), { name: "share_session", properties: { source: "session", include_targets: "on" } }), events.map((e) => e.body));
    check("no page error", p.errors.length === 0, p.errors.join("; "));

    console.log("nothing leaves the page to make it");
    const sent = p.seen.filter((r) => r.method === "POST" && r.key !== "event" && r.key !== "strength/sync");
    const carried = p.seen.filter((r) => r.body && /Intervals|Warm-up|4:05|PNG|iVBOR/.test(r.body));
    check("no request but the event posted a body", sent.length === 0, sent);
    check("no request body carries the session or the picture", carried.length === 0, carried.map((r) => r.key));
    check("every request made is to Daash's own app", p.outside.length === 0, p.outside);
    await p.ctx.close();

    console.log("a cancelled or failed share");
    p = await sessionSheet(browser, "2026-12-01");
    await p.page.evaluate(() => { window.__shareError = "AbortError"; });
    await p.page.click("#share-go");
    await p.page.waitForTimeout(300);
    check("cancelled says nothing", (await p.page.textContent("#share-status")) === "" && (await p.page.textContent("#share-go")).trim() === "Share", await p.page.textContent("#share-status"));
    check("and counts nothing", p.seen.filter((r) => r.key === "event" && /share_session/.test(r.body)).length === 0);
    await p.page.evaluate(() => { window.__shareError = "NotAllowedError"; });
    await p.page.click("#share-go");
    await p.page.waitForTimeout(300);
    check("another failure says so quietly", (await p.page.textContent("#share-status")) === "Sharing didn't work here. Save the image instead.", await p.page.textContent("#share-status"));
    check("and the button becomes Save image", (await p.page.textContent("#share-go")).trim() === "Save image");
    check("and counts nothing", p.seen.filter((r) => r.key === "event" && /share_session/.test(r.body)).length === 0);
    check("the sheet is still there to use", (await p.page.locator("#share-img").count()) === 1);
    check("no page error", p.errors.length === 0, p.errors.join("; "));
    await p.ctx.close();

    console.log("a browser that can't share files");
    p = await sessionSheet(browser, "2026-12-01", { canShare: false });
    check("the button says Save image", (await p.page.textContent("#share-go")).trim() === "Save image", await p.page.textContent("#share-go"));
    const [download] = await Promise.all([p.page.waitForEvent("download"), p.page.click("#share-go")]);
    check("it downloads the PNG", download.suggestedFilename() === "daash-session-2026-12-01.png", download.suggestedFilename());
    const file = await download.path();
    const head8 = fs.readFileSync(file).subarray(0, 8).toString("hex");
    check("a real PNG", head8 === "89504e470d0a1a0a", head8);
    await p.page.waitForTimeout(200);
    check("the toast says Image saved", (await p.page.textContent("#toast")) === "Image saved", await p.page.textContent("#toast"));
    check("and the sheet is closed", (await p.page.locator("#share-img").count()) === 0);
    const saved = p.seen.filter((r) => r.key === "event" && /share_session/.test(r.body));
    check("a save is counted once the same way", saved.length === 1 && same(JSON.parse(saved[0].body).properties, { source: "session", include_targets: "on" }), saved.map((e) => e.body));
    await p.ctx.close();

    // -- where the buttons are -------------------------------------------------------
    console.log("the session screen");
    p = await open(browser, { hash: "#/session/2026-12-01?from=today" });
    let btn = p.page.getByRole("button", { name: "Share this session as an image" });
    check("Share sits on the session screen", (await btn.count()) === 1);
    const box = await btn.boundingBox(), back = await p.page.locator(".back").boundingBox();
    check("level with the way back, 44 px high", box.height >= 44 && Math.abs(box.y - back.y) < 4, { box, back });
    check("secondary: outlined, not the red or the filled pill", await btn.evaluate((b) => !b.classList.contains("light") && !b.classList.contains("red")));
    check("one filled pill at most on the screen", (await p.page.locator("#screen .pill.light, #screen .pill.red").count()) <= 1);
    check("nothing scrolls sideways at 390", await p.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.ctx.close();
    for (const [name, date] of [["a rest day", "2026-12-08"], ["a finished run", "2026-12-09"], ["a past day", "2026-11-29"], ["a missed session", "2026-12-10"]]) {
      p = await open(browser, { hash: `#/session/${date}?from=today` });
      check(`no Share on ${name}`, (await p.page.locator("[data-share]").count()) === 0);
      await p.ctx.close();
    }
    p = await open(browser, { hash: "#/session/2026-12-01?from=today", viewport: { width: 1280, height: 800 } });
    check("the desktop panel has it too", (await p.page.locator("#panel [data-share]").count()) === 1);
    await p.page.locator("#panel [data-share]").click();
    await picture(p.page);
    check("and opens the sheet", /Share this session/.test(await p.page.textContent("#sheet")));
    await p.ctx.close();

    // Dec 7: one small share icon at the Next card's top right, for that card's session. The old
    // Share pill and the "Share tomorrow's run" row are gone; tomorrow is shared from its Plan row.
    console.log("Today, the Next card's share icon");
    const both = { [TODAY]: SESSIONS[TODAY], "2026-12-01": SESSIONS["2026-12-01"] };
    p = await open(browser, { hash: "#/today", todayPayload: todayScreen(TODAY, TODAY, both) });
    const icon = p.page.locator('.next-top [data-share="today_card"]');
    check("one share icon, at the card's top right", (await icon.count()) === 1 && (await p.page.locator("#screen [data-share]").count()) === 1);
    check("it is named Share this session", (await p.page.getByRole("button", { name: "Share this session", exact: true }).count()) === 1);
    const ib = await icon.boundingBox();
    const glyph = await icon.locator("svg").boundingBox();
    check("a 20 px glyph in a 44 px target", ib.width >= 44 && ib.height >= 44 && Math.round(glyph.width) === 20 && Math.round(glyph.height) === 20,
      JSON.stringify([ib.width, ib.height, glyph.width, glyph.height]));
    const cardBox = await p.page.locator('section[aria-label="Next session"]').boundingBox();
    check("the target stays inside the card", ib.x >= cardBox.x && ib.x + ib.width <= cardBox.x + cardBox.width + 0.5 && ib.y >= cardBox.y - 0.5,
      JSON.stringify([ib, cardBox]));
    check("muted until pressed", await icon.evaluate((b) => getComputedStyle(b).color === getComputedStyle(document.querySelector(".meta")).color));
    check("no Share pill on the card, and no row under it",
      (await p.page.locator(".next-pills [data-share], .next-pills .share-pill").count()) === 0 && (await p.page.locator(".share-row").count()) === 0
      && !/Share tomorrow/.test(await p.page.textContent("#screen")));
    const label = (await p.page.locator(".next-label").innerText()).replace(/\s+/g, " ").trim();
    // This test's card is labelled plain NEXT; on a real Today it reads NEXT · TODAY · on your watch.
    check("the watch line sits in the label, after it", /^NEXT · on your watch$/i.test(label), label);
    const lb = await p.page.locator(".next-label").boundingBox();
    check("label on the left, icon on the right, on one line", lb.x + lb.width <= ib.x + 1 && Math.abs((lb.y + lb.height / 2) - (ib.y + ib.height / 2)) < 12,
      JSON.stringify([lb, ib]));
    const pills = await p.page.$$eval(".next-pills > *", (xs) => xs.map((x) => { const r = x.getBoundingClientRect(); return { t: x.textContent.trim(), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; }));
    const inner = await p.page.locator(".next-pills").boundingBox();
    // No Share among them. Not feeling 100% joins Move on the second row when it is offered (app_not100_test.js).
    check("See the session is full width, with Move on the row under it, each 44 px high",
      same(pills.map((x) => x.t), ["See the session", "Move"]) && Math.abs(pills[0].w - inner.width) <= 1
      && pills[1].y > pills[0].y && pills.every((x) => x.h === 44), JSON.stringify(pills));
    check("one filled pill on Today", (await p.page.locator("#screen .pill.light, #screen .pill.red").count()) === 1);
    check("nothing scrolls sideways at 390", await p.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await icon.click();
    await picture(p.page);
    s = await sheetOf(p.page);
    check("it opens this session's picture, the same sheet as before", /Share this session/.test(await p.page.textContent("#sheet")) && s.kicker === "TODAY · MON 30 NOV", s.kicker);
    await p.page.click("#share-go");
    await p.page.waitForTimeout(300);
    let told = p.seen.filter((r) => r.key === "event" && /share_session/.test(r.body)).map((r) => JSON.parse(r.body).properties);
    check("counted once as share_session with source today_card, and no old button name",
      told.length === 1 && told[0].source === "today_card" && !("where" in told[0]) && same(Object.keys(told[0]).sort(), ["include_targets", "source"]), JSON.stringify(told));
    await p.ctx.close();

    console.log("Today at 360 px, and when tomorrow's session is next");
    p = await open(browser, { hash: "#/today", todayPayload: todayScreen(TODAY, TODAY, both), viewport: { width: 360, height: 800 } });
    const narrow = await p.page.$$eval(".next-pills > *", (xs) => xs.map((x) => { const r = x.getBoundingClientRect(); return { t: x.textContent.trim(), y: Math.round(r.y), h: Math.round(r.height) }; }));
    check("at 360 px the buttons are still 44 px high, the primary above the rest",
      narrow.length === 2 && narrow[1].y > narrow[0].y && narrow.every((x) => x.h === 44), JSON.stringify(narrow));
    check("nothing scrolls sideways at 360", await p.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.ctx.close();
    const tom = { "2026-12-01": SESSIONS["2026-12-01"], "2026-12-03": SESSIONS["2026-12-03"] };
    p = await open(browser, { hash: "#/today", todayPayload: todayScreen(TODAY, "2026-12-01", tom) });
    check("the icon shares the card's own session, which is tomorrow's", (await p.page.locator('.next-top [data-share="today_card"]').getAttribute("data-day")) === "2026-12-01");
    await p.page.click('.next-top [data-share]');
    await picture(p.page);
    s = await sheetOf(p.page);
    check("and opens tomorrow's picture", s.kicker === "TOMORROW · TUE 1 DEC", s.kicker);
    await p.ctx.close();
    p = await open(browser, { hash: "#/today", todayPayload: todayScreen(TODAY, TODAY, both), sessions: {} });
    await p.page.click('.next-top [data-share]');
    await p.page.waitForTimeout(400);
    check("a session that can't be fetched says so and opens nothing", (await p.page.textContent("#toast")) === "Couldn't get that session. Try again." && (await p.page.locator("#share-img").count()) === 0,
      await p.page.textContent("#toast"));
    await p.ctx.close();

    // -- names, targets, zoom --------------------------------------------------------
    console.log("controls, names and size");
    p = await sessionSheet(browser, "2026-12-01");
    const controls = await p.page.evaluate(() => [...document.querySelectorAll("#sheet button")].map((b) => {
      const r = b.getBoundingClientRect();
      return { name: (b.getAttribute("aria-label") || b.textContent).trim(), h: Math.round(r.height), w: Math.round(r.width) };
    }));
    check("every button has a name and is at least 44 px high", controls.length === 5 && controls.every((c) => c.name && c.h >= 44 && c.w >= 44), controls);
    check("the look is a radio group named Look", (await p.page.getByRole("radiogroup", { name: "Look" }).count()) === 1
      && (await p.page.getByRole("radio").count()) === 2);
    check("the sheet is a dialog and the picture has alt", (await p.page.getByRole("dialog").count()) === 1 && (await p.page.getByRole("img", { name: /Tomorrow, Tue 1 Dec/ }).count()) === 1);
    check("the status line is announced", (await p.page.locator('#share-status[role="status"]').count()) === 1);
    check("nothing scrolls sideways with the sheet open", await p.page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await p.page.keyboard.press("Escape");
    check("Escape closes it", (await p.page.locator("#share-img").count()) === 0);
    await p.ctx.close();
    p = await sessionSheet(browser, "2026-12-01", { viewport: { width: 195, height: 422 }, scale: 2 });
    const fit = await p.page.evaluate(() => {
      const sh = document.querySelector(".sheet");
      return { sheetWide: sh.scrollWidth > sh.clientWidth,
        scrolls: sh.scrollHeight > sh.clientHeight, buttons: [...sh.querySelectorAll("button")].every((b) => b.getBoundingClientRect().right <= innerWidth + 1) };
    });
    check("at 200% zoom nothing is cut off sideways and the sheet scrolls", !fit.sheetWide && fit.buttons && fit.scrolls, fit);
    if (SAMPLES) await p.page.screenshot({ path: path.join(SAMPLES, "sheet-200pct.png") });
    await p.ctx.close();

    // -- the palette -----------------------------------------------------------------
    console.log("the colours");
    const src = fs.readFileSync(path.join(DIR, "app.js"), "utf8");
    const block = (name) => src.slice(src.indexOf(`const ${name} = {`)).split(/\n\};\n/)[0] + "\n};";
    const { PALETTE, SHARE_VARS } = new Function(`${block("PALETTE")}\n${block("SHARE_VARS")}\nreturn { PALETTE, SHARE_VARS };`)();
    p = await open(browser, { hash: "#/session/2026-12-01?from=today" });
    for (const look of ["dark", "light"]) {
      const css = await p.page.evaluate(([l, vars]) => {
        document.documentElement.setAttribute("data-theme", l);
        const cs = getComputedStyle(document.documentElement);
        return Object.fromEntries(Object.entries(vars).map(([k, v]) => [k, cs.getPropertyValue(v).trim().toUpperCase()]));
      }, [look, SHARE_VARS]);
      check(`the ${look} palette is the app's own ${look} colours`, same(css, Object.fromEntries(Object.entries(PALETTE[look]).map(([k, v]) => [k, v.toUpperCase()]))), css);
    }
    await p.ctx.close();

    // -- sample pictures, from the real drawing ---------------------------------------
    if (SAMPLES) {
      fs.mkdirSync(SAMPLES, { recursive: true });
      const shoot = async (file, date, o = {}, act) => {
        const q = await sessionSheet(browser, date, o);
        if (act) await act(q.page);
        await q.page.click("#share-go");
        await q.page.waitForTimeout(300);
        const out = await q.page.evaluate(() => window.__shared[0].b64);
        fs.writeFileSync(path.join(SAMPLES, file), Buffer.from(out, "base64"));
        await q.ctx.close();
      };
      await shoot("intervals-paces-on.png", "2026-12-01");
      await shoot("intervals-light.png", "2026-12-01", {}, (pg) => redrawn(pg, () => pg.click('[data-look="light"]')));
      await shoot("easy-paces-off.png", TODAY, {}, (pg) => redrawn(pg, () => pg.click("#share-paces")));
      await shoot("race-day.png", "2027-04-25");
      await shoot("long-run-miles.png", "2026-12-03", { sessions: { ...SESSIONS, "2026-12-03": { ...SESSIONS["2026-12-03"], km: 17.7, steps: [step("Run", "11 mi", { colour: "long" })] } }, units: "mi" });
      await shoot("strength.png", "2026-12-04");
      await shoot("ten-steps.png", "2026-12-07");
      await shoot("intervals-miles.png", "2026-12-05", { units: "mi" });
    }
  } finally {
    await browser.close();
  }
  console.log(failed ? `\n${failed} failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})();
