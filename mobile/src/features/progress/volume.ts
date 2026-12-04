// Weekly distance from the runs list: the kilometres of the runs recorded in each week (Monday to
// Sunday), summed on the phone from real runs. A run without an ISO date (an older server's list
// carries only its printed "when" and no date it can be read from) cannot be placed in a week: then
// nothing is summed and the caller hides what it would have drawn. Never an estimate.
import { addDays, DAYS } from '../../domain/format';
import { mondayOf } from '../../data/today';

/** A run as Progress reads it: the runs list's row, with its date when the server sends one (additive). */
export type DatedRun = { id: string; totalKm: number; when?: string; title?: string; date?: string | null };

const ISO = /^\d{4}-\d{2}-\d{2}$/;
export const hasDate = (r: DatedRun): r is DatedRun & { date: string } => !!r.date && ISO.test(r.date);

/** True when the list can be put into weeks: every run has an ISO date (and there is at least one). */
export const datable = (runs: readonly DatedRun[]): boolean => runs.length > 0 && runs.every(hasDate);

/** The Mondays of the `n` weeks ending with the week of `today`, oldest first. */
export function lastMondays(today: string, n: number): string[] {
  const now = mondayOf(today);
  return Array.from({ length: n }, (_, i) => addDays(now, -7 * (n - 1 - i)));
}

/**
 * Kilometres run in each week starting on the given Mondays (0 for a week with no run, one decimal),
 * or null when the runs cannot be dated. Runs after `today` are never counted.
 */
export function weeklyDoneKm(runs: readonly DatedRun[], mondays: readonly string[], today?: string): number[] | null {
  if (!datable(runs)) return null;
  const sums = new Map<string, number>(mondays.map((m) => [m, 0]));
  for (const r of runs) {
    if (!hasDate(r) || (today && r.date > today)) continue;
    const m = mondayOf(r.date);
    if (sums.has(m)) sums.set(m, sums.get(m)! + r.totalKm);
  }
  return mondays.map((m) => Math.round(sums.get(m)! * 10) / 10);
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const WHEN = /^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) (\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b/;

/**
 * A run's ISO date from the runs list's `when` ("Tue 1 Dec · 07:30"), for a server that sends no `date`: the list is the last
 * 12 weeks, so the year is the one that puts the day on or before `today`, and the weekday must agree with it. Null when the
 * words do not read as a day (never a guessed date).
 */
export function dateFromWhen(when: string | null | undefined, today: string): string | null {
  const m = WHEN.exec((when ?? '').trim());
  if (!m || !ISO.test(today)) return null;
  const pad = (n: number) => String(n).padStart(2, '0');
  const y = Number(today.slice(0, 4));
  const month = MONTHS.indexOf(m[3]) + 1, day = Number(m[2]);
  for (const year of [y, y - 1]) {
    const iso = `${year}-${pad(month)}-${pad(day)}`;
    const t = new Date(`${iso}T00:00:00Z`);
    if (Number.isNaN(t.getTime()) || t.getUTCDate() !== day || iso > today) continue;
    return DAYS[(t.getUTCDay() + 6) % 7] === m[1] ? iso : null;
  }
  return null;
}

/** The runs with a date: the server's own `date`, else the one read from `when`. */
export const withDates = <T extends DatedRun>(runs: readonly T[], today: string): T[] =>
  runs.map((r) => (hasDate(r) ? r : { ...r, date: dateFromWhen(r.when, today) }));
