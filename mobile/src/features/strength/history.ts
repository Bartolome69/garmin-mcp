// Looking back over saved workouts: an exercise's best set and heaviest set by session, the exercises done, and Progress's
// Strength card. Saved workouts come newest first and hold only ticked sets.
import { addDays, shortDate } from '../../domain/format';
import { mondayOf } from '../../data/today';
import type { PlanVM } from '../plan/model';
import { doneCount, minutesOf, movementKey, schemeText, setText, type Movement, type StrengthExercise, type StrengthSet, type Workout } from './model';
import { fromKg, type WeightUnit } from './weight';

export type Session = { workout: Workout; exercise: StrengthExercise };

/** Every saved session of an exercise, newest first. */
export function sessionsOf(saved: Workout[], key: string): Session[] {
  return saved.flatMap((workout) => workout.exercises.filter((e) => movementKey(e) === key).map((exercise) => ({ workout, exercise })));
}
export const lastOf = (saved: Workout[], m: Pick<Movement, 'name' | 'equipment'>): StrengthExercise | null => sessionsOf(saved, movementKey(m))[0]?.exercise ?? null;

/** Heavier wins, then more reps (or a longer hold). Of two the same, the first given stays. */
const better = (a: StrengthSet, b: StrengthSet): boolean => ((a.kg ?? 0) !== (b.kg ?? 0) ? (a.kg ?? 0) > (b.kg ?? 0) : a.amount > b.amount);
export const topSet = (sets: StrengthSet[]): StrengthSet | null => sets.reduce<StrengthSet | null>((best, s) => (!best || better(s, best) ? s : best), null);

export type History = {
  movement: Movement;
  best: { set: StrengthSet; date: string };
  /** The top set of each session, oldest first: kg, or reps or seconds for bodyweight and holds. */
  points: { date: string; value: number }[];
  /** What the points count. */
  counts: 'weight' | 'reps' | 'time';
  sessions: Session[];
};

export function historyOf(saved: Workout[], key: string): History | null {
  const sessions = sessionsOf(saved, key);
  if (!sessions.length) return null;
  const movement = sessions[0].exercise;
  let best: History['best'] | null = null;
  for (const { workout, exercise } of sessions) {
    const set = topSet(exercise.sets);
    if (set && (!best || better(set, best.set))) best = { set, date: workout.date };
  }
  const weighted = sessions.some((s) => s.exercise.sets.some((x) => x.kg != null));
  const points = [...sessions].reverse().flatMap(({ workout, exercise }) => {
    const set = topSet(exercise.sets);
    const value = set ? (weighted ? set.kg : set.amount) : null;
    return value == null ? [] : [{ date: workout.date, value }];
  });
  return best ? { movement, best, points, counts: weighted ? 'weight' : movement.measure, sessions } : null;
}

/** The exercises done, the one done last first. */
export function exercisesDone(saved: Workout[]): { key: string; movement: Movement; last: Session }[] {
  const seen = new Map<string, { key: string; movement: Movement; last: Session }>();
  for (const workout of saved) for (const exercise of workout.exercises) {
    const key = movementKey(exercise);
    if (!seen.has(key)) seen.set(key, { key, movement: exercise, last: { workout, exercise } });
  }
  return [...seen.values()];
}

/** "Best 22.5 kg × 10 · 28 Dec", "Longest 0:50 · 14 Dec". */
export function bestLine(h: History, unit: WeightUnit): string {
  return `${h.counts === 'time' ? 'Longest' : 'Best'} ${setText(h.movement, h.best.set, unit)} · ${shortDate(h.best.date)}`;
}

/** "Last: 3 × 12 each side · 21 Dec". */
export function lastLine(s: Session): string {
  const top = topSet(s.exercise.sets);
  return `Last: ${schemeText(s.exercise, s.exercise.sets.length, top?.amount ?? 0)} · ${shortDate(s.workout.date)}`;
}

export type StrengthCard = {
  headline: string;
  week: string;                 // "1 of 2", or "1"
  avgMinutes: number;
  sets: number;
  recent: Workout[];
};

/**
 * Progress's card: the last four weeks (this one and the three before it). Planned sessions are counted only where the
 * plan on this phone holds the whole of those weeks; otherwise the headline says how many workouts there were.
 */
export function strengthCard(saved: Workout[], plan: Pick<PlanVM, 'weeks'> | null, today: string, unit: WeightUnit): StrengthCard | null {
  if (!saved.length) return null;
  const monday = mondayOf(today), from = addDays(monday, -21);
  const lately = saved.filter((w) => w.date >= from && w.date <= today);
  const planned = (start: string, end: string) => (plan?.weeks ?? []).flatMap((w) => w.days).flatMap((d) => d.sessions)
    .filter((s) => s.type === 'strength' && s.date >= start && s.date <= end);
  const isDone = (s: { id: string; done: boolean }) => s.done || saved.some((w) => w.sessionId === s.id);
  const held = [0, 7, 14, 21].every((n) => plan?.weeks.some((w) => w.start === addDays(from, n) && w.days.length));
  // Today's counts once it is done: until then it is still to come, not missed.
  const due = held ? planned(from, today).filter((s) => s.date < today || isDone(s)) : [];
  const count = due.length ? `${due.filter(isDone).length} of ${due.length} planned strength sessions done.`
    : `${lately.length} strength ${lately.length === 1 ? 'workout' : 'workouts'} in 4 weeks.`;
  const thisWeek = planned(monday, addDays(monday, 6));
  const loose = lately.filter((w) => w.date >= monday).length;
  const risen = biggestRise(lately, unit);
  return {
    headline: [count, risen ? `${risen.name} is up ${risen.by}.` : null].filter(Boolean).join(' '),
    week: thisWeek.length ? `${thisWeek.filter(isDone).length} of ${thisWeek.length}` : String(loose),
    avgMinutes: lately.length ? Math.round(lately.reduce((n, w) => n + minutesOf(w), 0) / lately.length) : 0,
    sets: lately.reduce((n, w) => n + doneCount(w), 0),
    recent: saved.slice(0, 3),
  };
}

/** The exercise whose heaviest set rose most between its first and last session of these workouts. */
function biggestRise(workouts: Workout[], unit: WeightUnit): { name: string; by: string } | null {
  let top: { name: string; by: string; kg: number } | null = null;
  for (const { key, movement } of exercisesDone(workouts)) {
    const h = historyOf(workouts, key);
    if (!h || h.counts !== 'weight' || h.points.length < 2) continue;
    const first = h.points[0].value, last = h.points[h.points.length - 1].value, kg = last - first;
    if (kg <= 0 || (top && kg <= top.kg)) continue;
    // Worked out in the unit read, so the figures on the chart give the same difference.
    top = { name: movement.name, kg, by: `${Math.round((fromKg(last, unit) - fromKg(first, unit)) * 100) / 100} ${unit}${movement.load === 'each' ? ' each' : ''}` };
  }
  return top;
}
