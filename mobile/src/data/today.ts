// The device's own date. Every date the app works out for itself (sample data, a race's
// countdown, "Your plan starts Mon 7 Dec", the goal step's "after today") starts from here,
// never from a date written into the code. A date is a date: YYYY-MM-DD in the phone's own
// time zone, read without time-zone arithmetic.
import { addDays, weekday } from '../domain/format';

const pad = (n: number) => String(n).padStart(2, '0');

let forTests: string | null = null;
/** Tests only: move the clock to this day (YYYY-MM-DD); null goes back to the phone's. */
export function setTodayForTests(iso: string | null): void { forTests = iso; }

/** Today on this phone, as YYYY-MM-DD in its own time zone. A moment given is read in that zone too. */
export function localToday(now?: Date): string {
  if (!now && forTests) return forTests;
  const d = now ?? new Date();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** This phone's IANA time zone ("Asia/Seoul"), or '' where the device won't say. Sent beside the date, so the server can work out the runner's day if the date is missing. */
export function localZone(): string {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch { return ''; }
}

/** The Monday of the week a day is in (weeks start on Monday). */
export function mondayOf(iso: string): string {
  return addDays(iso, -weekday(iso));
}

/** Whole days from one date to another (negative when `to` is earlier). */
export function daysBetween(from: string, to: string): number {
  const ms = (s: string) => { const [y, m, d] = s.split('-').map(Number); return Date.UTC(y, m - 1, d); };
  return Math.round((ms(to) - ms(from)) / 86400000);
}
