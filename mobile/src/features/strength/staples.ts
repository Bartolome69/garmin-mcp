// The exercises offered before a runner has any of their own: what runners do most, with what each is done with. Names are
// Garmin's or read as Garmin's by the server's matcher (garmin_mcp/exercise_names.py), so a log can go to Garmin later
// without renaming. The rest of Garmin's list is found by searching (catalogue.ts), and a name in neither can be typed.
import { movementKey, type Load, type Measure, type Movement, type PlannedExercise } from './model';

export type Staple = Movement & { group: string; sets: number; amount: number; rest: number | null };

const s = (name: string, equipment: string, load: Load, group: string, amount: number, o: Partial<Staple> = {}): Staple =>
  ({ name, equipment, load, group, amount, measure: 'reps' as Measure, perSide: false, sets: 3, rest: null, ...o });
const side = { perSide: true };
const hold = { measure: 'time' as Measure, rest: 60 };

export const STAPLES: readonly Staple[] = [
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
export const SHOWN_STAPLES = 8;

export const plannedStaple = (x: Staple): PlannedExercise => {
  const { group: _group, ...rest } = x;
  return { ...rest, kg: null, note: null };
};

/** Lower case, no accents or punctuation, no plural s: "Step ups" finds "Step-up". */
const fold = (t: string): string[] => t.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim()
  .split(' ').filter(Boolean).map((w) => (w.length > 2 && w.endsWith('s') && !w.endsWith('ss') ? w.slice(0, -1) : w));
const SHORT: Record<string, string[]> = { rdl: ['romanian', 'deadlift'], db: ['dumbbell'], bb: ['barbell'], kb: ['kettlebell'], bw: ['bodyweight'], pushup: ['push', 'up'], stepup: ['step', 'up'] };

export const foldName = (t: string): string => fold(t).join(' ');
export const queryWords = (q: string): string[] => fold(q).flatMap((w) => SHORT[w] ?? [w]);
export const matchesWords = (words: string[], have: string[]): boolean => words.every((w) => have.some((h) => h.startsWith(w)));

/** Whether every word typed begins a word of the exercise's name, equipment or group. */
export function matches(query: string, m: Movement & { group?: string }): boolean {
  return matchesWords(queryWords(query), fold([m.name, m.equipment, m.group].filter(Boolean).join(' ')));
}

const EQUIPMENT: [RegExp, string, Load][] = [
  [/\b(dumbbells?|db)\b/i, 'dumbbells', 'each'], [/\b(barbell|bb)\b/i, 'barbell', 'weight'], [/\b(kettlebells?|kb)\b/i, 'kettlebell', 'weight'],
  [/\bcable\b/i, 'cable', 'weight'], [/\bsmith[- ]machine\b/i, 'Smith machine', 'weight'], [/\bmachine\b/i, 'machine', 'weight'], [/\b(band|banded)\b(?!-)/i, 'band', 'body'],
  [/\b(body[- ]?weight)\b/i, 'bodyweight', 'body'], [/\bweighted\b/i, 'weighted', 'weight'],
];
/** Whether a name says what it is done with. */
export const saysEquipment = (text: string): boolean => EQUIPMENT.some(([re]) => re.test(text));
const SIDED = /\b(single[- ](leg|arm)|one[- ](leg|arm)|split squat|lunges?|step[- ]?ups?|side plank|bird dog|dead bug|pistol)\b/i;
/** One dumbbell held, not a pair. */
const ONE_HELD = /\b(goblet|single[- ]arm|one[- ]arm|suitcase|seated calf)\b/i;

/**
 * A name on its own (the plan's step, or typed), as an exercise: the staple of that name where there is one, else what its
 * words say. Equipment named at the front moves to the brackets ("Dumbbell step-up" is Step-up, dumbbells). With nothing
 * to go on it takes a weight: a column left blank is better than one that isn't there.
 */
export function movementFor(raw: string, hint: { timed?: boolean; kit?: string | null } = {}): Movement {
  const text = raw.trim().replace(/\s+/g, ' ');
  const kit = EQUIPMENT.find(([re]) => re.test(text)) ?? EQUIPMENT.find(([re]) => !!hint.kit && re.test(hint.kit));
  let name = kit ? text.replace(kit[0], ' ').replace(/\s+/g, ' ').trim().replace(/ (with|on|and|with a)$/i, '') : text;
  // "Kettlebell swing" is the movement's own name; with only the equipment there is no name left.
  if (!name || /^swings?$/i.test(name)) name = text;
  name = name.charAt(0).toUpperCase() + name.slice(1);
  const words = fold(name).join(' ');
  const same = STAPLES.filter((x) => fold(x.name).join(' ') === words);
  const known = same.find((x) => !kit || (x.equipment ?? '').startsWith(kit[1].replace(/s$/, ''))) ?? (kit ? undefined : same[0]);
  const timed = hint.timed ?? known?.measure === 'time';
  if (known) return { name: known.name, equipment: known.equipment, load: known.load, measure: timed ? 'time' : 'reps', perSide: known.perSide };
  const one = !!kit && kit[1] === 'dumbbells' && ONE_HELD.test(name);
  return {
    name, equipment: kit ? (one ? 'dumbbell' : kit[1]) : same[0] ? null : timed ? 'bodyweight' : null,
    load: kit ? (one ? 'weight' : kit[2]) : timed ? 'body' : 'weight', measure: timed ? 'time' : 'reps', perSide: SIDED.test(name),
  };
}

export const isStaple = (m: Movement): boolean => STAPLES.some((x) => movementKey(x) === movementKey(m));

// -- changing what an exercise is done with -----------------------------------------------------------------------------

export type Kit = { id: string; label: string; equipment: string; load: Load };
/** The choices of an exercise's Equipment: bodyweight first, as it is the one most often changed from or to. */
export const KITS: readonly Kit[] = [
  { id: 'body', label: 'Bodyweight', equipment: 'bodyweight', load: 'body' },
  { id: 'dumbbell', label: 'One dumbbell', equipment: 'dumbbell', load: 'weight' },
  { id: 'dumbbells', label: 'Two dumbbells', equipment: 'dumbbells', load: 'each' },
  { id: 'barbell', label: 'Barbell', equipment: 'barbell', load: 'weight' },
  { id: 'kettlebell', label: 'Kettlebell', equipment: 'kettlebell', load: 'weight' },
  { id: 'vest', label: 'Weighted vest', equipment: 'weighted vest', load: 'weight' },
  { id: 'machine', label: 'Machine', equipment: 'machine', load: 'weight' },
  { id: 'cable', label: 'Cable', equipment: 'cable', load: 'weight' },
  { id: 'other', label: 'Other weight', equipment: 'weighted', load: 'weight' },
];
export const kitOf = (m: Pick<Movement, 'equipment' | 'load'>): Kit | null => KITS.find((k) => k.equipment === m.equipment && k.load === m.load) ?? null;
/** The Equipment row's value: "Bodyweight", "Two dumbbells", or the exercise's own word ("Band"). */
export const kitWords = (m: Pick<Movement, 'equipment' | 'load'>): string =>
  kitOf(m)?.label ?? (m.equipment ? m.equipment.charAt(0).toUpperCase() + m.equipment.slice(1) : m.load === 'body' ? 'Bodyweight' : 'Weight');
