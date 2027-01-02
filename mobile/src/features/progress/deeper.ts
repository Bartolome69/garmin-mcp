// What Daash Pro adds to Progress (the answer's `deeper`, garmin_mcp/progress_deeper.py), and Free's line on this week against
// last. Every figure is the server's; here are the ranges, the bars, the scales and the words, once for both apps
// (scripts/progress-web.js). Distances are km and paces seconds per km until they are drawn.
import { addDays, finishTime, mmss, shortDate } from '../../domain/format';
import { distance } from '../../domain/units';
import { daysBetween, mondayOf } from '../../data/today';
import type { DatedRun } from './volume';
import { hasDate } from './volume';

export type LockedSection = { key: string; title: string; headline: string };
export type TrendWeek = { start: string; km: number; long: number; load: number };
export type SteadyPace = { hr: number; points: { date: string; paceSeconds: number }[]; line: string | null };
export type TrendsSection = { key: 'trends'; title: string; weeks: TrendWeek[]; pace?: SteadyPace };
export type EstimatePoint = { week: string; seconds: number; said: string; score?: number | null };
export type EstimateSection = { key: 'estimate'; title: string; wait?: string; have?: number; need?: number;
  line?: string; goal?: { seconds: number; said: string } | null; points?: EstimatePoint[] };
export type BestRow = { key: string; label: string; seconds: number; value: string; date: string; runId: string | null; race: boolean; isNew: boolean; beat: number | null };
export type RecordsSection = { key: 'records'; title: string; rows: BestRow[]; since: string };
export type RecapMonth = { month: string; title: string; km: number; runs: number; seconds: number | null; longest: number;
  best: { label: string; value: string } | null; change: number | null; text: string };
export type RecapsSection = { key: 'recaps'; title: string; months: RecapMonth[] };
export type Shares = { easy: number; long: number; quality: number };
export type BalanceSpan = Shares & { weeks: number; km: number; runs: number; line: string };
export type BalanceSection = { key: 'balance'; title: string; spans: BalanceSpan[]; target: Shares; targetFor: string };
export type OpenSection = TrendsSection | EstimateSection | RecordsSection | RecapsSection | BalanceSection;
export type Hint = { text: string; href?: string | null };
/** The answer's `deeper`. Locked, a section is its title and one line: there is nothing else in it to draw. */
export type Deeper =
  | { locked: true; sections: LockedSection[]; card: { title: string; text: string } | null; hint: Hint | null }
  | { locked: false; sections: OpenSection[]; hint: Hint | null };

const IMPORT = 'Import older runs with a Garmin CSV';
/** The hint, with its last sentence as the link where there is one. */
export function hintParts(h: Hint): { text: string; link: { label: string; href: string } | null } {
  const href = h.href && /^https?:/.test(h.href) ? h.href : null;
  return href ? { text: h.text.replace(` ${IMPORT}.`, ''), link: { label: IMPORT, href } } : { text: h.text, link: null };
}

const KEYS = ['trends', 'estimate', 'records', 'recaps', 'balance'];
type Raw = { locked?: unknown; sections?: unknown; card?: unknown; hint?: unknown } | null | undefined;

/** The answer as it is drawn, or null where there is nothing (a server from before it, or someone Pro has nothing to do with). */
export function deeperOf(raw: Raw): Deeper | null {
  if (!raw || !Array.isArray(raw.sections)) return null;
  const known = (raw.sections as { key?: string }[]).filter((s) => s && KEYS.includes(String(s.key)));
  const hint = (raw.hint as Hint | undefined)?.text ? (raw.hint as Hint) : null;
  if (!known.length && !hint) return null;
  if (raw.locked === false) return { locked: false, sections: known as OpenSection[], hint };
  return { locked: true, sections: known as LockedSection[], card: (raw.card as { title: string; text: string } | undefined) ?? null, hint };
}

const plural = (n: number, one: string) => `${n} ${n === 1 ? one : `${one}s`}`;
const one = (n: number): string => String(Math.round(n * 10) / 10);

// -- this week against last week (free) -----------------------------------------------------------------------------

export const WEEK_TITLE = 'This week against last week';
export type WeekRow = { key: 'distance' | 'runs' | 'time'; label: string; value: string; last: string };
export type WeekVM = { rows: WeekRow[]; spoken: string };

/** Hours and minutes as a runner says them: "3 h 12 min", "48 min". */
export function timeWords(seconds: number): string {
  const all = Math.round(seconds / 60), h = Math.floor(all / 60), m = all % 60;
  return [h ? `${h} h` : '', m || !h ? `${m} min` : ''].filter(Boolean).join(' ');
}

/** Distance, runs and time so far this week beside the whole of last week's. Null with no run in either. */
export function weekAgainst(runs: readonly (DatedRun & { seconds?: number | null })[], today: string): WeekVM | null {
  const monday = mondayOf(today), before = addDays(monday, -7);
  const sum = (from: string, to: string) => {
    const ran = runs.filter((r) => hasDate(r) && r.date >= from && r.date <= to);
    return { km: ran.reduce((n, r) => n + r.totalKm, 0), runs: ran.length, seconds: ran.reduce((n, r) => n + (r.seconds ?? 0), 0) };
  };
  const now = sum(monday, today), last = sum(before, addDays(monday, -1));
  if (!now.runs && !last.runs) return null;
  const rows: WeekRow[] = [
    { key: 'distance', label: 'Distance', value: `${one(now.km)} km`, last: `${one(last.km)} km last week` },
    { key: 'runs', label: 'Runs', value: String(now.runs), last: `${last.runs} last week` },
  ];
  if (now.seconds || last.seconds) rows.push({ key: 'time', label: 'Time', value: timeWords(now.seconds), last: `${timeWords(last.seconds)} last week` });
  return { rows, spoken: `${WEEK_TITLE}. ${rows.map((r) => `${r.label} ${r.value}, ${r.last}`).join('. ')}.` };
}

// -- long-range trends ----------------------------------------------------------------------------------------------

export type RangeKey = '6m' | '12m' | 'all';
export const RANGES: { key: RangeKey; label: string; weeks: number }[] = [
  { key: '6m', label: '6 months', weeks: 26 }, { key: '12m', label: '12 months', weeks: 52 }, { key: 'all', label: 'All time', weeks: Infinity },
];
export type TrendKey = 'km' | 'long' | 'load';
export const TRENDS: { key: TrendKey; label: string }[] = [{ key: 'km', label: 'Volume' }, { key: 'long', label: 'Long run' }, { key: 'load', label: 'Load' }];
/** More bars than this don't fit a phone: then each is a few weeks. */
const MOST_BARS = 53;

/** The ranges that show something different: with less than six months there is only all of it, and no picker. */
export const trendRanges = (weeks: readonly TrendWeek[]) => RANGES.filter((r) => r.key === 'all' || weeks.length > r.weeks);
/** The range on screen: the one picked, or the shortest there is. */
export const rangeOf = (weeks: readonly TrendWeek[], picked: string | null): RangeKey => {
  const ranges = trendRanges(weeks);
  return (ranges.find((r) => r.key === picked) ?? ranges[0]).key;
};

export type TrendBar = { start: string; end: string; weeks: number; value: number; current: boolean };
/** A bar a week, or one for every few weeks: their average, and for the long run their longest. */
export function trendBars(weeks: readonly TrendWeek[], range: RangeKey, what: TrendKey, today: string): TrendBar[] {
  const n = RANGES.find((r) => r.key === range)!.weeks;
  const now = mondayOf(today);
  let shown = Number.isFinite(n) ? weeks.slice(-n) : weeks.slice();
  const per = Math.ceil(shown.length / MOST_BARS);
  // This week isn't finished: it would pull down the average it was part of.
  if (per > 1) shown = shown.filter((w) => w.start < now);
  const out: TrendBar[] = [];
  for (let end = shown.length; end > 0; end -= per) {
    const part = shown.slice(Math.max(0, end - per), end), values = part.map((w) => w[what]);
    const value = what === 'long' ? Math.max(...values) : values.reduce((a, b) => a + b, 0) / part.length;
    out.unshift({ start: part[0].start, end: addDays(part[part.length - 1].start, 6), weeks: part.length, value: Math.round(value * 10) / 10, current: per === 1 && part[0].start === now });
  }
  return out;
}

const amount = (value: number, what: TrendKey) => (what === 'load' ? String(Math.round(value)) : `${one(value)} km`);
export function trendBarText(b: TrendBar, what: TrendKey): string {
  const when = b.weeks === 1 ? (b.current ? 'This week' : `Week of ${shortDate(b.start)}`) : `${longDate(b.start)} to ${longDate(b.end)}`;
  return `${when}: ${amount(b.value, what)}${b.weeks > 1 && what !== 'long' ? ' a week' : ''}`;
}
/** What the bars come to, over the finished weeks. */
export function trendHeadline(bars: readonly TrendBar[], what: TrendKey): string {
  const done = bars.filter((b) => !b.current);
  if (!done.length) return '';
  if (what === 'long') {
    const top = done.reduce((a, b) => (b.value > a.value ? b : a));
    return `Your longest run was ${one(top.value)} km.`;
  }
  const weeks = done.reduce((n, b) => n + b.weeks, 0), mean = done.reduce((n, b) => n + b.value * b.weeks, 0) / weeks;
  return what === 'km' ? `You averaged ${Math.round(mean)} km a week over ${plural(weeks, 'week')}.` : `Your load averaged ${Math.round(mean)} a week over ${plural(weeks, 'week')}.`;
}
export function trendNote(bars: readonly TrendBar[], what: TrendKey): string | null {
  const per = Math.max(...bars.map((b) => b.weeks));
  return per > 1 ? (what === 'long' ? `Each bar is the longest run of ${per} weeks.` : `Each bar is the average of ${per} weeks.`) : null;
}
export const trendSpoken = (bars: readonly TrendBar[], what: TrendKey): string => {
  const first = bars[0], last = bars[bars.length - 1];
  return `${{ km: 'Weekly volume', long: 'Longest run', load: 'Training load' }[what]}, ${longDate(first.start)} to ${longDate(last.end)}. ${trendHeadline(bars, what)} ${trendBarText(last, what)}.`;
};
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "5 Oct 2026". */
const longDate = (iso: string) => `${shortDate(iso)} ${iso.slice(0, 4)}`;
/** "Oct 2026": under a chart that can cover years. */
export const monthLabel = (iso: string): string => `${MONTHS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(0, 4)}`;
/** The bars named under the chart: the first, the middle and the last. */
export const trendTicks = (bars: readonly { start: string }[]): number[] => (bars.length < 3 ? [0] : bars.length < 9 ? [0, bars.length - 1] : [0, Math.floor((bars.length - 1) / 2), bars.length - 1]);

/** The steady pace's months inside the range; all of them when that leaves too few to be a line. */
export function paceInRange(pace: SteadyPace, range: RangeKey, today: string): SteadyPace['points'] {
  const n = RANGES.find((r) => r.key === range)!.weeks;
  if (!Number.isFinite(n)) return pace.points;
  const from = `${addDays(today, -7 * n).slice(0, 7)}-01`;
  const near = pace.points.filter((p) => p.date >= from);
  return near.length >= 3 ? near : pace.points;
}
export const STEADY_TITLE = 'Pace at a steady effort';
export const steadyNote = (p: SteadyPace): string => `Your easy runs each month, at ${p.hr} bpm. Quicker at the same heart rate is fitter.`;
export const steadyPointText = (p: { date: string; paceSeconds: number }): string => `${monthLabel(p.date)}: ${mmss(p.paceSeconds)} /km`;
export const steadySpoken = (points: SteadyPace['points'], line: string | null): string =>
  `${STEADY_TITLE}. ${steadyPointText(points[0])}, ${steadyPointText(points[points.length - 1])}. ${line ?? ''}`.trim();

// -- the goal estimate ----------------------------------------------------------------------------------------------

/** Two gridlines in whole minutes that hold every estimate and the goal, the quicker first. Further apart for longer races. */
export function estimateGrid(points: readonly EstimatePoint[], goal: number | null): [number, number] {
  const all = [...points.map((p) => p.seconds), ...(goal ? [goal] : [])], lo = Math.min(...all), hi = Math.max(...all);
  const step = hi > 7200 ? 300 : hi > 2400 ? 60 : 30;
  const low = Math.floor(lo / step) * step;
  return [low, Math.max(low + step, Math.ceil(hi / step) * step)];
}
export const estimatePointText = (p: EstimatePoint): string => `Week of ${shortDate(p.week)}: ${p.said}${p.score != null ? `, score ${Math.round(p.score)}` : ''}`;
export const estimateSpoken = (s: EstimateSection): string => `${s.title}. ${s.line ?? ''}${s.goal ? ` Your goal is ${s.goal.said}.` : ''}`;
export const estimateAxis = (seconds: number): string => finishTime(seconds);
/** Where each week sits along the chart, 0 to 1. */
export function alongWeeks(points: readonly { week: string }[]): number[] {
  const span = daysBetween(points[0].week, points[points.length - 1].week);
  return points.map((p) => (span > 0 ? daysBetween(points[0].week, p.week) / span : 0));
}

// -- records, recaps and balance ------------------------------------------------------------------------------------

export const bestWhen = (r: BestRow): string => [longDate(r.date), r.race ? 'race' : null, r.isNew && r.beat ? `${mmss(r.beat)} quicker` : null].filter(Boolean).join(' · ');
export const bestSince = (s: RecordsSection): string => `From your runs since ${longDate(s.since)}.`;
export const RECAPS_SHOWN = 3;
export const recapFigures = (m: RecapMonth): { label: string; value: string }[] => [
  { label: 'Distance', value: `${Math.round(m.km)} km` }, { label: 'Runs', value: String(m.runs) },
  ...(m.seconds ? [{ label: 'Time', value: timeWords(m.seconds) }] : []),
];
export const SHARES: { key: keyof Shares; label: string }[] = [{ key: 'easy', label: 'Easy' }, { key: 'long', label: 'Long' }, { key: 'quality', label: 'Quality' }];
export const sharesWords = (s: Shares): string => SHARES.map((k) => `${k.label} ${s[k.key]}%`).join(' · ');
export const spanTitle = (s: BalanceSpan): string => `Last ${s.weeks} weeks`;
export const targetTitle = (b: BalanceSection): string => `Target for ${b.targetFor}`;
export const BALANCE_NOTE = 'Share of your distance. Quality is tempo, intervals and races. The target is a simple guide, and your plan comes first.';

/** A distance on a chart's axis, in the runner's unit. */
export const axisKm = (km: number): number => distance(km);
