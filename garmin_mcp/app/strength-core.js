// Made by mobile/scripts/strength-web.js from the native app's own files: change those and run it again.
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

// -- mobile/src/features/strength/entry.ts
"features/strength/entry"(exports) {
exports.entrySuffix = exports.entryStep = exports.pressKey = exports.digitsToSeconds = exports.TIME_STEP = void 0;
exports.typeKey = typeKey;
exports.entryText = entryText;
exports.entryChange = entryChange;
exports.nudgeEntry = nudgeEntry;
exports.readTime = readTime;
exports.readNumber = readNumber;
// Typing a set's numbers, the same in both apps: the keypad's keys, the steps up and down, and what is kept of them. Also
// the plain boxes of a saved workout being corrected.
const format_1 = use("domain/format");
const weight_1 = use("features/strength/weight");
const MAX = { weight: 999.5, reps: 999, time: 5999 };
exports.TIME_STEP = 5;
/** Typed digits as seconds, the way a kitchen timer reads them: 45 is 0:45, 130 is 1:30. */
const digitsToSeconds = (d) => { const n = Number(d || 0); return Math.floor(n / 100) * 60 + (n % 100); };
exports.digitsToSeconds = digitsToSeconds;
/** One key's effect on what is typed. Digits, one point (a weight's), at most two places after it. */
function typeKey(text, key, weight) {
    if (key === 'back')
        return text.slice(0, -1);
    if (key === '.')
        return !weight || text.includes('.') ? text : `${text || '0'}.`;
    const next = text === '0' ? key : text + key;
    const [whole, part] = next.split('.');
    return whole.length > (weight ? 3 : 4) || (part?.length ?? 0) > 2 ? text : next;
}
const timed = (x) => x.field === 'amount' && x.e.measure === 'time';
/** The number the keypad shows; '' for a weight not given yet. */
function entryText({ s, field, unit, typed, ...x }) {
    const time = timed({ s, field, unit, typed, ...x });
    if (typed != null)
        return time ? (0, format_1.mmss)((0, exports.digitsToSeconds)(typed)) : typed;
    if (field === 'weight')
        return s.kg == null ? '' : (0, weight_1.weightText)(s.kg, unit);
    return time ? (0, format_1.mmss)(s.amount) : String(s.amount);
}
/** What is typed after one more key. */
const pressKey = (x, key) => typeKey(x.typed ?? (key === 'back' ? (timed(x) ? '' : entryText(x)) : ''), key, x.field === 'weight');
exports.pressKey = pressKey;
/** What was typed, as a change to the set; null when nothing was, or nothing that counts. */
function entryChange(x) {
    const { typed, unit } = x;
    if (typed == null)
        return null;
    if (x.field === 'weight')
        return { kg: typed === '' || typed === '.' ? null : (0, weight_1.toKg)(Math.min(MAX.weight, Number(typed)), unit) };
    const n = timed(x) ? Math.min(MAX.time, (0, exports.digitsToSeconds)(typed)) : Math.min(MAX.reps, Number(typed || 0));
    // Nothing typed, or none: a set of no reps isn't one, so the number stays.
    return n > 0 ? { amount: n } : null;
}
/** What − and + add: the runner's step for a weight, 5 s for a hold, one rep. */
const entryStep = (x, weightStep) => (x.field === 'weight' ? weightStep : timed(x) ? exports.TIME_STEP : 1);
exports.entryStep = entryStep;
function nudgeEntry(x, by) {
    const { typed, s, unit } = x, weight = x.field === 'weight', time = timed(x);
    const value = typed != null ? (time ? (0, exports.digitsToSeconds)(typed) : Number(typed || 0)) : weight ? (s.kg == null ? 0 : (0, weight_1.fromKg)(s.kg, unit)) : s.amount;
    const next = Math.max(weight ? 0 : 1, Math.round((value + by) * 100) / 100);
    return weight ? { kg: (0, weight_1.toKg)(Math.min(MAX.weight, next), unit) } : { amount: Math.min(time ? MAX.time : MAX.reps, next) };
}
/** After the number: "kg each", "reps each side"; nothing after a time. */
const entrySuffix = (x) => (x.field === 'weight' ? `${x.unit}${x.e.load === 'each' ? ' each' : ''}`
    : timed(x) ? '' : `reps${x.e.perSide ? ' each side' : ''}`);
exports.entrySuffix = entrySuffix;
/** "0:45", "45" or "1:30" as seconds; null for anything else. */
function readTime(t) {
    const m = /^(?:(\d{1,3}):)?(\d{1,4})$/.exec(t.trim());
    if (!m || (m[1] != null && Number(m[2]) > 59))
        return null;
    const n = Number(m[1] ?? 0) * 60 + Number(m[2]);
    return n > 0 ? n : null;
}
/** "22,5" and "22.5" alike; null when blank or not a number. */
function readNumber(t) {
    const n = Number(t.trim().replace(',', '.'));
    return t.trim() && Number.isFinite(n) && n >= 0 && n < 1000 ? n : null;
}
},

// -- mobile/src/features/strength/history.ts
"features/strength/history"(exports) {
exports.topSet = exports.lastOf = void 0;
exports.sessionsOf = sessionsOf;
exports.historyOf = historyOf;
exports.exercisesDone = exercisesDone;
exports.bestLine = bestLine;
exports.lastLine = lastLine;
exports.strengthCard = strengthCard;
// Looking back over saved workouts: an exercise's best set and heaviest set by session, the exercises done, and Progress's
// Strength card. Saved workouts come newest first and hold only ticked sets.
const format_1 = use("domain/format");
const today_1 = use("data/today");
const model_1 = use("features/strength/model");
const weight_1 = use("features/strength/weight");
/** Every saved session of an exercise, newest first. */
function sessionsOf(saved, key) {
    return saved.flatMap((workout) => workout.exercises.filter((e) => (0, model_1.movementKey)(e) === key).map((exercise) => ({ workout, exercise })));
}
const lastOf = (saved, m) => sessionsOf(saved, (0, model_1.movementKey)(m))[0]?.exercise ?? null;
exports.lastOf = lastOf;
/** Heavier wins, then more reps (or a longer hold). Of two the same, the first given stays. */
const better = (a, b) => ((a.kg ?? 0) !== (b.kg ?? 0) ? (a.kg ?? 0) > (b.kg ?? 0) : a.amount > b.amount);
const topSet = (sets) => sets.reduce((best, s) => (!best || better(s, best) ? s : best), null);
exports.topSet = topSet;
function historyOf(saved, key) {
    const sessions = sessionsOf(saved, key);
    if (!sessions.length)
        return null;
    const movement = sessions[0].exercise;
    let best = null;
    for (const { workout, exercise } of sessions) {
        const set = (0, exports.topSet)(exercise.sets);
        if (set && (!best || better(set, best.set)))
            best = { set, date: workout.date };
    }
    const weighted = sessions.some((s) => s.exercise.sets.some((x) => x.kg != null));
    const points = [...sessions].reverse().flatMap(({ workout, exercise }) => {
        const set = (0, exports.topSet)(exercise.sets);
        const value = set ? (weighted ? set.kg : set.amount) : null;
        return value == null ? [] : [{ date: workout.date, value }];
    });
    return best ? { movement, best, points, counts: weighted ? 'weight' : movement.measure, sessions } : null;
}
/** The exercises done, the one done last first. */
function exercisesDone(saved) {
    const seen = new Map();
    for (const workout of saved)
        for (const exercise of workout.exercises) {
            const key = (0, model_1.movementKey)(exercise);
            if (!seen.has(key))
                seen.set(key, { key, movement: exercise, last: { workout, exercise } });
        }
    return [...seen.values()];
}
/** "Best 22.5 kg × 10 · 28 Dec", "Longest 0:50 · 14 Dec". */
function bestLine(h, unit) {
    return `${h.counts === 'time' ? 'Longest' : 'Best'} ${(0, model_1.setText)(h.movement, h.best.set, unit)} · ${(0, format_1.shortDate)(h.best.date)}`;
}
/** "Last: 3 × 12 each side · 21 Dec". */
function lastLine(s) {
    const top = (0, exports.topSet)(s.exercise.sets);
    return `Last: ${(0, model_1.schemeText)(s.exercise, s.exercise.sets.length, top?.amount ?? 0)} · ${(0, format_1.shortDate)(s.workout.date)}`;
}
/**
 * Progress's card: the last four weeks (this one and the three before it). Planned sessions are counted only where the
 * plan on this phone holds the whole of those weeks; otherwise the headline says how many workouts there were.
 */
function strengthCard(saved, plan, today, unit) {
    if (!saved.length)
        return null;
    const monday = (0, today_1.mondayOf)(today), from = (0, format_1.addDays)(monday, -21);
    const lately = saved.filter((w) => w.date >= from && w.date <= today);
    const planned = (start, end) => (plan?.weeks ?? []).flatMap((w) => w.days).flatMap((d) => d.sessions)
        .filter((s) => s.type === 'strength' && s.date >= start && s.date <= end);
    const isDone = (s) => s.done || saved.some((w) => w.sessionId === s.id);
    const held = [0, 7, 14, 21].every((n) => plan?.weeks.some((w) => w.start === (0, format_1.addDays)(from, n) && w.days.length));
    // Today's counts once it is done: until then it is still to come, not missed.
    const due = held ? planned(from, today).filter((s) => s.date < today || isDone(s)) : [];
    const count = due.length ? `${due.filter(isDone).length} of ${due.length} planned strength sessions done.`
        : `${lately.length} strength ${lately.length === 1 ? 'workout' : 'workouts'} in 4 weeks.`;
    const thisWeek = planned(monday, (0, format_1.addDays)(monday, 6));
    const loose = lately.filter((w) => w.date >= monday).length;
    const risen = biggestRise(lately, unit);
    return {
        headline: [count, risen ? `${risen.name} is up ${risen.by}.` : null].filter(Boolean).join(' '),
        week: thisWeek.length ? `${thisWeek.filter(isDone).length} of ${thisWeek.length}` : String(loose),
        avgMinutes: lately.length ? Math.round(lately.reduce((n, w) => n + (0, model_1.minutesOf)(w), 0) / lately.length) : 0,
        sets: lately.reduce((n, w) => n + (0, model_1.doneCount)(w), 0),
        recent: saved.slice(0, 3),
    };
}
/** The exercise whose heaviest set rose most between its first and last session of these workouts. */
function biggestRise(workouts, unit) {
    let top = null;
    for (const { key, movement } of exercisesDone(workouts)) {
        const h = historyOf(workouts, key);
        if (!h || h.counts !== 'weight' || h.points.length < 2)
            continue;
        const first = h.points[0].value, last = h.points[h.points.length - 1].value, kg = last - first;
        if (kg <= 0 || (top && kg <= top.kg))
            continue;
        // Worked out in the unit read, so the figures on the chart give the same difference.
        top = { name: movement.name, kg, by: `${Math.round(((0, weight_1.fromKg)(last, unit) - (0, weight_1.fromKg)(first, unit)) * 100) / 100} ${unit}${movement.load === 'each' ? ' each' : ''}` };
    }
    return top;
}
},

// -- mobile/src/features/strength/logged.ts
"features/strength/logged"(exports) {
exports.loggedLine = void 0;
exports.loggedFor = loggedFor;
exports.withLogged = withLogged;
const model_1 = use("features/strength/model");
/**
 * The saved workout for a planned session: the one started from it, or, when Garmin gave the session a new id since (a
 * move does), one of the same name on its day.
 */
function loggedFor(s, saved) {
    if (s.type !== 'strength')
        return null;
    return saved.find((w) => w.sessionId === s.id) ?? saved.find((w) => w.sessionId != null && w.date === s.date && w.title === s.title) ?? null;
}
/** "36 min · 14 sets": the row's line, after Done. */
const loggedLine = (w) => `${(0, model_1.minutesOf)(w)} min · ${(0, model_1.setsWords)((0, model_1.doneCount)(w))}`;
exports.loggedLine = loggedLine;
function withLogged(vm, saved) {
    if (!saved.some((w) => w.sessionId))
        return vm;
    let changed = false;
    const weeks = vm.weeks.map((week) => ({ ...week, days: week.days.map((d) => ({ ...d, sessions: d.sessions.map((s) => {
                const w = loggedFor(s, saved);
                if (!w)
                    return s;
                changed = true;
                return { ...s, done: true, loggedId: w.id, loggedLine: (0, exports.loggedLine)(w), outcome: null };
            }) })) }));
    return changed ? { ...vm, weeks } : vm;
}
},

// -- mobile/src/features/strength/model.ts
"features/strength/model"(exports) {
exports.FEEL_WORDS = exports.exercisesWords = exports.setsWords = exports.savedLine = exports.minutesOf = exports.restWords = exports.amountText = exports.endRest = exports.rename = exports.setNote = exports.setExerciseRest = exports.addExercise = exports.pause = exports.run = exports.restLeft = exports.restFor = exports.doneCount = exports.allSets = exports.isDone = exports.movementKey = exports.newId = exports.AWAY_PAUSE_MS = exports.NEW_TITLE = exports.REST_STEP = exports.DEFAULT_REST = void 0;
exports.elapsed = elapsed;
exports.currentSet = currentSet;
exports.tickSet = tickSet;
exports.untickSet = untickSet;
exports.editSet = editSet;
exports.addSet = addSet;
exports.removeSet = removeSet;
exports.exerciseFrom = exerciseFrom;
exports.removeExercise = removeExercise;
exports.swapExercise = swapExercise;
exports.moveExercise = moveExercise;
exports.nudgeRest = nudgeRest;
exports.startWorkout = startWorkout;
exports.repeatOf = repeatOf;
exports.finish = finish;
exports.openSetWords = openSetWords;
exports.loadText = loadText;
exports.schemeText = schemeText;
exports.previousText = previousText;
exports.setText = setText;
exports.columnHeads = columnHeads;
exports.metaParts = metaParts;
// A strength workout as the phone keeps it: a workout holds exercises, an exercise holds sets. Everything here is pure
// (a workout in, a workout out), so the screens, the store and the tests share one set of rules:
//   - a set's numbers are filled in before it is done (last time's, else the plan's) and ticking logs them as shown;
//   - ticking starts the exercise's rest; unticking the set that started it stops it;
//   - times are moments, not counters: the clock and the rest are worked out from when they started or end, so both
//     are right after the app was in the background or killed.
const format_1 = use("domain/format");
const weight_1 = use("features/strength/weight");
exports.DEFAULT_REST = 90;
exports.REST_STEP = 15;
exports.NEW_TITLE = 'Strength workout';
/** Left for longer than this, the clock stops at the moment it was left: a workout forgotten overnight isn't nine hours long. */
exports.AWAY_PAUSE_MS = 30 * 60 * 1000;
let count = 0;
/** An id no other set, exercise or workout on this phone has. */
const newId = (prefix) => `${prefix}${Date.now().toString(36)}${(count += 1).toString(36)}${Math.random().toString(36).slice(2, 6)}`;
exports.newId = newId;
/** The same movement across workouts: its name and equipment, whatever their case. */
const movementKey = (m) => `${m.name.trim().toLowerCase()}|${(m.equipment ?? '').trim().toLowerCase()}`;
exports.movementKey = movementKey;
// -- reading a workout ----------------------------------------------------------------------------------------------
const isDone = (s) => s.doneAt != null;
exports.isDone = isDone;
const allSets = (w) => w.exercises.flatMap((e) => e.sets);
exports.allSets = allSets;
const doneCount = (w) => (0, exports.allSets)(w).filter(exports.isDone).length;
exports.doneCount = doneCount;
/** Seconds on the clock at `now`. */
function elapsed(w, now) {
    return Math.max(0, Math.floor(w.clock + (w.runningSince == null ? 0 : (now - w.runningSince) / 1000)));
}
const restFor = (w, e) => e.rest ?? w.defaultRest;
exports.restFor = restFor;
/** Whole seconds of rest left (0 once it is over); null with no rest. */
const restLeft = (w, now) => (w.rest ? Math.max(0, Math.ceil((w.rest.endsAt - now) / 1000)) : null);
exports.restLeft = restLeft;
/**
 * The set to do next: after the one ticked last, the next open one in the same exercise, else the first open one in the
 * workout. So a runner who does exercise 3 first is pointed at its next set and not back at exercise 1.
 */
function currentSet(w) {
    let last = null, at = -1;
    for (const e of w.exercises)
        for (const s of e.sets)
            if (s.doneAt != null && s.doneAt > at) {
                at = s.doneAt;
                last = e;
            }
    for (const e of last ? [last, ...w.exercises] : w.exercises) {
        const index = e.sets.findIndex((s) => !(0, exports.isDone)(s));
        if (index >= 0)
            return { exercise: e, set: e.sets[index], index };
    }
    return null;
}
// -- changing one ---------------------------------------------------------------------------------------------------
const onExercise = (w, id, f) => ({ ...w, exercises: w.exercises.map((e) => (e.id === id ? f(e) : e)) });
/** Any change to the workout starts a paused clock again: they are back at it. */
const run = (w, now) => (w.runningSince == null && w.endedAt == null ? { ...w, runningSince: now } : w);
exports.run = run;
/** Stops the clock at `at`, keeping what is on it. */
const pause = (w, at) => (w.runningSince == null ? w : { ...w, clock: elapsed(w, Math.max(at, w.runningSince)), runningSince: null, rest: null });
exports.pause = pause;
function tickSet(w, exerciseId, setId, now) {
    const e = w.exercises.find((x) => x.id === exerciseId);
    const s = e?.sets.find((x) => x.id === setId);
    if (!e || !s || (0, exports.isDone)(s))
        return w;
    const next = onExercise((0, exports.run)(w, now), exerciseId, (x) => ({ ...x, sets: x.sets.map((y) => (y.id === setId ? { ...y, doneAt: now } : y)) }));
    // Nothing left to rest for after the last set.
    const total = (0, exports.restFor)(w, e);
    return { ...next, rest: currentSet(next) && total > 0 ? { endsAt: now + total * 1000, total, exerciseId, setId } : null };
}
function untickSet(w, exerciseId, setId) {
    const next = onExercise(w, exerciseId, (e) => ({ ...e, sets: e.sets.map((s) => (s.id === setId ? { ...s, doneAt: null } : s)) }));
    return w.rest?.setId === setId ? { ...next, rest: null } : next;
}
/**
 * A set's weight or count, typed. A new weight carries to the open sets after it that had the same one (or none): three
 * sets at a new weight are typed once. Reps are the set's own.
 */
function editSet(w, exerciseId, setId, change) {
    return onExercise(w, exerciseId, (e) => {
        const at = e.sets.findIndex((s) => s.id === setId);
        if (at < 0)
            return e;
        const was = e.sets[at].kg;
        return { ...e, sets: e.sets.map((s, i) => {
                if (i === at)
                    return { ...s, ...change };
                if (i > at && change.kg !== undefined && !(0, exports.isDone)(s) && (s.kg === was || s.kg == null))
                    return { ...s, kg: change.kg };
                return s;
            }) };
    });
}
/** One more set, the same as the last. */
function addSet(w, exerciseId) {
    return onExercise(w, exerciseId, (e) => {
        const last = e.sets[e.sets.length - 1];
        return { ...e, sets: [...e.sets, { id: (0, exports.newId)('s'), kg: last?.kg ?? null, amount: last?.amount ?? (e.measure === 'time' ? 30 : 10), doneAt: null }] };
    });
}
/** Takes a set out; an exercise's only set stays (Remove exercise takes the lot). */
function removeSet(w, exerciseId, setId) {
    const next = onExercise(w, exerciseId, (e) => (e.sets.length > 1 ? { ...e, sets: e.sets.filter((s) => s.id !== setId) } : e));
    return w.rest?.setId === setId ? { ...next, rest: null } : next;
}
function exerciseFrom(p, last, added = false) {
    const { sets, amount, kg, rest, note, ...movement } = p;
    const past = last?.sets ?? [];
    return {
        ...movement, id: (0, exports.newId)('e'), rest, note, ...(added ? { added } : null),
        // Last time's numbers, set for set; a set it didn't have takes its last one. The plan's own count of sets stands.
        sets: Array.from({ length: sets }, (_, i) => {
            const s = past[Math.min(i, past.length - 1)];
            return { id: (0, exports.newId)('s'), kg: movement.load === 'body' ? null : s?.kg ?? kg, amount: s && last.measure === p.measure ? s.amount : amount, doneAt: null };
        }),
    };
}
const addExercise = (w, e) => ({ ...w, exercises: [...w.exercises, e] });
exports.addExercise = addExercise;
function removeExercise(w, id) {
    return { ...w, exercises: w.exercises.filter((e) => e.id !== id), rest: w.rest?.exerciseId === id ? null : w.rest };
}
/** Another exercise in its place. Sets already ticked were done with the old one, so it stays with those and the new one follows it. */
function swapExercise(w, id, to) {
    return { ...w, exercises: w.exercises.flatMap((e) => {
            if (e.id !== id)
                return [e];
            const done = e.sets.filter(exports.isDone);
            return done.length ? [{ ...e, sets: done }, to] : [to];
        }), rest: w.rest?.exerciseId === id ? null : w.rest };
}
/** Moves an exercise up (-1) or down (+1) the list. */
function moveExercise(w, id, by) {
    const from = w.exercises.findIndex((e) => e.id === id), to = from + by;
    if (from < 0 || to < 0 || to >= w.exercises.length)
        return w;
    const exercises = [...w.exercises];
    [exercises[from], exercises[to]] = [exercises[to], exercises[from]];
    return { ...w, exercises };
}
const setExerciseRest = (w, id, rest) => onExercise(w, id, (e) => ({ ...e, rest }));
exports.setExerciseRest = setExerciseRest;
const setNote = (w, id, note) => onExercise(w, id, (e) => ({ ...e, note: note.trim() || null }));
exports.setNote = setNote;
const rename = (w, title) => (title.trim() ? { ...w, title: title.trim() } : w);
exports.rename = rename;
/** 15 s more or less. Taking it to nothing ends the rest there. */
function nudgeRest(w, by, now) {
    if (!w.rest)
        return w;
    const endsAt = Math.max(now, w.rest.endsAt + by * 1000);
    return { ...w, rest: { ...w.rest, endsAt, total: Math.max(w.rest.total + by, Math.ceil((endsAt - now) / 1000), 1) } };
}
const endRest = (w) => (w.rest ? { ...w, rest: null } : w);
exports.endRest = endRest;
// -- starting and finishing -----------------------------------------------------------------------------------------
function startWorkout(p, opts) {
    return {
        id: (0, exports.newId)('w'), title: p.title, date: opts.date, startedAt: opts.now, endedAt: null, clock: 0, runningSince: opts.now,
        sessionId: p.sessionId, defaultRest: opts.defaultRest, rest: null, feel: null,
        exercises: p.exercises.map((e) => exerciseFrom(e, opts.last?.(e) ?? null)),
    };
}
/** A saved workout as one to do again: its exercises, as many sets as were done. */
function repeatOf(w) {
    return { title: w.title, sessionId: null, exercises: w.exercises.map((e) => {
            const { id: _id, sets, added: _added, ...rest } = e;
            return { ...rest, sets: sets.length, amount: sets[0]?.amount ?? 10, kg: sets[0]?.kg ?? null };
        }) };
}
/** Finished: only what was ticked is kept. */
function finish(w, now, feel) {
    return { ...w, clock: elapsed(w, now), runningSince: null, endedAt: now, rest: null, feel,
        exercises: w.exercises.map((e) => ({ ...e, sets: e.sets.filter(exports.isDone) })).filter((e) => e.sets.length) };
}
/** "Plank set 3 and 3 sets of single-leg glute bridge": the open sets, in the finish question's words. */
function openSetWords(w) {
    const parts = [];
    let n = 0;
    for (const e of w.exercises) {
        const open = e.sets.map((s, i) => ((0, exports.isDone)(s) ? null : i + 1)).filter((i) => i != null);
        n += open.length;
        if (open.length === 1)
            parts.push(`${e.name} set ${open[0]}`);
        else if (open.length)
            parts.push(`${open.length} sets of ${e.name.charAt(0).toLowerCase()}${e.name.slice(1)}`);
    }
    if (parts.length > 3)
        return { count: n, words: `They’re in ${parts.length} exercises` };
    const words = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0] ?? '';
    return { count: n, words: words.charAt(0).toUpperCase() + words.slice(1) };
}
// -- words ----------------------------------------------------------------------------------------------------------
/** "10", "0:45": a set's count as a column shows it. */
const amountText = (m, amount) => (m.measure === 'time' ? (0, format_1.mmss)(amount) : String(amount));
exports.amountText = amountText;
/** "45 s", "1:30": a hold in a line of words. */
const holdWords = (s) => (s < 60 ? `${s} s` : (0, format_1.mmss)(s));
/** "20 kg", "2 × 16 kg", or null for bodyweight and a weight not known. */
function loadText(m, kg, unit) {
    if (kg == null || m.load === 'body')
        return null;
    return `${m.load === 'each' ? '2 × ' : ''}${(0, weight_1.weightText)(kg, unit)} ${unit}`;
}
/** "3 × 10", "3 × 8 each side", "3 × 45 s"; `short` drops "side". */
function schemeText(m, sets, amount, short = false) {
    return `${sets} × ${m.measure === 'time' ? holdWords(amount) : amount}${m.perSide ? (short ? ' each' : ' each side') : ''}`;
}
/** A set as the Previous column has it: "20 × 10", "12", "0:45". */
function previousText(m, s, unit) {
    if (!s)
        return '—';
    const n = (0, exports.amountText)(m, s.amount);
    return m.load === 'body' || s.kg == null ? n : `${(0, weight_1.weightText)(s.kg, unit)} × ${n}`;
}
/** A logged set in full: "22.5 kg × 10", "2 × 10 kg × 8 each side", "15", "0:45". */
function setText(m, s, unit) {
    const load = loadText(m, s.kg, unit);
    return `${load ? `${load} × ` : ''}${(0, exports.amountText)(m, s.amount)}${m.perSide ? ' each side' : ''}`;
}
/** The columns over a set's weight and count. */
function columnHeads(m, unit) {
    return {
        weight: m.load === 'body' ? '' : m.load === 'each' ? `${unit.toUpperCase()} each` : unit.toUpperCase(),
        amount: m.measure === 'time' ? (m.perSide ? 'Time/side' : 'Time') : m.perSide ? 'Reps/side' : 'Reps',
    };
}
/** The line under an exercise's name: "3 × 10 · 20 kg", "Rest 90 s", "2 of 3 done". */
function metaParts(w, e, unit) {
    const first = e.sets.find((s) => !(0, exports.isDone)(s)) ?? e.sets[0];
    const load = first ? loadText(e, first.kg, unit) : null;
    return [
        [first ? schemeText(e, e.sets.length, first.amount) : null, load].filter(Boolean).join(' · '),
        `Rest ${(0, exports.restWords)((0, exports.restFor)(w, e))}`,
        `${e.sets.filter(exports.isDone).length} of ${e.sets.length} done`,
    ];
}
/** "90 s", "2 min", "Off". */
const restWords = (s) => (s <= 0 ? 'Off' : s > 90 && s % 60 === 0 ? `${s / 60} min` : `${s} s`);
exports.restWords = restWords;
const minutesOf = (w) => Math.max(1, Math.round(w.clock / 60));
exports.minutesOf = minutesOf;
/** "Mon 21 Dec · 34 min · 15 sets". */
const savedLine = (w) => `${(0, format_1.dayDate)(w.date)} · ${(0, exports.minutesOf)(w)} min · ${(0, exports.setsWords)((0, exports.doneCount)(w))}`;
exports.savedLine = savedLine;
const setsWords = (n) => `${n} ${n === 1 ? 'set' : 'sets'}`;
exports.setsWords = setsWords;
const exercisesWords = (n) => `${n} ${n === 1 ? 'exercise' : 'exercises'}`;
exports.exercisesWords = exercisesWords;
exports.FEEL_WORDS = { easy: 'Easy', right: 'About right', hard: 'Hard' };
},

// -- mobile/src/features/strength/planned.ts
"features/strength/planned"(exports) {
exports.readAmount = readAmount;
exports.exercisesOf = exercisesOf;
exports.plannedFrom = plannedFrom;
exports.aboutMinutes = aboutMinutes;
const model_1 = use("features/strength/model");
const staples_1 = use("features/strength/staples");
/** "10 reps", "45 s", "1:30", "2 min" as a count; null for a step with neither (until lap). */
function readAmount(text) {
    let m = /^(\d+)\s*reps?\b/i.exec(text);
    if (m)
        return { timed: false, amount: Number(m[1]) };
    m = /^(\d+)\s*s\b/i.exec(text);
    if (m)
        return { timed: true, amount: Number(m[1]) };
    m = /^(\d+):(\d{2})$/.exec(text.trim());
    if (m)
        return { timed: true, amount: Number(m[1]) * 60 + Number(m[2]) };
    m = /^(\d+)\s*min\b/i.exec(text);
    return m ? { timed: true, amount: Number(m[1]) * 60 } : null;
}
function exerciseOf(step, sets, rest) {
    const count = readAmount(step.name);
    const [label, ...notes] = step.detail.split(' · ');
    if (!count || !label?.trim())
        return null;
    const note = notes.join(' · ').trim();
    // The server's note is the weight's kind alone ("Dumbbell") when Garmin's name leaves it out: that is the equipment, not a note.
    const kit = /^(dumbbell|barbell|kettlebell)$/i.test(note) ? note : null;
    const pause = rest ? readAmount(rest.name) : null;
    return { ...(0, staples_1.movementFor)(label, { timed: count.timed, kit }), sets, amount: count.amount, kg: null, rest: pause?.timed ? pause.amount : null, note: kit ? null : note || null };
}
/** A planned strength session's exercises, in order; empty when the server sent none that can be read. */
function exercisesOf(steps) {
    const out = [];
    for (const item of steps) {
        const rows = item.kind === 'repeat' ? item.steps : [item];
        rows.forEach((row, i) => {
            if (row.kind === 'rest' || row.kind === 'recovery')
                return;
            const after = rows[i + 1];
            const e = exerciseOf(row, item.kind === 'repeat' ? item.times : 1, after && (after.kind === 'rest' || after.kind === 'recovery') ? after : undefined);
            if (e)
                out.push(e);
        });
    }
    return out;
}
function plannedFrom(s) {
    if (s.type !== 'strength')
        return null;
    return { title: s.title, sessionId: s.id, exercises: exercisesOf(s.detail?.steps ?? []) };
}
/** About how long it takes: the time it took last, else 40 s a set and its rest, to the nearest 5 minutes. */
function aboutMinutes(p, defaultRest, last) {
    if (last)
        return (0, model_1.minutesOf)(last);
    const secs = p.exercises.reduce((n, e) => n + e.sets * ((e.measure === 'time' ? e.amount : 40) * (e.perSide ? 1.5 : 1) + (e.rest ?? defaultRest)), 0);
    return Math.max(5, Math.round(secs / 300) * 5);
}
},

// -- mobile/src/features/strength/staples.ts
"features/strength/staples"(exports) {
exports.isStaple = exports.plannedStaple = exports.SHOWN_STAPLES = exports.STAPLES = void 0;
exports.matches = matches;
exports.movementFor = movementFor;
// The exercises offered before a runner has any of their own: what runners do most, with what each is done with. Names are
// Garmin's or read as Garmin's by the server's matcher (garmin_mcp/exercise_names.py), so a log can go to Garmin later
// without renaming. The whole catalogue (1,800 names) stays on the server: a name that isn't here can be typed.
const model_1 = use("features/strength/model");
const s = (name, equipment, load, group, amount, o = {}) => ({ name, equipment, load, group, amount, measure: 'reps', perSide: false, sets: 3, rest: null, ...o });
const side = { perSide: true };
const hold = { measure: 'time', rest: 60 };
exports.STAPLES = [
    s('Back squat', 'barbell', 'weight', 'Legs', 8),
    s('Split squat', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Reverse lunge', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Standing calf raise', 'bodyweight', 'body', 'Lower leg', 15),
    s('Deadlift', 'barbell', 'weight', 'Back of legs', 6),
    s('Romanian deadlift', 'dumbbells', 'each', 'Back of legs', 8),
    s('Glute bridge', 'bodyweight', 'body', 'Hips', 12),
    s('Plank', 'bodyweight', 'body', 'Core, timed', 45, hold),
    s('Goblet squat', 'dumbbell', 'weight', 'Legs', 10),
    s('Step-up', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Single-leg glute bridge', 'bodyweight', 'body', 'Hips, single leg', 12, side),
    s('Side plank', 'bodyweight', 'body', 'Core, timed', 30, { ...hold, ...side }),
    s('Bulgarian split squat', 'dumbbells', 'each', 'Legs, single leg', 8, side),
    s('Hip thrust', 'barbell', 'weight', 'Hips', 8),
    s('Seated calf raise', 'dumbbell', 'weight', 'Lower leg', 12),
    s('Single-leg calf raise', 'bodyweight', 'body', 'Lower leg, single leg', 12, side),
    s('Kettlebell swing', 'kettlebell', 'weight', 'Back of legs', 12),
    s('Dead bug', 'bodyweight', 'body', 'Core', 10, side),
    s('Bird dog', 'bodyweight', 'body', 'Core', 10, side),
    s('Push-up', 'bodyweight', 'body', 'Upper body', 10),
    s('Bent-over row', 'dumbbells', 'each', 'Upper body', 10),
    s('Overhead press', 'dumbbells', 'each', 'Upper body', 8),
];
/** The ones shown before a search; the rest are found by typing. */
exports.SHOWN_STAPLES = 8;
const plannedStaple = (x) => {
    const { group: _group, ...rest } = x;
    return { ...rest, kg: null, note: null };
};
exports.plannedStaple = plannedStaple;
/** Lower case, no accents or punctuation, no plural s: "Step ups" finds "Step-up". */
const fold = (t) => t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim()
    .split(' ').filter(Boolean).map((w) => (w.length > 2 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w));
const SHORT = { rdl: ['romanian', 'deadlift'], db: ['dumbbell'], bb: ['barbell'], kb: ['kettlebell'], bw: ['bodyweight'], pushup: ['push', 'up'], stepup: ['step', 'up'] };
/** Whether every word typed begins a word of the exercise's name, equipment or group. */
function matches(query, m) {
    const have = fold([m.name, m.equipment, m.group].filter(Boolean).join(' '));
    return fold(query).flatMap((w) => SHORT[w] ?? [w]).every((w) => have.some((h) => h.startsWith(w)));
}
const EQUIPMENT = [
    [/\b(dumbbells?|db)\b/i, 'dumbbells', 'each'], [/\b(barbell|bb)\b/i, 'barbell', 'weight'], [/\b(kettlebells?|kb)\b/i, 'kettlebell', 'weight'],
    [/\bcable\b/i, 'cable', 'weight'], [/\bmachine\b/i, 'machine', 'weight'], [/\b(band|banded)\b/i, 'band', 'body'],
    [/\b(body[- ]?weight)\b/i, 'bodyweight', 'body'], [/\bweighted\b/i, 'weighted', 'weight'],
];
const SIDED = /\b(single[- ](leg|arm)|one[- ](leg|arm)|split squat|lunges?|step[- ]?ups?|side plank|bird dog|dead bug|pistol)\b/i;
/** One dumbbell held, not a pair. */
const ONE_HELD = /\b(goblet|single[- ]arm|one[- ]arm|suitcase|seated calf)\b/i;
/**
 * A name on its own (the plan's step, or typed), as an exercise: the staple of that name where there is one, else what its
 * words say. Equipment named at the front moves to the brackets ("Dumbbell step-up" is Step-up, dumbbells). With nothing
 * to go on it takes a weight: a column left blank is better than one that isn't there.
 */
function movementFor(raw, hint = {}) {
    const text = raw.trim().replace(/\s+/g, ' ');
    const kit = EQUIPMENT.find(([re]) => re.test(text)) ?? EQUIPMENT.find(([re]) => !!hint.kit && re.test(hint.kit));
    let name = kit ? text.replace(kit[0], ' ').replace(/\s+/g, ' ').trim() : text;
    // "Kettlebell swing" is the movement's own name; with only the equipment there is no name left.
    if (!name || /^swings?$/i.test(name))
        name = text;
    name = name.charAt(0).toUpperCase() + name.slice(1);
    const words = fold(name).join(' ');
    const same = exports.STAPLES.filter((x) => fold(x.name).join(' ') === words);
    const known = same.find((x) => !kit || (x.equipment ?? '').startsWith(kit[1].replace(/s$/, ''))) ?? (kit ? undefined : same[0]);
    const timed = hint.timed ?? known?.measure === 'time';
    if (known)
        return { name: known.name, equipment: known.equipment, load: known.load, measure: timed ? 'time' : 'reps', perSide: known.perSide };
    const one = !!kit && kit[1] === 'dumbbells' && ONE_HELD.test(name);
    return {
        name, equipment: kit ? (one ? 'dumbbell' : kit[1]) : same[0] ? null : timed ? 'bodyweight' : null,
        load: kit ? (one ? 'weight' : kit[2]) : timed ? 'body' : 'weight', measure: timed ? 'time' : 'reps', perSide: SIDED.test(name),
    };
}
const isStaple = (m) => exports.STAPLES.some((x) => (0, model_1.movementKey)(x) === (0, model_1.movementKey)(m));
exports.isStaple = isStaple;
},

// -- mobile/src/features/strength/sync.ts
"features/strength/sync"(exports) {
exports.isPending = exports.pendingCount = exports.markChanged = exports.newSync = exports.SEND_MAX = exports.SYNC_PATH = void 0;
exports.adopt = adopt;
exports.requestFor = requestFor;
exports.applyReply = applyReply;
exports.SYNC_PATH = '/app/api/strength/sync';
/** As many as the server takes in one call. */
exports.SEND_MAX = 50;
const newSync = (owner = null) => ({ owner, rev: 0, pending: {}, known: {} });
exports.newSync = newSync;
const without = (of, id) => { const { [id]: _gone, ...rest } = of; return rest; };
/** A workout saved, edited or deleted here. Always later than the server's own time for it, however slow this clock is. */
const markChanged = (s, id, now) => ({ ...s, pending: { ...s.pending, [id]: Math.max(now, (s.known[id] ?? 0) + 1) } });
exports.markChanged = markChanged;
/** Saved workouts the state has never heard of (saved before there was a sync, or its last write was lost): they are to be sent. */
function adopt(s, saved) {
    const lost = saved.filter((w) => s.known[w.id] == null && s.pending[w.id] == null);
    return lost.length ? { ...s, pending: { ...s.pending, ...Object.fromEntries(lost.map((w) => [w.id, w.endedAt ?? w.startedAt])) } } : s;
}
const pendingCount = (s) => Object.keys(s.pending).length;
exports.pendingCount = pendingCount;
const isPending = (s, id) => s.pending[id] != null;
exports.isPending = isPending;
function requestFor(s, saved) {
    const have = new Map(saved.map((w) => [w.id, w]));
    return { since: s.rev, owner: s.owner,
        changes: Object.entries(s.pending).slice(0, exports.SEND_MAX).map(([id, at]) => ({ id, at, workout: have.get(id) ?? null })) };
}
/** The answer, on what is here now, which may have changed since the question was sent. */
function applyReply(s, saved, sent, reply) {
    // Signed out by an expired session and in again as someone else: theirs is fetched, and the other runner's goes.
    if (reply.other)
        return { state: (0, exports.newSync)(reply.owner), put: [], drop: saved.map((w) => w.id), again: true };
    let pending = s.pending, known = s.known;
    // Taken, unless it was changed again while the question was on its way.
    for (const c of sent.changes)
        if (pending[c.id] === c.at) {
            pending = without(pending, c.id);
            known = c.workout ? { ...known, [c.id]: Math.max(c.at, known[c.id] ?? 0) } : without(known, c.id);
        }
    const put = [], drop = [];
    for (const id of reply.deleted ?? []) {
        // A deleted workout stays deleted, whatever was changed here since.
        pending = without(pending, id);
        known = without(known, id);
        if (saved.some((w) => w.id === id))
            drop.push(id);
    }
    for (const { id, at, workout } of reply.workouts ?? []) {
        known = { ...known, [id]: at };
        if (pending[id] == null) {
            put.push(workout);
            continue;
        }
        pending = { ...pending, [id]: Math.max(pending[id], at + 1) };
    }
    const state = { owner: reply.owner, rev: reply.rev ?? s.rev, pending, known };
    return { state, put, drop, again: !!reply.more || Object.keys(pending).length > 0 };
}
},

// -- mobile/src/features/strength/weight.ts
"features/strength/weight"(exports) {
exports.DEFAULT_STEP = exports.WEIGHT_STEPS = exports.weightText = exports.weightUnitFor = exports.LB_PER_KG = void 0;
exports.fromKg = fromKg;
exports.toKg = toKg;
exports.LB_PER_KG = 2.2046226218;
const weightUnitFor = (unit) => (unit === 'mi' ? 'lb' : 'kg');
exports.weightUnitFor = weightUnitFor;
/** kg as a number in the unit. Pounds go to the nearest half, so 45 lb typed is 45 lb read back; kg to a hundredth (1.25 kg plates). */
function fromKg(kg, unit) {
    return unit === 'lb' ? Math.round(kg * exports.LB_PER_KG * 2) / 2 : Math.round(kg * 100) / 100;
}
function toKg(value, unit) {
    return unit === 'lb' ? Math.round((value / exports.LB_PER_KG) * 10000) / 10000 : value;
}
/** "22.5", "45": the figure alone. */
const weightText = (kg, unit) => String(fromKg(kg, unit));
exports.weightText = weightText;
/** The steps the − and + keys can take, and the one they take until the runner says. */
exports.WEIGHT_STEPS = { kg: [1, 1.25, 2.5, 5], lb: [2.5, 5, 10] };
exports.DEFAULT_STEP = { kg: 2.5, lb: 5 };
},

// -- mobile/src/features/strength/words.ts
"features/strength/words"(exports) {
exports.sessionLastDone = exports.lastRun = exports.workoutFigures = exports.startClock = exports.secondsWords = exports.setName = exports.RESTS = void 0;
exports.aboutLine = aboutLine;
exports.plannedNote = plannedNote;
exports.gridFor = gridFor;
// The logger's lines of words that need more than one workout, and the few figures round them: the same in both apps.
const format_1 = use("domain/format");
const history_1 = use("features/strength/history");
const model_1 = use("features/strength/model");
const planned_1 = use("features/strength/planned");
exports.RESTS = [0, 30, 60, 90, 120, 180];
/** A set's name for a screen reader: "Goblet squat, set 2". */
const setName = (e, i) => `${e.name}, set ${i + 1}`;
exports.setName = setName;
const secondsWords = (s) => (s < 60 ? `${s} ${s === 1 ? 'second' : 'seconds'}` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ''}`);
exports.secondsWords = secondsWords;
/** "06:50": when it was started, on this device's clock. */
const startClock = (ms) => { const d = new Date(ms); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
exports.startClock = startClock;
const workoutFigures = (w, seconds) => [
    { label: 'Time', value: (0, format_1.mmss)(seconds) }, { label: 'Sets', value: String((0, model_1.doneCount)(w)) },
    { label: 'Exercises', value: String(w.exercises.filter((e) => e.sets.some((s) => s.doneAt != null)).length) },
];
exports.workoutFigures = workoutFigures;
/** The last saved workout of the same plan session's name: "last done Mon 21 Dec", and how long it took. */
const lastRun = (saved, title) => saved.find((w) => w.title === title && w.exercises.length) ?? null;
exports.lastRun = lastRun;
/** "About 35 min · 5 exercises". */
function aboutLine(p, saved, defaultRest) {
    if (!p.exercises.length)
        return 'Strength';
    return `About ${(0, planned_1.aboutMinutes)(p, defaultRest, (0, exports.lastRun)(saved, p.title))} min · ${(0, model_1.exercisesWords)(p.exercises.length)}`;
}
/** "Weights come from last time. Rest 90 s between sets, 60 s for the plank." */
function plannedNote(p, saved, defaultRest) {
    const loaded = p.exercises.filter((e) => e.load !== 'body');
    const known = loaded.filter((e) => e.kg != null || (0, history_1.lastOf)(saved, e));
    const weights = !loaded.length ? null : known.length === loaded.length ? 'Weights come from last time.' : known.length ? 'Weights come from last time, where you’ve logged one.' : 'Add your weights as you go. They’re here next time.';
    const rests = new Map();
    for (const e of p.exercises) {
        const s = e.rest ?? defaultRest;
        rests.set(s, [...(rests.get(s) ?? []), e]);
    }
    const [main, ...others] = [...rests].sort((a, b) => b[1].length - a[1].length);
    const lower = (t) => `${t.charAt(0).toLowerCase()}${t.slice(1)}`;
    const odd = others.length === 1 && others[0][1].length === 1 ? `, ${(0, model_1.restWords)(others[0][0])} for the ${lower(others[0][1][0].name)}` : others.length ? ', unless an exercise says otherwise' : '';
    return [weights, main ? `Rest ${(0, model_1.restWords)(main[0])} between sets${odd}.` : null].filter(Boolean).join(' ');
}
const sessionLastDone = (saved, title) => { const w = (0, exports.lastRun)(saved, title); return w ? `last done ${(0, format_1.dayDate)(w.date)}` : null; };
exports.sessionLastDone = sessionLastDone;
/** Three gridlines round the values: equal steps, whole or half figures. */
function gridFor(values) {
    const min = Math.min(...values), max = Math.max(...values);
    const step = [0.5, 1, 2.5, 5, 10, 20, 25, 50, 100].find((s) => Math.floor(min / s) * s + 2 * s >= max) ?? Math.ceil((max - min) / 2);
    const low = Math.max(0, Math.floor(min / step) * step);
    return [low, low + step, low + 2 * step];
}
},
};

export const aboutLine = use("features/strength/words").aboutLine;
export const aboutMinutes = use("features/strength/planned").aboutMinutes;
export const addDays = use("domain/format").addDays;
export const addExercise = use("features/strength/model").addExercise;
export const addSet = use("features/strength/model").addSet;
export const adopt = use("features/strength/sync").adopt;
export const allSets = use("features/strength/model").allSets;
export const amountText = use("features/strength/model").amountText;
export const applyReply = use("features/strength/sync").applyReply;
export const AWAY_PAUSE_MS = use("features/strength/model").AWAY_PAUSE_MS;
export const bestLine = use("features/strength/history").bestLine;
export const columnHeads = use("features/strength/model").columnHeads;
export const currentSet = use("features/strength/model").currentSet;
export const dayDate = use("domain/format").dayDate;
export const DAYS = use("domain/format").DAYS;
export const DEFAULT_REST = use("features/strength/model").DEFAULT_REST;
export const DEFAULT_STEP = use("features/strength/weight").DEFAULT_STEP;
export const digitsToSeconds = use("features/strength/entry").digitsToSeconds;
export const doneCount = use("features/strength/model").doneCount;
export const editSet = use("features/strength/model").editSet;
export const elapsed = use("features/strength/model").elapsed;
export const endRest = use("features/strength/model").endRest;
export const entryChange = use("features/strength/entry").entryChange;
export const entryStep = use("features/strength/entry").entryStep;
export const entrySuffix = use("features/strength/entry").entrySuffix;
export const entryText = use("features/strength/entry").entryText;
export const exerciseFrom = use("features/strength/model").exerciseFrom;
export const exercisesDone = use("features/strength/history").exercisesDone;
export const exercisesOf = use("features/strength/planned").exercisesOf;
export const exercisesWords = use("features/strength/model").exercisesWords;
export const FEEL_WORDS = use("features/strength/model").FEEL_WORDS;
export const finish = use("features/strength/model").finish;
export const finishTime = use("domain/format").finishTime;
export const fromKg = use("features/strength/weight").fromKg;
export const gridFor = use("features/strength/words").gridFor;
export const historyOf = use("features/strength/history").historyOf;
export const isDone = use("features/strength/model").isDone;
export const isPending = use("features/strength/sync").isPending;
export const isStaple = use("features/strength/staples").isStaple;
export const lastLine = use("features/strength/history").lastLine;
export const lastOf = use("features/strength/history").lastOf;
export const lastRun = use("features/strength/words").lastRun;
export const LB_PER_KG = use("features/strength/weight").LB_PER_KG;
export const loadText = use("features/strength/model").loadText;
export const loggedFor = use("features/strength/logged").loggedFor;
export const loggedLine = use("features/strength/logged").loggedLine;
export const longDate = use("domain/format").longDate;
export const markChanged = use("features/strength/sync").markChanged;
export const matches = use("features/strength/staples").matches;
export const metaParts = use("features/strength/model").metaParts;
export const minutesOf = use("features/strength/model").minutesOf;
export const mmss = use("domain/format").mmss;
export const moveExercise = use("features/strength/model").moveExercise;
export const movementFor = use("features/strength/staples").movementFor;
export const movementKey = use("features/strength/model").movementKey;
export const NEW_TITLE = use("features/strength/model").NEW_TITLE;
export const newId = use("features/strength/model").newId;
export const newSync = use("features/strength/sync").newSync;
export const nudgeEntry = use("features/strength/entry").nudgeEntry;
export const nudgeRest = use("features/strength/model").nudgeRest;
export const openSetWords = use("features/strength/model").openSetWords;
export const parseDate = use("domain/format").parseDate;
export const pause = use("features/strength/model").pause;
export const pendingCount = use("features/strength/sync").pendingCount;
export const plannedFrom = use("features/strength/planned").plannedFrom;
export const plannedNote = use("features/strength/words").plannedNote;
export const plannedStaple = use("features/strength/staples").plannedStaple;
export const pressKey = use("features/strength/entry").pressKey;
export const previousText = use("features/strength/model").previousText;
export const readAmount = use("features/strength/planned").readAmount;
export const readNumber = use("features/strength/entry").readNumber;
export const readTime = use("features/strength/entry").readTime;
export const removeExercise = use("features/strength/model").removeExercise;
export const removeSet = use("features/strength/model").removeSet;
export const rename = use("features/strength/model").rename;
export const repeatOf = use("features/strength/model").repeatOf;
export const requestFor = use("features/strength/sync").requestFor;
export const REST_STEP = use("features/strength/model").REST_STEP;
export const restFor = use("features/strength/model").restFor;
export const restLeft = use("features/strength/model").restLeft;
export const RESTS = use("features/strength/words").RESTS;
export const restWords = use("features/strength/model").restWords;
export const roundHalfUp = use("domain/format").roundHalfUp;
export const run = use("features/strength/model").run;
export const savedLine = use("features/strength/model").savedLine;
export const schemeText = use("features/strength/model").schemeText;
export const secondsWords = use("features/strength/words").secondsWords;
export const SEND_MAX = use("features/strength/sync").SEND_MAX;
export const sessionLastDone = use("features/strength/words").sessionLastDone;
export const sessionsOf = use("features/strength/history").sessionsOf;
export const setExerciseRest = use("features/strength/model").setExerciseRest;
export const setName = use("features/strength/words").setName;
export const setNote = use("features/strength/model").setNote;
export const setsWords = use("features/strength/model").setsWords;
export const setText = use("features/strength/model").setText;
export const shortDate = use("domain/format").shortDate;
export const SHOWN_STAPLES = use("features/strength/staples").SHOWN_STAPLES;
export const STAPLES = use("features/strength/staples").STAPLES;
export const startClock = use("features/strength/words").startClock;
export const startWorkout = use("features/strength/model").startWorkout;
export const strengthCard = use("features/strength/history").strengthCard;
export const swapExercise = use("features/strength/model").swapExercise;
export const SYNC_PATH = use("features/strength/sync").SYNC_PATH;
export const tickSet = use("features/strength/model").tickSet;
export const TIME_STEP = use("features/strength/entry").TIME_STEP;
export const toKg = use("features/strength/weight").toKg;
export const topSet = use("features/strength/history").topSet;
export const typeKey = use("features/strength/entry").typeKey;
export const untickSet = use("features/strength/model").untickSet;
export const weekday = use("domain/format").weekday;
export const WEIGHT_STEPS = use("features/strength/weight").WEIGHT_STEPS;
export const weightText = use("features/strength/weight").weightText;
export const weightUnitFor = use("features/strength/weight").weightUnitFor;
export const withLogged = use("features/strength/logged").withLogged;
export const workoutFigures = use("features/strength/words").workoutFigures;
