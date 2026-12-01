// Fixtures the engines wrote (runs, connections, the onboarding import) carry dates from the
// day they were generated: an `_anchor` Monday and every date as an offset from it. The
// device's week is not that week, so each date, timestamp, dated id and "Tue 24 Nov" is
// moved by the whole weeks between the anchor's Monday and the device's own Monday. Whole
// weeks, so a Tuesday stays a Tuesday and no weekday word needs re-deriving.
import { addDays, DAYS, parseDate, weekday } from '../../domain/format';
import { daysBetween, mondayOf } from '../../data/today';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const ISO = /\d{4}-\d{2}-\d{2}/g;
// "Tue 24 Nov", "24 Nov", "Wed 25": a day as the fixtures print it (the year isn't in the words).
const WORDS = new RegExp(`\\b(?:(${DAYS.join('|')}) )?(\\d{1,2}) (${MONTHS.join('|')})\\b`, 'g');

/** Whole weeks from the anchor's Monday to the Monday of `today`. */
export function weeksFrom(anchor: string, today: string): number {
  return Math.round(daysBetween(mondayOf(anchor), mondayOf(today)) / 7);
}

/** The year a printed "24 Nov" means: the one that puts it nearest the anchor. */
function yearNear(anchor: string, month: number, day: number): number {
  const base = parseDate(anchor).y;
  return [base - 1, base, base + 1].reduce((best, y) => {
    const here = Math.abs(daysBetween(anchor, `${y}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`));
    const was = Math.abs(daysBetween(anchor, `${best}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`));
    return here < was ? y : best;
  }, base);
}

function moveText(text: string, anchor: string, days: number): string {
  return text
    .replace(ISO, (iso) => (parseDate(iso).m >= 1 && parseDate(iso).m <= 12 ? addDays(iso, days) : iso))
    .replace(WORDS, (_all, wd: string | undefined, d: string, mon: string) => {
      const month = MONTHS.indexOf(mon) + 1;
      const from = `${yearNear(anchor, month, Number(d))}-${String(month).padStart(2, '0')}-${String(Number(d)).padStart(2, '0')}`;
      const to = addDays(from, days);
      return `${wd ? `${DAYS[weekday(to)]} ` : ''}${parseDate(to).d} ${MONTHS[parseDate(to).m - 1]}`;
    });
}

/** `value` with every date moved so the anchor's week becomes the week of `today`. */
export function rebase<T>(value: T, anchor: string, today: string): T {
  const days = weeksFrom(anchor, today) * 7;
  if (days === 0) return value;
  const walk = (v: unknown): unknown => {
    if (typeof v === 'string') return moveText(v, anchor, days);
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === 'object') {
      return Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, x]) => [moveText(k, anchor, days), walk(x)]));
    }
    return v;
  };
  return walk(value) as T;
}
