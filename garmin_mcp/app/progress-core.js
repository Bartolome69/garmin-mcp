// Made by mobile/scripts/progress-web.js from the native app's own files: change those and run it again.
const made = {};
function use(name) { if (!made[name]) { made[name] = {}; FILES[name](made[name]); } return made[name]; }

const FILES = {
// -- mobile/src/data/today.ts
"data/today"(exports) {
exports.setTodayForTests = setTodayForTests;
exports.localToday = localToday;
exports.localZone = localZone;
exports.mondayOf = mondayOf;
exports.daysBetween = daysBetween;
// The device's own date. Every date the app works out for itself (sample data, a race's
// countdown, "Your plan starts Mon 7 Dec", the goal step's "after today") starts from here,
// never from a date written into the code. A date is a date: YYYY-MM-DD in the phone's own
// time zone, read without time-zone arithmetic.
const format_1 = use("domain/format");
const pad = (n) => String(n).padStart(2, '0');
let forTests = null;
/** Tests only: move the clock to this day (YYYY-MM-DD); null goes back to the phone's. */
function setTodayForTests(iso) { forTests = iso; }
/** Today on this phone, as YYYY-MM-DD in its own time zone. A moment given is read in that zone too. */
function localToday(now) {
    if (!now && forTests)
        return forTests;
    const d = now ?? new Date();
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
/** This phone's IANA time zone ("Asia/Seoul"), or '' where the device won't say. Sent beside the date, so the server can work out the runner's day if the date is missing. */
function localZone() {
    try {
        return Intl.DateTimeFormat().resolvedOptions().timeZone || '';
    }
    catch {
        return '';
    }
}
/** The Monday of the week a day is in (weeks start on Monday). */
function mondayOf(iso) {
    return (0, format_1.addDays)(iso, -(0, format_1.weekday)(iso));
}
/** Whole days from one date to another (negative when `to` is earlier). */
function daysBetween(from, to) {
    const ms = (s) => { const [y, m, d] = s.split('-').map(Number); return Date.UTC(y, m - 1, d); };
    return Math.round((ms(to) - ms(from)) / 86400000);
}
},

// -- mobile/src/domain/format.ts
"domain/format"(exports) {
// Small formatters shared by the on-device engines, matching garmin_mcp/domain/model.py.
exports.DAYS = exports.roundHalfUp = void 0;
exports.mmss = mmss;
exports.parseDate = parseDate;
exports.shortDate = shortDate;
exports.weekday = weekday;
exports.addDays = addDays;
exports.finishTime = finishTime;
exports.longDate = longDate;
exports.dayDate = dayDate;
/** Rounds .5 up, like Python's round_half_up on the server, so both agree to the second. */
const roundHalfUp = (x) => Math.floor(x + 0.5);
exports.roundHalfUp = roundHalfUp;
function mmss(seconds) {
    const total = (0, exports.roundHalfUp)(seconds);
    const pad = (n) => String(n).padStart(2, '0');
    if (total >= 3600)
        return `${Math.floor(total / 3600)}:${pad(Math.floor((total % 3600) / 60))}:${pad(total % 60)}`;
    return `${Math.floor(total / 60)}:${pad(total % 60)}`;
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
exports.DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
/** A calendar date as YYYY-MM-DD, read without time zones: a date is a date. */
function parseDate(iso) {
    const [y, m, d] = iso.split('-').map(Number);
    return { y, m, d };
}
function shortDate(iso) {
    const { m, d } = parseDate(iso);
    return `${d} ${MONTHS[m - 1]}`;
}
/** Monday = 0 … Sunday = 6, as Python's date.weekday(). */
function weekday(iso) {
    const { y, m, d } = parseDate(iso);
    return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
}
function addDays(iso, n) {
    const { y, m, d } = parseDate(iso);
    return new Date(Date.UTC(y, m - 1, d + n)).toISOString().slice(0, 10);
}
/**
 * A finish time as runners say it, the one way every screen writes a predicted or target
 * time: hours and minutes from an hour up ("3:20", "1:52"), minutes and seconds below
 * ("24:38"). Whole seconds first (half up), then the seconds of an hour-plus time are
 * dropped, never rounded up: 3:20:59 is "3:20". The twin of model.finish_time, held to
 * garmin_mcp/domain/fixtures/times.json.
 */
function finishTime(seconds) {
    const total = (0, exports.roundHalfUp)(seconds);
    const pad = (n) => String(n).padStart(2, '0');
    if (total >= 3600)
        return `${Math.floor(total / 3600)}:${pad(Math.floor((total % 3600) / 60))}`;
    return `${Math.floor(total / 60)}:${pad(total % 60)}`;
}
const DAYS_LONG = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/** "Tuesday 1 December": the day said in full (weekday, day, month), for a screen reader. */
function longDate(iso) {
    const { m, d } = parseDate(iso);
    return `${DAYS_LONG[weekday(iso)]} ${d} ${MONTHS_LONG[m - 1]}`;
}
/** "Sun 25 Apr": a day with its own weekday, printed from the date and nothing else. */
function dayDate(iso) {
    return `${exports.DAYS[weekday(iso)]} ${shortDate(iso)}`;
}
},

// -- mobile/src/domain/units.ts
"domain/units"(exports) {
exports.unitText = exports.paceSeconds = exports.perUnit = exports.distanceText = exports.distance = exports.subscribeUnits = exports.unitWord = exports.paceUnit = exports.unitName = exports.isMiles = exports.MILE_M = exports.KM_PER_MI = void 0;
exports.setUnits = setUnits;
exports.milesText = milesText;
exports.stepDistance = stepDistance;
// Whether the runner reads miles (Dec 5). One switch for the whole app: the server says it on every answer
// (X-Daash-Units: mi or km, api/client.ts), and everything a person reads is turned at the edge, here, the way
// the web app's D() and U() do. Distances stay km underneath (a session's distanceKm, a week's plannedKm, the
// plan the server stores): only what is drawn changes, never what is decided.
//
//   isMiles() / unitName()   the unit now (ui/useUnits.ts is the hook that redraws a screen when it changes)
//   distance(km)             a km figure as a number in the unit, one decimal
//   distanceText(km)         "6.2 mi" / "10 km", with a whole number's ".0" dropped
//   unitText(text)           a sentence written in km, in the unit (the same words as the server's miles_text)
//   paceSeconds(secPerKm)    a pace per km as seconds per unit, for mmss()
//
// Text (ui/Text.tsx) runs every string it draws through unitText, so a view model that writes "6 km easy" says
// "3.7 mi easy" for a miles runner without each screen knowing. A runner's own words (a session's title, a
// run's name) are drawn with `own` and left as written.
exports.KM_PER_MI = 1.609344;
exports.MILE_M = 1609.344;
let current = 'km';
const listeners = new Set();
const isMiles = () => current === 'mi';
exports.isMiles = isMiles;
const unitName = () => current;
exports.unitName = unitName;
/** "/km" or "/mi": the suffix of a pace. */
const paceUnit = () => (current === 'mi' ? '/mi' : '/km');
exports.paceUnit = paceUnit;
/** "km" or "miles", for a heading ("Weekly km", "Weekly miles"). */
const unitWord = () => (current === 'mi' ? 'miles' : 'km');
exports.unitWord = unitWord;
/** Sets the unit; anything but 'mi' or 'km' (a server that says nothing) changes nothing. Returns whether it changed. */
function setUnits(unit) {
    if ((unit !== 'mi' && unit !== 'km') || unit === current)
        return false;
    current = unit;
    for (const cb of [...listeners])
        cb();
    return true;
}
const subscribe = (cb) => { listeners.add(cb); return () => { listeners.delete(cb); }; };
exports.subscribeUnits = subscribe;
const one = (x) => {
    const s = x.toFixed(1);
    return s.endsWith('.0') ? s.slice(0, -2) : s;
};
/** A km figure as a number in the runner's unit, to one decimal. */
const distance = (km) => (current === 'mi' ? Math.round((km / exports.KM_PER_MI) * 10) / 10 : km);
exports.distance = distance;
/** "6.2 mi", "10 km": a km figure with its unit, a whole number's ".0" dropped. */
const distanceText = (km) => `${one((0, exports.distance)(km))} ${current}`;
exports.distanceText = distanceText;
/** What a km figure is divided by to be drawn in the runner's unit: 1 for km, 1.609344 for miles (a chart's bars and gridlines). */
const perUnit = () => (current === 'mi' ? exports.KM_PER_MI : 1);
exports.perUnit = perUnit;
/** Seconds per km as seconds per unit. */
const paceSeconds = (secPerKm) => (current === 'mi' ? secPerKm * exports.KM_PER_MI : secPerKm);
exports.paceSeconds = paceSeconds;
// The same patterns as the server's miles_text (share.py); tests/units_test.py holds the two together.
const NUM = '(?:\\d{1,3}(?:,\\d{3})+|\\d+)(?:\\.\\d+)?';
const START = '(?<![\\w/])(?<!\\d[.,:])'; // not inside a word, a decimal or a clock
const KM_UNIT = '(km|kilometres?)(/week\\b)?(?![\\w/])';
const S_PER_KM = '( ?(?:s|secs?|seconds))(/km| per km)\\b';
const CLOCK = '\\d{1,2}:\\d{2}';
const mi = (v) => {
    const miles = one(Number(v.replace(/,/g, '')) / exports.KM_PER_MI);
    return v.includes(',') ? miles.replace(/\B(?=(?:\d{3})+(?:\.|$))/g, ',') : miles;
};
const clock = (c) => {
    const [m, s] = c.split(':');
    const secs = Math.round((Number(m) * 60 + Number(s)) * exports.KM_PER_MI);
    return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`;
};
// The unit is often said once, after the last figure ("49 of 66 km", "14, 16 and 18 km"): every figure it covers is
// converted. A bare "and" isn't enough ("week 3 and 5 km").
const KM = new RegExp(`${START}(${NUM}(?:(?:, ${NUM})+,? (?:and|or) ${NUM}|(?: to | or | of |[\\u2013-])${NUM})?) ${KM_UNIT}`, 'g');
const KM_BETWEEN = new RegExp(`\\b(between ${NUM} and ${NUM}) ${KM_UNIT}`, 'g');
const SECS = new RegExp(`${START}(${NUM}(?:(?: to | or |[\\u2013-])${NUM})?)${S_PER_KM}`, 'g');
const SECS_LIST = new RegExp(`\\b((?:by|between) ${NUM}(?:, ${NUM})* and ${NUM})${S_PER_KM}`, 'g');
const PACE = new RegExp(`(?<![\\w:])((?:between ${CLOCK} and |${CLOCK}(?: to | or |[\\u2013-]))?${CLOCK}) ?(/km|per km)\\b`, 'g');
const NUMS = new RegExp(NUM, 'g');
const CLOCKS = new RegExp(CLOCK, 'g');
const kmOut = (_m, figures, unit, week) => `${figures.replace(NUMS, mi)} ${unit === 'km' ? 'mi' : 'miles'}${week ?? ''}`;
const secsOut = (_m, figures, unit, per) => `${figures.replace(NUMS, (n) => String(Math.round(Number(n.replace(/,/g, '')) * exports.KM_PER_MI)))}${unit}${per === '/km' ? '/mi' : ' per mile'}`;
const paceOut = (_m, clocks, per) => `${clocks.replace(CLOCKS, clock)} ${per === '/km' ? '/mi' : 'per mile'}`;
/**
 * A sentence written in km, in miles: "6.9 km easy" is "4.3 mi easy", "20 to 32 km a week" is "12.4 to 19.9 mi a week",
 * "4:05–4:15 /km" is "6:34–6:50 /mi", "24 s/km" is "39 s/mi", and "per km" and "kilometres" are "per mile" and
 * "miles", and a lone "/km" is "/mi". The server's miles_text (share.py), for the strings this app writes itself. Anything it doesn't
 * recognise, km/h, and a figure per kg per km (running economy) are left alone.
 */
function milesText(text) {
    if (!/km|kilomet/.test(text))
        return text;
    // Block glues a number to "km" with a non-breaking space so the line doesn't break there. Treat that
    // space as a normal one while converting, then glue the miles figure back the same way.
    const tied = text.includes('\u00a0');
    let out = tied ? text.replace(/\u00a0/g, ' ') : text;
    out = out.replace(KM_BETWEEN, kmOut).replace(KM, kmOut);
    out = out.replace(SECS_LIST, secsOut).replace(SECS, secsOut);
    out = out.replace(PACE, paceOut);
    out = out.replace(/(?<!kg )\bper (?:km|kilometre)\b/g, 'per mile').replace(/\b(planned|Weekly|weekly) km\b/g, (_m, w) => `${w} miles`).replace(/(?<!kg)\/km\b/g, '/mi'); // a pace unit on its own ("Rep pace /km")
    // Put the glue back on whatever unit the figure ended on, including a km figure this left alone (km/h).
    return tied ? out.replace(/ (?=(?:mi|miles|km|kilometres)\b)/g, '\u00a0').replace(/\bof (?=\d)/g, 'of\u00a0') : out;
}
/** A sentence in the runner's unit: as written for km, in miles for miles. */
const unitText = (text) => (current === 'mi' ? milesText(text) : text);
exports.unitText = unitText;
/**
 * A step's distance in the runner's unit. `kmText` and `metresText` are the kilometre
 * wording (kept exactly, including "800 m" under a kilometre). A miles runner reads every
 * step in miles, including a cool-down under a kilometre: 805 m is 0.5 mi, not 805 m.
 * From a mile up that is one decimal, as milesText turns "12 km" into "7.5 mi".
 * Under a mile it is two decimals, so 400 m is 0.25 mi.
 */
function stepDistance(metres, kmText, metresText) {
    if (!(0, exports.isMiles)())
        return metres >= 1000 ? kmText : metresText;
    const miles = metres / exports.MILE_M;
    const text = (miles >= 1 ? miles.toFixed(1) : miles.toFixed(2)).replace(/0+$/, '').replace(/\.$/, '');
    return `${text} mi`;
}
},

// -- mobile/src/features/plan/blockModel.ts
"features/plan/blockModel"(exports) {
exports.stripSpoken = exports.labelWidth = exports.CHART_HEIGHT = exports.CHART = exports.defaultWeek = exports.blockTitle = exports.kmText = exports.doneKm = void 0;
exports.blockWeeks = blockWeeks;
exports.blockStats = blockStats;
exports.coachNote = coachNote;
exports.weekPanel = weekPanel;
exports.chartSpoken = chartSpoken;
exports.xLabels = xLabels;
exports.stripSegments = stripSegments;
exports.stripLabel = stripLabel;
exports.raceFlags = raceFlags;
// Plan · Block's numbers beyond the plan model: what was run each week, the four stats, the coach
// line, the tap-a-week panel and the chart's geometry. Pure, no React. Every week number, phase,
// peak and race week still comes from planModel.ts; this only adds what was run (from the weeks the
// app holds, or the server's typed optional per-week km) and never makes a number up: what is not
// known is null and its element is hidden.
const today_1 = use("data/today");
const planModel_1 = use("features/plan/planModel");
const summary_1 = use("features/plan/summary");
const round1 = (n) => Math.round(n * 10) / 10;
/** The kilometres of a held week's recorded sessions. */
const doneKm = (w) => round1(w.days.flatMap((d) => d.sessions).filter((s) => s.done && s.distanceKm != null).reduce((t, s) => t + s.distanceKm, 0));
exports.doneKm = doneKm;
const usable = (w) => !!w && (w.status == null || w.status === 'ok') && w.days.length > 0;
/** Every week of the plan with what was run: the held week's recorded sessions first (the freshest), else the server's runKm. */
function blockWeeks(m, held = []) {
    const byStart = new Map(held.filter(usable).map((w) => [w.start, w]));
    return m.weekList.map((w) => {
        const started = m.state === 'after' || (m.state === 'during' && w.n <= m.currentWeek);
        const week = w.start ? byStart.get(w.start) ?? null : null;
        const run = !started ? null : week ? (0, exports.doneKm)(week) : w.runKm != null ? round1(w.runKm) : null;
        return { ...w, run, held: week, started };
    });
}
/** "193" or "21.1": a distance without a needless ".0". */
const kmText = (n) => (Number.isInteger(n) ? `${n}` : n.toFixed(1));
exports.kmText = kmText;
/** The stats grid: run so far, longest run, weeks to race day, prediction. Each is left out when its number is not known. */
function blockStats(m, plan, weeks, today) {
    const started = weeks.filter((w) => w.started);
    const out = [];
    if (started.length && started.every((w) => w.run != null)) {
        out.push({ id: 'stat-run', label: 'Run so far', value: `${(0, exports.kmText)(Math.round(started.reduce((t, w) => t + w.run, 0)))} km` });
    }
    const sessions = started.every((w) => w.held) ? started.flatMap((w) => w.held.days.flatMap((d) => d.sessions)).filter((s) => s.done && s.distanceKm != null) : [];
    const longest = plan?.longestRunKm ?? (sessions.length ? Math.max(...sessions.map((s) => s.distanceKm)) : null);
    if (longest != null && longest > 0)
        out.push({ id: 'stat-longest', label: 'Longest run', value: `${(0, exports.kmText)(round1(longest))} km` });
    if (m.raceDate && m.state !== 'after') {
        const n = Math.round((0, today_1.daysBetween)((0, today_1.mondayOf)(today), (0, today_1.mondayOf)(m.raceDate)) / 7);
        if (n > 0)
            out.push({ id: 'stat-weeks', label: 'Weeks to race day', value: `${n}` });
        else if (n === 0)
            out.push({ id: 'stat-weeks', label: 'Weeks to race day', value: 'Race week' });
    }
    const garmin = plan?.garminPrediction ?? null;
    const own = plan ? (0, summary_1.predictedText)(plan) : null;
    if (garmin)
        out.push({ id: 'stat-prediction', label: 'Prediction · Garmin', value: garmin });
    else if (own)
        out.push({ id: 'stat-prediction', label: 'Prediction', value: own });
    return out;
}
/** The coach line over the chart: composed here from the plan model, only when the peak is known. */
function coachNote(m, plan) {
    if (m.peakWeek == null || m.peakKm == null)
        return null;
    const race = plan?.name ? plan.name : m.raceDate ? 'race day' : null;
    if (!race)
        return null;
    return m.currentWeek > m.peakWeek
        ? `Volume peaked at ${m.peakKm} km in week ${m.peakWeek} and now tapers for ${race}.`
        : `Volume builds to ${m.peakKm} km in week ${m.peakWeek}, then tapers for ${race}.`;
}
/** The title of Block: "London Marathon · 25 weeks", "25 weeks of training" with no race name. */
const blockTitle = (m, plan, fallback) => plan?.name ? `${plan.name} · ${m.weeks} weeks` : plan ? `${m.weeks} weeks of training` : fallback ?? `${m.weeks} weeks`;
exports.blockTitle = blockTitle;
/** The week a chart opens on: this week, else the first (before the plan) or the last (after it). */
const defaultWeek = (m) => (m.currentWeek > 0 ? m.currentWeek : m.state === 'after' ? m.weeks : 1);
exports.defaultWeek = defaultWeek;
const DOW = (dow) => dow.charAt(0).toUpperCase() + dow.slice(1, 3).toLowerCase();
/** The tap-a-week panel: "Week 5 · 30 Nov to 6 Dec", "19 of 60 km" (planned only for a week to come), the sessions when held. */
function weekPanel(w) {
    const title = w.start ? `Week ${w.n} · ${(0, planModel_1.rangeWords)(w.start, w.end)}` : `Week ${w.n}`;
    const km = w.started && w.run != null
        ? w.km != null ? `${(0, exports.kmText)(w.run)} of ${w.km} km` : `${(0, exports.kmText)(w.run)} km run`
        : w.km != null ? `${w.km} km planned` : null;
    const sessions = w.held
        ? w.held.days.flatMap((d) => d.sessions.filter((s) => s.type !== 'rest').map((s) => `${DOW(d.dow)} ${s.title}`)).join(' · ') || 'Nothing planned'
        : null;
    return { title, km, sessions, spoken: [(0, planModel_1.spoken)(title), km, sessions].filter(Boolean).join('. ') };
}
/** The chart's name for a screen reader: the plan model's timeline summary, the planned range and this week's distance. */
function chartSpoken(m, weeks) {
    const parts = [(0, planModel_1.timelineSpoken)(m)];
    const km = weeks.map((w) => w.km).filter((k) => k != null);
    if (km.length === weeks.length && km.length) {
        const lo = Math.min(...km), hi = Math.max(...km);
        parts.push(lo === hi ? `Planned ${lo} km a week.` : `Planned ${lo} to ${hi} km a week.`);
    }
    const now = weeks.find((w) => w.current);
    if (now && now.run != null)
        parts.push(now.km != null ? `This week ${(0, exports.kmText)(now.run)} of ${now.km} km so far.` : `This week ${(0, exports.kmText)(now.run)} km so far.`);
    return parts.join(' ');
}
// -- the chart's geometry ------------------------------------------------------------------------
/** Heights in points: the flags lane, the bars, the gap, the phase strip and the week numbers under it. */
exports.CHART = { flags: 26, bars: 130, gap: 8, strip: 16, axis: 20, yAxis: 26, bar: 0.64 };
exports.CHART_HEIGHT = exports.CHART.flags + exports.CHART.bars + exports.CHART.gap + exports.CHART.strip + exports.CHART.axis;
/** A rough width of a 12 pt label: a strip or flag name is drawn only where the whole of it fits, never cut. */
const labelWidth = (s) => Math.ceil(s.length * 6.9);
exports.labelWidth = labelWidth;
/** The week numbers under the chart: 1, every 5th and the last, leaving out any that would sit on another. */
function xLabels(weeks, slot, minGap = 20) {
    const want = [1, ...Array.from({ length: Math.floor(weeks / 5) }, (_, i) => (i + 1) * 5), weeks].filter((n, i, a) => n >= 1 && a.indexOf(n) === i);
    const out = [];
    for (const n of [...want].reverse()) {
        if (!out.length || (out[out.length - 1] - n) * slot >= minGap)
            out.push(n);
    }
    return out.reverse();
}
/** The phase strip: one segment per phase, or one for a plan that names none ("Plan from Garmin Coach"). */
function stripSegments(m) {
    if (m.phases.length)
        return m.phases.map((p) => ({ key: p.name, label: p.name, from: p.from, to: p.to, index: p.index, spokenName: p.name }));
    const one = (0, planModel_1.singlePhase)(m);
    return one ? [{ key: 'plan', label: one.title, from: 1, to: m.weeks, index: 0, spokenName: one.title }] : [];
}
/**
 * What a strip segment `width` points wide shows (the owner's answer, 3 Dec): the phase's full name where it fits, else its initial
 * ("E", "B", "P", "T", "R") where that fits, else nothing. Never a cut word.
 */
function stripLabel(name, width) {
    if ((0, exports.labelWidth)(name) + 8 <= width)
        return name;
    const initial = name.trim().charAt(0).toUpperCase();
    return initial && (0, exports.labelWidth)(initial) + 8 <= width ? initial : null;
}
/** A strip segment as a screen reader says it, whatever is drawn on it: always the full name and its weeks. */
const stripSpoken = (s) => `${s.spokenName}, ${s.from === s.to ? `week ${s.from}` : `weeks ${s.from} to ${s.to}`}`;
exports.stripSpoken = stripSpoken;
function raceFlags(m, plan) {
    const out = [];
    if (m.raceWeek)
        out.push({ week: m.raceWeek, label: plan?.name ?? 'Race day', goal: true });
    if (m.start) {
        for (const r of plan?.races ?? []) {
            if (!r || !/^\d{4}-\d{2}-\d{2}$/.test(r.date ?? ''))
                continue;
            const n = Math.floor((0, today_1.daysBetween)(m.start, (0, today_1.mondayOf)(r.date)) / 7) + 1;
            if (n >= 1 && n <= m.weeks && n !== m.raceWeek)
                out.push({ week: n, label: r.name, goal: false });
        }
    }
    return out;
}
},

// -- mobile/src/features/plan/model.ts
"features/plan/model"(exports) {
// Plan's view model (build prompt, sections 5.3, 5.5 and 5.6): what the server
// sends, already worked out by the engines (garmin_mcp/domain/), with the words to
// show. The app draws it and never recomputes a plan number. Two things run on the
// device, from the shared engines held to the server's answers by fixtures: the
// back-to-back check while dragging (domain/backToBack.ts) and Easier / Harder pace
// steps on a session (domain/paces.ts).
exports.flagged = exports.trimWeek = void 0;
exports.noPlanAhead = noPlanAhead;
exports.allSessions = allSessions;
exports.findSession = findSession;
exports.weekIndexOf = weekIndexOf;
exports.numbersOf = numbersOf;
/**
 * No plan and nothing planned from today on: the Plan tab's empty state, not five blank weeks.
 * `plan` is null only from a server that sends it (an older one leaves it out), so that one's weeks stand.
 */
function noPlanAhead(vm) {
    if (!vm.weeks.length)
        return true;
    return vm.plan === null && !allSessions(vm).some((s) => !s.done && s.type !== 'rest' && s.date >= vm.today);
}
/**
 * The week "Trim week N" is offered for: over its band AND changed by the runner. A week the
 * generator made is never trimmed; `edited` is absent from an older server, whose own
 * `trim` then stands.
 */
const trimWeek = (weeks) => weeks.find((w) => w.trim && w.edited !== false) ?? null;
exports.trimWeek = trimWeek;
/** A week drawn as over the band (the warning colour): only one the runner changed. */
const flagged = (w) => w.over && w.edited !== false;
exports.flagged = flagged;
function allSessions(vm) {
    return vm.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions));
}
function findSession(vm, id) {
    return allSessions(vm).find((s) => s.id === id) ?? null;
}
function weekIndexOf(vm, start) {
    const i = vm.weeks.findIndex((w) => w.start === start);
    return i < 0 ? 0 : i;
}
/** Numbers a runner reads on Plan, for the Coach on/off parity check. */
function numbersOf(vm) {
    return [
        vm.weeks.map((w) => [w.title, w.summary, w.days.map((d) => d.sessions.map((s) => [s.sub, s.distanceKm, s.detail?.meta,
                s.detail?.steps]))]),
        vm.block, vm.trends, vm.basis,
    ];
}
},

// -- mobile/src/features/plan/planModel.ts
"features/plan/planModel"(exports) {
exports.peakValue = exports.raceNote = exports.summaryLine = exports.spoken = exports.weekOf = exports.weekAt = exports.weekRangeWords = exports.THIS_WEEK = exports.BACK_TO_THIS_WEEK = exports.AFTER_PLAN = exports.BEFORE_PLAN = exports.RACE_WEEK = exports.PURPOSE = void 0;
exports.rangeWords = rangeWords;
exports.purposeOf = purposeOf;
exports.kmWords = kmWords;
exports.choosePeak = choosePeak;
exports.buildFrame = buildFrame;
exports.planModel = planModel;
exports.planSourceOf = planSourceOf;
exports.planFromBlock = planFromBlock;
exports.weekNumberOf = weekNumberOf;
exports.phaseOfWeek = phaseOfWeek;
exports.weekLabel = weekLabel;
exports.weekTitle = weekTitle;
exports.weekHeading = weekHeading;
exports.pendingSummary = pendingSummary;
exports.peakText = peakText;
exports.nowValue = nowValue;
exports.phaseLine = phaseLine;
exports.timelineSpoken = timelineSpoken;
exports.singlePhase = singlePhase;
exports.planTitle = planTitle;
// The one plan model. Week, Block, Today, the widgets, the sample Coach and the sample data
// all say a week number, a phase, the peak week, the race week or a range of days from here
// and nowhere else, so they cannot disagree: Week N on the Week tab is "Week N of M" on Block
// for the same Monday, the phases cover weeks 1 to M with no gap, and the peak week lies in
// Peak (in Build when the plan has no Peak).
//
// It is the twin of garmin_mcp/domain/plan_frame.py (the server's one table of weeks) and is held
// to the server's answers for every Monday of a 12-, 20- and 25-week plan by
// planFrames.fixture.json (written by scripts/domain_fixtures.py).
//
// Where it reads from, in order of trust:
//   'frame'   the plan object carries `calendar` (a server with the plan frame): every week's
//             Monday, phase and planned km are the server's own;
//   'phases'  an older server's plan object: the weeks are counted from `start`, a week's phase is
//             the phase whose weeks hold it, and kilometres are not known. A peak that lies outside
//             Peak (or Build) is dropped, never drawn;
//   'block'   no plan object at all: only what the block's own strings say, with no dates.
// Nothing is invented: what is not known is null and is left out of the words.
//
// Pure: no React, no clock of its own beyond the device's date for "before" and "after" the plan,
// and every date is read as a calendar date (domain/format.ts), never through a time zone.
const today_1 = use("data/today");
const format_1 = use("domain/format");
/** The one line of what each phase is for, held equal to the server's PURPOSE (plan_frame.py) by planFrames.fixture.json. */
exports.PURPOSE = {
    Base: 'Easy volume, one quality session a week',
    Build: 'Threshold and longer long runs',
    Peak: 'The two longest runs, race-pace work',
    Taper: 'Volume down, sharpness kept',
};
/** The label of the race week in a week's title; its phase stays Taper. */
exports.RACE_WEEK = 'Race week';
exports.BEFORE_PLAN = 'Before your plan';
exports.AFTER_PLAN = 'After your plan';
exports.BACK_TO_THIS_WEEK = 'Back to this week';
exports.THIS_WEEK = 'This week';
const isoDate = (s) => !!s && /^\d{4}-\d{2}-\d{2}$/.test(s);
// -- words ----------------------------------------------------------------------------------------
/** "5 to 25 Apr", across a month "28 Dec to 3 Jan". The twin of plan_frame.range_words. */
function rangeWords(start, end) {
    const a = (0, format_1.parseDate)(start), b = (0, format_1.parseDate)(end);
    return a.m === b.m ? `${a.d} to ${(0, format_1.shortDate)(end)}` : `${(0, format_1.shortDate)(start)} to ${(0, format_1.shortDate)(end)}`;
}
/** "14 to 20 Dec": a week's seven days in words. */
const weekRangeWords = (monday) => rangeWords(monday, (0, format_1.addDays)(monday, 6));
exports.weekRangeWords = weekRangeWords;
/** The one line for a phase: the server's when it is not just the name echoed, else the table's, else none. */
function purposeOf(name, given) {
    if (given && given.trim() && given.trim() !== name)
        return given;
    return exports.PURPOSE[name] ?? null;
}
/** "55 to 80 km/week", "60 km/week", or null when the range is not known. */
function kmWords(low, high) {
    if (low == null || high == null)
        return null;
    return low === high ? `${low} km/week` : `${low} to ${high} km/week`;
}
// -- the peak and the frame (twins of plan_frame.choose_peak and build_frame) ----------------------
/**
 * The peak week: the week with the most kilometres in Peak, in Build when the plan has no Peak, in any
 * training week otherwise. The race week is never the peak. A tie goes to the latest such week. Null
 * when there is nothing to choose from or any candidate's distance is not known.
 */
function choosePeak(phases, km, raceWeek) {
    if (!phases.some(Boolean))
        return null; // no week has a phase: nothing for a peak to sit inside
    const weeks = phases.map((_, i) => i + 1).filter((n) => n !== raceWeek);
    let pool = [];
    for (const label of ['Peak', 'Build']) {
        pool = weeks.filter((n) => phases[n - 1] === label);
        if (pool.length)
            break;
    }
    if (!pool.length)
        pool = weeks;
    if (!pool.length || pool.some((n) => km[n - 1] == null))
        return null;
    return pool.reduce((best, n) => (km[n - 1] >= km[best - 1] ? n : best));
}
/**
 * The plan frame from one phase label and one distance per week, counted from a Monday: the twin of
 * plan_frame.build_frame, for the sample plan and the tests. Phases are the runs of equal labels, so they
 * tile 1..M by construction.
 */
function buildFrame(i) {
    const m = i.phases.length;
    const first = (0, today_1.mondayOf)(i.start);
    let raceWeek = null;
    if (i.raceDate) {
        const k = Math.floor((0, today_1.daysBetween)(first, (0, today_1.mondayOf)(i.raceDate)) / 7) + 1;
        raceWeek = k >= 1 && k <= m ? k : null;
    }
    const peakWeek = choosePeak(i.phases, i.km, raceWeek);
    const calendar = i.phases.map((phase, k) => ({ n: k + 1, start: (0, format_1.addDays)(first, 7 * k), phase, km: i.km[k] == null ? null : Math.round(i.km[k]) }));
    const phases = [];
    let n = 1;
    while (n <= m) {
        const label = i.phases[n - 1];
        let to = n;
        while (to < m && i.phases[to] === label)
            to += 1;
        if (label) {
            const body = Array.from({ length: to - n + 1 }, (_, k) => n + k).filter((w) => w !== raceWeek).map((w) => i.km[w - 1]);
            const known = body.length > 0 && body.every((v) => v != null);
            const holdsRace = raceWeek != null && raceWeek >= n && raceWeek <= to;
            phases.push({
                name: label, from: n, to, starts: (0, format_1.addDays)(first, 7 * (n - 1)),
                ends: holdsRace && i.raceDate ? i.raceDate : (0, format_1.addDays)(first, 7 * (to - 1) + 6),
                kmLow: known ? Math.round(Math.min(...body)) : null,
                kmHigh: known ? Math.round(Math.max(...body)) : null,
                purpose: exports.PURPOSE[label] ?? null,
            });
        }
        n = to + 1;
    }
    const peakKm = peakWeek != null && i.km[peakWeek - 1] != null ? Math.round(i.km[peakWeek - 1]) : null;
    return { weeks: m, phases, calendar, raceWeek, peakWeek, peakKm, startKm: i.km[0] == null ? null : Math.round(i.km[0]), frame: 1 };
}
function assemble(i) {
    const M = i.weeks;
    const phaseAt = (n) => i.phases.findIndex((p) => n >= p.from && n <= p.to);
    const nameAt = (n) => i.raw.find((w) => w.n === n)?.phase ?? null;
    // A peak that contradicts the phases (outside Peak, or outside Build when there is no Peak, or the race week) is
    // not drawn: an older server's first-of-the-maxima week can be in Build while Peak comes later.
    const names = new Set(i.phases.map((p) => p.name));
    const wanted = names.has('Peak') ? 'Peak' : names.has('Build') ? 'Build' : null;
    // And none with no phase at all: a peak sits inside a phase (the twin of choose_peak).
    const peakOk = i.phases.length > 0 && i.peakWeek != null && i.peakWeek >= 1 && i.peakWeek <= M && i.peakWeek !== i.raceWeek && (!wanted || nameAt(i.peakWeek) === wanted);
    const peakWeek = peakOk ? i.peakWeek : null;
    const peakKm = peakOk ? i.peakKm : null;
    const weekList = i.raw.map((w) => {
        const start = w.start || (i.start ? (0, format_1.addDays)(i.start, 7 * (w.n - 1)) : '');
        return {
            n: w.n, start, end: start ? (0, format_1.addDays)(start, 6) : '', phase: w.phase, phaseIndex: w.phase ? phaseAt(w.n) : -1, km: w.km,
            runKm: typeof w.runKm === 'number' ? w.runKm : null, plannedWas: typeof w.plannedWas === 'number' ? w.plannedWas : null,
            peak: w.n === peakWeek, race: w.n === i.raceWeek, current: w.n === i.currentWeek,
        };
    });
    const phases = i.phases.map((p, index) => {
        const startWeek = weekList[p.from - 1], endWeek = weekList[p.to - 1];
        const holdsRace = i.raceWeek != null && i.raceWeek >= p.from && i.raceWeek <= p.to;
        const starts = startWeek?.start || (isoDate(p.starts) ? p.starts : '');
        const ends = isoDate(p.ends) ? p.ends : holdsRace && i.raceDate ? i.raceDate : endWeek?.end ?? '';
        return {
            name: p.name, index, from: p.from, to: p.to, weeks: p.to - p.from + 1, starts, ends,
            kmLow: p.kmLow ?? null, kmHigh: p.kmHigh ?? null, purpose: purposeOf(p.name, p.purpose),
            current: i.currentWeek >= p.from && i.currentWeek <= p.to,
            hasPeak: peakWeek != null && peakWeek >= p.from && peakWeek <= p.to, hasRace: holdsRace,
        };
    });
    const sorted = [...phases].sort((a, b) => a.from - b.from);
    const covered = sorted.length > 0 && sorted[0].from === 1 && sorted[sorted.length - 1].to === M && sorted.every((p, k) => k === 0 || p.from === sorted[k - 1].to + 1);
    return {
        weeks: M, currentWeek: i.currentWeek, state: i.state, start: i.start, raceDate: i.raceDate, raceDay: i.raceDay, raceWeek: i.raceWeek,
        peakWeek, peakKm, phases, weekList, covered, source: i.source, planSource: i.planSource ?? null,
    };
}
function stateOf(currentWeek, start, today) {
    if (currentWeek > 0)
        return 'during';
    return start && today < start ? 'before' : 'after';
}
const memo = new WeakMap();
/** The plan model from the plan object (Plan, Today and the reveal all carry it). The same object and day give the same model. */
function planModel(plan, today = (0, today_1.localToday)()) {
    const known = memo.get(plan);
    if (known && known.today === today)
        return known.model;
    const model = buildModel(plan, today);
    memo.set(plan, { today, model });
    return model;
}
function buildModel(plan, today) {
    const M = plan.weeks;
    const framed = (plan.frame ?? 0) >= 1 && Array.isArray(plan.calendar) && plan.calendar.length === M;
    const raceDate = isoDate(plan.raceDate) ? plan.raceDate : null;
    let raceWeek = null;
    if (framed)
        raceWeek = plan.raceWeek ?? null;
    else if (raceDate) {
        const k = Math.floor((0, today_1.daysBetween)(plan.start, (0, today_1.mondayOf)(raceDate)) / 7) + 1;
        raceWeek = k >= 1 && k <= M ? k : null;
    }
    const phaseName = (n) => plan.phases.find((p) => n >= p.from && n <= p.to)?.name ?? null;
    const raw = framed
        ? plan.calendar.map((w) => ({ n: w.n, start: w.start, phase: w.phase, km: w.km, runKm: w.runKm, plannedWas: w.plannedWas }))
        : Array.from({ length: M }, (_, k) => ({ n: k + 1, start: (0, format_1.addDays)(plan.start, 7 * k), phase: phaseName(k + 1), km: null }));
    return assemble({
        weeks: M, currentWeek: plan.currentWeek, state: stateOf(plan.currentWeek, plan.start, today), start: plan.start, raceDate,
        raceDay: raceDate ? (0, format_1.dayDate)(raceDate) : plan.raceDay, raceWeek, raw, phases: plan.phases, peakWeek: plan.peakWeek, peakKm: plan.peakKm,
        source: framed ? 'frame' : 'phases', planSource: planSourceOf(plan),
    });
}
/** Where the plan's weeks come from: the server's `source`, else (an older server) a Garmin-led plan's id, "garmin:LM"; null with no id. */
function planSourceOf(plan) {
    if (plan.source === 'garmin' || plan.source === 'daash')
        return plan.source;
    if (!plan.id)
        return null;
    return plan.id.startsWith('garmin:') ? 'garmin' : 'daash';
}
/**
 * The model from the block's own strings, for a server that sends no plan object: its weeks, phases, this
 * week and peak line. No dates (its phases' starts are words), no kilometres by week, no race week.
 */
function planFromBlock(block) {
    if (!block || !(block.totalWeeks > 0) || !Array.isArray(block.phases))
        return null;
    const M = block.totalWeeks;
    const m = /^Peak week (\d+)(?: · (\d+) km)?$/.exec(block.peak ?? '');
    const lead = block.phases.find((p) => p.from === 1);
    const start = lead && isoDate(lead.starts) ? lead.starts : null;
    const name = (n) => block.phases.find((p) => n >= p.from && n <= p.to)?.name ?? null;
    return assemble({
        weeks: M, currentWeek: block.currentWeek, state: block.currentWeek > 0 ? 'during' : /^Starts /.test(block.now ?? '') ? 'before' : 'after', start,
        raceDate: null, raceDay: block.raceDate || null, raceWeek: null,
        raw: Array.from({ length: M }, (_, k) => ({ n: k + 1, start: start ? (0, format_1.addDays)(start, 7 * k) : '', phase: name(k + 1), km: null })),
        phases: block.phases.map((p) => ({ name: p.name, from: p.from, to: p.to, starts: p.starts, purpose: p.purpose ?? p.focus })),
        peakWeek: m ? Number(m[1]) : null, peakKm: m && m[2] ? Number(m[2]) : null, source: 'block',
    });
}
// -- reading it -----------------------------------------------------------------------------------
/** A week's number in the plan, 0 outside it (before week 1, after the last, or with no dates). */
function weekNumberOf(m, monday) {
    if (!m.start)
        return 0;
    const k = Math.floor((0, today_1.daysBetween)(m.start, (0, today_1.mondayOf)(monday)) / 7) + 1;
    return k >= 1 && k <= m.weeks ? k : 0;
}
const weekAt = (m, n) => m.weekList[n - 1] ?? null;
exports.weekAt = weekAt;
function phaseOfWeek(m, n) {
    const w = (0, exports.weekAt)(m, n);
    return w && w.phaseIndex >= 0 ? m.phases[w.phaseIndex] ?? null : null;
}
/** "Week 7 of 20 · Build", "Week 20 of 20 · Race week", "Week 7 of 20" when no phase is known. '' outside the plan. */
function weekLabel(m, n) {
    const w = (0, exports.weekAt)(m, n);
    if (!w)
        return '';
    const head = `Week ${w.n} of ${m.weeks}`;
    return w.race ? `${head} · ${exports.RACE_WEEK}` : w.phase ? `${head} · ${w.phase}` : head;
}
/** "Week 7 of 20" for this week, or null outside the plan: the phrase the server's kicker carries. */
const weekOf = (m) => (m.currentWeek > 0 ? `Week ${m.currentWeek} of ${m.weeks}` : null);
exports.weekOf = weekOf;
/** The title of the week starting on `monday`, inside the plan or not. '' when the model has no dates. */
function weekTitle(m, monday) {
    if (!m.start)
        return '';
    const n = weekNumberOf(m, monday);
    return n ? weekLabel(m, n) : (0, today_1.mondayOf)(monday) < m.start ? exports.BEFORE_PLAN : exports.AFTER_PLAN;
}
/** A title as it is spoken: the dot is a pause. */
const spoken = (words) => words.replace(/ · /g, ', ');
exports.spoken = spoken;
/**
 * What the Week header says about the week shown: its title from the plan model (the server's own title
 * when there is no plan object), and how it stands to this week. The relative word starts the second line;
 * the range of days is said once there.
 */
function weekHeading(m, monday, currentMonday, serverTitle) {
    const delta = Math.round((0, today_1.daysBetween)(currentMonday, monday) / 7);
    const relative = delta === 0 ? 'this' : delta === 1 ? 'next' : delta === -1 ? 'last' : null;
    const own = m && m.source !== 'block' ? weekTitle(m, monday) : '';
    return { title: own || serverTitle, delta, relative, isCurrent: delta === 0, relativeWord: relative === 'next' ? 'Next week' : relative === 'last' ? 'Last week' : null };
}
/** The second line of the header: "Next week · 30 Nov to 6 Dec · 0 of 54 km", or the server's own line as it is. */
const summaryLine = (summary, h) => (h.relativeWord ? `${h.relativeWord} · ${summary}` : summary);
exports.summaryLine = summaryLine;
/**
 * The second line of the header for a week whose sessions are not here (yet): its days and, when the plan knows it, its planned
 * distance: "14 to 20 Dec · 54 km planned". Never a count of sessions done, and never a number the plan does not know.
 */
function pendingSummary(m, monday) {
    const range = (0, exports.weekRangeWords)(monday);
    const n = m ? weekNumberOf(m, monday) : 0;
    const km = m && n ? (0, exports.weekAt)(m, n)?.km ?? null : null;
    return km != null ? `${range} · ${km} km planned` : range;
}
/** The race week, said once: "Race week is week 20, Sun 25 Apr." */
const raceNote = (m) => (m.raceWeek ? `Race week is week ${m.raceWeek}${m.raceDay ? `, ${m.raceDay}` : ''}.` : null);
exports.raceNote = raceNote;
/** "Peak week 17 · 80 km", "Peak week 17" when its distance is not known, null when the peak is not known. */
function peakText(m) {
    if (m.peakWeek == null)
        return null;
    return m.peakKm != null ? `Peak week ${m.peakWeek} · ${m.peakKm} km` : `Peak week ${m.peakWeek}`;
}
/** The peak as a stat value: "Week 17 · 80 km". */
const peakValue = (m) => (m.peakWeek == null ? null : m.peakKm != null ? `Week ${m.peakWeek} · ${m.peakKm} km` : `Week ${m.peakWeek}`);
exports.peakValue = peakValue;
/** What the header's first stat says: "Week 7 of 20", "Starts Mon 7 Dec" before the plan, "Plan finished" after. */
function nowValue(m) {
    if (m.currentWeek > 0)
        return `Week ${m.currentWeek} of ${m.weeks}`;
    if (m.state === 'before' && m.start)
        return `Starts ${(0, format_1.dayDate)(m.start)}`;
    return m.state === 'before' ? 'Not started' : 'Plan finished';
}
/** One phase's legend row: its name, its weeks and days, its weekly kilometres and its one line of purpose. */
function phaseLine(p, m) {
    const weeksWords = p.from === p.to ? `Week ${p.from}` : `Weeks ${p.from} to ${p.to}`;
    const days = p.starts && p.ends ? rangeWords(p.starts, p.ends) : null;
    const km = kmWords(p.kmLow, p.kmHigh);
    const note = p.hasRace ? (0, exports.raceNote)(m) : null;
    const head = [`${p.name}, ${weeksWords.toLowerCase()}`, days, km ? km.replace('km/week', 'km a week') : null].filter(Boolean).join(', ');
    return {
        title: p.name,
        dates: [weeksWords, days].filter(Boolean).join(' · '),
        km,
        purpose: p.purpose,
        raceNote: note,
        spoken: [`${head}.`, p.purpose ? `${p.purpose}.` : null, note, p.current ? 'Now.' : null].filter(Boolean).join(' '),
    };
}
/** The timeline's whole spoken summary: the legend rows are the readable content; this is the picture in words. */
function timelineSpoken(m) {
    const parts = [`Plan timeline, ${m.weeks} weeks.`];
    if (m.phases.length)
        parts.push(`${m.phases.map((p) => `${p.name} ${p.from === p.to ? `week ${p.from}` : `weeks ${p.from} to ${p.to}`}`).join(', ')}.`);
    if (m.currentWeek > 0) {
        // The week and the phase that holds it (the race week is in Taper): the picture's "now" in words.
        const phase = phaseOfWeek(m, m.currentWeek)?.name;
        const race = (0, exports.weekAt)(m, m.currentWeek)?.race;
        parts.push(`You are in week ${m.currentWeek}${phase ? `, ${phase}${race ? ', race week' : ''}` : race ? ', race week' : ''}.`);
    }
    else if (m.state === 'before' && m.start)
        parts.push(`The plan starts ${(0, format_1.dayDate)(m.start)}.`);
    else if (m.state === 'after')
        parts.push('The plan has finished.');
    if (m.peakWeek != null)
        parts.push(`Peak week is week ${m.peakWeek}.`);
    if (m.raceWeek != null)
        parts.push(`Race week is week ${m.raceWeek}.`);
    return parts.join(' ');
}
/**
 * The one legend row of a plan that names no phase (a Garmin-led plan whose workouts carry none): never a made-up
 * phase, only what is known: the plan's weeks and days, its weekly kilometres when every training week's distance is
 * known, and the race week. Null when the plan has phases (their rows say it) or no weeks.
 */
function singlePhase(m) {
    if (m.phases.length || m.weeks < 1)
        return null;
    const title = m.planSource === 'garmin' ? 'Plan from Garmin Coach' : 'Your plan';
    const weeksWords = m.weeks === 1 ? 'Week 1' : `Weeks 1 to ${m.weeks}`;
    const first = m.weekList[0]?.start || m.start || '';
    const last = m.weekList[m.weeks - 1]?.end || '';
    const end = m.raceDate && m.raceWeek ? m.raceDate : last;
    const days = first && end ? rangeWords(first, end) : null;
    const body = m.weekList.filter((w) => !w.race);
    const known = body.length > 0 && body.every((w) => w.km != null);
    const km = known ? kmWords(Math.min(...body.map((w) => w.km)), Math.max(...body.map((w) => w.km))) : null;
    const note = (0, exports.raceNote)(m);
    const current = m.currentWeek > 0;
    const spoken = [`${title}.`, `${[weeksWords, days].filter(Boolean).join(', ')}.`, km ? `${km.replace('km/week', 'kilometres a week')}.` : null, note, current ? `You are in week ${m.currentWeek}.` : null].filter(Boolean).join(' ');
    return { title, dates: [weeksWords, days].filter(Boolean).join(' · '), km, raceNote: note, spoken, current };
}
/** "20 weeks to London Marathon", the one way every surface titles the block. */
function planTitle(plan) {
    return plan.name ? `${plan.weeks} weeks to ${plan.name}` : plan.raceDate ? `${plan.weeks} weeks to race day` : `${plan.weeks} weeks of training`;
}
},

// -- mobile/src/features/plan/summary.ts
"features/plan/summary"(exports) {
exports.phaseList = exports.weeksLine = exports.startText = exports.raceDayText = exports.targetText = exports.predictedText = void 0;
exports.hasSummary = hasSummary;
exports.predictionWords = predictionWords;
exports.raceKmOf = raceKmOf;
exports.distanceWords = distanceWords;
// The plan in one object: the weeks, phases, start, peak, race day and predicted time that
// the onboarding reveal, Block, Trends and Today all show, and the only words for them.
// The server sends it as `plan` on the reveal, on Plan and on Today (garmin_mcp/domain/
// onboarding.py summary()); a server from before it sends nothing, and each screen then
// shows the strings it is given. Sample data builds the same object from one generated
// plan (features/sample/), so the four surfaces cannot disagree.
//
// Everything a screen says about a week number, a phase, the peak or the race week is worked out
// from this object by ONE module, planModel.ts; nothing else computes them.
const format_1 = use("domain/format");
/** The predicted time, written the one way (finishTime) whenever its seconds are known. */
const predictedText = (p) => (p.predictedSeconds != null ? (0, format_1.finishTime)(p.predictedSeconds) : p.predicted);
exports.predictedText = predictedText;
const targetText = (p) => (p.targetSeconds != null ? (0, format_1.finishTime)(p.targetSeconds) : p.target);
exports.targetText = targetText;
/** The race day as its own date reads: "Sun 25 Apr". Null when the plan has no dated race. */
const raceDayText = (p) => (p.raceDate ? (0, format_1.dayDate)(p.raceDate) : p.raceDay);
exports.raceDayText = raceDayText;
/** "Mon 7 Dec": when week 1 starts, printed from its date. */
const startText = (p) => (0, format_1.dayDate)(p.start);
exports.startText = startText;
const weeksLine = (p) => `Your plan · ${p.weeks} weeks`;
exports.weeksLine = weeksLine;
/** The phases as the reveal's bar draws them: a name and a number of weeks. */
const phaseList = (p) => p.phases.map((ph) => ({ label: ph.name, weeks: ph.to - ph.from + 1 }));
exports.phaseList = phaseList;
/** Whether a payload carries a plan summary (an older server's doesn't). */
function hasSummary(p) {
    return !!p && typeof p === 'object' && typeof p.weeks === 'number' && Array.isArray(p.phases) && typeof p.start === 'string';
}
/**
 * The two times Trends' prediction card shows: from the plan object when the payload has one
 * (the same words as the reveal), else from the card's own seconds, else its text.
 */
function predictionWords(p, plan) {
    const today = (plan && (0, exports.predictedText)(plan)) ?? (p.todaySeconds != null ? (0, format_1.finishTime)(p.todaySeconds) : p.today);
    const target = (plan && (0, exports.targetText)(plan)) ?? (p.targetSeconds != null ? (0, format_1.finishTime)(p.targetSeconds) : p.target);
    return { today, target };
}
/**
 * The goal race's distance in km: the server's `raceKm`, else read from the race's name ("London Marathon", "Big Half",
 * "Park 10K"); null when neither says (never guessed from a time).
 */
function raceKmOf(s) {
    if (typeof s.raceKm === 'number' && s.raceKm > 0)
        return s.raceKm;
    const name = (s.name ?? '').toLowerCase();
    const n = /(?<![\d.])(\d+(?:\.\d+)?)\s*(km|k)\b/.exec(name);
    if (n)
        return Number(n[1]);
    if (/\bhalf\b/.test(name))
        return 21.1;
    if (/marathon/.test(name))
        return 42.2;
    return null;
}
/** "Marathon", "Half marathon", else the distance itself ("10 km", "15 km"). */
function distanceWords(km) {
    if (Math.abs(km - 42.2) <= 0.5)
        return 'Marathon';
    if (Math.abs(km - 21.1) <= 0.3)
        return 'Half marathon';
    const r = Math.round(km * 10) / 10;
    return `${Number.isInteger(r) ? r : r.toFixed(1)} km`;
}
},

// -- mobile/src/features/progress/deeper.ts
"features/progress/deeper"(exports) {
exports.axisKm = exports.BALANCE_NOTE = exports.targetTitle = exports.spanTitle = exports.sharesWords = exports.SHARES = exports.recapFigures = exports.RECAPS_SHOWN = exports.bestSince = exports.bestWhen = exports.estimateAxis = exports.estimateSpoken = exports.estimatePointText = exports.steadySpoken = exports.steadyPointText = exports.steadyNote = exports.STEADY_TITLE = exports.trendTicks = exports.monthLabel = exports.trendSpoken = exports.rangeOf = exports.trendRanges = exports.TRENDS = exports.RANGES = exports.WEEK_TITLE = void 0;
exports.hintParts = hintParts;
exports.deeperOf = deeperOf;
exports.timeWords = timeWords;
exports.weekAgainst = weekAgainst;
exports.trendBars = trendBars;
exports.trendBarText = trendBarText;
exports.trendHeadline = trendHeadline;
exports.trendNote = trendNote;
exports.paceInRange = paceInRange;
exports.estimateGrid = estimateGrid;
exports.alongWeeks = alongWeeks;
// What Daash Pro adds to Progress (the answer's `deeper`, garmin_mcp/progress_deeper.py), and Free's line on this week against
// last. Every figure is the server's; here are the ranges, the bars, the scales and the words, once for both apps
// (scripts/progress-web.js). Distances are km and paces seconds per km until they are drawn.
const format_1 = use("domain/format");
const units_1 = use("domain/units");
const today_1 = use("data/today");
const volume_1 = use("features/progress/volume");
const IMPORT = 'Import older runs with a Garmin CSV';
/** The hint, with its last sentence as the link where there is one. */
function hintParts(h) {
    const href = h.href && /^https?:/.test(h.href) ? h.href : null;
    return href ? { text: h.text.replace(` ${IMPORT}.`, ''), link: { label: IMPORT, href } } : { text: h.text, link: null };
}
const KEYS = ['trends', 'estimate', 'records', 'recaps', 'balance'];
/** The answer as it is drawn, or null where there is nothing (a server from before it, or someone Pro has nothing to do with). */
function deeperOf(raw) {
    if (!raw || !Array.isArray(raw.sections))
        return null;
    const known = raw.sections.filter((s) => s && KEYS.includes(String(s.key)));
    const hint = raw.hint?.text ? raw.hint : null;
    if (!known.length && !hint)
        return null;
    if (raw.locked === false)
        return { locked: false, sections: known, hint };
    return { locked: true, sections: known, card: raw.card ?? null, hint };
}
const plural = (n, one) => `${n} ${n === 1 ? one : `${one}s`}`;
const one = (n) => String(Math.round(n * 10) / 10);
// -- this week against last week (free) -----------------------------------------------------------------------------
exports.WEEK_TITLE = 'This week against last week';
/** Hours and minutes as a runner says them: "3 h 12 min", "48 min". */
function timeWords(seconds) {
    const all = Math.round(seconds / 60), h = Math.floor(all / 60), m = all % 60;
    return [h ? `${h} h` : '', m || !h ? `${m} min` : ''].filter(Boolean).join(' ');
}
/** Distance, runs and time so far this week beside the whole of last week's. Null with no run in either. */
function weekAgainst(runs, today) {
    const monday = (0, today_1.mondayOf)(today), before = (0, format_1.addDays)(monday, -7);
    const sum = (from, to) => {
        const ran = runs.filter((r) => (0, volume_1.hasDate)(r) && r.date >= from && r.date <= to);
        return { km: ran.reduce((n, r) => n + r.totalKm, 0), runs: ran.length, seconds: ran.reduce((n, r) => n + (r.seconds ?? 0), 0) };
    };
    const now = sum(monday, today), last = sum(before, (0, format_1.addDays)(monday, -1));
    if (!now.runs && !last.runs)
        return null;
    const rows = [
        { key: 'distance', label: 'Distance', value: `${one(now.km)} km`, last: `${one(last.km)} km last week` },
        { key: 'runs', label: 'Runs', value: String(now.runs), last: `${last.runs} last week` },
    ];
    if (now.seconds || last.seconds)
        rows.push({ key: 'time', label: 'Time', value: timeWords(now.seconds), last: `${timeWords(last.seconds)} last week` });
    return { rows, spoken: `${exports.WEEK_TITLE}. ${rows.map((r) => `${r.label} ${r.value}, ${r.last}`).join('. ')}.` };
}
exports.RANGES = [
    { key: '6m', label: '6 months', weeks: 26 }, { key: '12m', label: '12 months', weeks: 52 }, { key: 'all', label: 'All time', weeks: Infinity },
];
exports.TRENDS = [{ key: 'km', label: 'Volume' }, { key: 'long', label: 'Long run' }, { key: 'load', label: 'Load' }];
/** More bars than this don't fit a phone: then each is a few weeks. */
const MOST_BARS = 53;
/** The ranges that show something different: with less than six months there is only all of it, and no picker. */
const trendRanges = (weeks) => exports.RANGES.filter((r) => r.key === 'all' || weeks.length > r.weeks);
exports.trendRanges = trendRanges;
/** The range on screen: the one picked, or the shortest there is. */
const rangeOf = (weeks, picked) => {
    const ranges = (0, exports.trendRanges)(weeks);
    return (ranges.find((r) => r.key === picked) ?? ranges[0]).key;
};
exports.rangeOf = rangeOf;
/** A bar a week, or one for every few weeks: their average, and for the long run their longest. */
function trendBars(weeks, range, what, today) {
    const n = exports.RANGES.find((r) => r.key === range).weeks;
    const now = (0, today_1.mondayOf)(today);
    let shown = Number.isFinite(n) ? weeks.slice(-n) : weeks.slice();
    const per = Math.ceil(shown.length / MOST_BARS);
    // This week isn't finished: it would pull down the average it was part of.
    if (per > 1)
        shown = shown.filter((w) => w.start < now);
    const out = [];
    for (let end = shown.length; end > 0; end -= per) {
        const part = shown.slice(Math.max(0, end - per), end), values = part.map((w) => w[what]);
        const value = what === 'long' ? Math.max(...values) : values.reduce((a, b) => a + b, 0) / part.length;
        out.unshift({ start: part[0].start, end: (0, format_1.addDays)(part[part.length - 1].start, 6), weeks: part.length, value: Math.round(value * 10) / 10, current: per === 1 && part[0].start === now });
    }
    return out;
}
const amount = (value, what) => (what === 'load' ? String(Math.round(value)) : `${one(value)} km`);
function trendBarText(b, what) {
    const when = b.weeks === 1 ? (b.current ? 'This week' : `Week of ${(0, format_1.shortDate)(b.start)}`) : `${longDate(b.start)} to ${longDate(b.end)}`;
    return `${when}: ${amount(b.value, what)}${b.weeks > 1 && what !== 'long' ? ' a week' : ''}`;
}
/** What the bars come to, over the finished weeks. */
function trendHeadline(bars, what) {
    const done = bars.filter((b) => !b.current);
    if (!done.length)
        return '';
    if (what === 'long') {
        const top = done.reduce((a, b) => (b.value > a.value ? b : a));
        return `Your longest run was ${one(top.value)} km.`;
    }
    const weeks = done.reduce((n, b) => n + b.weeks, 0), mean = done.reduce((n, b) => n + b.value * b.weeks, 0) / weeks;
    return what === 'km' ? `You averaged ${Math.round(mean)} km a week over ${plural(weeks, 'week')}.` : `Your load averaged ${Math.round(mean)} a week over ${plural(weeks, 'week')}.`;
}
function trendNote(bars, what) {
    const per = Math.max(...bars.map((b) => b.weeks));
    return per > 1 ? (what === 'long' ? `Each bar is the longest run of ${per} weeks.` : `Each bar is the average of ${per} weeks.`) : null;
}
const trendSpoken = (bars, what) => {
    const first = bars[0], last = bars[bars.length - 1];
    return `${{ km: 'Weekly volume', long: 'Longest run', load: 'Training load' }[what]}, ${longDate(first.start)} to ${longDate(last.end)}. ${trendHeadline(bars, what)} ${trendBarText(last, what)}.`;
};
exports.trendSpoken = trendSpoken;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "5 Oct 2026". */
const longDate = (iso) => `${(0, format_1.shortDate)(iso)} ${iso.slice(0, 4)}`;
/** "Oct 2026": under a chart that can cover years. */
const monthLabel = (iso) => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
exports.monthLabel = monthLabel;
/** The bars named under the chart: the first, the middle and the last. */
const trendTicks = (bars) => (bars.length < 3 ? [0] : bars.length < 9 ? [0, bars.length - 1] : [0, Math.floor((bars.length - 1) / 2), bars.length - 1]);
exports.trendTicks = trendTicks;
/** The steady pace's months inside the range; all of them when that leaves too few to be a line. */
function paceInRange(pace, range, today) {
    const n = exports.RANGES.find((r) => r.key === range).weeks;
    if (!Number.isFinite(n))
        return pace.points;
    const from = `${(0, format_1.addDays)(today, -7 * n).slice(0, 7)}-01`;
    const near = pace.points.filter((p) => p.date >= from);
    return near.length >= 3 ? near : pace.points;
}
exports.STEADY_TITLE = 'Pace at a steady effort';
const steadyNote = (p) => `Your easy runs each month, at ${p.hr} bpm. Quicker at the same heart rate is fitter.`;
exports.steadyNote = steadyNote;
const steadyPointText = (p) => `${(0, exports.monthLabel)(p.date)}: ${(0, format_1.mmss)(p.paceSeconds)} /km`;
exports.steadyPointText = steadyPointText;
const steadySpoken = (points, line) => `${exports.STEADY_TITLE}. ${(0, exports.steadyPointText)(points[0])}, ${(0, exports.steadyPointText)(points[points.length - 1])}. ${line ?? ''}`.trim();
exports.steadySpoken = steadySpoken;
// -- the goal estimate ----------------------------------------------------------------------------------------------
/** Two gridlines in whole minutes that hold every estimate and the goal, the quicker first. Further apart for longer races. */
function estimateGrid(points, goal) {
    const all = [...points.map((p) => p.seconds), ...(goal ? [goal] : [])], lo = Math.min(...all), hi = Math.max(...all);
    const step = hi > 7200 ? 300 : hi > 2400 ? 60 : 30;
    const low = Math.floor(lo / step) * step;
    return [low, Math.max(low + step, Math.ceil(hi / step) * step)];
}
const estimatePointText = (p) => `Week of ${(0, format_1.shortDate)(p.week)}: ${p.said}${p.score != null ? `, score ${Math.round(p.score)}` : ''}`;
exports.estimatePointText = estimatePointText;
const estimateSpoken = (s) => `${s.title}. ${s.line ?? ''}${s.goal ? ` Your goal is ${s.goal.said}.` : ''}`;
exports.estimateSpoken = estimateSpoken;
const estimateAxis = (seconds) => (0, format_1.finishTime)(seconds);
exports.estimateAxis = estimateAxis;
/** Where each week sits along the chart, 0 to 1. */
function alongWeeks(points) {
    const span = (0, today_1.daysBetween)(points[0].week, points[points.length - 1].week);
    return points.map((p) => (span > 0 ? (0, today_1.daysBetween)(points[0].week, p.week) / span : 0));
}
// -- records, recaps and balance ------------------------------------------------------------------------------------
const bestWhen = (r) => [longDate(r.date), r.race ? 'race' : null, r.isNew && r.beat ? `${(0, format_1.mmss)(r.beat)} quicker` : null].filter(Boolean).join(' · ');
exports.bestWhen = bestWhen;
const bestSince = (s) => `From your runs since ${longDate(s.since)}.`;
exports.bestSince = bestSince;
exports.RECAPS_SHOWN = 3;
const recapFigures = (m) => [
    { label: 'Distance', value: `${Math.round(m.km)} km` }, { label: 'Runs', value: String(m.runs) },
    ...(m.seconds ? [{ label: 'Time', value: timeWords(m.seconds) }] : []),
];
exports.recapFigures = recapFigures;
exports.SHARES = [{ key: 'easy', label: 'Easy' }, { key: 'long', label: 'Long' }, { key: 'quality', label: 'Quality' }];
const sharesWords = (s) => exports.SHARES.map((k) => `${k.label} ${s[k.key]}%`).join(' · ');
exports.sharesWords = sharesWords;
const spanTitle = (s) => `Last ${s.weeks} weeks`;
exports.spanTitle = spanTitle;
const targetTitle = (b) => `Target for ${b.targetFor}`;
exports.targetTitle = targetTitle;
exports.BALANCE_NOTE = 'Share of your distance. Quality is tempo, intervals and races. The target is a simple guide, and your plan comes first.';
/** A distance on a chart's axis, in the runner's unit. */
const axisKm = (km) => (0, units_1.distance)(km);
exports.axisKm = axisKm;
},

// -- mobile/src/features/progress/model.ts
"features/progress/model"(exports) {
exports.addWeeks = exports.weekStartLabel = exports.recordWhen = exports.RECORDS_TITLE = exports.volumeKey = exports.LOAD_NOTE = exports.volumeNote = exports.CONSISTENCY = exports.RAMP = exports.VOLUME_WEEKS = exports.peakKmWords = exports.repPointText = exports.longKey = exports.longAxes = exports.lastWeekLabel = exports.DRIFT_NOTE = exports.QUALITY_NOTE = exports.EASY_SHARE_TARGET = exports.easyPointText = exports.fitnessTabs = exports.FITNESS_TABS = exports.planAxis = exports.plausibleFinish = exports.comingSpoken = exports.COMING_NOTE = exports.COMING_TITLE = exports.paceText = exports.km1 = exports.monthOf = exports.NOT_ENOUGH = exports.PROBLEMS = exports.EMPTY_WORDS = exports.TILE_HINT = exports.raceKmOf = exports.distanceWords = void 0;
exports.buildProgress = buildProgress;
exports.askAgainIn = askAgainIn;
exports.sectionsSeen = sectionsSeen;
exports.planWeekText = planWeekText;
exports.planLink = planLink;
exports.loadWeekText = loadWeekText;
exports.goalBarSpoken = goalBarSpoken;
exports.tileFigures = tileFigures;
exports.easyHeadline = easyHeadline;
exports.easySpoken = easySpoken;
exports.easyShareSpoken = easyShareSpoken;
exports.qualityHeadline = qualityHeadline;
exports.qualitySpoken = qualitySpoken;
exports.paceGrid = paceGrid;
exports.hrGrid = hrGrid;
exports.alongDates = alongDates;
exports.longTicks = longTicks;
exports.longBar = longBar;
exports.longWeekText = longWeekText;
exports.nearestPoint = nearestPoint;
exports.longHeadline = longHeadline;
exports.longSpoken = longSpoken;
exports.driftLine = driftLine;
exports.judgeWeek = judgeWeek;
exports.weekLine = weekLine;
exports.insightLine = insightLine;
exports.against = against;
exports.consistencyLine = consistencyLine;
exports.volumeWeekText = volumeWeekText;
exports.volumeSpoken = volumeSpoken;
exports.volumeStats = volumeStats;
exports.hitWords = hitWords;
exports.volumeTicks = volumeTicks;
// Progress, worked out in one pure function from what the app already has (the plan payload, its
// plan object, the runs list) plus the optional `progress` extras a server may send with the plan.
// Every number shown is one of those numbers or computed from them here; the words around them are
// the app's. A section whose data is absent is left out (or says "Not enough data yet"); nothing is
// ever made up. The extras are typed and optional: the server sends the ones the runner's data supports
// (garmin_mcp/progress_screen.py), sample data sends synthetic ones (progress.fixture.json).
// The web app runs this same file, bundled by scripts/progress-web.js (garmin_mcp/app/progress-core.js):
// run that after a change here. No React and no Expo in it or in what it imports.
const format_1 = use("domain/format");
const units_1 = use("domain/units");
const today_1 = use("data/today");
const blockModel_1 = use("features/plan/blockModel");
const model_1 = use("features/plan/model");
const planModel_1 = use("features/plan/planModel");
const summary_1 = use("features/plan/summary");
Object.defineProperty(exports, "distanceWords", { enumerable: true, get: function () { return summary_1.distanceWords; } });
Object.defineProperty(exports, "raceKmOf", { enumerable: true, get: function () { return summary_1.raceKmOf; } });
const tiles_1 = use("features/progress/tiles");
const deeper_1 = use("features/progress/deeper");
const volume_1 = use("features/progress/volume");
exports.TILE_HINT = { all: 'Tap for each week', one: 'Tap again to clear' };
exports.EMPTY_WORDS = 'Progress appears after your first synced runs.';
/** One read failed on the server: said, so what is missing isn't taken for what the runner hasn't done. */
exports.PROBLEMS = {
    runs: 'Your runs couldn’t be read just now, so some of this is missing. Try again in a moment.',
    plan: 'Your plan couldn’t be read just now, so what depends on it is missing. Try again in a moment.',
};
exports.NOT_ENOUGH = 'Not enough data yet';
const MONTHS_LONG = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const monthOf = (iso) => MONTHS_LONG[(0, format_1.parseDate)(iso).m - 1];
exports.monthOf = monthOf;
const km1 = (n) => (Math.round(n * 10) / 10).toFixed(Number.isInteger(Math.round(n * 10) / 10) ? 0 : 1);
exports.km1 = km1;
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const pct = (n) => `${n > 0 ? '+' : n < 0 ? '−' : ''}${Math.abs(Math.round(n))}%`;
/** A pace a runner reads: "3:41 /km". */
const paceText = (s) => `${(0, format_1.mmss)(s)} /km`;
exports.paceText = paceText;
/** The race in short: its name and day ("London Marathon 25 Apr"). */
function raceWords(m, name) {
    if (!name)
        return null;
    return m?.raceDate ? `${name} ${(0, format_1.shortDate)(m.raceDate)}` : name;
}
function buildProgress(i) {
    const { plan, today } = i;
    // A run with no ISO date from the server has its day read from its printed "when" (an older server), never guessed.
    const runs = (0, volume_1.withDates)(i.runs, today);
    const summary = plan?.plan ?? null;
    const extras = plan?.progress ?? null;
    const m = summary ? (0, planModel_1.planModel)(summary, today) : null;
    const race = raceWords(m, summary?.name ?? null);
    const before = m?.state === 'before';
    const startDay = m?.start ? (0, format_1.dayDate)(m.start) : null;
    const label = m && m.state === 'during' && m.currentWeek > 0
        ? [`Week ${m.currentWeek} of ${m.weeks}`, race].filter(Boolean).join(' · ')
        : before && startDay ? [`Plan starts ${startDay}`, race].filter(Boolean).join(' · ') : null;
    const sync = extras?.backfill ? `Imported ${plural(extras.backfill.weeks, 'week')} of runs from ${extras.backfill.source}.` : null;
    const raceLabel = ['Race estimate', summary?.name && m?.raceDate ? `${summary.name}, ${(0, format_1.shortDate)(m.raceDate)}` : summary?.name ?? null].filter(Boolean).join(' · ');
    const vm = {
        label, sync, first: before && !!extras?.backfill, raceLabel,
        problem: i.missing?.includes('runs') ? exports.PROBLEMS.runs : i.missing?.includes('plan') ? exports.PROBLEMS.plan : null,
        estimate: estimateOf(plan, m, extras, before),
        tiles: tilesOf(m, runs, today, extras, plan?.longRun ?? null),
        recap: extras?.recap ?? null,
        fitness: fitnessOf(extras?.fitness, ranThisWeek(runs, today)),
        volume: volumeOf(plan, m, runs, today, before),
        plan: m ? stripOf(m, extras?.fitness?.long) : null,
        load: loadOf(plan),
        records: extras?.records ?? [],
        coming: comingOf(extras?.coming, runs, today),
        week: (0, deeper_1.weekAgainst)(runs, today),
        deeper: (0, deeper_1.deeperOf)(i.deeper),
        empty: false,
    };
    vm.empty = !vm.problem && !vm.estimate && !vm.tiles.length && !vm.fitness && !vm.volume && !vm.load && !vm.records.length;
    return vm;
}
/** How long to wait before asking again while the server is still reading runs, in ms, by how often it has been asked. Then it
 *  is left for the next visit. */
const ASK_AGAIN = [5000, 8000, 15000, 30000];
function askAgainIn(plan, asked) {
    return (plan?.progress?.reading ?? 0) > 0 ? ASK_AGAIN[asked] ?? null : null;
}
/** progress_seen's yes or no for each section: which were on the screen, and nothing of what they said. */
function sectionsSeen(vm, also) {
    return {
        has_confidence: also.confidence, has_estimate: !also.confidence && !!vm.estimate, has_plan: !!vm.plan, has_tiles: vm.tiles.length > 0,
        has_recap: !!vm.recap, has_volume: !!vm.volume, has_fitness: !!vm.fitness, has_strength: also.strength, has_training: !!vm.load,
        has_records: vm.records.length > 0, has_coming: vm.coming.length > 0,
    };
}
// -- still to come --------------------------------------------------------------------------------------------------
exports.COMING_TITLE = 'Still to come';
exports.COMING_NOTE = 'These appear once there’s enough to go on.';
const COMING = {
    easy: (c) => (c.why === 'heart_rate'
        ? { title: 'Easy pace', text: 'Whether your easy runs are getting quicker at the same heart rate. Needs runs recorded with heart rate.', of: null }
        : { title: 'Easy pace', text: 'Whether your easy runs are getting quicker at the same heart rate. Counts easy runs of 3 km or more.', of: 'weeks' }),
    long: () => ({ title: 'Long runs', text: 'Your longest run, week by week.', of: 'weeks' }),
    quality: (c) => (c.why === 'reading'
        ? { title: 'Quality', text: 'Your pace and heart rate in the reps. Reading your recent sessions now, this can take a minute.', of: null }
        : { title: 'Quality', text: 'Your pace and heart rate in the reps, from tempo and interval sessions.', of: 'sessions of one kind' }),
    recap: (c) => ({ title: 'Month recap', text: `${c.month} in a sentence, from ${(0, format_1.shortDate)(c.from)}.`, of: c.have < c.need ? `runs in ${c.month}` : null }),
};
/** What the server says is still to fill, in words; and the averages (tiles.ts), which wait for runs in finished weeks. */
function comingOf(rows, runs, today) {
    if (!Array.isArray(rows))
        return [];
    const out = [];
    const line = (key, title, text, have, need, of) => out.push({ key, title, text, dots: of ? { have: Math.min(have, need), need, words: `${Math.min(have, need)} of ${need} ${of}` } : null });
    if (!(0, tiles_1.avgRun)(runs, today)) {
        // The four weeks the averages will read from next Monday on, this one finished.
        const monday = (0, today_1.mondayOf)(today), from = (0, format_1.addDays)(monday, -21);
        const have = runs.filter((r) => (0, volume_1.hasDate)(r) && r.date >= from && r.date <= today).length;
        const text = 'Your average run, hard sessions and the long run’s share of the week.';
        if (have < tiles_1.MIN_RUNS)
            line('averages', 'Averages', text, have, tiles_1.MIN_RUNS, 'runs');
        else
            line('averages', 'Averages', `${text} From Monday, when this week is finished.`, have, tiles_1.MIN_RUNS, null);
    }
    for (const c of rows) {
        if (!COMING[c.key] || (c.key === 'recap' && !(c.month && c.from)))
            continue;
        const { title, text, of } = COMING[c.key](c);
        line(c.key, title, text, c.have, c.need, of);
    }
    return out;
}
const comingSpoken = (c) => `${c.title}. ${c.text}${c.dots ? ` ${c.dots.words} so far.` : ''}`;
exports.comingSpoken = comingSpoken;
// -- race estimate --------------------------------------------------------------------------------------------------
function estimateOf(plan, m, extras, before) {
    const summary = plan?.plan ?? null;
    const e = extras?.raceEstimate;
    const goal = summary?.targetSeconds ?? null;
    if (e && e.lowSeconds <= e.seconds && e.seconds <= e.highSeconds) {
        const value = (0, format_1.finishTime)(e.seconds);
        const goalText = goal != null ? (0, format_1.finishTime)(goal) : null;
        const minutes = goal != null ? Math.round(Math.abs(e.seconds - goal) / 60) : null;
        const inside = goal != null && goal >= e.lowSeconds && goal <= e.highSeconds;
        let headline;
        let status;
        if (before && extras?.backfill) {
            headline = `Your first estimate is ${value}, from ${plural(extras.backfill.weeks, 'week')} of runs imported from ${extras.backfill.source}.`;
            status = { tone: 'muted', word: 'First estimate, from imported runs' };
        }
        else if (goal == null || minutes == null) {
            headline = `Your estimate is ${value}.`;
            status = { tone: 'muted', word: 'No goal time set' };
        }
        else if (e.seconds <= goal) {
            headline = minutes === 0 ? `On track: your estimate is your ${goalText} goal.` : `On track: your estimate is ${plural(minutes, 'minute')} inside your ${goalText} goal.`;
            status = { tone: 'good', word: `Goal ${goalText} is ${inside ? 'inside' : 'slower than'} the range` };
        }
        else if (inside) {
            headline = `On track: your estimate is ${plural(minutes, 'minute')} off your ${goalText} goal, and inside its range.`;
            status = { tone: 'good', word: `Goal ${goalText} is inside the range` };
        }
        else {
            headline = `Your estimate is ${plural(minutes, 'minute')} off your ${goalText} goal, outside its range.`;
            status = { tone: 'warn', word: `Goal ${goalText} is quicker than the range` };
        }
        const weeksLeft = m?.raceWeek != null ? (before ? m.raceWeek - 1 : m.raceWeek - m.currentWeek) : null;
        const gapWords = goal != null && minutes != null
            ? (e.seconds > goal ? `${minutes} min to your ${goalText} goal` : `${minutes} min inside your ${goalText} goal`) : null;
        const weeksWords = weeksLeft != null && weeksLeft >= 0 ? `${plural(weeksLeft, 'week')} ${before ? 'from plan start' : 'to go'}` : null;
        const gap = [[gapWords, weeksWords].filter(Boolean).join(' · '), 'Shaded: the likely range.'].filter(Boolean).join('. ');
        const garmin = e.garminSeconds != null ? `Garmin says ${(0, format_1.finishTime)(e.garminSeconds)}${e.garminNote ? `, ${e.garminNote}` : ''}.` : null;
        return {
            kind: 'estimate', headline, value,
            range: `(${(0, format_1.finishTime)(e.lowSeconds)}–${(0, format_1.finishTime)(e.highSeconds)})`,
            forLine: summary?.name ? `for ${summary.name}${m?.raceDate ? `, ${(0, format_1.shortDate)(m.raceDate)}` : ''}` : '',
            status, bar: { low: e.lowSeconds, high: e.highSeconds, now: e.seconds, goal },
            gap, garmin, signals: e.signals ?? [], sharpen: e.sharpen ?? null, footnote: e.footnote ?? null,
        };
    }
    // No estimate from Daash's model (today's server sends none): Garmin's own prediction, when the app has it. That is the
    // typed optional `garminPrediction`, or a Garmin-led plan's predicted time (the server reads it from Garmin's race
    // predictor). A plan Daash made predicts from the runner's own race, which is not Garmin's: then nothing is shown.
    if (!summary)
        return null;
    const km = (0, summary_1.raceKmOf)(summary);
    // A time that cannot be a finish time for the goal race's distance (a half's time for a marathon, from an older server
    // that read the wrong race) is left out rather than shown under the marathon's name.
    const fits = (secs) => secs == null || km == null || (0, exports.plausibleFinish)(secs, km);
    const predictedSecs = summary.garminPrediction ? secondsOf(summary.garminPrediction) : summary.predictedSeconds;
    const garmin = summary.garminPrediction ?? ((0, planModel_1.planSourceOf)(summary) === 'garmin' ? (0, summary_1.predictedText)(summary) : null);
    if (!garmin || !fits(predictedSecs))
        return null;
    const target = fits(summary.targetSeconds) ? (0, summary_1.targetText)(summary) : null;
    return { kind: 'garmin', value: garmin, target, note: summary.garminNote?.trim() || null, distance: km != null ? (0, summary_1.distanceWords)(km) : null };
}
// -- the goal race's distance ---------------------------------------------------------------------------------------
/** Quicker than 2:50 /km for the whole race is not a finish time (faster than any world record): it is another race's time. */
const plausibleFinish = (seconds, km) => seconds / km >= 170;
exports.plausibleFinish = plausibleFinish;
/** "3:21" or "3:21:10" (hours first for these race times), "42:30" under an hour, as seconds; null when it does not read. */
function secondsOf(t) {
    const p = t.trim().split(':').map(Number);
    if (p.some((x) => !Number.isFinite(x)))
        return null;
    if (p.length === 3)
        return p[0] * 3600 + p[1] * 60 + p[2];
    if (p.length === 2)
        return p[0] < 10 ? p[0] * 3600 + p[1] * 60 : p[0] * 60 + p[1];
    return null;
}
// -- the plan strip and the training load ---------------------------------------------------------------------------
/** The plan's weeks with their km, when enough of them are known to draw. */
function planBars(m, long) {
    const longest = new Map((long?.byDate ? [] : long?.weeks ?? []).filter((w) => w.start).map((w) => [w.start, w]));
    const bars = m.weekList.filter((w) => w.start).map((w) => {
        const of = longest.get(w.start);
        const race = of?.plannedKm == null && of?.race?.km != null;
        const km = race ? of.race.km : of?.plannedKm;
        return { n: w.n, start: w.start, km: w.km != null && w.km > 0 ? w.km : null, long: km != null ? { km, race } : null };
    });
    return bars.filter((b) => b.km != null).length >= 2 ? bars : null;
}
const planAxis = () => `Planned ${shortUnit()} each week`;
exports.planAxis = planAxis;
/** The tapped week's readout: "Week 18, 1 Mar · 84 km, longest 32 km", "Week 20, 15 Mar · 74 km, race 21.1 km". */
function planWeekText(b) {
    const u = (n) => `${(0, exports.km1)((0, units_1.distance)(n))} ${shortUnit()}`;
    return `Week ${b.n}, ${(0, format_1.shortDate)(b.start)} · ${b.km == null ? 'nothing planned yet' : u(b.km)}${b.km != null && b.long ? `, ${b.long.race ? 'race' : 'longest'} ${u(b.long.km)}` : ''}`;
}
/** The week the link under the strip opens: the tapped one, else this week, else the plan's first. */
function planLink(p, picked) {
    const bars = p.bars ?? [], on = bars.find((b) => b.start === picked), now = bars.find((b) => b.n === p.current);
    const b = on ?? now ?? bars[0];
    return b ? { start: b.start, label: on || !now ? `See week ${b.n} in Plan` : 'See this week in Plan' } : null;
}
function stripOf(m, long) {
    const segments = (0, blockModel_1.stripSegments)(m);
    if (!segments.length || m.weeks < 1)
        return null;
    const now = m.currentWeek > 0 ? (0, planModel_1.phaseOfWeek)(m, m.currentWeek) : null;
    const after = now ? m.phases.find((p) => p.from === now.to + 1) ?? null : m.state === 'before' ? m.phases[0] ?? null : null;
    const title = m.currentWeek > 0 ? (0, planModel_1.weekLabel)(m, m.currentWeek) : m.state === 'before' && m.start ? `Plan starts ${(0, format_1.dayDate)(m.start)}` : 'Plan finished';
    const next = after && after.starts ? `${after.name} starts ${(0, format_1.dayDate)(after.starts)}.` : null;
    const spoken = [`${title.replace(/ · /g, ', ')}.`, `Phases: ${segments.map((s) => `${s.spokenName} ${s.from === s.to ? `week ${s.from}` : `weeks ${s.from} to ${s.to}`}`).join(', ')}.`, next].filter(Boolean).join(' ');
    const bars = planBars(m, long);
    const kms = bars ? ` Planned each week: ${bars.filter((b) => b.km != null).map((b) => `week ${b.n} ${(0, exports.km1)(b.km)} km`).join(', ')}.` : '';
    return { weeks: m.weeks, current: m.currentWeek, segments, title, next, spoken: spoken + kms, bars };
}
function loadOf(plan) {
    const weeks = (plan?.trends?.load?.weeks ?? []).filter((w) => w && typeof w.load === 'number');
    if (!weeks.some((w) => w.low != null && w.high != null))
        return null;
    const done = weeks.filter((w) => w.state === 'done' && w.low != null && w.high != null);
    const inside = done.filter((w) => w.load >= w.low && w.load <= w.high).length;
    const over = done.filter((w) => w.load > w.high).length;
    const headline = done.length
        ? `${inside === done.length ? (done.length === 1 ? 'Last week' : `All ${done.length} finished weeks`) : `${inside} of ${plural(done.length, 'finished week')}`} sat inside ${done.length === 1 ? 'its' : 'their'} load band${over ? `, ${over} above it` : ''}.`
        : 'Your weekly load against each week’s band, from what is planned.';
    const spoken = `Weekly training load: ${weeks.map((w) => `${(0, format_1.shortDate)(w.starts)} ${Math.round(w.load)}${w.low != null && w.high != null ? `, band ${Math.round(w.low)} to ${Math.round(w.high)}` : ''}${w.state === 'planned' ? ' planned' : w.state === 'current' ? ' this week' : ''}`).join('; ')}.`;
    return { weeks, headline, spoken };
}
/** The tapped week's readout: "Week 3, 7 Dec · load 333, in band 300 to 366", "Week 5, 21 Dec · plan 337, over band 290 to 330". */
function loadWeekText(w) {
    const when = w.state === 'current' ? 'This week' : w.number ? `Week ${w.number}, ${(0, format_1.shortDate)(w.starts)}` : `Week of ${(0, format_1.shortDate)(w.starts)}`;
    const n = Math.round(w.load), band = w.low != null && w.high != null ? { low: Math.round(w.low), high: Math.round(w.high) } : null;
    // Judged on the exact figures, as the headline is.
    const at = band ? `, ${w.load > w.high ? 'over' : w.load < w.low ? 'under' : 'in'} band ${band.low} to ${band.high}` : '';
    return `${when} · ${w.state === 'planned' ? 'plan' : 'load'} ${n}${at}`;
}
/** The race estimate in words for a screen reader's reading of the goal bar. */
function goalBarSpoken(e) {
    const b = e.bar;
    return `Estimate ${(0, format_1.finishTime)(b.now)}, likely range ${(0, format_1.finishTime)(b.low)} to ${(0, format_1.finishTime)(b.high)}`
        + (b.goal != null ? `, goal ${(0, format_1.finishTime)(b.goal)}.` : '.');
}
// -- snapshot -------------------------------------------------------------------------------------------------------
function tilesOf(m, runs, today, extras, longRun) {
    const tiles = [];
    // Dec 22: the macro tiles replace This week and Sessions (Plan shows the week). Each is left out without the data it needs.
    tiles.push(...macroTiles(runs, today));
    const dated = runs.filter(volume_1.hasDate);
    // Longest run: inside the block when the runs carry dates and the block has begun, else the list's 12 weeks. A race is
    // never the longest run (Dec 22: a half marathon stood in for a marathon block's long runs). Tapping it opens the run;
    // with a plan, a bar to the plan's longest long run (the plan payload's longRun, additive).
    const runsOnly = runs.filter((r) => r.type !== 'race');
    const inBlock = m?.state === 'during' && m.start && dated.length === runs.length ? runsOnly.filter((r) => (0, volume_1.hasDate)(r) && r.date >= m.start) : null;
    const pool = inBlock && inBlock.length ? inBlock : runsOnly;
    if (pool.length) {
        const longest = pool.reduce((a, r) => (r.totalKm > a.totalKm ? r : a));
        const when = (0, volume_1.hasDate)(longest) ? (0, format_1.shortDate)(longest.date) : null;
        const label = inBlock && inBlock.length ? 'Longest run this block' : 'Longest run';
        // The run's time and pace beside its day (pace in km: Text shows it per mile for a runner in miles).
        const secs = longest.seconds && longest.seconds > 0 ? longest.seconds : null;
        const time = secs ? (0, format_1.mmss)(secs) : longest.duration || null;
        const pace = secs && longest.totalKm > 0 ? `${(0, format_1.mmss)(secs / longest.totalKm)}\u00a0/km` : null;
        const sub = [inBlock && inBlock.length ? null : 'last 12 weeks', when, time, pace].filter(Boolean).join(' · ') || null;
        const goal = longRun && longRun.km > 0 ? longRun : null;
        const note = !goal ? null : longest.totalKm >= goal.km ? 'As long as your plan’s longest run'
            : `Plan builds to ${(0, exports.km1)(goal.km)} km in week ${goal.week}`;
        tiles.push({ key: 'longest', label, value: (0, exports.km1)(longest.totalKm), unit: 'km', km: longest.totalKm, sub,
            runId: longest.id,
            note: note ? { text: note, tone: 'text' } : null,
            viz: goal ? { kind: 'goal', done: Math.min(1, longest.totalKm / goal.km) } : null,
            spoken: `${label}, ${(0, exports.km1)(longest.totalKm)} kilometres${when ? `, ${when}` : ''}${time ? `, ${time}` : ''}${note ? `. ${note}` : ''}` });
    }
    const best = extras?.bestSession;
    if (best) {
        const sub = `${best.title} · ${(0, format_1.shortDate)(best.date)}`;
        tiles.push({ key: 'best', label: 'Best session this month', value: (0, format_1.mmss)(best.paceSeconds), unit: '/km', paceKm: best.paceSeconds, sub,
            spoken: `Best session this month, ${(0, format_1.mmss)(best.paceSeconds)} per kilometre, ${sub.replace(' · ', ', ')}` });
    }
    return tiles;
}
function macroTiles(runs, today) {
    const out = [];
    const avg = (0, tiles_1.avgRun)(runs, today);
    if (avg) {
        const sub = `${avg.hr != null ? `at ${avg.hr} bpm` : 'no heart rate'} · last 4 weeks`;
        out.push({ key: 'average', label: 'Your average run', value: (0, format_1.mmss)(avg.paceKm), unit: '/km', paceKm: avg.paceKm, sub,
            diff: avg.diff, tone: 'text', note: avg.note ? { text: avg.note, tone: avg.tone } : null,
            viz: avg.trend.length ? { kind: 'spark', points: avg.trend, tone: avg.tone } : null,
            spoken: `Your average run, ${(0, format_1.mmss)(avg.paceKm)} per kilometre, ${sub.replace(' · ', ', ')}${avg.note ? `. ${avg.note}` : ''}` });
    }
    const split = (0, tiles_1.easyHard)(runs, today);
    if (split?.kind === 'zones') {
        out.push({ key: 'split', label: 'Easy / hard', value: String(split.easy), of: `/ ${100 - split.easy}`, sub: '% of running time, last 4 weeks',
            tone: split.tone, note: { text: split.note, tone: 'text' }, viz: { kind: 'split', easy: split.easy, mid: split.mid, hard: split.hard },
            spoken: `Easy and hard, ${split.easy}% easy and ${100 - split.easy}% harder, of running time over the last 4 weeks. ${split.note}` });
    }
    else if (split) {
        const most = Math.max(1, ...split.weeks);
        out.push({ key: 'split', label: 'Hard sessions', value: String(split.perWeek), unit: 'a week', sub: 'last 4 weeks, by session type',
            note: { text: split.note, tone: 'text' }, viz: { kind: 'bars', bars: split.weeks.map((n, i) => ({ h: n / most, is: n ? 'hard' : 'none', start: split.starts[i],
                    week: { value: String(n), sub: `${n === 1 ? 'hard session' : 'hard sessions'}, week of ${(0, format_1.shortDate)(split.starts[i])}` } })) },
            spoken: `Hard sessions, ${split.perWeek} a week over the last 4 weeks: ${split.weeks.map((n, i) => `${n} in the week of ${(0, format_1.shortDate)(split.starts[i])}`).join(', ')}. ${split.note}` });
    }
    const share = (0, tiles_1.longShare)(runs, today);
    if (share) {
        const top = Math.max(share.limit / 100, ...share.weeks.map((w) => w.share ?? 0));
        out.push({ key: 'share', label: 'Long run share', value: String(share.pct), unit: '%', sub: 'of the week, last 4 weeks', tone: share.tone,
            note: { text: share.note, tone: 'text' },
            viz: { kind: 'bars', bars: share.weeks.map((w) => ({ h: (w.share ?? 0) / top,
                    is: w.share == null ? 'none' : w.race ? 'race' : w.share * 100 > share.limit ? 'over' : 'long', start: w.start,
                    week: { value: String(Math.round((w.share ?? 0) * 100)), unit: '%', sub: w.share == null ? `no runs, week of ${(0, format_1.shortDate)(w.start)}`
                            : `${(0, exports.km1)(w.longKm)} km of ${(0, exports.km1)(w.km)} km, ${w.race ? 'race week' : 'week'} of ${(0, format_1.shortDate)(w.start)}` } })) },
            spoken: `Long run share, ${share.pct}% of the week over the last 4 weeks: ${share.weeks.map((w) => `${w.share == null ? 'no runs' : `${Math.round(w.share * 100)}%`} in the week of ${(0, format_1.shortDate)(w.start)}`).join(', ')}. ${share.note}` });
    }
    return out;
}
/** A tile's figures, in the runner's unit: km and pace per km underneath, miles and per mile for a runner who reads miles. */
function tileFigures(t) {
    if ((0, units_1.isMiles)() && t.km != null)
        return { value: (0, exports.km1)((0, units_1.distance)(t.km)), of: t.ofKm != null ? `of ${(0, exports.km1)((0, units_1.distance)(t.ofKm))}` : t.of, unit: 'mi' };
    if ((0, units_1.isMiles)() && t.paceKm != null)
        return { value: (0, format_1.mmss)((0, units_1.paceSeconds)(t.paceKm)), of: t.of, unit: '/mi' };
    return { value: t.value, of: t.of, unit: t.unit };
}
exports.FITNESS_TABS = [
    { key: 'easy', label: 'Easy' }, { key: 'quality', label: 'Quality' }, { key: 'long', label: 'Long runs' },
];
/** Whether a run is dated in the week of `today` so far: null when the runs carry no dates (it cannot be told). */
function ranThisWeek(runs, today) {
    if (!(0, volume_1.weeklyDoneKm)(runs, [(0, today_1.mondayOf)(today)], today))
        return null;
    return runs.some((r) => (0, volume_1.hasDate)(r) && r.date >= (0, today_1.mondayOf)(today) && r.date <= today);
}
/** `ran`: whether this week has a run yet. With none, a share of this week's easy-day time cannot exist, so it is left out. */
function fitnessOf(f, ran = null) {
    if (!f)
        return null;
    const easy = f.easy && f.easy.points.length >= 2 ? (ran === false ? { ...f.easy, easyShare: null } : f.easy) : null;
    const kinds = (f.quality?.kinds ?? []).filter((k) => k.points.length >= 2);
    const long = f.long && f.long.weeks.length ? f.long : null;
    if (!easy && !kinds.length && !long)
        return null;
    return { easy, quality: kinds.length ? { kinds } : null, long };
}
const fitnessTabs = (f) => exports.FITNESS_TABS.map((t) => t.key).filter((k) => !!f[k]);
exports.fitnessTabs = fitnessTabs;
const change = (s) => Math.abs(Math.round(s));
/** What the latest point is compared with: "September", or "the week of 1 Dec" when both are in one month. */
const since = (a, b, week) => (a.slice(0, 7) !== b.slice(0, 7) ? (0, exports.monthOf)(a) : week ? `the week of ${(0, format_1.shortDate)(a)}` : (0, format_1.shortDate)(a));
/** "Easy pace at 142 bpm is 11 s/km quicker than in September." */
function easyHeadline(e, first = false) {
    const a = e.points[0], b = e.points[e.points.length - 1];
    const d = a.paceSeconds - b.paceSeconds;
    const way = d >= 0 ? 'quicker' : 'slower';
    if (first)
        return `In the ${plural(e.points.length, 'week')} imported, easy pace at ${e.hr} bpm got ${change(d)} s/km ${way}.`;
    const then = since(a.date, b.date, true);
    return d === 0 ? `Easy pace at ${e.hr} bpm is the same as in ${then}.` : `Easy pace at ${e.hr} bpm is ${change(d)} s/km ${way} than in ${then}.`;
}
function easySpoken(e) {
    return `Easy pace at ${e.hr} beats per minute, week by week: ${e.points.map((p) => `${(0, format_1.shortDate)(p.date)} ${(0, format_1.mmss)((0, units_1.paceSeconds)(p.paceSeconds))}`).join(', ')}.`;
}
/** The tapped week's readout: "Week of 7 Dec · 5:34 /km". The heart rate it is at is in the headline. */
const easyPointText = (p) => `Week of ${(0, format_1.shortDate)(p.date)} · ${(0, format_1.mmss)((0, units_1.paceSeconds)(p.paceSeconds))} ${(0, units_1.paceUnit)()}`;
exports.easyPointText = easyPointText;
/** The easy-days share's target (the owner's answer, 3 Dec): drawn as a dashed line, never a colour. */
exports.EASY_SHARE_TARGET = 80;
/** "Easy days actually easy: 84% of easy-day time this week, 80% target." */
function easyShareSpoken(share) {
    return `Easy days actually easy: ${Math.round(share)}% of easy-day time this week, ${exports.EASY_SHARE_TARGET}% target.`;
}
/** "Threshold reps got 4 s/km quicker since October while heart rate fell 3 bpm." */
function qualityHeadline(k) {
    const a = k.points[0], b = k.points[k.points.length - 1];
    const d = a.paceSeconds - b.paceSeconds, h = b.hr - a.hr;
    const pace = d === 0 ? 'held the same pace' : `got ${change(d)} s/km ${d > 0 ? 'quicker' : 'slower'}`;
    const hr = h === 0 ? 'heart rate held' : `heart rate ${h < 0 ? 'fell' : 'rose'} ${Math.abs(h)} bpm`;
    return `${k.label} reps ${pace} since ${since(a.date, b.date, false)} while ${hr}.`;
}
function qualitySpoken(k) {
    return `${k.label} reps, pace and heart rate: ${k.points.map((p) => `${(0, format_1.shortDate)(p.date)} ${(0, format_1.mmss)((0, units_1.paceSeconds)(p.paceSeconds))} at ${p.hr}`).join(', ')}.`;
}
exports.QUALITY_NOTE = 'Reps only, warm-up and recoveries left out. Your latest sessions are here, and older ones you have opened.';
exports.DRIFT_NOTE = 'Cardiac drift: how much heart rate rose in the second half of a long run at steady pace. Runs with big pace changes are left out, and so are older runs you haven’t opened.';
/** Two pace gridlines on 10-second steps that hold every point, the quicker first. */
function paceGrid(paces) {
    const lo = Math.floor(Math.min(...paces) / 10) * 10;
    const hi = Math.ceil(Math.max(...paces) / 10) * 10;
    return [lo, hi === lo ? lo + 10 : hi];
}
/** Two heart rate gridlines on 5-beat steps that hold every point, the lower first. */
function hrGrid(hrs) {
    const lo = Math.floor(Math.min(...hrs) / 5) * 5;
    return [lo, Math.max(lo + 5, Math.ceil(Math.max(...hrs) / 5) * 5)];
}
/** Where each point sits along its chart, 0 to 1, by its date: a week off leaves its gap. */
function alongDates(points) {
    const first = points[0]?.date ?? '', span = first ? (0, today_1.daysBetween)(first, points[points.length - 1].date) : 0;
    return points.map((p) => (span > 0 ? (0, today_1.daysBetween)(first, p.date) / span : 0));
}
/** The last week's name under a weekly chart: "This week", or its Monday when the latest point is older. */
const lastWeekLabel = (monday, today) => (monday === (0, today_1.mondayOf)(today) ? 'This week' : (0, format_1.shortDate)(monday));
exports.lastWeekLabel = lastWeekLabel;
/** The weeks named under the long runs chart: the first, every fifth and the last of the plan, or every fourth by date. */
function longTicks(l) {
    const last = l.weeks.length;
    if (l.byDate)
        return l.weeks.filter((w, i) => w.start && i % 4 === 0).map((w) => ({ n: w.n, label: (0, format_1.shortDate)(w.start) }));
    return l.weeks.filter((w) => w.n === 1 || w.n % 5 === 0 || (w.n === last && last % 5 > 1)).map((w) => ({ n: w.n, label: String(w.n) }));
}
/** A week of the long runs chart: how long its bar is and what it stands for. Null when nothing was run or is planned. */
function longBar(w) {
    const race = !!w.race && w.plannedKm == null; // a week with a long run planned too is that long run's
    const km = w.km ?? w.plannedKm ?? w.race?.km ?? null;
    return km == null ? null : { km, run: w.km != null, race };
}
const shortUnit = () => ((0, units_1.unitWord)() === 'km' ? 'km' : 'mi');
/** What the long runs chart's two axes are, written on it. */
const longAxes = (l) => ({ y: `Longest run each week, ${shortUnit()}`, x: l.byDate ? 'Week starting' : 'Week of your plan' });
exports.longAxes = longAxes;
/** A week of it, to remember which one was tapped. */
const longKey = (w) => w.start ?? String(w.n);
exports.longKey = longKey;
/** The tapped bar's readout: "Week 5, 30 Nov · 21.3 km run of 22 planned", "Week 10, 4 Jan · 22 km planned", "Week 20, 15 Mar · City Half, 21.1 km". */
function longWeekText(l, w) {
    const u = (n) => (0, exports.km1)((0, units_1.distance)(n));
    const when = l.byDate && w.start ? `Week of ${(0, format_1.shortDate)(w.start)}` : `Week ${w.n}${w.start ? `, ${(0, format_1.shortDate)(w.start)}` : ''}`;
    const bar = longBar(w);
    if (!bar)
        return `${when} · ${w.race ? w.race.title ?? 'Race' : 'no long run'}`;
    // Kept to one line on a phone, so the chart under it stays put: a race to come is named, not also called planned.
    const km = `${u(bar.km)} ${shortUnit()}`;
    if (bar.race)
        return `${when} · ${w.race.title ?? 'Race'}, ${km}${bar.run ? ' run' : ''}`;
    return `${when} · ${km} ${bar.run ? 'run' : 'planned'}${bar.run && w.plannedKm != null ? ` of ${u(w.plannedKm)} planned` : ''}`;
}
/** The tapped session's readout: "24 Dec · 4:05 /km at 162 bpm". */
const repPointText = (p) => `${(0, format_1.shortDate)(p.date)} · ${(0, format_1.mmss)((0, units_1.paceSeconds)(p.paceSeconds))} ${(0, units_1.paceUnit)()} at ${p.hr} bpm`;
exports.repPointText = repPointText;
/** The point nearest a tap, both 0 to 1 along the chart (alongDates). */
function nearestPoint(along, at) {
    return along.reduce((best, x, i) => (Math.abs(x - at) < Math.abs(along[best] - at) ? i : best), 0);
}
const range = (a, b, unit = '') => (a === b ? `${a}${unit}` : `${a} to ${b}${unit}`);
/** The peak long run's distance in words: "30 to 33 km", or "33 km". */
const peakKmWords = (p) => range(p.low, p.high, ' km');
exports.peakKmWords = peakKmWords;
/** "Long runs are on plan: 18.4 km so far, building to 30 to 33 km in weeks 17 to 19." */
function longHeadline(l) {
    const done = l.weeks.filter((w) => w.km != null);
    const last = done[done.length - 1];
    const longest = done.reduce((a, w) => Math.max(a, w.km ?? 0), 0);
    if (l.byDate)
        return `Your longest run in the last ${plural(l.weeks.length, 'week')} is ${(0, exports.km1)(longest)} km.`;
    const onPlan = last && last.plannedKm != null ? (last.km ?? 0) >= last.plannedKm * 0.9 : null;
    const head = onPlan ? 'Long runs are on plan: ' : 'Long runs: ';
    const peak = l.peak ? `, building to ${range(l.peak.low, l.peak.high, ' km')} in ${l.peak.from === l.peak.to ? 'week' : 'weeks'} ${range(l.peak.from, l.peak.to)}` : '';
    return `${head}${(0, exports.km1)(longest)} km so far${peak}.`;
}
function longSpoken(l) {
    const u = (n) => (0, exports.km1)((0, units_1.distance)(n)); // bare figures: in the runner's unit, with the unit said in words
    const race = (w) => (longBar(w)?.race ? `${w.km != null ? ', ' : ''}race${w.km == null ? `, ${u(w.race.km)} planned` : ''}` : '');
    const rows = l.weeks.filter((w) => longBar(w)).map((w) => `${l.byDate && w.start ? `week of ${(0, format_1.shortDate)(w.start)}` : `week ${w.n}`} ${w.km != null ? `${u(w.km)} run` : ''}${w.plannedKm != null ? `${w.km != null ? ', ' : ''}${u(w.plannedKm)} planned` : ''}${race(w)}`.trim());
    return `Longest run each week${l.weeks.some((w) => w.plannedKm != null) ? ' against the plan' : ''}: ${rows.join('; ')}.` + (l.peak ? ` Peak ${range(Math.round((0, units_1.distance)(l.peak.low)), Math.round((0, units_1.distance)(l.peak.high)))} ${(0, units_1.unitWord)() === 'km' ? 'kilometres' : 'miles'} in ${l.peak.from === l.peak.to ? 'week' : 'weeks'} ${range(l.peak.from, l.peak.to)}.` : '');
}
/** "Cardiac drift: +4 bpm on the last long run, falling from +7." (rows newest first) */
function driftLine(rows) {
    if (!rows.length)
        return null;
    const sign = (n) => `${n >= 0 ? '+' : '−'}${Math.abs(n)}`;
    const [now, ...older] = rows;
    const first = older[older.length - 1];
    const trend = first ? `, ${first.bpm > now.bpm ? 'falling' : first.bpm < now.bpm ? 'rising' : 'level'} from ${sign(first.bpm)}` : '';
    return `Cardiac drift: ${sign(now.bpm)} bpm on the last long run${trend}.`;
}
// -- weekly volume --------------------------------------------------------------------------------------------------
exports.VOLUME_WEEKS = 12;
function volumeOf(plan, m, runs, today, before) {
    const mondays = (0, volume_1.lastMondays)(today, exports.VOLUME_WEEKS);
    const done = (0, volume_1.weeklyDoneKm)(runs, mondays, today);
    if (!done)
        return null;
    // First connect: never a blank chart. Weeks before the first run are dropped (a backfill shorter than 12 weeks shows what it has).
    const firstRun = runs.filter(volume_1.hasDate).reduce((a, r) => (!a || r.date < a ? r.date : a), null);
    if (!firstRun)
        return null;
    const from = Math.max(0, mondays.findIndex((d) => d >= (0, today_1.mondayOf)(firstRun)));
    const plannedAt = (monday) => m?.weekList.find((w) => w.start === monday)?.km ?? null;
    const weeks = mondays.slice(from).map((start, i) => ({
        start, done: done[from + i], planned: plannedAt(start), current: start === (0, today_1.mondayOf)(today), up: false, change: null, target: null,
    }));
    for (const w of weeks)
        w.target = w.planned != null && w.planned > 0 ? Math.round(w.planned * exports.CONSISTENCY * 10) / 10 : null;
    // ↑: a finished week more than 10% up on the week before it; this week by its plan when it has one.
    const size = (w) => (w.current ? w.planned ?? null : w.done);
    weeks.forEach((w, i) => {
        const prev = weeks[i - 1];
        const now = size(w);
        if (prev && now != null && prev.done > 0 && now > prev.done * 1.1)
            w.up = true;
        if (prev && now != null && prev.done > 0)
            w.change = Math.round((now / prev.done - 1) * 100);
    });
    const finished = weeks.filter((w) => !w.current);
    const average = finished.length ? Math.round(finished.reduce((a, w) => a + w.done, 0) / finished.length) : Math.round(weeks[0].done);
    const cur = weeks.find((w) => w.current) ?? null;
    const prev = cur ? weeks[weeks.indexOf(cur) - 1] : undefined;
    const span = finished.length;
    // Before a week has finished there is only this week to speak of.
    let headline = `${(0, exports.km1)(weeks[weeks.length - 1].done)} km so far this week.`;
    const load = plan?.trends?.load;
    const over = load ? (0, model_1.trimWeek)(load.weeks) : null;
    const warning = load?.warning && (over || !load.weeks.some((w) => w.over)) ? load.warning : null;
    const planned = finished.filter((w) => w.target != null);
    const hit = planned.filter((w) => w.done >= w.target).length;
    const consistency = consistencyLine(hit, planned.length);
    // Option D (owner's pick, 21 Dec): the base is the last 4 finished weeks' km RUN (fewer early on), the band runs from
    // it to a 10% build, and this week's plan is judged against it. A runner coming back to a level they held in the
    // last 12 weeks (their best 4-week stretch) is "back toward" it, not warned.
    const lastFour = finished.slice(-4);
    const base = lastFour.length ? { km: round1(lastFour.reduce((a, w) => a + w.done, 0) / lastFour.length), weeks: lastFour.length } : null;
    const build = base ? round1(base.km * 1.1) : null;
    let best = 0;
    for (let i = 3; i < finished.length; i++)
        best = Math.max(best, finished.slice(i - 3, i + 1).reduce((a, w) => a + w.done, 0) / 4);
    const thisWeek = base && base.km > 0 && cur?.planned != null && !before
        ? judgeWeek(cur.planned, base.km, prev?.done ?? 0, round1(best)) : null;
    const insight = insightLine(finished);
    if (base) {
        // The stats row's spoken form (and the screen reader's header for the card).
        const avg = base.weeks === 1 ? 'last week' : `over the last ${base.weeks} weeks`;
        headline = `You averaged ${Math.round(base.km)} km a week ${avg}. A 10% build is ${Math.round(base.km * 1.1)} km.`
            + (thisWeek ? ` This week's plan is ${(0, exports.km1)(thisWeek.planned)} km, ${against(thisWeek.planned, base.km, 'that average')}.` : '');
    }
    const line = thisWeek && base ? { text: weekLine(thisWeek, base, round1(best)), warn: thisWeek.tone === 'big' && !warning }
        : insight ? { text: insight, warn: false } : null;
    const withPlan = finished.filter((w) => w.target != null).slice(-6);
    const hits = withPlan.length ? { marks: withPlan.map((w) => w.done >= w.target), hit: withPlan.filter((w) => w.done >= w.target).length } : null;
    return { headline, weeks, average, span, insight, base, build, thisWeek, line, hits, warning, trim: warning ? over?.trim ?? null : null, consistency };
}
const round1 = (n) => Math.round(n * 10) / 10;
/** This week's plan against the base: its % and how to read it (big = over RAMP on the base AND on last week's run). */
function judgeWeek(planned, base, lastRun, best) {
    const pct = Math.round((planned / base - 1) * 100);
    const tone = pct < -10 ? 'light'
        : pct <= 10 ? 'steady'
            : best >= base * (1 + exports.RAMP) && planned <= best * 1.1 ? 'return'
                : pct > exports.RAMP * 100 && planned > lastRun * (1 + exports.RAMP) ? 'big' : 'over';
    return { planned, pct, tone };
}
/** The card's one sentence for this week's plan, by its tone. */
function weekLine(w, base, best) {
    const avg = base.weeks === 1 ? 'last week' : `your ${base.weeks}-week average`;
    switch (w.tone) {
        case 'light': return `A lighter week: the plan is ${-w.pct}% under ${avg}.`;
        case 'steady': return `A steady week: the plan is within 10% of ${avg}.`;
        case 'return': return `The plan takes you back toward the ${(0, exports.km1)(best)} km weeks you ran recently.`;
        case 'big': return `This week's plan is ${w.pct}% above ${avg}. A 10% build would be about ${Math.round(base.km * 1.1)} km.`;
        default: return `This week's plan is ${w.pct}% above ${avg}, a little more than a 10% build.`;
    }
}
/** A planned week this far above both last week's run and the 4-week average is "a big step up". */
exports.RAMP = 0.25;
/**
 * One sentence on the shape of the finished weeks (km run): a run of rises, a cutback just taken, or a steady
 * stretch. Observations, never rules; null when none fits.
 */
function insightLine(finished) {
    const f = finished.filter((w) => w.done > 0);
    if (f.length < 2)
        return null;
    const last = f[f.length - 1], before = f[f.length - 2];
    let streak = 0;
    for (let i = f.length - 1; i > 0 && f[i].done > f[i - 1].done * 1.05; i--)
        streak++;
    if (streak >= 3) {
        const from = f[f.length - 1 - streak].done;
        const step = Math.round((Math.pow(last.done / from, 1 / streak) - 1) * 100);
        return `Up ${streak} weeks in a row, about ${step}% a week. A lighter week soon would let it sink in.`;
    }
    if (last.done < before.done * 0.9) {
        return `Last week was a lighter week, ${Math.round((1 - last.done / before.done) * 100)}% down on the one before.`;
    }
    const four = f.slice(-4);
    if (four.length === 4) {
        const mean = four.reduce((a, w) => a + w.done, 0) / 4;
        if (four.every((w) => Math.abs(w.done / mean - 1) <= 0.1))
            return `Steady: your last 4 weeks were all within 10% of ${Math.round(mean)} km.`;
    }
    return null;
}
/** "69% more than the 44.5 km you ran last week", "12% less than …", "the same as …": a figure against another, in words. */
function against(now, base, what) {
    const p = Math.round((now / base - 1) * 100);
    return p === 0 ? `the same as ${what}` : `${Math.abs(p)}% ${p > 0 ? 'more' : 'less'} than ${what}`;
}
/** A week counts as consistent at this share of its planned km (the dashed "80% target" mark). */
exports.CONSISTENCY = 0.8;
/**
 * The consistency line. It counts only the finished weeks that had a plan (the ones with a dashed target), so it
 * says so: "3 of 3 finished weeks" under a 12-week chart read as if the other 9 had been left out.
 */
function consistencyLine(hit, of) {
    if (of <= 0)
        return null;
    const share = `${Math.round(exports.CONSISTENCY * 100)}%`;
    if (of === 1)
        return hit ? `The one week you had a plan for reached ${share} of its planned km.` : `The one week you had a plan for came in under ${share} of its planned km.`;
    if (hit === of)
        return `All ${of} weeks you had a plan for reached ${share} of their planned km.`;
    return `${hit} of the ${of} weeks you had a plan for reached ${share} of their planned km.`;
}
/** The tapped bar's readout: "Week of 16 Nov · 35.2 km run of 41 planned · −9% on the week before", "This week · 44.5 km run so far of 49 planned · plan +12% on last week". */
function volumeWeekText(w) {
    const u = (n) => (0, exports.km1)((0, units_1.distance)(n));
    const unit = (0, units_1.unitWord)() === 'km' ? 'km' : 'mi';
    const when = w.current ? 'This week' : `Week of ${(0, format_1.shortDate)(w.start)}`;
    const done = `${u(w.done)} ${unit} run${w.current ? ' so far' : ''}`;
    const change = w.change == null ? '' : w.current ? (w.planned != null ? ` · plan ${pct(w.change)} on last week` : '')
        : ` · ${pct(w.change)} on the week before`;
    return `${when} · ${done}${w.planned != null ? ` of ${u(w.planned)} planned` : ''}${change}`;
}
function volumeSpoken(v) {
    const u = (n) => (0, exports.km1)((0, units_1.distance)(n)); // bare figures: in the runner's unit, with the unit said in words
    const rows = v.weeks.map((w) => `${(0, format_1.shortDate)(w.start)} ${u(w.done)} run${w.current ? ' so far' : ''}${w.planned != null ? ` of ${u(w.planned)} planned` : ''}`);
    return `Weekly ${(0, units_1.unitWord)() === 'km' ? 'kilometres' : 'miles'}, ${plural(v.weeks.length, 'week')}: ${rows.join('; ')}. Average ${v.average} km${v.span ? ` over ${plural(v.span, 'week')}` : ''}.${v.consistency ? ` ${v.consistency}` : ''}`;
}
/** What the volume card shows, saying only what is drawn: no band before a week has finished, no plan's rule without a plan. */
const volumeNote = (v) => ['Bars are the km you ran.',
    v.base ? 'The green band runs from your average over the last 4 weeks to 10% above it, a steady build.' : '',
    v.hits ? 'Plan reached means at least 80% of that week\'s planned km.' : '', v.base ? 'A guide, not a rule.' : ''].filter(Boolean).join(' ');
exports.volumeNote = volumeNote;
exports.LOAD_NOTE = 'Each week’s load against the band its plan allows. An observation to watch, not a rule.';
/** The card's three figures: the 4-week average, a 10% build and this week's plan against it (or this week's km so far). Empty before a week has finished. */
function volumeStats(v) {
    if (!v.base || v.build == null)
        return [];
    const cur = v.weeks.find((w) => w.current);
    const out = [
        { label: v.base.weeks === 1 ? 'Last week' : `${v.base.weeks}-week avg`, value: `${Math.round(v.base.km)} km`, sub: 'a week', warn: false },
        { label: '10% build', value: `${Math.round(v.build)} km`, sub: 'a steady step', warn: false },
    ];
    if (v.thisWeek)
        out.push({ label: 'This week', value: pct(v.thisWeek.pct), sub: `${(0, exports.km1)(v.thisWeek.planned)} km planned`, warn: v.thisWeek.tone === 'big' });
    else if (cur)
        out.push({ label: 'This week', value: `${(0, exports.km1)(cur.done)} km`, sub: 'run so far', warn: false });
    return out;
}
/** What the green band is, under the chart; null when there is none. */
const volumeKey = (v) => (!v.base || !v.build ? null
    : `${Math.round(v.base.km)} km to ${Math.round(v.build)} km: ${v.base.weeks === 1 ? 'last week' : `${v.base.weeks}-week avg`} to a 10% build`);
exports.volumeKey = volumeKey;
/** "3 of last 6 weeks", beside the dots, and the same said in full. */
function hitWords(hits) {
    const n = hits.marks.length;
    return {
        text: n === 1 ? (hits.hit ? 'Last planned week' : 'Not last planned week') : `${hits.hit} of last ${n} weeks`,
        spoken: `Plan reached in ${hits.hit} of the last ${n} ${n === 1 ? 'week' : 'weeks'} that had a plan`,
    };
}
/** The records' heading. Twelve weeks can't say "personal best", so it doesn't. */
exports.RECORDS_TITLE = 'Best of the last 12 weeks';
const recordWhen = (r) => r.when ?? (0, format_1.shortDate)(r.date);
exports.recordWhen = recordWhen;
/** The x-axis labels a volume chart writes: the first week, then every fourth, and this week ("14 Sep", "12 Oct", …). */
function volumeTicks(weeks) {
    const out = [];
    for (let i = 0; i < weeks.length; i += 4)
        out.push(i);
    const last = weeks.length - 1;
    if (last > 0 && !out.includes(last)) {
        if (last - out[out.length - 1] < 2)
            out.pop();
        out.push(last);
    }
    return out;
}
const weekStartLabel = (iso) => (0, format_1.shortDate)(iso);
exports.weekStartLabel = weekStartLabel;
const addWeeks = (iso, n) => (0, format_1.addDays)(iso, 7 * n);
exports.addWeeks = addWeeks;
},

// -- mobile/src/features/progress/tiles.ts
"features/progress/tiles"(exports) {
exports.shareLimit = exports.EASY_FLOOR = exports.EFFICIENCY_STEP = exports.MIN_RUNS = exports.WEEKS = void 0;
exports.avgRun = avgRun;
exports.easyHard = easyHard;
exports.longShare = longShare;
exports.diffWords = diffWords;
// Progress's macro tiles (Dec 22): your average run, easy / hard, long run share. They replace This week and Sessions,
// which Plan already shows. Each is worked out on the phone from the runs list (GET /app/api/v1/runs), whose rows carry
// the run's moving seconds, average heart rate and time in each heart-rate zone when the source has them (additive:
// an older server sends none, and then only what can be read from distance and type is drawn).
//
// The rules were tried on 12 weeks of a real runner's Garmin runs before they were written (Dec 21):
//   - Average run: every run's pace and heart rate over the last 4 finished weeks against the 4 before. Both move with
//     the mix of sessions (a race week reads "faster"), so the arrow that is coloured is pace per heartbeat, which
//     cancels most of the mix; it is called up or down only past 3% (it wandered up to 3% on its own).
//   - Easy / hard: by heart-rate zone only. Splits by session type or average heart rate came out 20 points lower for
//     the same weeks (a whole interval session counted as hard), so without zones the tile counts hard sessions instead.
//   - Long run share: race weeks are left out (a half marathon is most of its week), and the line where it turns amber
//     moves with how many runs a week there are (40% at 5 or more, 45% at 4, 50% at 3 or fewer).
const today_1 = use("data/today");
const format_1 = use("domain/format");
const volume_1 = use("features/progress/volume");
exports.WEEKS = 4;
exports.MIN_RUNS = 3;
/** Pace per heartbeat has to move this much before the tile calls it up or down. */
exports.EFFICIENCY_STEP = 0.03;
/** Heart rate has to cover this share of the running time for the average to stand. */
const HR_COVER = 0.7;
/** Zones have to cover this share of the running time for the split to stand. */
const ZONE_COVER = 0.8;
exports.EASY_FLOOR = 70;
const HARD_TYPES = new Set(['tempo', 'intervals', 'race']);
/** Runs shorter than this don't count towards runs a week (a warm-up jog saved on its own). */
const SHORT_KM = 3;
const finished = (today, n) => (0, volume_1.lastMondays)((0, format_1.addDays)((0, today_1.mondayOf)(today), -7), n);
const inWeeks = (runs, mondays) => {
    const set = new Set(mondays);
    return runs.filter((r) => (0, volume_1.hasDate)(r) && set.has((0, today_1.mondayOf)(r.date)));
};
const timed = (r) => typeof r.seconds === 'number' && r.seconds > 0 && r.totalKm > 0;
function aggregate(runs) {
    const rs = runs.filter(timed);
    const km = rs.reduce((a, r) => a + r.totalKm, 0);
    const sec = rs.reduce((a, r) => a + r.seconds, 0);
    const withHr = rs.filter((r) => typeof r.avgHr === 'number' && r.avgHr > 0);
    const hrSec = withHr.reduce((a, r) => a + r.seconds, 0);
    const hr = sec > 0 && hrSec >= HR_COVER * sec ? withHr.reduce((a, r) => a + r.avgHr * r.seconds, 0) / hrSec : null;
    return { km, sec, hr, n: rs.length };
}
/** Metres a minute per beat: pace per heartbeat. */
const perBeat = (a) => (a.hr && a.sec ? (a.km * 1000) / (a.sec / 60) / a.hr : null);
function avgRun(runs, today) {
    const weeks = finished(today, exports.WEEKS * 3); // 12 finished weeks: enough for 8 rolling points and the 4 before
    const now = aggregate(inWeeks(runs, weeks.slice(-exports.WEEKS)));
    if (now.n < exports.MIN_RUNS)
        return null;
    const before = aggregate(inWeeks(runs, weeks.slice(-2 * exports.WEEKS, -exports.WEEKS)));
    const paceKm = now.sec / now.km;
    const compare = before.n >= exports.MIN_RUNS;
    const diff = compare ? { paceS: Math.round(paceKm - before.sec / before.km), hr: now.hr != null && before.hr != null ? Math.round(now.hr - before.hr) : null } : null;
    const trend = [];
    if (now.hr != null) {
        for (let end = exports.WEEKS; end <= weeks.length; end++) {
            const e = perBeat(aggregate(inWeeks(runs, weeks.slice(end - exports.WEEKS, end))));
            if (e != null)
                trend.push(Math.round(e * 1000) / 1000);
        }
    }
    const a = perBeat(now);
    const b = compare ? perBeat(before) : null;
    const change = a != null && b != null ? a / b - 1 : null;
    const tone = change == null ? 'text' : change >= exports.EFFICIENCY_STEP ? 'good' : change <= -exports.EFFICIENCY_STEP ? 'warn' : 'text';
    const pct = change == null ? 0 : Math.round(Math.abs(change) * 100);
    const note = change == null ? (now.hr == null ? 'Pace only: no heart rate on most runs.' : null)
        : tone === 'good' ? `${pct}% more pace per heartbeat`
            : tone === 'warn' ? `${pct}% less pace per heartbeat. Tired, ill or hot weather?`
                : 'Steady pace per heartbeat';
    return { paceKm, hr: now.hr != null ? Math.round(now.hr) : null, runs: now.n, diff, trend: trend.length > 1 ? trend : [], change, tone, note };
}
function easyHard(runs, today) {
    const weeks = finished(today, exports.WEEKS);
    const rs = inWeeks(runs, weeks);
    if (rs.length < exports.MIN_RUNS)
        return null;
    const runSec = rs.filter(timed).reduce((a, r) => a + r.seconds, 0);
    const zoned = rs.filter((r) => Array.isArray(r.zones) && r.zones.length === 5);
    const z = [0, 1, 2, 3, 4].map((i) => zoned.reduce((a, r) => a + (r.zones[i] || 0), 0));
    const total = z.reduce((a, b) => a + b, 0);
    if (total > 0 && runSec > 0 && total >= ZONE_COVER * runSec) {
        const easy = Math.round((100 * (z[0] + z[1])) / total);
        const hard = Math.round((100 * (z[3] + z[4])) / total);
        const low = easy < exports.EASY_FLOOR;
        return { kind: 'zones', easy, mid: Math.max(0, 100 - easy - hard), hard, tone: low ? 'warn' : 'text',
            note: low ? `Under ${exports.EASY_FLOOR}% easy. Most runs should feel easy.` : 'By heart rate zone. Aim: about 80 / 20' };
    }
    if (!rs.some((r) => r.type))
        return null;
    const per = weeks.map((m) => inWeeks(rs, [m]).filter((r) => HARD_TYPES.has(String(r.type))).length);
    return { kind: 'sessions', perWeek: Math.round((per.reduce((a, b) => a + b, 0) / exports.WEEKS) * 2) / 2, weeks: per, starts: weeks,
        note: total > 0 ? 'Zones on too few runs for an 80 / 20 split' : 'No heart rate zones, so no 80 / 20 split' };
}
const shareLimit = (perWeek) => (perWeek >= 5 ? 40 : perWeek === 4 ? 45 : 50);
exports.shareLimit = shareLimit;
function longShare(runs, today) {
    const weeks = finished(today, exports.WEEKS);
    const rows = weeks.map((m) => {
        const rs = inWeeks(runs, [m]);
        const km = rs.reduce((a, r) => a + r.totalKm, 0);
        if (!rs.length || km <= 0)
            return { start: m, share: null, race: false, runs: 0, longKm: 0, km: 0 };
        const longest = rs.reduce((a, r) => (r.totalKm > a.totalKm ? r : a));
        return { start: m, longKm: longest.totalKm, km, share: longest.totalKm / km, race: longest.type === 'race', runs: rs.filter((r) => r.totalKm >= SHORT_KM).length };
    });
    const kept = rows.filter((w) => w.share != null && !w.race);
    if (kept.length < 2)
        return null;
    const share = kept.reduce((a, w) => a + w.share, 0) / kept.length;
    const perWeek = Math.round(kept.reduce((a, w) => a + w.runs, 0) / kept.length);
    const limit = (0, exports.shareLimit)(perWeek);
    const pct = Math.round(share * 100);
    const high = pct > limit;
    const runsWord = `${perWeek} ${perWeek === 1 ? 'run' : 'runs'} a week`;
    const raced = rows.some((w) => w.race);
    const note = [high ? `High for ${runsWord}. Above ${limit}% one run carries too much of the week.` : `In range for ${runsWord}`,
        raced ? 'Race week left out.' : null].filter(Boolean).join('. ').replace('..', '.');
    return { pct, perWeek, limit, weeks: rows.map(({ start, share: s, race, longKm, km }) => ({ start, share: s, race, longKm, km })), tone: high ? 'warn' : 'text', note };
}
/** "vs the 4 weeks before: 2 s/km quicker, 1 bpm lower", in the runner's unit (perUnit: seconds per km -> per mile). */
function diffWords(diff, miles) {
    const s = Math.round(Math.abs(diff.paceS) * (miles ? 1.609344 : 1));
    const unit = miles ? 's/mi' : 's/km';
    const pace = s === 0 ? 'same pace' : `${s} ${unit} ${diff.paceS < 0 ? 'quicker' : 'slower'}`;
    const hr = diff.hr == null ? null : diff.hr === 0 ? 'same heart rate' : `${Math.abs(diff.hr)} bpm ${diff.hr < 0 ? 'lower' : 'higher'}`;
    return `vs the 4 weeks before: ${[pace, hr].filter(Boolean).join(', ')}`;
}
},

// -- mobile/src/features/progress/volume.ts
"features/progress/volume"(exports) {
exports.withDates = exports.datable = exports.hasDate = void 0;
exports.lastMondays = lastMondays;
exports.weeklyDoneKm = weeklyDoneKm;
exports.dateFromWhen = dateFromWhen;
// Weekly distance from the runs list: the kilometres of the runs recorded in each week (Monday to
// Sunday), summed on the phone from real runs. A run without an ISO date (an older server's list
// carries only its printed "when" and no date it can be read from) cannot be placed in a week: then
// nothing is summed and the caller hides what it would have drawn. Never an estimate.
const format_1 = use("domain/format");
const today_1 = use("data/today");
const ISO = /^\d{4}-\d{2}-\d{2}$/;
const hasDate = (r) => !!r.date && ISO.test(r.date);
exports.hasDate = hasDate;
/** True when the list can be put into weeks: every run has an ISO date (and there is at least one). */
const datable = (runs) => runs.length > 0 && runs.every(exports.hasDate);
exports.datable = datable;
/** The Mondays of the `n` weeks ending with the week of `today`, oldest first. */
function lastMondays(today, n) {
    const now = (0, today_1.mondayOf)(today);
    return Array.from({ length: n }, (_, i) => (0, format_1.addDays)(now, -7 * (n - 1 - i)));
}
/**
 * Kilometres run in each week starting on the given Mondays (0 for a week with no run, one decimal),
 * or null when the runs cannot be dated. Runs after `today` are never counted.
 */
function weeklyDoneKm(runs, mondays, today) {
    if (!(0, exports.datable)(runs))
        return null;
    const sums = new Map(mondays.map((m) => [m, 0]));
    for (const r of runs) {
        if (!(0, exports.hasDate)(r) || (today && r.date > today))
            continue;
        const m = (0, today_1.mondayOf)(r.date);
        if (sums.has(m))
            sums.set(m, sums.get(m) + r.totalKm);
    }
    return mondays.map((m) => Math.round(sums.get(m) * 10) / 10);
}
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WHEN = /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b/;
/**
 * A run's ISO date from the runs list's `when` ("Tue 1 Dec · 07:30"), for a server that sends no `date`: the list is the last
 * 12 weeks, so the year is the one that puts the day on or before `today`, and the weekday must agree with it. Null when the
 * words do not read as a day (never a guessed date).
 */
function dateFromWhen(when, today) {
    const m = WHEN.exec((when ?? '').trim());
    if (!m || !ISO.test(today))
        return null;
    const pad = (n) => String(n).padStart(2, '0');
    const y = Number(today.slice(0, 4));
    const month = MONTHS.indexOf(m[3]) + 1, day = Number(m[2]);
    for (const year of [y, y - 1]) {
        const iso = `${year}-${pad(month)}-${pad(day)}`;
        // A day the month does not have (31 Nov) rolls over: not a day.
        if ((0, format_1.addDays)(iso, 0) !== iso || iso > today)
            continue;
        return format_1.DAYS[(0, format_1.weekday)(iso)] === m[1] ? iso : null;
    }
    return null;
}
/** The runs with a date: the server's own `date`, else the one read from `when`. */
const withDates = (runs, today) => runs.map((r) => ((0, exports.hasDate)(r) ? r : { ...r, date: dateFromWhen(r.when, today) }));
exports.withDates = withDates;
},

// -- mobile/src/ui/chart/scale.ts
"ui/chart/scale"(exports) {
exports.gridSteps = gridSteps;
exports.chartTop = chartTop;
// A chart's scale, on its own so the web app's charts are ruled the same way (scripts/progress-web.js). No React here.
/** Nice gridline values for a maximum: steps of 10, 20, 30 or 50 so there are two or three lines (30 / 60 / 90 km). */
function gridSteps(max) {
    if (!(max > 0))
        return [];
    const step = gridStep(max);
    const out = [];
    for (let v = step; v <= max + 1e-9; v += step)
        out.push(v);
    return out;
}
const gridStep = (max) => [5, 10, 20, 30, 50, 100].find((s) => max / s <= 3.2) ?? Math.ceil(max / 3 / 100) * 100;
/** The value a chart's top edge stands for: the maximum, with a little room above (never below the highest gridline). */
function chartTop(max) {
    if (!(max > 0))
        return 1;
    return Math.max(max * 1.08, gridSteps(max).slice(-1)[0] ?? 0);
}
},
};

export const addDays = use("domain/format").addDays;
export const addWeeks = use("features/progress/model").addWeeks;
export const against = use("features/progress/model").against;
export const alongDates = use("features/progress/model").alongDates;
export const alongWeeks = use("features/progress/deeper").alongWeeks;
export const askAgainIn = use("features/progress/model").askAgainIn;
export const avgRun = use("features/progress/tiles").avgRun;
export const axisKm = use("features/progress/deeper").axisKm;
export const BALANCE_NOTE = use("features/progress/deeper").BALANCE_NOTE;
export const bestSince = use("features/progress/deeper").bestSince;
export const bestWhen = use("features/progress/deeper").bestWhen;
export const blockStats = use("features/plan/blockModel").blockStats;
export const blockTitle = use("features/plan/blockModel").blockTitle;
export const blockWeeks = use("features/plan/blockModel").blockWeeks;
export const buildProgress = use("features/progress/model").buildProgress;
export const CHART = use("features/plan/blockModel").CHART;
export const CHART_HEIGHT = use("features/plan/blockModel").CHART_HEIGHT;
export const chartSpoken = use("features/plan/blockModel").chartSpoken;
export const chartTop = use("ui/chart/scale").chartTop;
export const coachNote = use("features/plan/blockModel").coachNote;
export const COMING_NOTE = use("features/progress/model").COMING_NOTE;
export const COMING_TITLE = use("features/progress/model").COMING_TITLE;
export const comingSpoken = use("features/progress/model").comingSpoken;
export const CONSISTENCY = use("features/progress/model").CONSISTENCY;
export const consistencyLine = use("features/progress/model").consistencyLine;
export const datable = use("features/progress/volume").datable;
export const dateFromWhen = use("features/progress/volume").dateFromWhen;
export const dayDate = use("domain/format").dayDate;
export const DAYS = use("domain/format").DAYS;
export const deeperOf = use("features/progress/deeper").deeperOf;
export const defaultWeek = use("features/plan/blockModel").defaultWeek;
export const diffWords = use("features/progress/tiles").diffWords;
export const distance = use("domain/units").distance;
export const distanceText = use("domain/units").distanceText;
export const doneKm = use("features/plan/blockModel").doneKm;
export const DRIFT_NOTE = use("features/progress/model").DRIFT_NOTE;
export const driftLine = use("features/progress/model").driftLine;
export const EASY_FLOOR = use("features/progress/tiles").EASY_FLOOR;
export const EASY_SHARE_TARGET = use("features/progress/model").EASY_SHARE_TARGET;
export const easyHard = use("features/progress/tiles").easyHard;
export const easyHeadline = use("features/progress/model").easyHeadline;
export const easyPointText = use("features/progress/model").easyPointText;
export const easyShareSpoken = use("features/progress/model").easyShareSpoken;
export const easySpoken = use("features/progress/model").easySpoken;
export const EFFICIENCY_STEP = use("features/progress/tiles").EFFICIENCY_STEP;
export const EMPTY_WORDS = use("features/progress/model").EMPTY_WORDS;
export const estimateAxis = use("features/progress/deeper").estimateAxis;
export const estimateGrid = use("features/progress/deeper").estimateGrid;
export const estimatePointText = use("features/progress/deeper").estimatePointText;
export const estimateSpoken = use("features/progress/deeper").estimateSpoken;
export const finishTime = use("domain/format").finishTime;
export const FITNESS_TABS = use("features/progress/model").FITNESS_TABS;
export const fitnessTabs = use("features/progress/model").fitnessTabs;
export const goalBarSpoken = use("features/progress/model").goalBarSpoken;
export const gridSteps = use("ui/chart/scale").gridSteps;
export const hasDate = use("features/progress/volume").hasDate;
export const hintParts = use("features/progress/deeper").hintParts;
export const hitWords = use("features/progress/model").hitWords;
export const hrGrid = use("features/progress/model").hrGrid;
export const insightLine = use("features/progress/model").insightLine;
export const isMiles = use("domain/units").isMiles;
export const judgeWeek = use("features/progress/model").judgeWeek;
export const KM_PER_MI = use("domain/units").KM_PER_MI;
export const km1 = use("features/progress/model").km1;
export const kmText = use("features/plan/blockModel").kmText;
export const labelWidth = use("features/plan/blockModel").labelWidth;
export const lastMondays = use("features/progress/volume").lastMondays;
export const lastWeekLabel = use("features/progress/model").lastWeekLabel;
export const LOAD_NOTE = use("features/progress/model").LOAD_NOTE;
export const loadWeekText = use("features/progress/model").loadWeekText;
export const longAxes = use("features/progress/model").longAxes;
export const longBar = use("features/progress/model").longBar;
export const longDate = use("domain/format").longDate;
export const longHeadline = use("features/progress/model").longHeadline;
export const longKey = use("features/progress/model").longKey;
export const longShare = use("features/progress/tiles").longShare;
export const longSpoken = use("features/progress/model").longSpoken;
export const longTicks = use("features/progress/model").longTicks;
export const longWeekText = use("features/progress/model").longWeekText;
export const MILE_M = use("domain/units").MILE_M;
export const milesText = use("domain/units").milesText;
export const MIN_RUNS = use("features/progress/tiles").MIN_RUNS;
export const mmss = use("domain/format").mmss;
export const monthLabel = use("features/progress/deeper").monthLabel;
export const monthOf = use("features/progress/model").monthOf;
export const nearestPoint = use("features/progress/model").nearestPoint;
export const NOT_ENOUGH = use("features/progress/model").NOT_ENOUGH;
export const paceGrid = use("features/progress/model").paceGrid;
export const paceInRange = use("features/progress/deeper").paceInRange;
export const paceSeconds = use("domain/units").paceSeconds;
export const paceText = use("features/progress/model").paceText;
export const paceUnit = use("domain/units").paceUnit;
export const parseDate = use("domain/format").parseDate;
export const peakKmWords = use("features/progress/model").peakKmWords;
export const perUnit = use("domain/units").perUnit;
export const planAxis = use("features/progress/model").planAxis;
export const planLink = use("features/progress/model").planLink;
export const planWeekText = use("features/progress/model").planWeekText;
export const plausibleFinish = use("features/progress/model").plausibleFinish;
export const PROBLEMS = use("features/progress/model").PROBLEMS;
export const QUALITY_NOTE = use("features/progress/model").QUALITY_NOTE;
export const qualityHeadline = use("features/progress/model").qualityHeadline;
export const qualitySpoken = use("features/progress/model").qualitySpoken;
export const raceFlags = use("features/plan/blockModel").raceFlags;
export const RAMP = use("features/progress/model").RAMP;
export const rangeOf = use("features/progress/deeper").rangeOf;
export const RANGES = use("features/progress/deeper").RANGES;
export const recapFigures = use("features/progress/deeper").recapFigures;
export const RECAPS_SHOWN = use("features/progress/deeper").RECAPS_SHOWN;
export const RECORDS_TITLE = use("features/progress/model").RECORDS_TITLE;
export const recordWhen = use("features/progress/model").recordWhen;
export const repPointText = use("features/progress/model").repPointText;
export const roundHalfUp = use("domain/format").roundHalfUp;
export const sectionsSeen = use("features/progress/model").sectionsSeen;
export const setUnits = use("domain/units").setUnits;
export const shareLimit = use("features/progress/tiles").shareLimit;
export const SHARES = use("features/progress/deeper").SHARES;
export const sharesWords = use("features/progress/deeper").sharesWords;
export const shortDate = use("domain/format").shortDate;
export const spanTitle = use("features/progress/deeper").spanTitle;
export const STEADY_TITLE = use("features/progress/deeper").STEADY_TITLE;
export const steadyNote = use("features/progress/deeper").steadyNote;
export const steadyPointText = use("features/progress/deeper").steadyPointText;
export const steadySpoken = use("features/progress/deeper").steadySpoken;
export const stepDistance = use("domain/units").stepDistance;
export const stripLabel = use("features/plan/blockModel").stripLabel;
export const stripSegments = use("features/plan/blockModel").stripSegments;
export const stripSpoken = use("features/plan/blockModel").stripSpoken;
export const subscribeUnits = use("domain/units").subscribeUnits;
export const targetTitle = use("features/progress/deeper").targetTitle;
export const TILE_HINT = use("features/progress/model").TILE_HINT;
export const tileFigures = use("features/progress/model").tileFigures;
export const timeWords = use("features/progress/deeper").timeWords;
export const trendBars = use("features/progress/deeper").trendBars;
export const trendBarText = use("features/progress/deeper").trendBarText;
export const trendHeadline = use("features/progress/deeper").trendHeadline;
export const trendNote = use("features/progress/deeper").trendNote;
export const trendRanges = use("features/progress/deeper").trendRanges;
export const TRENDS = use("features/progress/deeper").TRENDS;
export const trendSpoken = use("features/progress/deeper").trendSpoken;
export const trendTicks = use("features/progress/deeper").trendTicks;
export const unitName = use("domain/units").unitName;
export const unitText = use("domain/units").unitText;
export const unitWord = use("domain/units").unitWord;
export const VOLUME_WEEKS = use("features/progress/model").VOLUME_WEEKS;
export const volumeKey = use("features/progress/model").volumeKey;
export const volumeNote = use("features/progress/model").volumeNote;
export const volumeSpoken = use("features/progress/model").volumeSpoken;
export const volumeStats = use("features/progress/model").volumeStats;
export const volumeTicks = use("features/progress/model").volumeTicks;
export const volumeWeekText = use("features/progress/model").volumeWeekText;
export const WEEK_TITLE = use("features/progress/deeper").WEEK_TITLE;
export const weekAgainst = use("features/progress/deeper").weekAgainst;
export const weekday = use("domain/format").weekday;
export const weekLine = use("features/progress/model").weekLine;
export const weeklyDoneKm = use("features/progress/volume").weeklyDoneKm;
export const weekPanel = use("features/plan/blockModel").weekPanel;
export const WEEKS = use("features/progress/tiles").WEEKS;
export const weekStartLabel = use("features/progress/model").weekStartLabel;
export const withDates = use("features/progress/volume").withDates;
export const xLabels = use("features/plan/blockModel").xLabels;
