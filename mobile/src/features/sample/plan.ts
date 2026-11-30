// The sample runner's plan, dated from the device's own day. One generated plan (the
// engines' own output for the London persona, plan.fixture.json, written by
// scripts/domain_fixtures.py with no dates in it) is laid onto the calendar so that its last
// week is the week of the sample race. Everything the sample shows about the plan (Today,
// Plan, Block, Trends, the onboarding reveal) is read from this one object, so the weeks,
// phases, peak and predicted time can't differ between screens.
import { addDays, dayDate, DAYS, parseDate } from '../../domain/format';
import { daysBetween, mondayOf } from '../../data/today';
import type { Basis } from '../plan/model';
import type { PlanSummary } from '../plan/summary';
import type { StructurePart } from '../today/model';
import type { WorkoutV1 } from '../../domain/workout';
import FIXTURE from './plan.fixture.json';
import { sampleRace, type SampleRace } from './race';

export type SampleRow = {
  dow: number; type: 'easy' | 'tempo' | 'intervals' | 'long' | 'race'; typeLabel: string; title: string; km: number; minutes: number;
  pace: [number, number] | null; sub: string; structure: StructurePart[]; legend: string[]; workout: WorkoutV1; received: WorkoutV1;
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
  summary: Omit<PlanSummary, 'id' | 'raceDate' | 'raceDay' | 'start' | 'startLabel' | 'currentWeek' | 'phases'> & { phases: { name: string; from: number; to: number }[] };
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

/** The sample plan on `today`: week 1 is 19 weeks before the race's own week. */
export function samplePlan(today: string): SamplePlan {
  const race = sampleRace(today);
  const total = CASES.weeks.length;
  const start = addDays(mondayOf(race.date), -7 * (total - 1));
  const weeks: SampleWeek[] = CASES.weeks.map((w, i) => {
    const monday = addDays(start, 7 * i);
    return { ...w, start: monday, rows: w.rows.map((r) => ({ ...r, date: addDays(monday, r.dow) })) };
  });
  const k = Math.floor(daysBetween(start, mondayOf(today)) / 7) + 1;
  const s = CASES.summary;
  const summary: PlanSummary = {
    ...s,
    id: `sample-${race.date}`,
    name: race.name,
    raceDate: race.date,
    raceDay: dayDate(race.date),
    start,
    startLabel: dayDate(start),
    currentWeek: k >= 1 && k <= total ? k : 0,
    phases: s.phases.map((p) => ({ ...p, starts: addDays(start, 7 * (p.from - 1)) })),
  };
  // The 10K the paces come from was run six weeks before the week the sample's data was made.
  const basis: Basis = { raceKm: CASES.basis.raceKm, raceSeconds: CASES.basis.raceSeconds, raceDate: addDays(mondayOf(today), -42) };
  return { race, today, start, summary, weeks, basis, easy: CASES.basis.easy, answers: CASES.answers };
}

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
