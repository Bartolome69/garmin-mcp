// Weekly distance from the runs list: the kilometres of the runs recorded in each week (Monday to
// Sunday), summed on the phone from real runs. A run without an ISO date (an older server's list
// carries only its printed "when") cannot be placed in a week: then nothing is summed and the caller
// hides what it would have drawn. Never an estimate.
import { addDays } from '../../domain/format';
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
