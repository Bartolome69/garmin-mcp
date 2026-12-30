// A strength workout as the phone keeps it: a workout holds exercises, an exercise holds sets. Everything here is pure
// (a workout in, a workout out), so the screens, the store and the tests share one set of rules:
//   - a set's numbers are filled in before it is done (last time's, else the plan's) and ticking logs them as shown;
//   - ticking starts the exercise's rest; unticking the set that started it stops it;
//   - times are moments, not counters: the clock and the rest are worked out from when they started or end, so both
//     are right after the app was in the background or killed.
import { dayDate, mmss } from '../../domain/format';
import { weightText, type WeightUnit } from './weight';

/** What the weight column holds: one weight, one in each hand, the body, or nothing (a hold). */
export type Load = 'weight' | 'each' | 'body';
/** What a set counts: reps or seconds. */
export type Measure = 'reps' | 'time';

/** An exercise's own facts, the same in a workout, in the list to add from and in its history. */
export type Movement = {
  name: string;                  // "Goblet squat"
  equipment: string | null;      // "dumbbell", in brackets after the name; null when nothing says
  load: Load;
  measure: Measure;
  /** Counted for each side (single-leg work). */
  perSide: boolean;
};

export type StrengthSet = {
  id: string;
  /** kg (each hand's, for a pair); null: bodyweight, or not known yet. */
  kg: number | null;
  /** Reps, or seconds for a hold. */
  amount: number;
  /** When it was ticked (ms); null until then. */
  doneAt: number | null;
};

export type StrengthExercise = Movement & {
  id: string;
  sets: StrengthSet[];
  /** Seconds; null takes the workout's default. */
  rest: number | null;
  note: string | null;
  /** Added during the workout, not from the plan or a repeated workout. */
  added?: boolean;
  /** Shared by exercises the plan has done in turn, a set of each. It holds while they are next to each other (`supersetOf`). */
  superset?: string;
};

export type Rest = { endsAt: number; total: number; exerciseId: string; setId: string };
export type Feel = 'easy' | 'right' | 'hard';

export type Workout = {
  id: string;
  title: string;
  /** The day it counts on (YYYY-MM-DD). */
  date: string;
  startedAt: number;
  /** Null while it is in progress. */
  endedAt: number | null;
  /** Seconds on the clock before `runningSince`. */
  clock: number;
  /** When the clock was last started; null while paused and once saved. */
  runningSince: number | null;
  /** The plan's session it is for. */
  sessionId: string | null;
  defaultRest: number;
  rest: Rest | null;
  exercises: StrengthExercise[];
  feel: Feel | null;
  /** Its sets are being added after it was done (a watch timed it): the clock stands still and nothing rests. Gone once saved. */
  past?: boolean;
};

/** An exercise as a plan or a past workout asks for it: what to do, before there is a set to tick. */
export type PlannedExercise = Movement & {
  sets: number; amount: number; kg: number | null; rest: number | null; note: string | null; superset?: string;
  /** Each set's own count, where they aren't all `amount`. */
  amounts?: number[];
};
export type PlannedWorkout = { title: string; sessionId: string | null; exercises: PlannedExercise[] };

export const DEFAULT_REST = 90;
export const REST_STEP = 15;
export const NEW_TITLE = 'Strength workout';
/** Left for longer than this, the clock stops at the moment it was left: a workout forgotten overnight isn't nine hours long. */
export const AWAY_PAUSE_MS = 30 * 60 * 1000;

let count = 0;
/** An id no other set, exercise or workout on this phone has. */
export const newId = (prefix: string): string => `${prefix}${Date.now().toString(36)}${(count += 1).toString(36)}${Math.random().toString(36).slice(2, 6)}`;

/** The same movement across workouts: its name and equipment, whatever their case. */
export const movementKey = (m: Pick<Movement, 'name' | 'equipment'>): string => `${m.name.trim().toLowerCase()}|${(m.equipment ?? '').trim().toLowerCase()}`;

// -- reading a workout ----------------------------------------------------------------------------------------------

export const isDone = (s: StrengthSet): boolean => s.doneAt != null;
export const allSets = (w: Workout): StrengthSet[] => w.exercises.flatMap((e) => e.sets);
export const doneCount = (w: Workout): number => allSets(w).filter(isDone).length;

/** Seconds on the clock at `now`. */
export function elapsed(w: Workout, now: number): number {
  return Math.max(0, Math.floor(w.clock + (w.runningSince == null ? 0 : (now - w.runningSince) / 1000)));
}

export const restFor = (w: Workout, e: StrengthExercise): number => e.rest ?? w.defaultRest;
/** Whole seconds of rest left (0 once it is over); null with no rest. */
export const restLeft = (w: Workout, now: number): number | null => (w.rest ? Math.max(0, Math.ceil((w.rest.endsAt - now) / 1000)) : null);

/** The exercises done in turn with the one at `i`, itself included, in order; only itself when it is on its own. */
export function supersetOf<T extends { superset?: string }>(list: T[], i: number): T[] {
  const id = list[i]?.superset;
  if (!id) return list.slice(i, i + 1);
  let from = i, to = i + 1;
  while (from > 0 && list[from - 1].superset === id) from -= 1;
  while (to < list.length && list[to].superset === id) to += 1;
  return list.slice(from, to);
}
/** A list as its exercises on their own and its supersets, in order. */
export function inGroups<T extends { superset?: string }>(list: T[]): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < list.length; i += out[out.length - 1].length) out.push(supersetOf(list, i));
  return out;
}
/** "Superset with Pull up": the line on an exercise's card; null when it is on its own. */
export function supersetWords(w: Workout, e: StrengthExercise): string | null {
  const others = supersetOf(w.exercises, w.exercises.indexOf(e)).filter((x) => x !== e);
  return others.length ? `Superset with ${others.map((x) => x.name).join(', ')}` : null;
}

/**
 * The set to do next: after the one ticked last, the next open one in the same exercise, else the first open one in the
 * workout. So a runner who does exercise 3 first is pointed at its next set and not back at exercise 1. That goes for a
 * superset too: the runner takes its exercises in turn themselves, and the list doesn't move under them.
 */
export function currentSet(w: Workout): { exercise: StrengthExercise; set: StrengthSet; index: number } | null {
  let last: StrengthExercise | null = null, at = -1;
  for (const e of w.exercises) for (const s of e.sets) if (s.doneAt != null && s.doneAt > at) { at = s.doneAt; last = e; }
  for (const e of last ? [last, ...w.exercises] : w.exercises) {
    const index = e.sets.findIndex((s) => !isDone(s));
    if (index >= 0) return { exercise: e, set: e.sets[index], index };
  }
  return null;
}

// -- changing one ---------------------------------------------------------------------------------------------------

const onExercise = (w: Workout, id: string, f: (e: StrengthExercise) => StrengthExercise): Workout =>
  ({ ...w, exercises: w.exercises.map((e) => (e.id === id ? f(e) : e)) });

/** Any change to the workout starts a paused clock again: they are back at it. */
export const run = (w: Workout, now: number): Workout => (w.runningSince == null && w.endedAt == null && !w.past ? { ...w, runningSince: now } : w);

/** Stops the clock at `at`, keeping what is on it. */
export const pause = (w: Workout, at: number): Workout =>
  (w.runningSince == null ? w : { ...w, clock: elapsed(w, Math.max(at, w.runningSince)), runningSince: null, rest: null });

export function tickSet(w: Workout, exerciseId: string, setId: string, now: number): Workout {
  const e = w.exercises.find((x) => x.id === exerciseId);
  const s = e?.sets.find((x) => x.id === setId);
  if (!e || !s || isDone(s)) return w;
  const next = onExercise(run(w, now), exerciseId, (x) => ({ ...x, sets: x.sets.map((y) => (y.id === setId ? { ...y, doneAt: now } : y)) }));
  // Nothing left to rest for after the last set.
  const total = restFor(w, e);
  return { ...next, rest: !w.past && currentSet(next) && total > 0 ? { endsAt: now + total * 1000, total, exerciseId, setId } : null };
}

export function untickSet(w: Workout, exerciseId: string, setId: string): Workout {
  const next = onExercise(w, exerciseId, (e) => ({ ...e, sets: e.sets.map((s) => (s.id === setId ? { ...s, doneAt: null } : s)) }));
  return w.rest?.setId === setId ? { ...next, rest: null } : next;
}

/**
 * A set's weight or count, typed. A new weight carries to the open sets after it that had the same one (or none): three
 * sets at a new weight are typed once. Reps are the set's own.
 */
export function editSet(w: Workout, exerciseId: string, setId: string, change: { kg?: number | null; amount?: number }): Workout {
  return onExercise(w, exerciseId, (e) => {
    const at = e.sets.findIndex((s) => s.id === setId);
    if (at < 0) return e;
    const was = e.sets[at].kg;
    return { ...e, sets: e.sets.map((s, i) => {
      if (i === at) return { ...s, ...change };
      if (i > at && change.kg !== undefined && !isDone(s) && (s.kg === was || s.kg == null)) return { ...s, kg: change.kg };
      return s;
    }) };
  });
}

/** One more set, the same as the last. */
export function addSet(w: Workout, exerciseId: string): Workout {
  return onExercise(w, exerciseId, (e) => {
    const last = e.sets[e.sets.length - 1];
    return { ...e, sets: [...e.sets, { id: newId('s'), kg: last?.kg ?? null, amount: last?.amount ?? (e.measure === 'time' ? 30 : 10), doneAt: null }] };
  });
}

/** Takes a set out; an exercise's only set stays (Remove exercise takes the lot). */
export function removeSet(w: Workout, exerciseId: string, setId: string): Workout {
  const next = onExercise(w, exerciseId, (e) => (e.sets.length > 1 ? { ...e, sets: e.sets.filter((s) => s.id !== setId) } : e));
  return w.rest?.setId === setId ? { ...next, rest: null } : next;
}

export function exerciseFrom(p: PlannedExercise, last: StrengthExercise | null, added = false): StrengthExercise {
  const { sets, amount, amounts, kg, rest, note, ...movement } = p;
  const past = last?.sets ?? [];
  return {
    ...movement, id: newId('e'), rest, note, ...(added ? { added } : null),
    // Last time's numbers, set for set; a set it didn't have takes its last one. The plan's own count of sets stands.
    sets: Array.from({ length: sets }, (_, i) => {
      const s = past[Math.min(i, past.length - 1)];
      return { id: newId('s'), kg: movement.load === 'body' ? null : s?.kg ?? kg, amount: s && last!.measure === p.measure ? s.amount : amounts?.[i] ?? amount, doneAt: null };
    }),
  };
}

export const addExercise = (w: Workout, e: StrengthExercise): Workout => ({ ...w, exercises: [...w.exercises, e] });

export function removeExercise(w: Workout, id: string): Workout {
  return { ...w, exercises: w.exercises.filter((e) => e.id !== id), rest: w.rest?.exerciseId === id ? null : w.rest };
}

/** Another exercise in its place. Sets already ticked were done with the old one, so it stays with those and the new one follows it. */
export function swapExercise(w: Workout, id: string, to: StrengthExercise): Workout {
  return { ...w, exercises: w.exercises.flatMap((e) => {
    if (e.id !== id) return [e];
    const done = e.sets.filter(isDone), now = e.superset ? { ...to, superset: e.superset } : to;
    return done.length ? [{ ...e, sets: done }, now] : [now];
  }), rest: w.rest?.exerciseId === id ? null : w.rest };
}

/** Puts an exercise at a place in the list, the others closing up behind it. */
export function placeExercise(w: Workout, id: string, to: number): Workout {
  const from = w.exercises.findIndex((e) => e.id === id);
  if (from < 0 || to < 0 || to >= w.exercises.length || to === from) return w;
  const exercises = w.exercises.filter((e) => e.id !== id);
  exercises.splice(to, 0, w.exercises[from]);
  return { ...w, exercises };
}
/** One place up (-1) or down (+1): the same move without dragging. */
export const moveExercise = (w: Workout, id: string, by: -1 | 1): Workout => placeExercise(w, id, w.exercises.findIndex((e) => e.id === id) + by);
/** Where a row dragged `dy` from place `from` would land: it takes a neighbour's place once it is half over it. */
export function dropIndex(heights: number[], from: number, dy: number): number {
  let to = from, left = Math.abs(dy);
  const step = dy < 0 ? -1 : 1;
  while (heights[to + step] !== undefined && left > heights[to + step] / 2) { to += step; left -= heights[to]; }
  return to;
}

/**
 * What an exercise is done with, changed: a calf raise with dumbbells instead of the body alone. Open sets take the last
 * weights lifted that way (`last`), or wait for one. Ticked sets change with it, except that a weight already lifted is
 * never thrown away: going to bodyweight, those sets stay as they were, as an exercise of their own above it.
 */
export function setEquipment(w: Workout, id: string, kit: Pick<Movement, 'equipment' | 'load'>, last: StrengthExercise | null): Workout {
  const e = w.exercises.find((x) => x.id === id);
  if (!e || (e.equipment === kit.equipment && e.load === kit.load)) return w;
  const { equipment, load } = kit;
  if (load === 'body' && e.sets.some((s) => isDone(s) && s.kg != null)) {
    const open = e.sets.filter((s) => !isDone(s));
    return open.length ? swapExercise(w, id, { ...e, id: newId('e'), equipment, load, sets: open.map((s) => ({ ...s, kg: null })) }) : w;
  }
  return onExercise(w, id, (x) => ({ ...x, equipment, load, sets: x.sets.map((s, i) => ({ ...s, kg: load === 'body' ? null : isDone(s) ? s.kg
    : last?.sets[Math.min(i, last.sets.length - 1)]?.kg ?? s.kg })) }));
}

export const setExerciseRest = (w: Workout, id: string, rest: number | null): Workout => onExercise(w, id, (e) => ({ ...e, rest }));
export const setNote = (w: Workout, id: string, note: string): Workout => onExercise(w, id, (e) => ({ ...e, note: note.trim() || null }));
export const rename = (w: Workout, title: string): Workout => (title.trim() ? { ...w, title: title.trim() } : w);

/** 15 s more or less. Taking it to nothing ends the rest there. */
export function nudgeRest(w: Workout, by: number, now: number): Workout {
  if (!w.rest) return w;
  const endsAt = Math.max(now, w.rest.endsAt + by * 1000);
  return { ...w, rest: { ...w.rest, endsAt, total: Math.max(w.rest.total + by, Math.ceil((endsAt - now) / 1000), 1) } };
}
export const endRest = (w: Workout): Workout => (w.rest ? { ...w, rest: null } : w);

// -- starting and finishing -----------------------------------------------------------------------------------------

export function startWorkout(p: PlannedWorkout, opts: { now: number; date: string; defaultRest: number; last?: (m: Movement) => StrengthExercise | null }): Workout {
  return {
    id: newId('w'), title: p.title, date: opts.date, startedAt: opts.now, endedAt: null, clock: 0, runningSince: opts.now,
    sessionId: p.sessionId, defaultRest: opts.defaultRest, rest: null, feel: null,
    exercises: p.exercises.map((e) => exerciseFrom(e, opts.last?.(e) ?? null)),
  };
}

/** A saved workout as one to do again: its exercises, as many sets as were done. */
export function repeatOf(w: Workout): PlannedWorkout {
  return { title: w.title, sessionId: null, exercises: w.exercises.map((e) => {
    const { id: _id, sets, added: _added, ...rest } = e;
    return { ...rest, sets: sets.length, amount: sets[0]?.amount ?? 10, kg: sets[0]?.kg ?? null };
  }) };
}

/** Finished: only what was ticked is kept. */
export function finish(w: Workout, now: number, feel: Feel | null): Workout {
  const { past, ...kept } = w;
  return { ...kept, clock: elapsed(w, now), runningSince: null, endedAt: past ? w.startedAt + w.clock * 1000 : now, rest: null, feel,
    exercises: w.exercises.map((e) => ({ ...e, sets: e.sets.filter(isDone) })).filter((e) => e.sets.length) };
}

/** "Plank set 3 and 3 sets of single-leg glute bridge": the open sets, in the finish question's words. */
export function openSetWords(w: Workout): { count: number; words: string } {
  const parts: string[] = [];
  let n = 0;
  for (const e of w.exercises) {
    const open = e.sets.map((s, i) => (isDone(s) ? null : i + 1)).filter((i): i is number => i != null);
    n += open.length;
    if (open.length === 1) parts.push(`${e.name} set ${open[0]}`);
    else if (open.length) parts.push(`${open.length} sets of ${e.name.charAt(0).toLowerCase()}${e.name.slice(1)}`);
  }
  if (parts.length > 3) return { count: n, words: `They’re in ${parts.length} exercises` };
  const words = parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : parts[0] ?? '';
  return { count: n, words: words.charAt(0).toUpperCase() + words.slice(1) };
}

// -- words ----------------------------------------------------------------------------------------------------------

/** "10", "0:45": a set's count as a column shows it. */
export const amountText = (m: Pick<Movement, 'measure'>, amount: number): string => (m.measure === 'time' ? mmss(amount) : String(amount));
/** "45 s", "1:30": a hold in a line of words. */
const holdWords = (s: number): string => (s < 60 ? `${s} s` : mmss(s));

/** "20 kg", "2 × 16 kg", or null for bodyweight and a weight not known. */
export function loadText(m: Pick<Movement, 'load'>, kg: number | null, unit: WeightUnit): string | null {
  if (kg == null || m.load === 'body') return null;
  return `${m.load === 'each' ? '2 × ' : ''}${weightText(kg, unit)} ${unit}`;
}

/** "3 × 10", "3 × 8 each side", "3 × 45 s"; `short` drops "side". */
export function schemeText(m: Pick<Movement, 'measure' | 'perSide'>, sets: number, amount: number, short = false): string {
  return `${sets} × ${m.measure === 'time' ? holdWords(amount) : amount}${m.perSide ? (short ? ' each' : ' each side') : ''}`;
}

/** The same for a planned exercise: "3 × 6–10" where its sets differ. */
export function planScheme(e: PlannedExercise, short = false): string {
  const words = schemeText(e, e.sets, e.amount, short);
  if (!e.amounts) return words;
  const low = Math.min(...e.amounts), high = Math.max(...e.amounts);
  return words.replace(`× ${e.measure === 'time' ? holdWords(e.amount) : e.amount}`, `× ${e.measure === 'time' ? `${holdWords(low)}–${holdWords(high)}` : `${low}–${high}`}`);
}

/** A set as the Previous column has it: "20 × 10", "12", "0:45". */
export function previousText(m: Pick<Movement, 'load' | 'measure'>, s: StrengthSet | null | undefined, unit: WeightUnit): string {
  if (!s) return '—';
  const n = amountText(m, s.amount);
  return m.load === 'body' || s.kg == null ? n : `${weightText(s.kg, unit)} × ${n}`;
}

/** A logged set in full: "22.5 kg × 10", "2 × 10 kg × 8 each side", "15", "0:45". */
export function setText(m: Movement, s: StrengthSet, unit: WeightUnit): string {
  const load = loadText(m, s.kg, unit);
  return `${load ? `${load} × ` : ''}${amountText(m, s.amount)}${m.perSide ? ' each side' : ''}`;
}

/**
 * What was done of an exercise, in as few lines as say it: "3 × 8 each side · 2 × 12 kg" when every set was the same,
 * else a line a set ("20 kg × 10", "6 reps").
 */
export function doneLines(e: StrengthExercise, unit: WeightUnit): string[] {
  const [first, ...rest] = e.sets;
  if (first && rest.every((s) => s.kg === first.kg && s.amount === first.amount)) return [[schemeText(e, e.sets.length, first.amount), loadText(e, first.kg, unit)].filter(Boolean).join(' · ')];
  return e.sets.map((s) => (loadText(e, s.kg, unit) || e.measure === 'time' ? setText(e, s, unit) : `${s.amount} reps${e.perSide ? ' each side' : ''}`));
}

/** The columns over a set's weight and count. */
export function columnHeads(m: Movement, unit: WeightUnit): { weight: string; amount: string } {
  return {
    weight: m.load === 'body' ? '' : m.load === 'each' ? `${unit.toUpperCase()} each` : unit.toUpperCase(),
    amount: m.measure === 'time' ? (m.perSide ? 'Time/side' : 'Time') : m.perSide ? 'Reps/side' : 'Reps',
  };
}

/** The line under an exercise's name: "3 × 10 · 20 kg", "Rest 90 s", "2 of 3 done". */
export function metaParts(w: Workout, e: StrengthExercise, unit: WeightUnit): string[] {
  const first = e.sets.find((s) => !isDone(s)) ?? e.sets[0];
  const load = first ? loadText(e, first.kg, unit) : null;
  return [
    [first ? schemeText(e, e.sets.length, first.amount) : null, load].filter(Boolean).join(' · '),
    `Rest ${restWords(restFor(w, e))}`,
    `${e.sets.filter(isDone).length} of ${e.sets.length} done`,
  ];
}

/** "90 s", "2 min", "Off". */
export const restWords = (s: number): string => (s <= 0 ? 'Off' : s > 90 && s % 60 === 0 ? `${s / 60} min` : `${s} s`);
export const minutesOf = (w: Workout): number => Math.max(1, Math.round(w.clock / 60));
/** "Mon 21 Dec · 34 min · 15 sets". */
export const savedLine = (w: Workout): string => `${dayDate(w.date)} · ${minutesOf(w)} min · ${setsWords(doneCount(w))}`;
export const setsWords = (n: number): string => `${n} ${n === 1 ? 'set' : 'sets'}`;
export const exercisesWords = (n: number): string => `${n} ${n === 1 ? 'exercise' : 'exercises'}`;
export const FEEL_WORDS: Record<Feel, string> = { easy: 'Easy', right: 'About right', hard: 'Hard' };
