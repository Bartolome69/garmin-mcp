// Not feeling 100% for the sample plan (synthetic only): the server's answers (garmin_mcp/app.py not_100_options and
// not_100_apply), shaped and worded as it shapes and words them, from the sample's own week. The rules are a short copy of
// garmin_mcp/feeling.py's: by the session's kind (a hard one: Make it easy, Lighter run, Swap, Skip; an easy or long run:
// Lighter run, Swap, Skip), a fifth shorter at the same pace, a swap within the week that keeps hard days apart, 2, 3 or 5
// days off. Nothing is written: the sample has no Garmin, so the week stays as it was and the answer says what would change.
// EXPO_PUBLIC_DAASH_WATCH=fail makes the first change fail as Garmin's refusal does (a 502 with watch_failed).
import { ApiError } from '../../api/errors';
import { localToday, mondayOf } from '../../data/today';
import { addDays, mmss, parseDate, weekday } from '../../domain/format';
import type { PlanSession, PlanWeek } from '../plan/model';
import type { Not100Body, Not100Option, Not100Result, Not100Sheet, Not100Span } from '../today/not100';
import { samplePlan } from './plan';
import { samplePlanVM } from './planVM';

const DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const QUALITY = new Set(['tempo', 'intervals']);
const HARD = new Set(['tempo', 'intervals', 'race']);
const EASY = new Set(['easy', 'recovery']);
const LIGHTER = 0.8;
export const DAYS_OFF = [2, 3, 5];
export const WATCH_UPDATED = 'Updated on your watch. Arrives at next sync.';
export const WATCH_REMOVED = 'Removed from your watch.';

const dayWord = (d: string, today: string) => (d === today ? 'today' : DAY_NAMES[weekday(d)]);
const whose = (d: string, today: string) => { const w = dayWord(d, today); return `${w[0].toUpperCase()}${w.slice(1)}'s`; };
const km1 = (km: number) => Math.round(km * 10) / 10;
const the = (name: string) => (/^(easy|long|recovery)\b/i.test(name) ? name[0].toLowerCase() + name.slice(1) : name);
const what = (s: PlanSession) => (s.distanceKm ? `${s.distanceKm} km` : the(s.title));

type Ctx = { today: string; sessions: PlanSession[]; weeks: PlanWeek[] };

function context(): Ctx {
  const today = localToday();
  const vm = samplePlanVM(today, false);
  const sessions = vm.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions)).filter((s) => s.type !== 'rest');
  return { today, sessions, weeks: vm.weeks };
}

function chosenOn(c: Ctx, day: string): PlanSession {
  const s = c.sessions.find((x) => x.date === day && !x.done);
  if (!s) throw new ApiError(`Nothing is planned on ${day}.`, 409, false);
  if (s.type === 'race') throw new ApiError('Races stay where they are.', 409, false);
  return s;
}

/** Each touched week's planned km, before and after the sessions that come off. */
function totalsAfter(c: Ctx, off: PlanSession[]): { label: string; from: number; to: number }[] {
  const mondays = [...new Set(off.map((s) => mondayOf(s.date)))].sort();
  return mondays.flatMap((monday) => {
    const week = c.weeks.find((w) => w.start === monday);
    const planned = week ? (week.plannedKm ?? week.days.flatMap((d) => d.sessions).reduce((n, s) => n + (s.distanceKm ?? 0), 0)) : 0;
    if (!planned) return [];
    const gone = off.filter((s) => mondayOf(s.date) === monday).reduce((n, s) => n + (s.distanceKm ?? 0), 0);
    const { m, d } = parseDate(monday);
    return [{ label: monday === mondayOf(c.today) ? 'This week' : `Week of ${d} ${MONTHS[m - 1]}`,
      from: Math.round(planned), to: Math.round(Math.max(0, planned - gone)) }];
  });
}

/** Whether moving `chosen` to `to` (and `back` to its day) puts two hard days, or a hard day and a long run, side by side. */
function breaks(c: Ctx, chosen: PlanSession, to: string, back: PlanSession | null): boolean {
  const typeOn = (d: string) => c.sessions.filter((s) => s.date === d && s !== chosen && s !== back).map((s) => s.type as string)
    .concat(d === to ? [chosen.type] : d === chosen.date && back ? [back.type] : []);
  const hard = (d: string) => typeOn(d).some((t) => HARD.has(t));
  const long = (d: string) => typeOn(d).includes('long');
  return [chosen.date, to].some((d) => [addDays(d, -1), addDays(d, 1)].some((n) =>
    (hard(d) && hard(n)) || (hard(d) && long(n)) || (long(d) && hard(n))));
}

/** The later day this week a session can swap with, and the session coming back (feeling.swap_day). */
function swapDay(c: Ctx, chosen: PlanSession): { to: string; back: PlanSession | null } | null {
  if (!QUALITY.has(chosen.type) && chosen.type !== 'long' && !EASY.has(chosen.type)) return null;
  const sunday = addDays(mondayOf(chosen.date), 6);
  const easyDays: { to: string; back: PlanSession }[] = [];
  const emptyDays: { to: string; back: null }[] = [];
  for (let d = addDays(chosen.date, 1); d <= sunday; d = addDays(d, 1)) {
    const there = c.sessions.filter((s) => s.date === d);
    if (there.some((s) => s.done || HARD.has(s.type) || s.type === 'long')) continue;
    const run = there.find((s) => EASY.has(s.type));
    if (run) easyDays.push({ to: d, back: run }); else emptyDays.push({ to: d, back: null });
  }
  const order = EASY.has(chosen.type) ? emptyDays : [...easyDays, ...emptyDays];
  return order.find((o) => !breaks(c, chosen, o.to, o.back)) ?? null;
}

function daysOff(c: Ctx, day: string, n: number) {
  const last = addDays(day, n - 1);
  const inside = c.sessions.filter((s) => !s.done && s.date >= day && s.date <= last);
  const after = c.sessions.filter((s) => !s.done && s.date > last && s.type !== 'race').sort((a, b) => a.date.localeCompare(b.date));
  return { off: inside.filter((s) => s.type !== 'race'), races: inside.filter((s) => s.type === 'race'), back: after[0] ?? null };
}

/** The sheet for the session on `day`: GET /app/api/not100/{day}. */
export function sampleNot100(day: string, coach: boolean): Not100Sheet {
  const c = context();
  const s = chosenOn(c, day);
  const t = c.today;
  const km = s.distanceKm ?? null;
  const minutes = s.minutes ?? (km ? Math.round(km * 6) : null);
  const choices: Record<string, Not100Option> = {};
  if (QUALITY.has(s.type) && minutes) {
    const easy = samplePlan(t).easy;
    choices.easy = { choice: 'easy', label: 'Make it easy',
      said: `${whose(day, t)} ${s.title} becomes an easy ${minutes} min run at ${mmss(easy[0])}–${mmss(easy[1])}/km.` };
  }
  if (km || minutes) {
    choices.lighter = { choice: 'lighter', label: 'Lighter run', said: km
      ? `${whose(day, t)} ${km} km becomes ${km1(km * LIGHTER)} km, at the same pace.`
      : `${whose(day, t)} ${minutes} min becomes ${Math.round(minutes! * LIGHTER)} min, at the same pace.` };
  }
  if (QUALITY.has(s.type) || s.type === 'long' || EASY.has(s.type)) {
    const found = swapDay(c, s);
    choices.swap = found ? {
      choice: 'swap', label: `Swap with ${dayWord(found.to, t)}`,
      said: found.back
        ? `${whose(found.to, t)} ${the(found.back.title)} comes to ${dayWord(day, t)}, and the ${the(s.title)} moves to ${dayWord(found.to, t)}.`
        : `The ${the(s.title)} moves to ${dayWord(found.to, t)}, and ${dayWord(day, t)} becomes a rest day.`,
    } : { choice: 'swap', label: 'Swap with a later day',
      unavailable: EASY.has(s.type) ? 'No free day later this week.' : 'No later day this week keeps hard days apart.' };
  }
  const week = totalsAfter(c, [s]);
  choices.skip = { choice: 'skip', label: 'Skip this run',
    said: `${whose(day, t)} ${what(s)} comes off.${week.length && km ? ` ${week[0].label}: ${week[0].from} km → ${week[0].to} km.` : ''}` };
  const order = QUALITY.has(s.type) ? ['easy', 'lighter', 'swap', 'skip'] : ['lighter', 'swap', 'skip'];
  const options: Not100Option[] = order.filter((k) => choices[k]).map((k) => choices[k]);

  const race = samplePlan(t).race;
  const raceMonday = mondayOf(race.date);
  const spans: Not100Span[] = DAYS_OFF.map((n) => {
    const { off, races, back } = daysOff(c, day, n);
    const last = addDays(day, n - 1);
    // A marathon's taper is its last three weeks, race week included (feeling.taper_touched).
    const touched = last >= addDays(raceMonday, -14) && day <= race.date ? (day >= raceMonday ? 'race week' : 'taper') : null;
    return {
      days: n, label: `${n} days`,
      off: off.length ? off.map((x) => ({ day: DAY_NAMES[weekday(x.date)].slice(0, 3), name: x.title, km: x.distanceKm ? km1(x.distanceKm) : null })) : null,
      totals: totalsAfter(c, off).length ? totalsAfter(c, off) : null,
      back: back ? `${whose(back.date, t)} ${the(back.title)} becomes a lighter run.` : null,
      stays: races.length ? races.map((r) => `The ${r.title} stays.`) : null,
      note: touched ? `This touches your ${race.name} ${touched}; consider asking ${coach ? 'Coach' : 'Claude'}.` : null,
      said: `${off.length} session${off.length === 1 ? '' : 's'} come${off.length === 1 ? 's' : ''} off.`,
    };
  });
  options.push({ choice: 'days_off', label: 'A few days off', spans });
  options.push({ choice: 'ask', label: 'Talk it through with Claude',
    coach: coach ? { text: day === t ? "I'm not feeling 100% today. Can you help me adjust my week?"
      : `I'm not feeling 100% for ${whose(day, t)} session. Can you help me adjust my week?`, context: { date: day } } : null });
  return { date: day, name: s.title, schedule_id: sampleScheduleId(day), day: dayWord(day, t), title: 'Not feeling 100%?',
    sub: 'Busy, tired or a bit flat? Pick what fits. Nothing changes until you confirm.', options };
}

/** A made-up schedule id for a sample day (the sample has no Garmin calendar). */
export const sampleScheduleId = (day: string): number => Number(day.replace(/-/g, ''));

let refusals = process.env.EXPO_PUBLIC_DAASH_WATCH === 'fail' ? 1 : 0;
/** Tests only: how many changes are refused before one goes through. */
export function setSampleNot100RefusalsForTests(n: number): void { refusals = n; }

/** The change: POST /app/api/not100/{day}. What changed and the watch's words; the sample's week itself stays. */
export function sampleNot100Apply(day: string, body: Not100Body): Not100Result {
  if (refusals > 0) {
    refusals -= 1;
    throw new ApiError('Daash didn’t answer. Try again in a moment.', 502, true,
      { error: 'Couldn’t update your watch.', watch_failed: true, detail: 'Nothing changed. Try again in a moment.' });
  }
  const c = context();
  const s = chosenOn(c, day);
  const t = c.today;
  const put = (x: PlanSession, on = x.date) => ({ put: { workout_id: sampleScheduleId(x.date), date: on } });
  const row = (x: PlanSession, status: 'updated' | 'removed', on = x.date, name = x.title) => ({ date: on, name, status });
  let message: string;
  let watch: Not100Result['watch'];
  let undo: Not100Result['undo'];
  if (body.choice === 'easy' && QUALITY.has(s.type)) {
    const minutes = Math.max(10, Math.round(s.minutes ?? (s.distanceKm ?? 6) * 6));
    message = `${whose(day, t)} ${s.title} is now an easy ${minutes} min run.`;
    watch = [row(s, 'updated', day, `Easy run ${minutes} min`)]; undo = [put(s)];
  } else if (body.choice === 'lighter') {
    message = s.distanceKm ? `${whose(day, t)} ${s.distanceKm} km is now ${km1(s.distanceKm * LIGHTER)} km.` : `${whose(day, t)} ${the(s.title)} is now a fifth shorter.`;
    watch = [row(s, 'updated')]; undo = [put(s)];
  } else if (body.choice === 'swap') {
    const found = swapDay(c, s);
    if (!found) throw new ApiError(EASY.has(s.type) ? 'No free day later this week.' : 'No later day this week keeps hard days apart.', 409, false);
    message = `The ${the(s.title)} moved to ${dayWord(found.to, t)}, and ${found.back
      ? `the ${the(found.back.title)} is ${day === t ? 'today' : `on ${dayWord(day, t)}`}.` : `${dayWord(day, t)} is a rest day.`}`;
    watch = [row(s, 'updated', found.to), ...(found.back ? [row(found.back, 'updated', day)] : [])];
    undo = [put(s), ...(found.back ? [put(found.back)] : [])];
  } else if (body.choice === 'skip') {
    const week = totalsAfter(c, [s]);
    message = `${whose(day, t)} ${what(s)} is off.${week.length && s.distanceKm ? ` ${week[0].label} is now ${week[0].to} km.` : ''}`;
    watch = [row(s, 'removed')]; undo = [put(s)];
  } else if (body.choice === 'days_off' && body.days && DAYS_OFF.includes(body.days)) {
    const { off, races, back } = daysOff(c, day, body.days);
    const bits = [`${off.length} session${off.length === 1 ? '' : 's'} off for ${body.days} days`];
    if (back) bits.push(`${whose(back.date, t)} ${the(back.title)} is a lighter run`);
    if (races.length) bits.push(`${races.map((r) => `the ${r.title}`).join(' and ')} stays`);
    message = `${bits.join('. ')}.`;
    watch = [...off.map((x) => row(x, 'removed')), ...(back ? [row(back, 'updated')] : [])];
    undo = [...off.map((x) => put(x)), ...(back ? [put(back)] : [])];
  } else {
    throw new ApiError('Unknown choice.', 400, false);
  }
  const updated = watch.some((w) => w.status === 'updated');
  return { message, watch, watch_said: updated ? WATCH_UPDATED : WATCH_REMOVED, undo: undo.reverse(), sessions: watch.length };
}

/** POST /app/api/not100-undo. */
export function sampleNot100Undo(): { message: string; watch_said: string } {
  return { message: 'Back as it was.', watch_said: WATCH_UPDATED };
}
