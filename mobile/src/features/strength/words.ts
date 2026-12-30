// The logger's lines of words that need more than one workout, and the few figures round them: the same in both apps.
import { dayDate, mmss } from '../../domain/format';
import { lastOf } from './history';
import { doneCount, exercisesWords, inGroups, restWords, type PlannedExercise, type PlannedWorkout, type StrengthExercise, type Workout } from './model';
import { aboutMinutes } from './planned';

export const RESTS = [0, 30, 60, 90, 120, 180] as const;

/** A set's name for a screen reader: "Goblet squat, set 2". */
export const setName = (e: StrengthExercise, i: number): string => `${e.name}, set ${i + 1}`;

export const secondsWords = (s: number): string => (s < 60 ? `${s} ${s === 1 ? 'second' : 'seconds'}` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ''}`);

/** "06:50": when it was started, on this device's clock. */
export const startClock = (ms: number): string => { const d = new Date(ms); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

export const workoutFigures = (w: Workout, seconds: number) => [
  { label: 'Time', value: mmss(seconds) }, { label: 'Sets', value: String(doneCount(w)) },
  { label: 'Exercises', value: String(w.exercises.filter((e) => e.sets.some((s) => s.doneAt != null)).length) },
];

/** The last saved workout of the same plan session's name: "last done Mon 21 Dec", and how long it took. */
export const lastRun = (saved: Workout[], title: string): Workout | null => saved.find((w) => w.title === title && w.exercises.length) ?? null;

/** "About 35 min · 5 exercises", "About 35 min · 8 exercises, 4 supersets". */
export function aboutLine(p: PlannedWorkout, saved: Workout[], defaultRest: number): string {
  if (!p.exercises.length) return 'Strength';
  const pairs = inGroups(p.exercises).filter((g) => g.length > 1).length;
  return `About ${aboutMinutes(p, defaultRest, lastRun(saved, p.title))} min · ${exercisesWords(p.exercises.length)}${pairs ? `, ${pairs} ${pairs === 1 ? 'superset' : 'supersets'}` : ''}`;
}

/** "Weights come from last time. Rest 90 s between sets, 60 s for the plank." */
export function plannedNote(p: PlannedWorkout, saved: Workout[], defaultRest: number): string {
  const loaded = p.exercises.filter((e) => e.load !== 'body');
  const known = loaded.filter((e) => e.kg != null || lastOf(saved, e));
  const weights = !loaded.length ? null : known.length === loaded.length ? 'Weights come from last time.' : known.length ? 'Weights come from last time, where you’ve logged one.' : 'Add your weights as you go. They’re here next time.';
  const rests = new Map<number, PlannedExercise[]>();
  // In a superset, the rest that counts is the one after its last exercise.
  for (const e of inGroups(p.exercises).map((g) => g[g.length - 1])) { const s = e.rest ?? defaultRest; rests.set(s, [...(rests.get(s) ?? []), e]); }
  const [main, ...others] = [...rests].sort((a, b) => b[1].length - a[1].length);
  const lower = (t: string) => `${t.charAt(0).toLowerCase()}${t.slice(1)}`;
  const odd = others.length === 1 && others[0][1].length === 1 ? `, ${restWords(others[0][0])} for the ${lower(others[0][1][0].name)}` : others.length ? ', unless an exercise says otherwise' : '';
  return [weights, main ? `Rest ${restWords(main[0])} between sets${odd}.` : null].filter(Boolean).join(' ');
}

export const sessionLastDone = (saved: Workout[], title: string): string | null => { const w = lastRun(saved, title); return w ? `last done ${dayDate(w.date)}` : null; };

/** Three gridlines round the values: equal steps, whole or half figures. */
export function gridFor(values: number[]): number[] {
  const min = Math.min(...values), max = Math.max(...values);
  const step = [0.5, 1, 2.5, 5, 10, 20, 25, 50, 100].find((s) => Math.floor(min / s) * s + 2 * s >= max) ?? Math.ceil((max - min) / 2);
  const low = Math.max(0, Math.floor(min / step) * step);
  return [low, low + step, low + 2 * step];
}
