// The component catalogue's invented values: this week, dated from the device's own day, and six weeks of
// volume. Nothing here comes from a real runner or from the design mockups.
import { localToday } from '../../data/today';
import { addDays, shortDate, weekday } from '../../domain/format';
import type { WeekDay } from '../today/model';

const DAYS: Omit<WeekDay, 'date' | 'letter' | 'day' | 'today'>[] = [
  { type: 'rest', label: 'Rest', status: 'rest_done' },
  { type: 'intervals', label: 'Int', status: 'done', runId: 'catalogue-run-tue' },
  { type: 'easy', label: 'Easy', status: 'done', runId: 'catalogue-run-wed' },
  { type: 'easy', label: 'Easy', status: 'planned' },
  { type: 'strength', label: 'Str', status: 'planned' },
  { type: 'race', label: 'Race', status: 'planned' },
  { type: 'long', label: 'Long', status: 'planned' },
];
const LETTERS = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];

/** The Monday of the week that holds this day. */
export const mondayOf = (iso: string) => addDays(iso, -weekday(iso));

/**
 * This week, Monday to Sunday: rest, intervals and an easy run done, then easy, strength, a race and a long
 * run planned. The catalogue's "today" is the Wednesday, so every marker shows whatever the real day is.
 */
export function catalogueWeek(today: string = localToday()): WeekDay[] {
  const monday = mondayOf(today);
  return DAYS.map((d, i) => {
    const date = addDays(monday, i);
    return { ...d, date, letter: LETTERS[i], day: Number(date.slice(8, 10)), today: i === 2 };
  });
}

/** The catalogue's "today": the Wednesday of this week. */
export const catalogueToday = (today: string = localToday()) => addDays(mondayOf(today), 2);

export type VolumeWeek = { label: string; planned: number; done: number | null };

const KM: [number, number][] = [[36, 34], [40, 41], [30, 27], [44, 45], [48, 46], [52, 23]];

/** Six weeks of km ending this week (the last one so far), labelled by their Mondays. */
export function catalogueVolume(today: string = localToday()): VolumeWeek[] {
  const monday = mondayOf(today);
  return KM.map(([planned, done], i) => ({ label: shortDate(addDays(monday, 7 * (i - KM.length + 1))), planned, done }));
}

/** The chart's numbers in words: what a screen reader hears instead of the bars. */
export function volumeSpoken(weeks: VolumeWeek[]): string {
  const past = weeks.slice(0, -1).map((w) => `${w.label} ${w.done ?? 'no'} of ${w.planned} km`);
  const now = weeks[weeks.length - 1];
  return `Weekly km, ${weeks.length} weeks: ${past.join(', ')}; this week ${now.done ?? 0} so far of ${now.planned} km planned.`;
}
