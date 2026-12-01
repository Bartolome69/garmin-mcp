// The sample runner's goal race: the London Marathon, on its real date with its real weekday
// (a Sunday). Never a day written for a design: it is the next one that hasn't passed,
// from the device's date. A table holds the dates that are known; any other year takes
// the last Sunday of April, which is when London is run.
import { addDays, weekday } from '../../domain/format';

export type SampleRace = { name: string; date: string; km: number; target: string };

/** Known London Marathon dates, by year. */
export const LONDON_DATES: Record<number, string> = {
  2026: '2026-04-26',
  2027: '2027-04-25',
};

/** The last Sunday of April: where London falls when its date isn't in the table. */
export function lastSundayOfApril(year: number): string {
  const end = `${year}-04-30`;
  return addDays(end, -((weekday(end) + 1) % 7));
}

const londonIn = (year: number): string => LONDON_DATES[year] ?? lastSundayOfApril(year);

/** The race the sample is training for on `today`: this year's London if it hasn't passed, else next year's. */
export function sampleRace(today: string): SampleRace {
  const year = Number(today.slice(0, 4));
  let date = londonIn(year);
  if (date < today) date = londonIn(year + 1);
  return { name: 'London Marathon', date, km: 42.195, target: '3:15' };
}
