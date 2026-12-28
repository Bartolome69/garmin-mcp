// A strength session as the watch recorded it (garmin_mcp/strength_watch.py), next to what was logged here. Logged here with
// a watch running: the log's sets with the watch's heart rate and calories. On the watch only: its exercises and sets on the
// same page. No sets anywhere: its time and heart rate, and a workout to add the sets to. Where both have sets the log is
// drawn, because the watch guesses and the runner doesn't.
import type { StepItem } from '../plan/model';
import { onlyBody } from './catalogue';
import { lastOf } from './history';
import { exercisesOf } from './planned';
import { startWorkout, type PlannedExercise, type PlannedWorkout, type StrengthExercise, type Workout } from './model';
import { movementFor } from './staples';

/** What a watch measured, whatever was logged. */
export type WatchFigures = { started_at: number | null; seconds: number | null; hr: number | null; max_hr: number | null; calories: number | null };
/** One of a day's strength recordings. */
export type WatchRecording = WatchFigures & { activity_id: number | string; credit?: string };
export type WatchSet = { reps?: number; kg?: number; seconds?: number };
/** A strength activity, opened: its figures, its exercises (none for a free activity) and the plan's session it was. */
export type WatchStrength = WatchFigures & {
  exercises: { exercise: string; sets: WatchSet[] }[];
  plan: { session_id: string; title: string; steps: StepItem[] } | null;
};
export type WatchActivity = { activity_id: number | string; name: string; date?: string; when?: string; credit?: string; strength: WatchStrength };

/** The run endpoint's answer when it is a strength session, which has a page of its own; null for a run. */
export const strengthOf = (detail: unknown): WatchActivity | null => ((detail as WatchActivity | null | undefined)?.strength ? (detail as WatchActivity) : null);

/** A watch and the app are started and stopped a few minutes apart. */
const APART_MS = 5 * 60 * 1000;
/** How long a workout and a recording ran together, in ms, that few minutes allowed for; 0 or less when they didn't. */
function together(w: Workout, a: WatchFigures): number {
  if (a.started_at == null || w.endedAt == null) return 0;
  return Math.min(w.endedAt, a.started_at + (a.seconds ?? 0) * 1000) - Math.max(w.startedAt, a.started_at) + APART_MS;
}
function most<T>(list: T[], by: (x: T) => number): T | null {
  return list.reduce<T | null>((best, x) => (by(x) > Math.max(0, best ? by(best) : 0) ? x : best), null);
}

/** The recording a saved workout was done beside. */
export const recordingFor = (w: Workout, day: WatchRecording[]): WatchRecording | null => most(day, (a) => together(w, a));
/** The saved workout that is a recording's: done at the same time, or for the same session of the plan. */
export const loggedDuring = (a: WatchStrength, saved: Workout[]): Workout | null =>
  most(saved, (w) => together(w, a)) ?? saved.find((w) => !!a.plan && w.sessionId === a.plan.session_id) ?? null;

/** Heart rate and calories, those there are. */
export const watchFigures = (a: WatchFigures): { label: string; value: string }[] => [
  { label: 'Avg heart rate', value: a.hr }, { label: 'Max heart rate', value: a.max_hr }, { label: 'Calories', value: a.calories },
].flatMap((x) => (x.value == null ? [] : [{ label: x.label, value: String(x.value) }]));

/** The watch's sets as exercises to draw: one whose sets are partly counted and partly timed is two. */
function lifted(a: WatchStrength): StrengthExercise[] {
  const end = (a.started_at ?? 0) + (a.seconds ?? 0) * 1000;
  return a.exercises.flatMap((x, i) => [false, true].flatMap((timed) => {
    const sets = x.sets.filter((s) => (timed ? !s.reps && !!s.seconds : !!s.reps));
    if (!sets.length) return [];
    const m = movementFor(x.exercise, { timed }), heavy = sets.some((s) => s.kg != null);
    const id = `w${i}${timed ? 't' : ''}`;
    return [{
      ...m, ...(heavy && m.load === 'body' ? { load: 'weight' as const, equipment: null } : !heavy && !m.equipment && onlyBody(m.name) ? { load: 'body' as const, equipment: 'bodyweight' } : null),
      id, rest: null, note: null, sets: sets.map((s, n) => ({ id: `${id}s${n}`, kg: s.kg ?? null, amount: (timed ? s.seconds : s.reps)!, doneAt: end })),
    }];
  }));
}

/** The middle of a day where the runner is, for a recording that doesn't say when it began. */
const noon = (date: string): number => { const [y, m, d] = date.split('-').map(Number); return new Date(y, m - 1, d, 12).getTime(); };

/** The recording as a finished workout, so it is drawn on the same page as one logged here. It is never saved as it is. */
export function workoutOf(a: WatchActivity, today: string): Workout {
  const w = a.strength, start = w.started_at ?? noon(a.date ?? today);
  return { id: `watch-${a.activity_id}`, title: a.name, date: a.date ?? today, startedAt: start, endedAt: start + (w.seconds ?? 0) * 1000, clock: w.seconds ?? 0,
    runningSince: null, sessionId: w.plan?.session_id ?? null, defaultRest: 0, rest: null, exercises: lifted(w), feel: null };
}

const planOf = (a: WatchActivity, saved: Workout[]): PlannedExercise[] => exercisesOf(a.strength.plan?.steps ?? [], saved);
const countOf = (list: PlannedExercise[]): number => list.reduce((n, e) => n + e.sets, 0);
/** Whether the plan has more of it than the watch did: a session followed on the plan and not lapped set by set. */
export const fromPlan = (a: WatchActivity, saved: Workout[]): boolean => countOf(planOf(a, saved)) > a.strength.exercises.reduce((n, e) => n + e.sets.length, 0);

/**
 * The workout to add its sets to, already as long as the watch says it took. It holds the plan's exercises, else the ones
 * the watch recorded, ticked so that what is left is to correct them; a set with a weight nobody has given stays open, and
 * ticking it asks for one.
 */
export function addingTo(a: WatchActivity, saved: Workout[], opts: { today: string; defaultRest: number }): Workout {
  const done = workoutOf(a, opts.today), plan = fromPlan(a, saved);
  const p: PlannedWorkout = { title: done.title, sessionId: done.sessionId, exercises: plan ? planOf(a, saved) : [] };
  const w = startWorkout(p, { now: done.startedAt, date: done.date, defaultRest: opts.defaultRest, last: (m) => lastOf(saved, m) });
  const exercises = plan ? w.exercises.map((e) => ({ ...e, sets: e.sets.map((s) => (e.load !== 'body' && s.kg == null ? s : { ...s, doneAt: done.endedAt })) }))
    : done.exercises.map((e) => ({ ...e, id: `${w.id}-${e.id}`, sets: e.sets.map((s) => ({ ...s, id: `${w.id}-${s.id}` })) }));
  return { ...w, exercises, clock: done.clock, runningSince: null, past: true };
}

/** What the page to add them on says first, over the sets it starts with. */
export const ADDING_NOTE = 'Change or untick anything you did differently, then finish.';
