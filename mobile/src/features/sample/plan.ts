// The sample runner's plan, dated from the device's own day. One generated plan (the
// engines' own output for the London persona, plan.fixture.json, written by
// scripts/domain_fixtures.py with no dates in it) is laid onto the calendar so that its last
// week is the week of the sample race. Everything the sample shows about the plan (Today,
// Plan, Block, Trends, the onboarding reveal) is read from this one object, so the weeks,
// phases, peak and predicted time can't differ between screens.
import { addDays, dayDate, DAYS, finishTime, parseDate, shortDate } from '../../domain/format';
import { daysBetween, mondayOf } from '../../data/today';
import type { Basis } from '../plan/model';
import { buildFrame } from '../plan/planModel';
import FRAMES from '../plan/planFrames.fixture.json';
import type { PlanSummary } from '../plan/summary';
import type { StructurePart } from '../today/model';
import type { WorkoutV1 } from '../../domain/workout';
import FIXTURE from './plan.fixture.json';
import { sampleRace, type SampleRace } from './race';

/** How many weeks the sample plan runs: the engine's own 20, or a 12-, 25- or 26-week plan (fixture mode, for tests and screenshots). 26 is the longest plan Daash makes. */
export type SampleLength = 12 | 20 | 25 | 26;
const LENGTHS: SampleLength[] = [12, 20, 25, 26];
let lengthForTests: SampleLength | null = null;
/** Tests only: the sample plan's length; null goes back to the switch. */
export function setSampleLengthForTests(n: SampleLength | null): void { lengthForTests = n; }

/**
 * The sample plan's length. Switches, for the fixture build only: `EXPO_PUBLIC_DAASH_SAMPLE_WEEKS` (read when the
 * app is exported) and, in a browser, `?weeks=25` on the page's address (read each time). Anything but 12, 20, 25 or
 * 26 is the default 20. Sample data only: real data never reads this.
 */
export function sampleLength(): SampleLength {
  if (lengthForTests) return lengthForTests;
  const query = (globalThis as { location?: { search?: string } }).location?.search ?? '';
  const asked = Number(new URLSearchParams(query).get('weeks') ?? process.env.EXPO_PUBLIC_DAASH_SAMPLE_WEEKS);
  return LENGTHS.find((n) => n === asked) ?? 20;
}

/**
 * Whose plan the sample is: Daash's own (the default), or a Garmin-led plan whose workouts name no phase: `?plan=garmin` (every
 * week's distance read) or `?plan=garmin-unread` (the last six weeks not read: no distance for them). Fixture mode only, for
 * the Block and Week checks of a plan with no phase (the frame cases `gnp` and `gnpu`); real data never reads this.
 */
export type SampleFlavour = 'daash' | 'garmin' | 'garmin-unread';
let flavourForTests: SampleFlavour | null = null;
/** Tests only: the sample plan's flavour; null goes back to the switch. */
export function setSampleFlavourForTests(f: SampleFlavour | null): void { flavourForTests = f; }
export function sampleFlavour(): SampleFlavour {
  if (flavourForTests) return flavourForTests;
  const query = (globalThis as { location?: { search?: string } }).location?.search ?? '';
  const asked = new URLSearchParams(query).get('plan') ?? process.env.EXPO_PUBLIC_DAASH_SAMPLE_PLAN;
  return asked === 'garmin' || asked === 'garmin-unread' ? asked : 'daash';
}
/** How many weeks a Garmin-led sample leaves unread (no distance) in `garmin-unread`. */
export const UNREAD_WEEKS = 6;

type FrameCase = { key: string; plan: { calendar: { n: number; phase: string | null }[] } };
const FRAME_CASES = (FRAMES as unknown as { cases: { cases: FrameCase[] } }).cases.cases;

export type SampleRow = {
  dow: number; type: 'easy' | 'tempo' | 'intervals' | 'long' | 'race'; typeLabel: string; title: string; km: number; minutes: number;
  pace: [number, number] | null; sub: string; structure: StructurePart[]; legend: string[]; workout: WorkoutV1; received: WorkoutV1;
  /** What the run is for, as the server words it. */
  purpose?: { kind: string; head: string; text: string } | null;
};
export type SampleWeek = {
  n: number; phase: string; km: number; target: number; recovery: boolean; load: number; low: number; high: number;
  /** The Monday of the week. */
  start: string;
  rows: (SampleRow & { date: string })[];
};
type Fixture = {
  race: { name: string; date: string; km: number; target: string };
  basis: { raceKm: number; raceSeconds: number; raceDate: string; easy: [number, number]; assumed: boolean };
  answers: { avg_km: number; longest_km: number; days: number; level: string };
  summary: Pick<PlanSummary, 'name' | 'predicted' | 'predictedSeconds' | 'target' | 'targetSeconds' | 'basis'>;
  weeks: (Omit<SampleWeek, 'start' | 'rows'> & { rows: SampleRow[] })[];
  leadIn: Record<string, { dow: number; type: SampleRow['type']; typeLabel: string; title: string; distanceKm: number; sub: string; workout: WorkoutV1 }[]>;
};
const CASES = (FIXTURE as unknown as { cases: Fixture }).cases;

export type SamplePlan = {
  race: SampleRace;
  today: string;
  /** The Monday of week 1. */
  start: string;
  summary: PlanSummary;
  weeks: SampleWeek[];
  basis: Basis;
  easy: [number, number];
  answers: Fixture['answers'];
};

/** The engine's week (an index into its weeks) that stands for week `at` (an index) of a plan of another length: the same place in the same phase. */
function sourceWeek(calendar: { phase: string | null }[], at: number): number {
  const phase = calendar[at].phase;
  const pool = CASES.weeks.flatMap((w, i) => (w.phase === phase ? [i] : []));
  if (!pool.length) return Math.max(0, Math.min(CASES.weeks.length - 1, at));
  const first = calendar.findIndex((c) => c.phase === phase);
  const last = calendar.length - 1 - [...calendar].reverse().findIndex((c) => c.phase === phase);
  return pool[last === first ? pool.length - 1 : Math.round(((at - first) / (last - first)) * (pool.length - 1))];
}

type SetUp = { from: string; race: SampleRace; weeks?: SampleLength };
// The plan a sample runner was given in onboarding, so that Today, Plan, Block, Trends and the reveal stay one
// plan after it: its remaining weeks, from next Monday. Nothing is written to the phone in sample mode, so it
// lives as long as the app does; null is the sample's own plan (mid-plan, the demo's day).
let setUp: SetUp | null = null;

/**
 * The sample plan on `today`: week 1 is 19 weeks before the race's own week (11 or 24 for the 12- and 25-week
 * switch, sampleLength), unless the runner was given a plan in onboarding (setUpSamplePlan), then the one they were given.
 * The weeks, phases, peak and race week are the plan frame's (plan/planModel.ts buildFrame, the twin of the
 * server's): one phase and one distance per week, and everything else worked out from those.
 *
 * `from` (a Monday) is for a plan being made now, in onboarding: a plan that has already started
 * by then keeps only the weeks from `from` on, renumbered, with the phases, start and first week's
 * distance read from what is left, so week 1 is never a week that has passed. Everything else
 * (the race, the peak, the predicted time, the dates of every session) is the same plan's.
 * `race` is for the next year's race, when too little of this year's is left to plan.
 */
export function samplePlan(today: string, opts: Partial<SetUp> = {}): SamplePlan {
  const given = opts.from || opts.race ? opts : setUp ?? {};
  const race = given.race ?? sampleRace(today);
  const length = opts.weeks ?? given.weeks ?? sampleLength();
  const frameCase = FRAME_CASES.find((c) => c.key === `w${length}`)!;
  const full = addDays(mondayOf(race.date), -7 * (length - 1));
  const dropped = given.from && given.from > full ? Math.round(daysBetween(full, given.from) / 7) : 0;
  const start = addDays(full, 7 * dropped);
  // The sessions of a week come from the engine's 20 weeks, phase by phase: a week of Build takes a week of the engine's
  // Build, the same way through the phase (its first week for the first, its last for the last), so a 12- or a 25-week
  // plan rises from Base through Build to Peak and falls in Taper like the engine's own, never a Base of peak weeks. A
  // week's phase is the plan frame case's for this length.
  const calendar = frameCase.plan.calendar;
  const weeks: SampleWeek[] = Array.from({ length: length - dropped }, (_, i) => {
    const at = i + dropped;
    const source = CASES.weeks[sourceWeek(calendar, at)];
    const monday = addDays(start, 7 * i);
    return { ...source, n: i + 1, phase: frameCase.plan.calendar[at].phase ?? source.phase, start: monday, rows: source.rows.map((r) => ({ ...r, date: addDays(monday, r.dow) })) };
  });
  const k = Math.floor(daysBetween(start, mondayOf(today)) / 7) + 1;
  const flavour = sampleFlavour();
  // A Garmin-led plan names no phase: its weeks carry none, and a week not read has no distance (the plan frame's own rule).
  const phases = flavour === 'daash' ? weeks.map((w) => w.phase) : weeks.map(() => null);
  const km = weeks.map((w, i) => (flavour === 'garmin-unread' && i >= weeks.length - UNREAD_WEEKS ? null : Math.round(w.km)));
  const frame = buildFrame({ start, phases, km, raceDate: race.date });
  const summary: PlanSummary = {
    ...CASES.summary,
    ...(flavour === 'daash' ? {} : { predicted: null, predictedSeconds: null, target: null, targetSeconds: null, basis: null, source: 'garmin' as const }),
    ...frame,
    id: flavour === 'daash' ? `sample-${race.date}` : 'garmin:LM',
    name: race.name,
    // Only a Garmin plan's summary carries its race's distance (native.py's Garmin branch); a stored plan's is read from its name.
    ...(flavour === 'daash' ? {} : { raceKm: Math.round(race.km * 10) / 10 }),
    raceDate: race.date,
    raceDay: dayDate(race.date),
    start,
    startLabel: dayDate(start),
    currentWeek: k >= 1 && k <= weeks.length ? k : 0,
  };
  // The 10K the paces come from was run six weeks before the week the sample's data was made.
  const basis: Basis = { raceKm: CASES.basis.raceKm, raceSeconds: CASES.basis.raceSeconds, raceDate: addDays(mondayOf(today), -42) };
  return { race, today, start, summary: blockExtras(summary), weeks, basis, easy: CASES.basis.easy, answers: CASES.answers };
}

/** What run each week varies a little around the plan (synthetic: no real runner's weeks). */
const RUN_SHARE = [0.94, 1, 0.9, 1.04];

/**
 * The typed optional fields Plan · Block draws that no server sends yet (plan/summary.ts), filled with invented values so the
 * sample shows them: km run in the weeks before the window the app holds (the window's own weeks are summed from their
 * sessions), one week that was planned higher before it changed, a tune-up race, a Garmin prediction (with a note on its age) and
 * the longest run.
 * The plan frame (weeks, phases, km, peak, race week) is untouched.
 */
export function blockExtras(s: PlanSummary): PlanSummary {
  if (!s.calendar) return s;
  const window = s.currentWeek > 0 ? s.currentWeek - 1 : 0;
  const tuneUp = s.currentWeek > 0 && s.currentWeek + 2 < (s.raceWeek ?? s.weeks) ? s.calendar[s.currentWeek + 1] : null;
  return {
    ...s,
    calendar: s.calendar.map((w) => ({
      ...w,
      ...(w.n < window && w.km != null ? { runKm: Math.round(w.km * RUN_SHARE[w.n % RUN_SHARE.length]) } : {}),
      ...(w.n === window - 1 && w.km != null ? { plannedWas: w.km + 6 } : {}),
    })),
    ...(tuneUp ? { races: [{ name: 'Half', date: addDays(tuneUp.start, 5) }] } : {}),
    // Garmin's prediction, and its (invented) reason for being out of date: no race in the ten weeks before the plan began.
    ...(s.currentWeek > 0 && s.predictedSeconds != null
      ? { garminPrediction: finishTime(s.predictedSeconds + 90), garminNote: `no race since ${shortDate(addDays(s.start, -70)).split(' ')[1]}` } : {}),
    ...(s.currentWeek > 1 ? { longestRunKm: Math.round(Math.max(...s.calendar.slice(0, s.currentWeek).map((w) => w.km ?? 0)) * 3.2) / 10 } : {}),
  };
}

/** Fewer weeks than this to the race and onboarding plans for the next one. */
export const MIN_PLAN_WEEKS = 8;

/** Where a plan made on `today` starts (next Monday) and for which race. */
function onboardingChoice(today: string): SetUp {
  const from = addDays(mondayOf(today), 7);
  let race = sampleRace(today);
  if (daysBetween(from, mondayOf(race.date)) / 7 + 1 < MIN_PLAN_WEEKS) race = sampleRace(addDays(race.date, 1));
  return { from, race };
}

/**
 * The plan a runner who sets up on `today` is given: it starts next Monday and runs to the race.
 * With the whole plan still ahead that is the sample plan itself; once it has begun, its remaining
 * weeks; with too few left (the race is close), the next year's race.
 */
export const onboardingPlan = (today: string): SamplePlan => samplePlan(today, onboardingChoice(today));

/** The runner took the plan onboarding showed: from now on the sample is that plan. */
export function setUpSamplePlan(today: string): void { setUp = onboardingChoice(today); }

/** Back to the sample's own plan ("Reset to new user", and between tests). */
export function clearSamplePlan(): void { setUp = null; }

/** The sample week a day falls in, or null before week 1 and after the last. */
export function weekAt(plan: SamplePlan, date: string): SampleWeek | null {
  return plan.weeks.find((w) => w.start <= date && date <= addDays(w.start, 6)) ?? null;
}

/** The planned row on a day, or null (a rest day, or outside the plan). */
export function rowAt(plan: SamplePlan, date: string): (SampleRow & { date: string }) | null {
  return weekAt(plan, date)?.rows.find((r) => r.date === date) ?? null;
}

/** A week's kilometres, the one number Today, the Week tab and Block all show for it. */
export const weekKm = (w: SampleWeek): number => Math.round(w.km);

export type FillSession = {
  id: string; date: string; dow: string; day: number; type: SampleRow['type']; typeLabel: string; title: string;
  distanceKm: number; sub: string; workout: WorkoutV1;
};

/**
 * What this week could hold until the plan starts: week 1's own days from today on, harder
 * sessions as easy runs (the plan's own lead-in, plan.fixture.json). Empty when the plan has started.
 */
export function sampleFill(plan: SamplePlan): FillSession[] {
  if (plan.start <= mondayOf(plan.today)) return [];
  const weekday = (daysBetween(mondayOf(plan.today), plan.today));
  return (CASES.leadIn[String(weekday)] ?? []).map((r) => {
    const date = addDays(mondayOf(plan.today), r.dow);
    return {
      id: `fill-${date}`, date, dow: DAYS[r.dow].toUpperCase(), day: parseDate(date).d, type: r.type, typeLabel: r.typeLabel,
      title: r.title, distanceKm: r.distanceKm, sub: r.sub, workout: r.workout,
    };
  });
}
