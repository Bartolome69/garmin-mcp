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

/**
 * London 2027 is a two-day event: Saturday 24 April as well as Sunday 25. The sample keeps the Sunday; `?race=sat` on the
 * page's address (fixture mode, for the screenshots and the checks of a Saturday race date) runs it on the Saturday. Sample data only.
 */
export const LONDON_2027_SATURDAY = '2027-04-24';
function saturdayAsked(): boolean {
  const query = (globalThis as { location?: { search?: string } }).location?.search ?? '';
  return new URLSearchParams(query).get('race') === 'sat';
}

/** The race the sample is training for on `today`: this year's London if it hasn't passed, else next year's. */
export function sampleRace(today: string): SampleRace {
  const year = Number(today.slice(0, 4));
  let date = londonIn(year);
  if (date < today) date = londonIn(year + 1);
  if (date === LONDON_DATES[2027] && saturdayAsked()) date = LONDON_2027_SATURDAY;
  return { name: 'London Marathon', date, km: 42.195, target: '3:15' };
}
