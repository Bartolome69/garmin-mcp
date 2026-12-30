// Strength for the sample runner: eight weeks of two workouts a week, dated from the device's own day. The sample plan
// itself has no strength in it, so the screens that need a planned session, or a workout part way through, are asked for
// by name: `?strength=mid` on a web export (the screenshots), or a test. Nothing of a runner's own is ever read here.
import { addDays } from '../../domain/format';
import type { PlanSession, PlanVM, StepItem } from '../plan/model';
import type { TodayVM } from '../today/model';
import { addExercise, editSet, exerciseFrom, finish, pause, startWorkout, tickSet, type Movement, type StrengthExercise, type Workout } from './model';
import { plannedFrom } from './planned';
import { plannedStaple, STAPLES } from './staples';
import type { StrengthData } from './store';

/** planned: today's session is strength. The rest have it too, and are: never logged before, just started, resting, rest over, near the end, left and paused, saved. */
export const SCENES = ['planned', 'first', 'started', 'mid', 'rested', 'late', 'paused', 'saved', 'rest'] as const;
export type Scene = (typeof SCENES)[number];

let forTests: Scene | null = null;
/** Tests only: the scene the sample shows; null goes back to none. */
export function setStrengthSceneForTests(scene: Scene | null): void { forTests = scene; }

let launch: string | undefined;
/** The page's query at launch (the router drops it on the first navigation). */
function query(): URLSearchParams {
  launch ??= (globalThis as { location?: { search?: string } }).location?.search ?? '';
  return new URLSearchParams(launch);
}
export function strengthScene(): Scene | null {
  if (forTests) return forTests;
  const asked = query().get('strength');
  return SCENES.find((s) => s === asked) ?? null;
}
/** `?offline=1` with sample data: the workout screen says there is no connection. */
export const sampleOffline = (): boolean => query().get('offline') === '1';

export const SAMPLE_A = 'sample-strength-a';
export const SAMPLE_B = 'sample-strength-b';

const block = (name: string, times: number, amount: string, rest: string): StepItem => ({ kind: 'repeat', times, steps: [
  { kind: 'work', name: amount, detail: name, target: { kind: 'none' } }, { kind: 'rest', name: rest, detail: 'Rest', target: { kind: 'none' } }] });

const A: StepItem[] = [
  block('Goblet squat', 3, '10 reps', '90 s'), block('Dumbbell Romanian deadlift', 3, '8 reps', '90 s'), block('Dumbbell split squat', 3, '8 reps', '90 s'),
  block('Standing calf raise', 3, '15 reps', '90 s'), block('Plank', 3, '45 s', '60 s')];
const B: StepItem[] = [
  block('Dumbbell reverse lunge', 3, '8 reps', '90 s'), block('Dumbbell step-up', 3, '8 reps', '90 s'), block('Single-leg glute bridge', 3, '12 reps', '90 s'),
  block('Dead bug', 3, '10 reps', '60 s'), block('Side plank', 2, '30 s', '60 s')];

function session(id: string, date: string, title: string, steps: StepItem[], minutes: number): PlanSession {
  return { id, date, type: 'strength', typeLabel: 'Strength', title, sub: `About ${minutes} min`, distanceKm: null, minutes, done: false, watch: null,
    detail: { meta: `About ${minutes} min`, structure: [], legend: [], steps, adjustable: false } };
}

/** The sample plan with today's session strength A, and B three days on; as it is with no scene asked for. */
export function withSampleStrength(vm: PlanVM): PlanVM {
  const scene = strengthScene();
  if (!scene || scene === 'rest') return vm;
  const put: Record<string, PlanSession> = {
    [vm.today]: session(SAMPLE_A, vm.today, 'Runner strength A', A, 35),
    [addDays(vm.today, 3)]: session(SAMPLE_B, addDays(vm.today, 3), 'Runner strength B', B, 30),
  };
  return { ...vm, weeks: vm.weeks.map((w) => ({ ...w, days: w.days.map((d) => (put[d.date] ? { ...d, sessions: [put[d.date]] } : d)) })) };
}

/** Today for the same scenes: the strength session next, or (rest) nothing planned today. */
export function withSampleStrengthToday(vm: TodayVM): TodayVM {
  const scene = strengthScene();
  if (!scene) return vm;
  if (scene === 'rest') return { ...vm, session: null, done: null, week: { ...vm.week, days: vm.week.days.map((d) => (d.today ? { ...d, type: 'rest', label: 'Rest', status: 'rest' } : d)) } };
  return { ...vm, done: null,
    session: { id: SAMPLE_A, date: vm.date, type: 'strength', typeLabel: 'Strength', title: 'Runner strength A', meta: 'Today · about 35 min', minutes: 35,
      structure: [], legend: [], watch: { state: 'not_sent', at: null } },
    week: { ...vm.week, days: vm.week.days.map((d) => (d.today ? { ...d, type: 'strength', label: 'Str', status: 'planned', runId: null } : d)) } };
}

/** What each lift was at, by how many weeks ago (0 is this week). */
const KG: Record<string, number[]> = {
  'Goblet squat': [20, 20, 20, 20, 18, 18, 16, 16], 'Romanian deadlift': [16, 16, 16, 14, 14, 14, 12, 12], 'Split squat': [10, 10, 10, 8, 8, 8, 8, 8],
  'Reverse lunge': [10, 10, 10, 8, 8, 8, 8, 8], 'Step-up': [8, 8, 8, 8, 6, 6, 6, 6],
};
const kgOf = (m: Movement, week: number): number | null => KG[m.name]?.[Math.min(week, 7)] ?? null;

/** Ticks the first `n` sets, a minute apart from `from`. */
function ticked(w: Workout, n: number, from: number): Workout {
  let out = w, i = 0;
  for (const e of w.exercises) for (const s of e.sets) if (i < n) { out = tickSet(out, e.id, s.id, from + i * 60000); i += 1; }
  return out;
}

function done(id: string, date: string, now: number, daysAgo: number, week: number, letter: 'A' | 'B', minutes: number): Workout {
  const planned = plannedFrom(session(`${id}-session`, date, `Runner strength ${letter}`, letter === 'A' ? A : B, minutes))!;
  const start = now - daysAgo * 86400000 - minutes * 60000;
  const w = startWorkout({ ...planned, exercises: planned.exercises.map((e) => ({ ...e, kg: kgOf(e, week) })) }, { now: start, date, defaultRest: 90 });
  return { ...finish(ticked(w, 99, start), start + minutes * 60000, 'right'), id };
}

const MINUTES = [34, 33, 35, 34, 36, 33, 35];
function past(today: string, now: number): Workout[] {
  const a = MINUTES.map((m, i) => done(`sample-a${i + 1}`, addDays(today, -7 * (i + 1)), now, 7 * (i + 1), i + 1, 'A', m));
  const b = [31, 29, 30].map((m, i) => done(`sample-b${i + 1}`, addDays(today, -7 * i - 4), now, 7 * i + 4, i, 'B', m));
  return [...a, ...b];
}

/** What is on the sample runner's phone, for the scene asked for. */
export function sampleStrength(today: string, now: number, scene: Scene | null = strengthScene()): Partial<StrengthData> {
  if (scene === 'first') return { saved: [] };
  const saved = past(today, now);
  if (!scene || scene === 'planned' || scene === 'rest') return { saved };
  const planned = plannedFrom(session(SAMPLE_A, today, 'Runner strength A', A, 35))!;
  const last = (m: Movement): StrengthExercise | null => saved.flatMap((w) => w.exercises).find((e) => e.name === m.name) ?? null;
  const begin = (seconds: number) => startWorkout(planned, { now: now - seconds * 1000, date: today, defaultRest: 90, last });
  const resting = (w: Workout, left: number): Workout => (w.rest ? { ...w, rest: { ...w.rest, endsAt: now + left * 1000 } } : w);
  const late = (): Workout => {
    const bridge = STAPLES.find((x) => x.name === 'Single-leg glute bridge')!;
    const w = addExercise(begin(2028), exerciseFrom(plannedStaple(bridge), last(bridge), true));
    return { ...ticked(w, 14, now - 1500000), rest: null };
  };
  const at = (w: Workout): Partial<StrengthData> => ({ saved, active: w, activeSeen: now });
  switch (scene) {
    case 'started': return at(begin(12));
    case 'mid': return at(resting(ticked(begin(760), 2, now - 200000), 54));
    case 'rested': return at(resting(ticked(begin(965), 3, now - 260000), 0));
    case 'late': return at(late());
    case 'paused': return at(pause(ticked(begin(1102), 7, now - 900000), now));
    case 'saved': {
      const w = begin(2180);
      const third = w.exercises[0];
      return { saved: [{ ...finish(ticked(editSet(w, third.id, third.sets[2].id, { kg: 22.5 }), 14, now - 2000000), now, 'right'), id: 'sample-today' }, ...saved] };
    }
  }
}
