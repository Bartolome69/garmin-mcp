// Typing a set's numbers, the same in both apps: the keypad's keys, the steps up and down, and what is kept of them. Also
// the plain boxes of a saved workout being corrected.
import { mmss } from '../../domain/format';
import type { StrengthExercise, StrengthSet } from './model';
import { fromKg, toKg, weightText, type WeightUnit } from './weight';

export type Field = 'weight' | 'amount';
const MAX = { weight: 999.5, reps: 999, time: 5999 } as const;
export const TIME_STEP = 5;

/** Typed digits as seconds, the way a kitchen timer reads them: 45 is 0:45, 130 is 1:30. */
export const digitsToSeconds = (d: string): number => { const n = Number(d || 0); return Math.floor(n / 100) * 60 + (n % 100); };

/** One key's effect on what is typed. Digits, one point (a weight's), at most two places after it. */
export function typeKey(text: string, key: string, weight: boolean): string {
  if (key === 'back') return text.slice(0, -1);
  if (key === '.') return !weight || text.includes('.') ? text : `${text || '0'}.`;
  const next = text === '0' ? key : text + key;
  const [whole, part] = next.split('.');
  return whole.length > (weight ? 3 : 4) || (part?.length ?? 0) > 2 ? text : next;
}

/** What the keypad is on. `typed` is null until a key is pressed: the first one starts the number again instead of adding to it. */
export type Entry = { e: StrengthExercise; s: StrengthSet; field: Field; unit: WeightUnit; typed: string | null };
type Change = { kg?: number | null; amount?: number };
const timed = (x: Entry): boolean => x.field === 'amount' && x.e.measure === 'time';

/** The number the keypad shows; '' for a weight not given yet. */
export function entryText({ s, field, unit, typed, ...x }: Entry): string {
  const time = timed({ s, field, unit, typed, ...x });
  if (typed != null) return time ? mmss(digitsToSeconds(typed)) : typed;
  if (field === 'weight') return s.kg == null ? '' : weightText(s.kg, unit);
  return time ? mmss(s.amount) : String(s.amount);
}

/** What is typed after one more key. */
export const pressKey = (x: Entry, key: string): string =>
  typeKey(x.typed ?? (key === 'back' ? (timed(x) ? '' : entryText(x)) : ''), key, x.field === 'weight');

/** What was typed, as a change to the set; null when nothing was, or nothing that counts. */
export function entryChange(x: Entry): Change | null {
  const { typed, unit } = x;
  if (typed == null) return null;
  if (x.field === 'weight') return { kg: typed === '' || typed === '.' ? null : toKg(Math.min(MAX.weight, Number(typed)), unit) };
  const n = timed(x) ? Math.min(MAX.time, digitsToSeconds(typed)) : Math.min(MAX.reps, Number(typed || 0));
  // Nothing typed, or none: a set of no reps isn't one, so the number stays.
  return n > 0 ? { amount: n } : null;
}

/** What − and + add: the runner's step for a weight, 5 s for a hold, one rep. */
export const entryStep = (x: Entry, weightStep: number): number => (x.field === 'weight' ? weightStep : timed(x) ? TIME_STEP : 1);

export function nudgeEntry(x: Entry, by: number): Change {
  const { typed, s, unit } = x, weight = x.field === 'weight', time = timed(x);
  const value = typed != null ? (time ? digitsToSeconds(typed) : Number(typed || 0)) : weight ? (s.kg == null ? 0 : fromKg(s.kg, unit)) : s.amount;
  const next = Math.max(weight ? 0 : 1, Math.round((value + by) * 100) / 100);
  return weight ? { kg: toKg(Math.min(MAX.weight, next), unit) } : { amount: Math.min(time ? MAX.time : MAX.reps, next) };
}

/** After the number: "kg each", "reps each side"; nothing after a time. */
export const entrySuffix = (x: Entry): string => (x.field === 'weight' ? `${x.unit}${x.e.load === 'each' ? ' each' : ''}`
  : timed(x) ? '' : `reps${x.e.perSide ? ' each side' : ''}`);

/** "0:45", "45" or "1:30" as seconds; null for anything else. */
export function readTime(t: string): number | null {
  const m = /^(?:(\d{1,3}):)?(\d{1,4})$/.exec(t.trim());
  if (!m || (m[1] != null && Number(m[2]) > 59)) return null;
  const n = Number(m[1] ?? 0) * 60 + Number(m[2]);
  return n > 0 ? n : null;
}
/** "22,5" and "22.5" alike; null when blank or not a number. */
export function readNumber(t: string): number | null {
  const n = Number(t.trim().replace(',', '.'));
  return t.trim() && Number.isFinite(n) && n >= 0 && n < 1000 ? n : null;
}
