// The plan card and the share page, in a real browser.
//
// Both ran only in people's chats until the card broke twice on one Sunday
// (Oct 25): a progress answer crashed it ("(w.extra || []).slice is not a
// function"), and an opened run drew every lap the same width. Neither was
// caught, because nothing here drew the card. This draws it the way a chat
// does, with a stand-in host answering its messages, and fails on any error
// the page throws.
//
// Run: node tests/card_test.js   (needs the playwright package and Chromium)

const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require("playwright");

const ROOT = path.join(__dirname, "..");
const CARD = fs.readFileSync(process.env.CARD_FILE || path.join(ROOT, "garmin_mcp", "ui", "plan.html"), "utf8");
const SHARE = "file://" + path.join(ROOT, "docs", "share", "index.html");
const SESSION_CARD = fs.readFileSync(path.join(ROOT, "garmin_mcp", "ui", "session.html"), "utf8");
const RUN_CARD = fs.readFileSync(path.join(ROOT, "garmin_mcp", "ui", "run.html"), "utf8");

let failed = 0;
function check(name, ok, detail) {
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}${!ok && detail ? " — " + String(detail).slice(0, 300) : ""}`);
  if (!ok) failed += 1;
}

const monday = (() => { const t = new Date(); t.setDate(t.getDate() - (t.getDay() + 6) % 7); return t; })();
const md = (o) => { const t = new Date(monday); t.setDate(t.getDate() + o); return t.toISOString().slice(0, 10); };

// A long run with three reps, as get_activity_details answers for it.
const DETAILS = {
  summary: { distance_km: 17.29, duration: "1h 21m 08s", duration_seconds: 4868, pace_per_km: "4:41 /km", location: "Tower Hamlets",
    heart_rate: { average_bpm: 144, max_bpm: 168 } },
  splits: [
    { split: 1, intensity: "warmup", distance_km: 6, duration: "30m 03s", pace_per_km: "5:01 /km", avg_hr: 132 },
    { split: 2, distance_km: 2, duration: "8m 02s", pace_per_km: "4:01 /km", avg_hr: 159 },
    { split: 3, intensity: "recovery", distance_km: 0.17, duration: "1m 00s", pace_per_km: "5:55 /km", avg_hr: 154 },
    { split: 4, distance_km: 2, duration: "8m 00s", pace_per_km: "4:00 /km", avg_hr: 163 },
    { split: 5, intensity: "recovery", distance_km: 0.17, duration: "1m 00s", pace_per_km: "5:45 /km", avg_hr: 157 },
    { split: 6, distance_km: 2, duration: "7m 59s", pace_per_km: "4:00 /km", avg_hr: 162 },
    { split: 7, intensity: "recovery", distance_km: 0.19, duration: "1m 00s", pace_per_km: "5:11 /km", avg_hr: 161 },
    { split: 8, intensity: "cooldown", distance_km: 4.76, duration: "24m 04s", pace_per_km: "5:03 /km", avg_hr: 142 },
  ],
  same_route: { this_run_rank: "1 of 4 by pace" },
};
const PLAN = {
  source: "calendar", current_plan: { label: "B1", goal: "Base block (Norwegian singles style): 4 weeks" },
  weeks: [{ week: 1, starts: md(0), current: true, sessions: [{ date: md(0), day: "Mon", name: "Full body (runner) v2", type: "strength",
    sport: "strength", kind: "strength", status: "done", activity_id: 8, actual: "38m 58s" }, { date: md(2), day: "Wed", name: "Long 18km w 3x2km sub-T", type: "long",
    sport: "run", status: "done", activity_id: 7, actual_km: 17.29, actual_pace: "4:41 /km", actual_bpm: 144, planned_km: 18.1 }] }],
  next_session: null,
};
// get_progress counts a week's unplanned runs where get_plan lists them.
const PROGRESS = {
  weeks: [
    { week_of: md(-14), current: false, planned: 3, completed: 3, complete: true, missed: [], extra: 1 },
    { week_of: md(-7), current: false, planned: 3, completed: 3, complete: true, missed: [], extra: 2 },
    { week_of: md(0), current: true, planned: 2, completed: 1, complete: false, missed: [], extra: 0 },
  ],
  completed: 7, planned: 8,
  sessions: [md(-14), md(-12), md(-10), md(-7), md(-5), md(-3), md(0)].map((d) => ({ date: d, done_on: d, name: "Easy 8k", sport: "run", actual_km: 8 })),
  missed: [], unplanned: [{ date: md(-6), name: "Run", sport: "run" }],
  upcoming: [{ date: md(3), name: "Threshold 3x2k", sport: "run" }],
};

// One session, as get_session answers for it: a threshold session changed a
// moment ago, on a week with a strength day and a long run.
const SESSION = {
  card: "session", date: md(2), today: md(1),
  week: { label: "Week 3", starts: md(0), done: 1, planned: 4, days: [
    { date: md(0), type: "strength", status: "done" }, { date: md(1) }, { date: md(2), type: "threshold", status: "ahead" },
    { date: md(3), type: "easy", status: "ahead" }, { date: md(4) }, { date: md(5) }, { date: md(6), type: "long", status: "ahead" }] },
  session: { name: "Sub-T 3 × 2 km", type: "threshold", kind: "run", status: "ahead", key: true, workout_id: 7 },
  totals: { km: 10.9, minutes: 49, rep: { label: "Rep pace /km", value: "3:58–4:08" }, estimated: true },
  segments: [{ k: "easy", km: 2, part: "wu", secs: 618 }, { k: "work", km: 2, secs: 486 }, { k: "rec", km: 0.29, secs: 90, by: "time" },
    { k: "work", km: 2, secs: 486 }, { k: "rec", km: 0.29, secs: 90, by: "time" }, { k: "work", km: 2, secs: 486 },
    { k: "rec", km: 0.29, secs: 90, by: "time" }, { k: "easy", km: 2, part: "cd", secs: 618 }],
  steps: [{ kind: "warmup", label: "Warm up", amount: "2 km" },
    { kind: "repeat", times: 3, steps: [{ kind: "interval", label: "Run", amount: "2 km", target: "3:58–4:08/km" }, { kind: "recovery", label: "Recover", amount: "90 s" }] },
    { kind: "cooldown", label: "Cool down", amount: "2 km" }],
  also: [{ name: "Core", type: "strength", kind: "strength" }],
  change: { was: "Sub-T 3 × 3 km", same_ends: true },
};

// The chat around the card: answers its handshake, sends it a tool result,
// answers the tools it calls, and keeps any link it asks to open.
function host(result, src = "card.html", refreshed = null) {
  return `<!doctype html><body><iframe id=f style="width:420px;height:1100px;border:0"></iframe><script>
const f = document.getElementById("f"); window.opened = null; window.asked = []; window.calls = [];
window.addEventListener("message", (e) => {
  const m = e.data; if (!m || !m.method) return;
  const reply = (r) => f.contentWindow.postMessage({ jsonrpc: "2.0", id: m.id, result: r }, "*");
  if (m.method === "ui/initialize") reply({ hostInfo: { name: "test" }, hostCapabilities: { openLinks: {} }, hostContext: { theme: "light", displayMode: "inline" } });
  if (m.method === "ui/notifications/initialized") f.contentWindow.postMessage({ jsonrpc: "2.0", method: "ui/notifications/tool-result", params: { structuredContent: ${JSON.stringify(result)}, content: [] } }, "*");
  if (m.method === "tools/call") window.calls.push(m.params);
  // Dec 18: with window.freshLinks set, the server gives a card a fresh link when tapped.
  if (m.method === "tools/call" && m.params.name === "card_app_link" && window.freshLinks) {
    const a = m.params.arguments || {};
    return reply({ structuredContent: { url: "https://daash.test/app/#/" + a.route + "?login=fresh" + (a.week ? "&week=" + a.week : "") + (a.focus ? "&focus=" + a.focus : "") + "&source=card" } });
  }
  if (m.method === "tools/call") reply({ structuredContent: m.params.name === "get_activity_details" ? ${JSON.stringify(DETAILS)}
    : m.params.name === "get_session" && ${JSON.stringify(refreshed)} ? ${JSON.stringify(refreshed)}
    : m.params.name === "get_plan" ? (${JSON.stringify(refreshed)} || { ...${JSON.stringify(PLAN)}, _card: "https://daash.test/card/seen?u=f&v=view2&s=sig" }) : { error: "not in this test" } });
  if (m.method === "ui/open-link") { window.opened = m.params.url; reply({}); }
  if (m.method === "ui/message") { window.asked.push((m.params.content[0] || m.params.content).text); reply({}); }
});
f.src = ${JSON.stringify(src)};
</script></body>`;
}

function decode(url) {
  const b = url.split("#")[1].replace(/-/g, "+").replace(/_/g, "/");
  return JSON.parse(Buffer.from(b, "base64").toString("utf8"));
}

(async () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "daash-card-"));
  // As the hosted server serves it: told where to say it opened.
  const OPENED = "<script>window.__DAASH_CARD_OPENED__ = \"https://daash.test/card/opened\";</script>\n";
  fs.writeFileSync(path.join(dir, "card.html"), CARD.replace("<script>", OPENED + "<script>"));
  const browser = await chromium.launch();
  const errors = [];
  // What the cards report back on the link their answer carries.
  const SEEN = "https://daash.test/card/seen?u=f&v=view1&s=sig";
  const pings = [];
  const listen = (page) => page.route("https://daash.test/**", (r) => {
    pings.push({ url: r.request().url(), body: JSON.parse(r.request().postData() || "{}") });
    return r.fulfill({ status: 204 });
  });
  async function open(result) {
    fs.writeFileSync(path.join(dir, "host.html"), host(result));
    const page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await listen(page);
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(1200);
    return { page, card: page.frames()[1] };
  }

  // Nov 19: a card drawn from a fresh answer looks once more a moment later
  // (15 s in a chat, 0.3 s here) and redraws if a session changed, so a move
  // made after it was drawn shows; an old chat's card doesn't ask at all.
  let caseNo = 0;
  async function catchingUp(result, refreshed, source = CARD, wait = "300") {
    // Each case its own file: the browser keeps a page it has loaded.
    const name = `catch-${++caseNo}`;
    fs.writeFileSync(path.join(dir, name + ".html"), host(result, name + "-card.html", refreshed));
    fs.writeFileSync(path.join(dir, name + "-card.html"), source.replace("<script>",
      OPENED + `<script>window.__DAASH_CATCH_UP_MS__ = ${wait};</script>\n<script>`));
    const page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await listen(page);
    await page.goto("file://" + path.join(dir, name + ".html"));
    await page.waitForTimeout(3000);
    const card = page.frames()[1];
    // The drawn card and its toast only: the page's own script holds the words too.
    const out = { text: await card.evaluate(() => ((document.getElementById("app") || {}).textContent || "")
        + " TOAST:" + ((document.querySelector(".head .note, .head .caught") || {}).textContent || "")),
      calls: await page.evaluate(() => window.calls.filter((c) => c._meta && c._meta["daash/refresh"] === "auto")) };
    await page.close();
    return out;
  }

  try {
    const now = Math.floor(Date.now() / 1000);
    const moved = JSON.parse(JSON.stringify(PLAN));
    moved.weeks[0].sessions.push({ date: md(6), day: "Sun", name: "HM pace 3x3k", type: "threshold", sport: "run", status: "ahead", planned_km: 15.7, workout_id: 9, schedule_id: 99 });
    console.log("a card catching up with a change made after it was drawn");
    let up = await catchingUp({ ...PLAN, as_of: now }, { ...moved, as_of: now + 15 });
    check("a fresh card looks again once, marked as its own look",
      up.calls.length === 1 && up.calls[0].name === "get_plan", JSON.stringify(up.calls));
    check("and redraws with the change, saying so",
      /15\.7/.test(up.text) && /Updated with the changes just made/.test(up.text), up.text.replace(/\s+/g, " ").slice(0, 300));
    up = await catchingUp({ ...PLAN, as_of: now }, { ...PLAN, as_of: now + 15 });
    check("with nothing changed it stays as it was, without a word",
      up.calls.length === 1 && !/Updated with the changes/.test(up.text) && /sub-T/.test(up.text) && !/15\.7/.test(up.text),
      up.text.replace(/\s+/g, " ").slice(0, 200));
    up = await catchingUp({ ...PLAN, as_of: now - 3600 }, { ...moved, as_of: now });
    check("a card from an old chat doesn't look again", up.calls.length === 0 && !/15\.7/.test(up.text),
      JSON.stringify(up.calls));
    up = await catchingUp({ ...PLAN }, { ...moved, as_of: now });
    check("nor does one whose answer carries no time", up.calls.length === 0, JSON.stringify(up.calls));

    // Dec 30: a chat looked a run up, which drew it, then changed it: the card has to follow.
    console.log("the session card catching up with a change made after it was drawn");
    const twice = "[300, 900]";
    const asWas = { ...SESSION, change: undefined, session: { ...SESSION.session, name: "12 km easy", type: "easy" }, as_of: now };
    const asIs = { ...asWas, session: { ...asWas.session, name: "5 km easy", workout_id: 8 }, change: { was: "12 km easy" } };
    up = await catchingUp(asWas, asIs, SESSION_CARD, twice);
    check("it looks again, marked as its own look, and shows the new run and what it was",
      up.calls.length === 1 && up.calls[0].name === "get_session" && up.calls[0].arguments.date === asWas.date
      && /5 km easy/.test(up.text) && /Was 12 km easy/.test(up.text), JSON.stringify(up).slice(0, 400));
    up = await catchingUp(asWas, asWas, SESSION_CARD, twice);
    check("with nothing changed it looks twice at most and stays as it was",
      up.calls.length === 2 && /12 km easy/.test(up.text) && !/Was /.test(up.text), JSON.stringify(up.calls));
    up = await catchingUp({ ...asWas, as_of: now - 3600 }, asIs, SESSION_CARD, twice);
    check("one from an old chat doesn't look", up.calls.length === 0 && !/5 km easy/.test(up.text), JSON.stringify(up.calls));
    up = await catchingUp({ ...asIs, as_of: now }, asIs, SESSION_CARD, twice);
    check("nor does one already showing the change", up.calls.length === 0 && /Was 12 km easy/.test(up.text), JSON.stringify(up.calls));
    // Jan 1: the button read "Open in Daash app", then "Move or edit this run" once the card had looked again.
    const linked = { ...asWas, app_url: "https://daash.test/app/#/plan?login=abc", app_label: "Open in Daash app" };
    up = await catchingUp(linked, { ...asIs, app_url: linked.app_url, app_label: "Move or edit this run" }, SESSION_CARD, twice);
    check("its button reads Open in Daash app before and after it looks again",
      /5 km easy/.test(up.text) && /Open in Daash app/.test(up.text) && !/Move or edit this run/.test(up.text), up.text.slice(0, 400));
    pings.length = 0;

    console.log("a progress answer");
    let { page, card } = await open({ ...PROGRESS, _card: SEEN });
    let text = await card.evaluate(() => document.body.innerText);
    check("draws the card rather than the error box", !/didn.t load|not a function/.test(text) && /This week|Week/.test(text), text.slice(0, 200));
    await page.close();

    const opened = pings.filter((p) => p.url.endsWith("/card/opened"));
    check("it says it opened, at once, before anything else",
      opened.length === 1 && opened[0].body.stage === "opened" && opened[0].body.card === "plan" && pings[0] === opened[0], JSON.stringify(opened));
    const seen = pings.filter((p) => !p.url.endsWith("/card/opened"));
    check("it reports the progress answer, then the plan it fetched for itself, each once",
      seen.map((p) => p.url.match(/v=(\w+)/)[1]).join() === "view1,view2" && seen.every((p) => p.body.ok), JSON.stringify(pings));
    pings.length = 0;

    console.log("the Daash app's link");
    // Nov 6: everyone's plan card, not only the redesign preview accounts see.
    const APP = "https://daash.test/app/#/plan?login=abc";
    ({ page, card } = await open({ ...PLAN, app: { url: APP, note: "x" }, _card: SEEN }));
    let app = await card.evaluate(() => {
      const b = [...document.querySelectorAll(".head button")].find((x) => x.textContent === "Open in Daash app");
      const title = document.querySelector(".head .title"), doc = document.documentElement;
      return { button: !!b, overflow: doc.scrollWidth > doc.clientWidth + 1,
        oneLine: !!b && b.getBoundingClientRect().height < 50,
        under: !!b && b.getBoundingClientRect().top >= title.getBoundingClientRect().bottom,
        filled: !!b && getComputedStyle(b).backgroundColor === "rgb(221, 44, 37)" };
    });
    check("Open in Daash is one red button under the title, on one line, without a sideways scroll",
      app.button && !app.overflow && app.oneLine && app.under && app.filled, JSON.stringify(app));
    await card.evaluate(() => [...document.querySelectorAll(".head button")].find((x) => x.textContent === "Open in Daash app").click());
    await page.waitForTimeout(200);
    // Nov 15: on the week the card shows, as the card's own link.
    const went = String(await page.evaluate(() => window.opened));
    check("and opens the app's link, on the week shown", went.startsWith(APP + "&week=") && /week=\d{4}-\d{2}-\d{2}/.test(went), went);
    const taps = pings.filter((p) => p.body.tap);
    check("and says it was tapped, and that the link opened, on the card's own link",
      taps.length === 1 && taps[0].url === SEEN && taps[0].body.tap === "open_in_daash" && taps[0].body.opened === true, JSON.stringify(taps));
    const linkAsks = await page.evaluate(() => window.calls.filter((c) => c.name === "card_app_link"));
    check("it asked the server for a fresh link first, for the week shown",
      linkAsks.length === 1 && linkAsks[0].arguments.route === "plan" && /^\d{4}-\d{2}-\d{2}$/.test(linkAsks[0].arguments.week || ""), JSON.stringify(linkAsks));
    // Dec 18: where the server gives one, the fresh link is what opens, on the same week.
    await page.evaluate(() => { window.freshLinks = true; window.opened = null; });
    await card.evaluate(() => [...document.querySelectorAll(".head button")].find((x) => x.textContent === "Open in Daash app").click());
    await page.waitForTimeout(200);
    const fresh = String(await page.evaluate(() => window.opened));
    check("a tap opens a fresh link from the server, not the one drawn with the card",
      fresh.startsWith("https://daash.test/app/#/plan?login=fresh&week=") && fresh.split("week=")[1].slice(0, 10) === went.split("week=")[1].slice(0, 10), fresh);
    await page.close();
    pings.length = 0;

    console.log("an opened run");
    ({ page, card } = await open({ ...PLAN, _card: SEEN }));
    await page.waitForTimeout(8000);
    const waited = pings.filter((p) => p.body.stage === "waiting");
    pings.splice(0, pings.length, ...pings.filter((p) => !p.url.endsWith("/card/opened")));
    check("the card reports once that it drew, and never that it was still waiting, with the app and how long it took",
      waited.length === 0 && pings.length === 1 && pings[0].url === SEEN && pings[0].body.card === "plan" && pings[0].body.ok === true
      && /^test/.test(pings[0].body.host) && pings[0].body.ms > 0 && /result/.test(pings[0].body.steps), JSON.stringify(pings));
    await card.getByText(/sub-T/).first().click();
    await page.waitForTimeout(800);
    const bars = await card.evaluate(() => [...document.querySelectorAll(".splits span")].map((b) => ({
      rest: b.classList.contains("rest"), grow: +getComputedStyle(b).flexGrow, h: parseFloat(b.style.height) })));
    check("each lap is drawn", bars.length === 8, bars.length);
    check("the reps in colour and the rest in grey", bars.filter((b) => !b.rest).length === 3 && bars[0].rest && bars[7].rest, JSON.stringify(bars));
    check("each as wide as it took: the warm-up widest, a recovery narrowest",
      bars[0].grow > bars[1].grow && bars[1].grow > bars[2].grow, JSON.stringify(bars.map((b) => b.grow)));
    check("and as tall as it was fast", bars[1].h > bars[0].h && bars[0].h > bars[2].h, JSON.stringify(bars.map((b) => b.h)));
    check("with a dashed line at the average", await card.evaluate(() => !!document.querySelector(".splits i")));

    console.log("a card whose answer never comes");
    // Oct 30: Claude's Android app sent no answer to a card at all. The card
    // says how far it got, so it's plain whether the app ever spoke to it.
    fs.writeFileSync(path.join(dir, "silent.html"), `<!doctype html><body><iframe id=f style="width:420px;height:600px;border:0"></iframe><script>
const f = document.getElementById("f");
window.addEventListener("message", (e) => { const m = e.data; if (m && m.method === "ui/initialize")
  f.contentWindow.postMessage({ jsonrpc: "2.0", id: m.id, result: { hostInfo: { name: "silent" }, hostContext: {} } }, "*"); });
f.src = "card.html";</script></body>`);
    const silent = await browser.newPage();
    silent.on("pageerror", (e) => errors.push(e.message));
    const from = pings.length;
    await listen(silent);
    await silent.goto("file://" + path.join(dir, "silent.html"));
    await silent.waitForTimeout(8800);
    const told = pings.slice(from).map((p) => p.body);
    check("says it opened, then at 8 seconds that it's still waiting, after the app answered it",
      told.length === 2 && told[0].stage === "opened" && told[1].stage === "waiting" && /^silent/.test(told[1].host)
      && /init ok > ready sent$/.test(told[1].steps), JSON.stringify(told));
    await silent.close();

    console.log("sharing that run");
    await card.getByText("Share this run").click();
    await page.waitForTimeout(400);
    const url = await page.evaluate(() => window.opened);
    check("opens the share page", !!url && url.startsWith("https://garmin.daash.run/share/#"), url);
    const run = url ? decode(url) : {};
    check("carrying the run's name, numbers and laps",
      run.run === 1 && /3 × 2 km/.test(run.t) && run.f.length === 4 && run.l.length === 8 && run.k === "Base block", JSON.stringify(run).slice(0, 300));
    check("and the planned session it was, for the caption", run.pl && run.pl.ty === "long" && /^Long 18 km/.test(run.pl.n) && run.pl.k === 18.1,
      JSON.stringify(run.pl));
    check("with the reps' paces and heart rates, and no route ranking",
      run.n.length === 1 && /4:01, 4:00, 4:00/.test(run.n[0][1]) && !JSON.stringify(run).includes("Fastest"), JSON.stringify(run.n));

    console.log("the run's caption for Strava");
    // The same payload hosted_test.py captions in Python: the two must say the same.
    const sameRun = { v: 1, run: 1, t: "Sub-T 3\u00a0×\u00a03\u00a0km", s: "Wednesday 28 Oct · Tower Hamlets", k: "Run recap", c: "threshold",
      f: [["14.1", "km"], ["1:03:17", "time"], ["4:29", "/km average"], ["148", "bpm average"]], l: [], a: 269,
      n: [["c", "Reps at 4:03, 4:03, 4:04 /km · heart rate 157, 163, 163"]], g: "Garmin" };
    const capPage = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    capPage.on("pageerror", (e) => errors.push(e.message));
    await capPage.goto(SHARE + "#" + Buffer.from(JSON.stringify(sameRun)).toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""));
    await capPage.waitForTimeout(500);
    const cap = await capPage.evaluate(() => ({ shown: !document.getElementById("cap-g").hidden, text: document.getElementById("cap").textContent }));
    check("the share page shows the same caption the chat gives",
      cap.shown && cap.text === "Sub-T 3 × 3 km\n14.1 km · 1:03:17 · 4:29 /km · 148 bpm\nReps at 4:03, 4:03, 4:04 /km · heart rate 157, 163, 163\n\nvia daash.run",
      JSON.stringify(cap));
    await capPage.close();
    // With the planned session, as hosted_test.py captions the same runs.
    const capOf = async (payload) => {
      const pg = await browser.newPage({ viewport: { width: 420, height: 1100 } });
      pg.on("pageerror", (e) => errors.push(e.message));
      await pg.goto(SHARE + "#" + Buffer.from(JSON.stringify(payload)).toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""));
      await pg.waitForTimeout(400);
      const text = await pg.evaluate(() => document.getElementById("cap").textContent);
      await pg.close();
      return text;
    };
    const repsRun = { ...sameRun, l: [[927, 309, 0, 3, 131], [729, 243, 1, 3, 157], [90, 310, 0, 0.29, 150], [729, 243, 1, 3, 163],
      [90, 333, 0, 0.27, 155], [732, 244, 1, 3, 163], [427, 305, 0, 1.4, 140]],
      pl: { n: "Sub-T 3 × 3 km", ty: "threshold", k: 15.4, w: [3, 20], b: "London build", tg: "4:00–4:10/km" } };
    const repsText = await capOf(repsRun);
    check("an interval session's caption on the share page goes rep by rep, planned by daash.run",
      repsText === "Sub-T 3 × 3 km · week 3 of 20\nReps: 4:03 · 4:03 · 4:04 /km (target 4:00–4:10)\n14.1 km total · 161 bpm on the reps\nEvery rep on target ✓\n\nPlanned by daash.run",
      JSON.stringify(repsText));
    const longText = await capOf({ v: 1, run: 1, t: "Afternoon Run", s: "Sunday 8 Nov", k: "Run recap", c: "easy",
      f: [["16.3", "km"], ["1:22:00", "time"], ["5:02", "/km average"], ["139", "bpm average"]], l: [], a: 302, n: [], g: "Garmin Forerunner 265",
      pl: { n: "16 km easy", ty: "long", k: 16, w: [4, 20], b: "London build" } });
    check("and any other session says planned against ran, the same as the chat",
      longText === "Long run · week 4 of 20 · London build\nPlanned: 16 km easy\nRan: 16.3 km · 1:22:00 · 5:02 /km · 139 bpm\nOn plan ✓\n\nPlanned by daash.run",
      JSON.stringify(longText));

    console.log("a gym session");
    await card.getByText("Full body (runner) v2").first().click();
    await page.waitForTimeout(800);
    const acts = await card.evaluate(() => [...document.querySelectorAll(".detail .act")].map((b) => b.textContent));
    check("asks about the activity, not a run, and offers no run image", acts.join() === "Ask about this activity", JSON.stringify(acts));
    await page.close();

    console.log("the share page");
    for (const [what, payload, heading] of [
      ["a run", run, "Share this run"],
      ["a week", { v: 1, k: "now", t: "My week", s: "This week", w: md(0), a: ["17.3 km", "run so far"],
        r: [{ d: 2, c: "long", l: "Long", n: "18 km", st: "d", km: 17.3, p: "4:41 /km" }] }, "Share this week"],
    ]) {
      const hash = Buffer.from(JSON.stringify(payload), "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
      const share = await browser.newPage();
      share.on("pageerror", (e) => errors.push(e.message));
      await share.goto(SHARE + "#" + hash);
      await share.waitForTimeout(800);
      const drawn = await share.evaluate(() => ({ heading: document.getElementById("heading").textContent, img: document.getElementById("img").src }));
      check(`draws ${what}`, drawn.heading === heading && drawn.img.startsWith("blob:"), JSON.stringify(drawn));
      await share.close();
    }

    // Nov 29 (Chris): a run from a Garmin set to miles, its mile laps drawn as
    // "1.6 km". With mi: 1 the page draws miles from the km numbers it's sent.
    const drawnWords = async (payload) => {
      const pg = await browser.newPage({ viewport: { width: 420, height: 1100 } });
      pg.on("pageerror", (e) => errors.push(e.message));
      await pg.addInitScript(() => {
        window.__words = [];
        const real = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function (t, ...rest) { window.__words.push(String(t)); return real.call(this, t, ...rest); };
      });
      await pg.goto(SHARE + "#" + Buffer.from(JSON.stringify(payload), "utf8").toString("base64").replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""));
      await pg.waitForTimeout(600);
      const out = await pg.evaluate(() => ({ words: window.__words, cap: document.getElementById("cap") ? document.getElementById("cap").textContent : "" }));
      await pg.close();
      return out;
    };
    const mileLaps = [[391, 0, 0, 0.8, 116], [602, 374, 1, 1.61, 122], [601, 373, 1, 1.61, 127], [600, 373, 0, 1.61, 120],
      [603, 375, 1, 1.61, 129], [610, 379, 1, 1.61, 128], [139, 445, 0, 0.3, 118]];
    const milesRun = { v: 1, run: 1, t: "Vinerunners NVM training kickoff", s: "Sunday 29 Nov · Napa", k: "Run recap", c: "easy",
      f: [["10.2", "mi"], ["1:44:34", "time"], ["10:15", "/mi average"], ["126", "bpm average"]], l: mileLaps, a: 382, n: [], g: "Garmin", mi: 1 };
    const inMiles = await drawnWords(milesRun);
    check("a miles run's share image says miles, never km",
      inMiles.words.some((w) => /\b1 mi$/.test(w)) && !inMiles.words.some((w) => /\bkm\b/.test(w)) && inMiles.words.some((w) => /Warm-up 0\.5 mi/.test(w)),
      JSON.stringify(inMiles.words.filter((w) => /mi|km/.test(w))));
    check("its rep paces per mile", inMiles.words.some((w) => /^Reps at 10:0\d · 10:0\d.* \/mi$/.test(w)) || inMiles.words.some((w) => /10:0\d/.test(w)),
      JSON.stringify(inMiles.words.filter((w) => /:\d\d/.test(w))));
    const inKm = await drawnWords({ ...milesRun, mi: undefined, f: [["16.4", "km"], ["1:44:34", "time"], ["6:22", "/km average"], ["126", "bpm average"]] });
    check("and the same run without it is still in km", inKm.words.some((w) => /1\.6 km$/.test(w)) && !inKm.words.some((w) => /\bmi$/.test(w)),
      JSON.stringify(inKm.words.filter((w) => /mi|km/.test(w))));

    console.log("the workout card");
    fs.writeFileSync(path.join(dir, "session.html"), SESSION_CARD);
    fs.writeFileSync(path.join(dir, "host.html"), host({ ...SESSION, _card: SEEN }, "session.html"));
    page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await listen(page);
    const before = pings.length;
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(800);
    card = page.frames()[1];
    check("and so does the workout card", pings.length === before + 1 && pings[before].body.card === "session"
      && pings[before].body.ok === true && /^test/.test(pings[before].body.host), JSON.stringify(pings.slice(before)));
    const drawn = await card.evaluate(() => ({
      text: document.body.innerText,
      stats: document.querySelectorAll(".stat-v").length,
      segs: document.querySelectorAll(".seg").length,
      steps: document.querySelectorAll(".step").length,
      reps: document.querySelectorAll(".rep").length,
      mini: document.querySelectorAll(".mini i").length,
      me: [...document.querySelectorAll(".mini i")].findIndex((i) => i.classList.contains("me")),
    }));
    check("leads with the session, the key pill and the change", /Sub-T 3 × 2 km/.test(drawn.text) && /Key session/.test(drawn.text)
      && /Was Sub-T 3 × 3 km\. Same warm-up and cool-down\./.test(drawn.text.replace(/\s+/g, " ")), drawn.text.slice(0, 300));
    check("distance, time and rep pace", drawn.stats === 3 && /10\.9/.test(drawn.text) && /~49/.test(drawn.text) && /3:58–4:08/.test(drawn.text), drawn.text.slice(0, 400));
    check("the shape, and the steps with the repeat grouped", drawn.segs === 8 && drawn.steps === 4 && drawn.reps === 1
      && /3 km|2 km at 3:58–4:08 \/km/.test(drawn.text) && /Jog/.test(drawn.text), JSON.stringify(drawn));
    check("the day's other session, the watch line and the week", /Also .*Core/.test(drawn.text)
      && /Updated\. On your watch at the next sync/.test(drawn.text) && drawn.mini === 7 && drawn.me === 2
      && /Week 3 · 1 of 4 done/.test(drawn.text), drawn.text.slice(-300));
    await card.getByText("Undo").click();
    await card.getByText("See the week").click();
    await page.waitForTimeout(300);
    const asked = await page.evaluate(() => window.asked);
    check("Undo and See the week ask in the chat", asked.length === 2 && /^Undo the change to my Sub-T 3 × 2 km/.test(asked[0])
      && /this week on my plan card/.test(asked[1]), JSON.stringify(asked));
    await page.close();

    // Oct 30: a 24-week build to London. The week numbers ran into each
    // other, the last race was cut off, and Build was carried to race day.
    const longPlan = (n) => ({
      label: "MAR", name: "London build", goal: "London Marathon, sub-2:40", starts: md(7), ends: md(7 * n + 5),
      milestones: [{ label: "Half check", target: "1:21" }, { label: "Parkrun", target: "17:45" },
        { label: "Tune-up half", target: "1:17" }, { label: "London", target: "sub-2:40" }],
      phases: [{ label: "Base", from_week: 1, to_week: 8 }, { label: "Build", from_week: 9, to_week: 16 }, { label: "Taper", from_week: n - 1, to_week: n }],
      weeks: Array.from({ length: n }, (_, i) => ({ week: i + 1, starts: md(7 * (i + 1)), planned_km: 50 + i,
        sessions: [{ date: md(7 * (i + 1) + 1), day: "Tue", name: (10 + i) + "km easy", type: "easy", sport: "run", kind: "run", status: "ahead", planned_km: 50 + i }] })),
      next_session: null,
    });
    console.log("a long plan");
    ({ page, card } = await open({ ...longPlan(24), _card: SEEN }));
    let drawnLong = await card.evaluate(() => {
      const sc = document.querySelector(".scroller");
      return { long: !!document.querySelector(".chart.long"), fits: sc && sc.scrollWidth <= sc.clientWidth,
        lbls: [...document.querySelectorAll(".bars .bar-lbl")].map((l) => l.textContent).filter(Boolean),
        bands: [...document.querySelectorAll(".phase")].map((p) => p.textContent + ":" + p.style.gridColumn),
        races: [...document.querySelectorAll(".tl-node")].map((n) => n.getBoundingClientRect().right <= document.documentElement.clientWidth) };
    });
    check("a 24-week plan fits a phone without scrolling, every fourth week numbered",
      drawnLong.long && drawnLong.fits && drawnLong.lbls.join() === "1,5,9,13,17,21", JSON.stringify(drawnLong));
    check("its phases band from the server's weeks, with the weeks not known yet left blank",
      drawnLong.bands.join() === "BASE:span 8,BUILD:span 8,:span 6,TAPER:span 2", JSON.stringify(drawnLong.bands));
    check("and every race on the way is in sight", drawnLong.races.length === 5 && drawnLong.races.every(Boolean), JSON.stringify(drawnLong.races));
    await page.close();
    ({ page, card } = await open({ ...longPlan(30), _card: SEEN }));
    await card.evaluate(() => [...document.querySelectorAll(".bars .bar")][27].click());
    await page.waitForTimeout(200);
    drawnLong = await card.evaluate(() => {
      const sc = document.querySelector(".scroller"), bar = sc.querySelectorAll(".bar")[27];
      return { scrolls: sc.scrollWidth > sc.clientWidth, left: sc.scrollLeft,
        seen: bar.offsetLeft >= sc.scrollLeft && bar.offsetLeft + bar.offsetWidth <= sc.scrollLeft + sc.clientWidth };
    });
    check("30 weeks scroll sideways, and a week picked stays in view after the card redraws",
      drawnLong.scrolls && drawnLong.seen, JSON.stringify(drawnLong));
    await page.close();

    // Oct 30: the calendar showed the base block running now, with no
    // races: they were the London build's, the block that follows it.
    console.log("a lead-in block on the calendar");
    ({ page, card } = await open({ source: "calendar", current_plan: { label: "B1", goal: "Base block: 4 weeks to 8 Nov", weeks_total: 4 },
      upcoming_plan: { label: "MAR", name: "London build", starts: md(14), milestones: [{ label: "Half check", target: "1:21" }, { label: "London", target: "sub-2:40" }] },
      phases: [{ label: "Base", from_week: 3, to_week: 8 }],
      weeks: Array.from({ length: 8 }, (_, i) => ({ week: i + 1, starts: md(7 * (i - 1)), current: i === 1, planned_km: 50,
        sessions: [{ date: md(7 * (i - 1) + 1), day: "Tue", name: "10km easy", type: "easy", sport: "run", kind: "run", status: i < 1 ? "done" : "ahead", planned_km: 10 }] })),
      next_session: null, _card: SEEN }));
    text = await card.evaluate(() => document.body.innerText);
    check("a block leading into the next plan shows that plan's races, and its phases",
      /This block\s+4 weeks/.test(text) && /Half check/.test(text) && /London/.test(text) && /BASE/.test(text), text.slice(0, 500));
    await page.close();

    // Oct 30: on Garmin's page, day one had nothing to show, and people left.
    console.log("a new account with nothing yet");
    ({ page, card } = await open({ source: "waiting", since: md(0), upload: "https://daash.test/history?u=g&s=x", note: "x", _card: SEEN }));
    text = await card.evaluate(() => document.body.innerText);
    await card.getByText("Build tomorrow\u2019s workout").click();
    await page.waitForTimeout(300);
    const askedWaiting = await page.evaluate(() => window.asked.slice(-1)[0]);
    await card.getByText("Add past runs").click();
    await page.waitForTimeout(300);
    const openedWaiting = await page.evaluate(() => window.opened);
    check("a new account's card says the first run is coming, and offers a workout and past runs",
      /first run is on its way/.test(text) && /from now on/.test(text) && /workout for tomorrow/.test(askedWaiting || "")
      && openedWaiting === "https://daash.test/history?u=g&s=x", JSON.stringify({ text: text.slice(0, 200), askedWaiting, openedWaiting }));
    await page.close();

    console.log("a triathlon plan");
    ({ page, card } = await open({ label: "TRI", name: "70.3 build", goal: "Half Ironman", measure: "time", starts: md(7), ends: md(20),
      weeks: [1, 2].map((n) => ({ week: n, starts: md(7 * n), planned_min: 420 + 60 * n, sessions: [
        { date: md(7 * n), day: "Mon", name: "Swim 2km", type: "swim", sport: "swim", kind: "swim", status: "ahead", planned_min: 45 },
        { date: md(7 * n + 1), day: "Tue", name: "Ride 90min", type: "easy", sport: "ride", kind: "ride", status: "ahead", planned_min: 90 },
        { date: md(7 * n + 2), day: "Wed", name: "Run 10km", type: "easy", sport: "run", kind: "run", status: "ahead", planned_km: 10, planned_min: 50 }] })),
      next_session: null, _card: SEEN }));
    text = await card.evaluate(() => document.body.innerText);
    check("a triathlon's weeks are drawn in hours, and its sessions in time or km",
      /8h/.test(text) && /1h 30m/.test(text) && /10 km/.test(text) && !/480 km/.test(text), text.slice(0, 400));
    await page.close();

    // Dec 6: a plan with no running in it, as create_plan answers for "glute strength, 30 minute sessions,
    // Pilates twice a week". No distance, no pace, and nothing drawn as a run.
    console.log("a strength and Pilates plan");
    for (const width of [390, 760]) {
      fs.writeFileSync(path.join(dir, "host.html"), host({ label: "GL", name: "Glute strength", goal: "Stronger glutes in 6 weeks", measure: "time",
        starts: md(7), ends: md(47), weeks_total: 6, sessions_total: 30, completed: 0, missed: 0, remaining: 30,
        weeks: [1, 2, 3, 4, 5, 6].map((n) => ({ week: n, starts: md(7 * n), planned_min: 135, sessions: [
          { date: md(7 * n), day: "Mon", name: "Glute strength A", type: "strength", sport: "strength", kind: "strength", status: "ahead", planned_min: 25, workout_id: 1, schedule_id: 10 * n },
          { date: md(7 * n + 1), day: "Tue", name: "Pilates", type: "other", sport: "other", kind: "pilates", status: "ahead", planned_min: 30, workout_id: 2, schedule_id: 10 * n + 1 },
          { date: md(7 * n + 2), day: "Wed", name: "Glute strength B", type: "strength", sport: "strength", kind: "strength", status: "ahead", planned_min: 25, workout_id: 3, schedule_id: 10 * n + 2 },
          { date: md(7 * n + 5), day: "Sat", name: "Pilates", type: "other", sport: "other", kind: "pilates", status: "ahead", planned_min: 30, workout_id: 2, schedule_id: 10 * n + 3 }] })),
        next_session: { date: md(7), day: "Mon", name: "Glute strength A", type: "strength", sport: "strength", kind: "strength", status: "ahead", planned_min: 25, workout_id: 1, schedule_id: 10 },
        _card: SEEN }));
      page = await browser.newPage({ viewport: { width: Math.max(width, 420), height: 1100 } });
      page.on("pageerror", (e) => errors.push(e.message));
      await listen(page);
      await page.goto("file://" + path.join(dir, "host.html"));
      await page.evaluate((w) => { document.getElementById("f").style.width = w + "px"; }, width);
      await page.waitForTimeout(1200);
      card = page.frames()[1];
      text = await card.evaluate(() => document.body.innerText);
      check(`at ${width}px the card draws the plan: its name, both kinds of session and their lengths`,
        /Glute strength/.test(text) && /Pilates/.test(text) && /Strength/.test(text) && /30m/.test(text) && /25m/.test(text), text.slice(0, 400));
      check(`at ${width}px nothing is drawn as distance or pace, and the weeks aren't six zeros`,
        !/\bkm\b|\/km|\bmi\b/.test(text) && !/\n0\nW1/.test(text) && /2h 15m|2\.3/.test(text), text.slice(0, 400));
      check(`at ${width}px the legend names Strength and no Easy running`,
        await card.evaluate(() => { const l = [...document.querySelectorAll(".legend span")].map((x) => x.textContent.trim()); return l.includes("Strength") && !l.includes("Easy"); }));
      await page.close();
    }

    console.log("a workout in miles");
    fs.writeFileSync(path.join(dir, "host.html"), host({ ...SESSION, units: "mi", _card: SEEN }, "session.html"));
    page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await listen(page);
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(800);
    text = await page.frames()[1].evaluate(() => document.body.innerText);
    check("the workout card in miles too: its total, steps and paces",
      /\bmi\b/.test(text) && /\/mi/.test(text) && !/\d\s?km\b|\/km/.test(text.replace(/Sub-T 3 × \d km/g, "")), text.slice(0, 500));
    await page.close();

    console.log("a plan in miles");
    ({ page, card } = await open({ ...longPlan(3), units: "mi", weeks: [{ week: 1, starts: md(7), planned_km: 32.2, sessions: [
      { date: md(8), day: "Tue", name: "Steady", type: "easy", sport: "run", kind: "run", status: "ahead", planned_km: 16.1 },
      { date: md(9), day: "Wed", name: "Tempo", type: "threshold", sport: "run", kind: "run", status: "ahead", planned_km: 16.1 }] }],
      next_session: { date: md(8), day: "Tue", name: "Steady", type: "easy", sport: "run", kind: "run", status: "ahead", planned_km: 16.1,
        target: "5:00–5:10/km", steps: [{ kind: "interval", label: "Run", amount: "16.1 km", target: "5:00–5:10/km" }] }, _card: SEEN }));
    text = await card.evaluate(() => document.body.innerText);
    check("a Garmin set to miles sees miles and paces per mile, not km",
      /10 mi/.test(text) && /20 mi/.test(text) && /8:03–8:19\/mi/.test(text) && !/\bkm\b/.test(text), text.slice(0, 600));
    await page.close();

    // Nov 11: one run as its own card, the handoff's Run Card, for preview accounts first.
    console.log("the run card");
    const RUN = { ...DETAILS, activity_id: 7, credit: "Garmin Forerunner 265", _card: SEEN,
      summary: { ...DETAILS.summary, name: "Long 18km w 3x2km", type: "running", start_local: "2026-10-25T08:05:00.0" },
      share_image: { url: "https://garmin.daash.test/share/#run" },
      card: { type: "long", planned: "Long 18km w 3x2km", week: 3, weeks: 12, verdict: "All three reps on target.",
        app_url: "https://daash.test/app/#/run/7?login=abc&from=run_card" } };
    fs.writeFileSync(path.join(dir, "run.html"), RUN_CARD);
    fs.writeFileSync(path.join(dir, "host.html"), host(RUN, "run.html"));
    page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await listen(page);
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(800);
    let rc = await page.frames()[1].evaluate(() => ({
      text: document.body.innerText, reps: document.querySelectorAll(".rep").length, bars: document.querySelectorAll(".chart .bar").length,
      credit: (document.querySelector(".credit") || {}).textContent, overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1 }));
    check("a run as a card: its plan week, Garmin's credit, the reps as rows, the verdict",
      /Long · Week 3 of 12/.test(rc.text) && rc.credit === "Garmin Forerunner 265" && rc.reps === 3
      && /Rep 1/.test(rc.text) && /4:01/.test(rc.text) && /All three reps on target/.test(rc.text) && !rc.overflow, JSON.stringify(rc).slice(0, 400));
    check("the steady stretches and recoveries are grey bars between the reps",
      rc.bars === 7 && /Warm up 6 km/.test(rc.text) && /Cool down 5 km/.test(rc.text), JSON.stringify(rc).slice(0, 300));
    await page.frames()[1].evaluate(() => [...document.querySelectorAll("button")].find((b) => /Share/.test(b.textContent)).click());
    await page.waitForTimeout(200);
    check("Share opens the run's share image", (await page.evaluate(() => window.opened)) === RUN.share_image.url,
      String(await page.evaluate(() => window.opened)));
    await page.frames()[1].evaluate(() => [...document.querySelectorAll("button")].find((b) => b.textContent === "Open in Daash app").click());
    await page.waitForTimeout(200);
    check("Open in Daash opens the run in the app", (await page.evaluate(() => window.opened)) === RUN.card.app_url);
    const runTaps = pings.filter((p) => p.body.card === "run" && p.body.tap);
    check("and both taps are counted on the card's link",
      runTaps.map((p) => p.body.tap).join() === "share_run,open_in_daash" && runTaps.every((p) => p.url === SEEN), JSON.stringify(runTaps));
    await page.evaluate(() => { window.freshLinks = true; });
    await page.frames()[1].evaluate(() => [...document.querySelectorAll("button")].find((b) => b.textContent === "Open in Daash app").click());
    await page.waitForTimeout(200);
    check("and with the server's fresh link when it gives one, for the same run",
      (await page.evaluate(() => window.opened)) === "https://daash.test/app/#/run/7?login=fresh&source=card");
    await page.evaluate(() => { window.freshLinks = false; });
    await page.close();
    pings.length = 0;

    // Nov 14: a long run of 16 km steady then 3 km at half-marathon pace, both
    // "interval" laps on the watch, drew as one 19 km bar "at pace".
    const PARTS = { ...RUN, card: { type: "long", planned: "Long 20 km w 3 km HM", verdict: "On plan." },
      splits: [{ split: 1, intensity: "interval", distance_km: 16, pace_per_km: "4:55 /km", duration: "1h 18m 40s", avg_hr: 138 },
        { split: 2, intensity: "interval", distance_km: 3, pace_per_km: "3:51 /km", duration: "11m 33s", avg_hr: 173 },
        { split: 3, intensity: "cooldown", distance_km: 1, pace_per_km: "4:55 /km", duration: "4m 55s", avg_hr: 146 }] };
    fs.writeFileSync(path.join(dir, "host.html"), host(PARTS, "run.html"));
    page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(800);
    rc = await page.frames()[1].evaluate(() => ({ text: document.body.innerText,
      fills: [...document.querySelectorAll(".chart .bar")].map((b) => b.style.background) }));
    check("a long run's steady part and quicker stretch are two bars, blue then amber, as two named rows",
      rc.fills.length === 3 && /--long/.test(rc.fills[0]) && /--hard/.test(rc.fills[1]) && !rc.fills[2]
      && /Steady\s*16 km/.test(rc.text) && /Quicker\s*3 km/.test(rc.text) && !/19 km/.test(rc.text) && !/AT PACE/i.test(rc.text),
      JSON.stringify(rc).slice(0, 400));
    await page.close();

    // An easy run: every km in colour with its pace, and the splits in a line, no reps.
    const EASY = { ...RUN, card: { type: "easy", planned: "Easy 8k", verdict: "Easy and even." },
      splits: [5.20, 5.16, 5.14, 5.12].map((m, i) => ({ split: i + 1, distance_km: 1, duration: "5m " + Math.round((m % 1) * 100) + "s",
        pace_per_km: "5:" + String(Math.round((m % 1) * 100)).padStart(2, "0") + " /km", avg_hr: 126 + i * 3 })) };
    fs.writeFileSync(path.join(dir, "host.html"), host(EASY, "run.html"));
    page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(800);
    rc = await page.frames()[1].evaluate(() => ({ text: document.body.innerText, reps: document.querySelectorAll(".rep").length,
      labels: [...document.querySelectorAll(".chart .bar em")].map((e) => e.textContent) }));
    check("an easy run: each km's pace on its bar, the splits in a line, no rep rows",
      rc.reps === 0 && rc.labels.join() === "5:20,5:16,5:14,5:12" && /Km splits 5:20 to 5:12 · heart rate 126 to 135/.test(rc.text)
      && /Easy · /.test(rc.text) === false && /^Easy/m.test(rc.text), JSON.stringify(rc).slice(0, 400));
    await page.close();

    // Nov 11: an easy run with six 20 s strides. The km are the bars, the
    // strides thin bars after them and a line of their own, never reps.
    const km = [[1, "5m 20s", "5:20", 111], [1, "5m 03s", "5:03", 121], [1, "4m 53s", "4:53", 124], [1, "4m 56s", "4:56", 129],
      [1, "4m 55s", "4:55", 127], [1, "4m 54s", "4:54", 132], [1, "4m 52s", "4:52", 133], [1, "4m 53s", "4:53", 132], [0.93, "4m 37s", "4:58", 130]];
    const strideLaps = [["3:17", 141], ["3:40", 133], ["3:41", 129], ["3:16", 134], ["4:24", 135], ["3:33", 133]];
    const STRIDES = { ...RUN, card: { type: "easy", planned: "10 km easy + strides", verdict: "On target. Easy 8.9 km at 4:58, heart rate 126. Six strides, fastest 3:16." },
      splits: km.map((k, i) => ({ split: i + 1, distance_km: k[0], duration: k[1], pace_per_km: k[2] + " /km", avg_hr: k[3] }))
        .concat(strideLaps.flatMap((x, i) => [{ split: 10 + i * 2, distance_km: 0.09, duration: "20s", pace_per_km: x[0] + " /km", avg_hr: x[1] },
          { split: 11 + i * 2, intensity: "recovery", distance_km: 0.12, duration: "45s", pace_per_km: "5:50 /km", avg_hr: 136 }])) };
    fs.writeFileSync(path.join(dir, "host.html"), host(STRIDES, "run.html"));
    page = await browser.newPage({ viewport: { width: 420, height: 1100 } });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto("file://" + path.join(dir, "host.html"));
    await page.waitForTimeout(800);
    rc = await page.frames()[1].evaluate(() => ({ text: document.body.innerText, reps: document.querySelectorAll(".rep").length,
      bars: document.querySelectorAll(".chart .bar:not(.stride)").length, strides: document.querySelectorAll(".chart .bar.stride").length }));
    check("strides: the km as bars, six thin stride bars after them, a line for each, no rep rows",
      rc.reps === 0 && rc.bars === 9 && rc.strides === 6 && /6 strides of 20 s · fastest 3:16 \/km/.test(rc.text)
      && /Km 9 · 6 strides/.test(rc.text) && /Km splits 5:20 to 4:58/.test(rc.text), JSON.stringify(rc).slice(0, 500));
    await page.close();

    check("no page threw an error", errors.length === 0, errors.join(" | "));
  } finally {
    await browser.close();
    fs.rmSync(dir, { recursive: true, force: true });
  }
  console.log(failed ? `\n${failed} check(s) failed` : "\nall checks passed");
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
