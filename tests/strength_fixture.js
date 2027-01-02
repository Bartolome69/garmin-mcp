// The strength logger in a real browser, for its test and its screenshots: the app's files as they ship, its API stubbed,
// and a made-up runner with eight weeks of two strength workouts a week. The clock starts at 28 Dec 2026, 12:00 and runs.
// A scene is what is already in the browser: planned, first, started, mid, rested, late, paused, saved, rest.

const fs = require("fs");
const path = require("path");

const DIR = path.join(__dirname, "..", "garmin_mcp", "app");
const TYPES = { ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webmanifest": "application/json", ".svg": "image/svg+xml", ".png": "image/png", ".woff2": "font/woff2" };
const TODAY = "2026-12-28", NOON = Date.parse("2026-12-28T12:00:00Z"), DAY = 86400000;
const SID = 501;

const target = { kind: "none" };
const block = (name, times, amount, rest) => ({ kind: "repeat", times, steps: [{ kind: "work", name: amount, detail: name, target }, { kind: "rest", name: rest, detail: "Rest", target }] });
const A = [block("Goblet squat", 3, "10 reps", "90 s"), block("Dumbbell Romanian deadlift", 3, "8 reps", "90 s"), block("Dumbbell split squat", 3, "8 reps", "90 s"),
  block("Standing calf raise", 3, "15 reps", "90 s"), block("Plank", 3, "45 s", "60 s")];
const B = [block("Dumbbell reverse lunge", 3, "8 reps", "90 s"), block("Dumbbell step-up", 3, "8 reps", "90 s"), block("Single-leg glute bridge", 3, "12 reps", "90 s"),
  block("Dead bug", 3, "10 reps", "60 s"), block("Side plank", 2, "30 s", "60 s")];
const KG = { "Goblet squat": [20, 20, 20, 20, 18, 18, 16, 16], "Romanian deadlift": [16, 16, 16, 14, 14, 14, 12, 12], "Split squat": [10, 10, 10, 8, 8, 8, 8, 8],
  "Reverse lunge": [10, 10, 10, 8, 8, 8, 8, 8], "Step-up": [8, 8, 8, 8, 6, 6, 6, 6] };

const core = () => import(path.join(DIR, "strength-core.js"));
const iso = (daysAgo) => new Date(NOON - daysAgo * DAY).toISOString().slice(0, 10);

/** What the browser holds for a scene, as { active, seen, saved }. */
async function seed(given) {
  const scene = given === "supersets" ? "planned" : given;
  const C = await core();
  const plan = (title, sessionId, steps) => C.plannedFrom({ id: sessionId, title, type: "strength", detail: { steps } });
  const ticked = (w, n, from) => { let out = w, i = 0; for (const e of w.exercises) for (const s of e.sets) if (i < n) { out = C.tickSet(out, e.id, s.id, from + i * 60000); i += 1; } return out; };
  const done = (id, daysAgo, week, letter, minutes) => {
    const p = plan(`Runner strength ${letter}`, `g-${id}`, letter === "A" ? A : B), start = NOON - daysAgo * DAY - minutes * 60000;
    const w = C.startWorkout({ ...p, exercises: p.exercises.map((e) => ({ ...e, kg: KG[e.name]?.[Math.min(week, 7)] ?? null })) }, { now: start, date: iso(daysAgo), defaultRest: 90 });
    return { ...C.finish(ticked(w, 99, start), start + minutes * 60000, "right"), id };
  };
  const saved = scene === "first" ? [] : [...[34, 33, 35, 34, 36, 33, 35].map((m, i) => done(`a${i + 1}`, 7 * (i + 1), i + 1, "A", m)), ...[31, 29, 30].map((m, i) => done(`b${i + 1}`, 7 * i + 4, i, "B", m))]
    .sort((a, b) => b.date.localeCompare(a.date));
  const begin = (seconds) => C.startWorkout(plan("Runner strength A", `g${SID}`, A), { now: NOON - seconds * 1000, date: TODAY, defaultRest: 90, last: (m) => C.lastOf(saved, m) });
  const resting = (w, left) => ({ ...w, rest: { ...w.rest, endsAt: NOON + left * 1000 } });
  const active = {
    started: () => begin(12), mid: () => resting(ticked(begin(760), 2, NOON - 200000), 54), rested: () => resting(ticked(begin(965), 3, NOON - 260000), 0),
    late: () => ({ ...ticked(begin(2028), 14, NOON - 1500000), rest: null }), paused: () => C.pause(ticked(begin(1102), 7, NOON - 900000), NOON),
  }[scene];
  if (scene === "saved") {
    const w = begin(2180), e = w.exercises[0];
    saved.unshift({ ...C.finish(ticked(C.editSet(w, e.id, e.sets[2].id, { kg: 22.5 }), 14, NOON - 2000000), NOON, "right"), id: "today" });
  }
  return { active: active ? active() : null, saved };
}

const ask = { claude: "https://claude.ai/new?q=x", chatgpt: "https://chatgpt.com/?q=x", claude_app: "claude://claude.ai/new?q=x" };
const lift = { name: "Runner strength A", type: "strength", type_label: "Strength", colour: "strength", schedule_id: SID, strength: A };
const week = (rest) => {
  const s = (name, type_label, colour, schedule_id, more) => ({ name, type_label, colour, schedule_id, state: "ahead", watch: true, movable: true, ...more });
  const by = [rest ? [] : [s("Runner strength A", "Strength", "strength", SID, { state: "next", plan_min: 35 })], [s("8km easy", "Easy", "easy", 502, { plan_km: 8, plan_min: 42 })],
    [s("Threshold 4 × 2km", "Quality", "hard", 503, { plan_km: 14.3, plan_min: 64 })], [s("Runner strength B", "Strength", "strength", 504, { plan_min: 30 })], [], [s("22km long", "Long", "long", 505, { plan_km: 22, plan_min: 125 })], []];
  return by.map((sessions, i) => ({ date: iso(-i), dow: ["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"][i], n: Number(iso(-i).slice(8)), today: i === 0, sessions }));
};
function api(url, rest) {
  const days = week(rest), credit = "Garmin Forerunner 965";
  if (/today$/.test(url)) {
    const state = (d) => (!d.sessions.length ? "rest" : d.sessions[0].state === "next" ? "next" : "plan");
    const cal = { label: "Week 9", current: true, km: "44 km", days: days.map((d) => ({ date: d.date, n: d.n, today: d.today, chips: d.sessions.map((s) => ({ name: s.name, colour: s.colour, state: s.state, schedule_id: s.schedule_id, movable: true, v: s.plan_km ? `${s.plan_km} km` : `${s.plan_min} min` })) })) };
    return { today: TODAY, credit, kicker: "MON 28 DEC · WEEK 9 OF 25", headline: "London in 117 days", assistant: "Claude", initial: "S", ask,
      next: rest ? { date: iso(-1), kicker: "NEXT · TOMORROW", name: "8km easy", type: "easy", type_label: "Easy", colour: "easy", stats: [{ v: "8", u: "km", l: "Distance" }, { v: "~42", u: "min", l: "Time" }], segments: [], schedule_id: 502 }
        : { ...lift, date: TODAY, kicker: "NEXT · TODAY", stats: [{ v: "~35", u: "min", l: "Time" }], segments: [], on_watch: true },
      readiness: { source: "From Garmin", tiles: [{ l: "Readiness", v: "71", note: "Ready" }, { l: "Sleep", v: "7:42", note: "Score 82" }, { l: "Resting HR", v: "46", note: "Usual for you" }] },
      week: { days: days.map((d) => ({ date: d.date, letter: d.dow[0], n: d.n, today: d.today, state: state(d), colour: d.sessions[0]?.colour, dots: d.sessions.map((s) => s.colour) })), done: 0, planned: 44.3, unit: "km", verdict: null }, calendar: [cal] };
  }
  if (/plan/.test(url)) return { assistant: "Claude", credit, ask, block: null, today: TODAY, week: { title: "Week 9 · Base", range: "28 Dec to 3 Jan", current: true, starts: TODAY, next: iso(-7), planned: 44.3, done: 0, days } };
  if (/session\//.test(url)) {
    return { ...lift, date: TODAY, today: true, status: "next", kicker: "STRENGTH · TODAY", credit, minutes: 35, steps: [{ label: "Goblet squat", right: "3 × 10" }], structure_title: "Exercises", workout_id: 70, ask, assistant: "Claude",
      watch: { head: "On your watch", sub: "Scheduled. Arrives at its next sync." } };
  }
  if (/you$/.test(url)) {
    return { name: "Sam", initial: "S", credit, assistant: "Claude", ask, privacy: "https://daash.run/privacy", watch: { name: "Forerunner 965", synced: "Synced 5 min ago", line: "Workouts arrive at its next sync." },
      groups: [{ title: "Training", rows: [{ l: "Units", v: "Metric", sub: "From Garmin" }, { l: "Heart rate zones", v: "Z1 90 … Z5 176", sub: "From Garmin" }] }, { title: "Account", rows: [{ l: "Sign out", action: "signout" }] }],
      sections: [{ id: "connections", title: "Connections", rows: [] }, { id: "training", title: "Training", rows: [{ l: "Training settings", sub: "Zones, threshold pace, units and usual run time", href: "#/you/training", word: "training" }] }, { id: "settings", title: "", rows: [{ l: "Settings and account", sub: "Assistants, theme, your data and sign out", href: "#/you/settings", word: "settings" }] }] };
  }
  return {};
}

// What the watch has of today, as garmin_mcp/strength_watch.py sends it: a free activity, or one with its sets.
const FIGURES = { started_at: NOON - 2300 * 1000, seconds: 2260, hr: 93, max_hr: 145, calories: 262 };
const LIFTED = [{ exercise: "Dumbbell goblet squat", sets: [{ reps: 10, kg: 20 }, { reps: 10, kg: 20 }, { reps: 8, kg: 22.5 }] }, { exercise: "Pull up", sets: [{ reps: 6 }, { reps: 5 }] },
  { exercise: "Plank", sets: [{ seconds: 45 }, { seconds: 45 }] }];
const WATCH_ID = 9001;
const recorded = (kind) => ({ activity_id: WATCH_ID, date: TODAY, when: "Mon 28 Dec · 11:21", kicker: "Strength · Mon 28 Dec · 11:21", name: kind === "extra" ? "Strength" : "Runner strength A", type: "strength",
  type_label: "Strength", colour: "strength", credit: "Garmin Forerunner 965", assistant: "Claude",
  strength: { ...FIGURES, exercises: kind === "sets" ? LIFTED : [], plan: kind === "free" ? { session_id: `g${SID}`, title: "Runner strength A", steps: A } : null } });

/** The account's log, as garmin_mcp/strength_log.py keeps it. */
function account(owner = "me") {
  const log = new Map();
  let rev = 0;
  return { log, owner, calls: [], up: true,
    sync(body) {
      this.calls.push(body);
      if (body.owner && body.owner !== this.owner) return { owner: this.owner, other: true };
      for (const c of body.changes) { const was = log.get(c.id); if (!was || (was.workout && c.at >= was.at)) log.set(c.id, { at: c.at, workout: c.workout, rev: (rev += 1) }); }
      const news = [...log].filter(([, x]) => x.rev > body.since);
      return { owner: this.owner, rev, more: false, workouts: news.filter(([, x]) => x.workout).map(([id, x]) => ({ id, at: x.at, workout: x.workout })), deleted: news.filter(([, x]) => !x.workout).map(([id]) => id), refused: [] };
    } };
}

// The same runner with today's session as Garmin sends one built from supersets: every set written out, a repeat of one each.
const PAIRS = [["Dumbbell bulgarian split squat", "8 reps", "Pull up", "6 reps"], ["Single leg romanian deadlift with dumbbell", "6 reps", "Single arm neutral grip dumbbell row", "12 reps"],
  ["Dumbbell bench press", "10 reps", "Standing calf raise", "15 reps"], ["Weighted seated calf raise", "20 reps", "Hanging knee raise", "10 reps"]]
  .flatMap(([a, x, b, y]) => [0, 1, 2].flatMap(() => [block(a, 1, x, "15 s"), block(b, 1, y, "1 min")]));
const paired = (d) => ({ ...d, ...(d.strength ? { strength: PAIRS } : null), ...(d.next && d.next.strength ? { next: { ...d.next, strength: PAIRS } } : null) });

async function open(browser, { scene = "planned", hash = "#/today", width = 390, height = width === 360 ? 800 : 844, theme = "dark", miles = false, scale = 1, acct = account(), touch = width < 1024, storage = null, watch = null } = {}) {
  const ctx = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: scale, colorScheme: theme, timezoneId: "Europe/London", hasTouch: touch, serviceWorkers: "block", storageState: storage || undefined });
  await ctx.clock.install({ time: NOON });
  const data = await seed(scene);
  await ctx.addInitScript((d) => {
    if (sessionStorage.getItem("seeded")) return;
    sessionStorage.setItem("seeded", "1");
    localStorage.setItem("daash.access", "t");
    if (d.miles) localStorage.setItem("daash-miles", "1");
    localStorage.setItem("daash.dragged", "1");
    if (d.keep) return;
    if (d.saved.length) localStorage.setItem("daash.strength.saved", JSON.stringify(d.saved));
    if (d.active) localStorage.setItem("daash.strength.active", JSON.stringify({ workout: d.active, seen: Date.now() }));
  }, { ...data, miles, keep: !!storage });
  const unexpected = [];
  await ctx.route("http://daash.test/**", async (route) => {
    const url = new URL(route.request().url()), p = url.pathname;
    if (p.startsWith("/app/api/")) {
      const headers = { "X-Daash-Units": miles ? "mi" : "km" };
      if (p.endsWith("strength/sync")) return acct.up ? route.fulfill({ json: acct.sync(route.request().postDataJSON()), headers }) : route.abort("internetdisconnected");
      if (watch && p.endsWith("strength/watch")) return route.fulfill({ json: { activities: url.searchParams.get("date") === TODAY ? [{ activity_id: WATCH_ID, ...FIGURES, credit: "Garmin Forerunner 965" }] : [] }, headers });
      if (watch && p.endsWith(`run/${WATCH_ID}`)) return route.fulfill({ json: recorded(watch), headers });
      return route.fulfill({ json: scene === "supersets" ? paired(api(p)) : api(p, scene === "rest"), headers });
    }
    const name = p.replace(/^\/app\/?/, "") || "index.html", file = path.join(DIR, name);
    if (!fs.existsSync(file)) return route.fulfill({ status: 200, body: "{}", contentType: "application/json" });
    return route.fulfill({ body: fs.readFileSync(file), contentType: TYPES[path.extname(file)] || "application/octet-stream" });
  });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => unexpected.push(String(e.stack || e)));
  await page.goto(`http://daash.test/app/${hash}`);
  await page.waitForFunction(() => document.querySelector(".st-bar-wrap"));
  await page.waitForTimeout(250);
  return { ctx, page, acct, unexpected };
}

module.exports = { api, open, account, seed, core, recorded, TODAY, SID, WATCH_ID };
