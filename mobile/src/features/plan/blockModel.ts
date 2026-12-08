// Plan · Block's numbers beyond the plan model: what was run each week, the four stats, the coach
// line, the tap-a-week panel and the chart's geometry. Pure, no React. Every week number, phase,
// peak and race week still comes from planModel.ts; this only adds what was run (from the weeks the
// app holds, or the server's typed optional per-week km) and never makes a number up: what is not
// known is null and its element is hidden.
import { daysBetween, mondayOf } from '../../data/today';
import type { PlanWeek } from './model';
import { rangeWords, singlePhase, spoken, timelineSpoken, type PlanModel, type WeekInfo } from './planModel';
import { predictedText, type PlanSummary } from './summary';

export type BlockWeek = WeekInfo & {
  /** Kilometres run that week (one decimal), for a week that has started; null when not known or not started. */
  run: number | null;
  /** The week's sessions, when the app holds them. */
  held: PlanWeek | null;
  /** The week has started (it is this week or before it). */
  started: boolean;
};

const round1 = (n: number): number => Math.round(n * 10) / 10;

/** The kilometres of a held week's recorded sessions. */
export const doneKm = (w: PlanWeek): number => round1(w.days.flatMap((d) => d.sessions).filter((s) => s.done && s.distanceKm != null).reduce((t, s) => t + (s.distanceKm as number), 0));

const usable = (w: PlanWeek | undefined): w is PlanWeek => !!w && (w.status == null || w.status === 'ok') && w.days.length > 0;

/** Every week of the plan with what was run: the held week's recorded sessions first (the freshest), else the server's runKm. */
export function blockWeeks(m: PlanModel, held: PlanWeek[] = []): BlockWeek[] {
  const byStart = new Map(held.filter(usable).map((w) => [w.start, w]));
  return m.weekList.map((w) => {
    const started = m.state === 'after' || (m.state === 'during' && w.n <= m.currentWeek);
    const week = w.start ? byStart.get(w.start) ?? null : null;
    const run = !started ? null : week ? doneKm(week) : w.runKm != null ? round1(w.runKm) : null;
    return { ...w, run, held: week, started };
  });
}

/** "193" or "21.1": a distance without a needless ".0". */
export const kmText = (n: number): string => (Number.isInteger(n) ? `${n}` : n.toFixed(1));

export type BlockStat = { id: string; label: string; value: string };

/** The stats grid: run so far, longest run, weeks to race day, prediction. Each is left out when its number is not known. */
export function blockStats(m: PlanModel, plan: PlanSummary | null, weeks: BlockWeek[], today: string): BlockStat[] {
  const started = weeks.filter((w) => w.started);
  const out: BlockStat[] = [];
  if (started.length && started.every((w) => w.run != null)) {
    out.push({ id: 'stat-run', label: 'Run so far', value: `${kmText(Math.round(started.reduce((t, w) => t + (w.run as number), 0)))} km` });
  }
  const sessions = started.every((w) => w.held) ? started.flatMap((w) => (w.held as PlanWeek).days.flatMap((d) => d.sessions)).filter((s) => s.done && s.distanceKm != null) : [];
  const longest = plan?.longestRunKm ?? (sessions.length ? Math.max(...sessions.map((s) => s.distanceKm as number)) : null);
  if (longest != null && longest > 0) out.push({ id: 'stat-longest', label: 'Longest run', value: `${kmText(round1(longest))} km` });
  if (m.raceDate && m.state !== 'after') {
    const n = Math.round(daysBetween(mondayOf(today), mondayOf(m.raceDate)) / 7);
    if (n > 0) out.push({ id: 'stat-weeks', label: 'Weeks to race day', value: `${n}` });
    else if (n === 0) out.push({ id: 'stat-weeks', label: 'Weeks to race day', value: 'Race week' });
  }
  const garmin = plan?.garminPrediction ?? null;
  const own = plan ? predictedText(plan) : null;
  if (garmin) out.push({ id: 'stat-prediction', label: 'Prediction · Garmin', value: garmin });
  else if (own) out.push({ id: 'stat-prediction', label: 'Prediction', value: own });
  return out;
}

/** The coach line over the chart: composed here from the plan model, only when the peak is known. */
export function coachNote(m: PlanModel, plan: PlanSummary | null): string | null {
  if (m.peakWeek == null || m.peakKm == null) return null;
  const race = plan?.name ? plan.name : m.raceDate ? 'race day' : null;
  if (!race) return null;
  return m.currentWeek > m.peakWeek
    ? `Volume peaked at ${m.peakKm} km in week ${m.peakWeek} and now tapers for ${race}.`
    : `Volume builds to ${m.peakKm} km in week ${m.peakWeek}, then tapers for ${race}.`;
}

/** The title of Block: "London Marathon · 25 weeks", "25 weeks of training" with no race name. */
export const blockTitle = (m: PlanModel, plan: PlanSummary | null, fallback?: string | null): string =>
  plan?.name ? `${plan.name} · ${m.weeks} weeks` : plan ? `${m.weeks} weeks of training` : fallback ?? `${m.weeks} weeks`;

/** The week a chart opens on: this week, else the first (before the plan) or the last (after it). */
export const defaultWeek = (m: PlanModel): number => (m.currentWeek > 0 ? m.currentWeek : m.state === 'after' ? m.weeks : 1);

export type WeekPanel = { title: string; km: string | null; sessions: string | null; spoken: string };

const DOW = (dow: string) => dow.charAt(0).toUpperCase() + dow.slice(1, 3).toLowerCase();

/** The tap-a-week panel: "Week 5 · 30 Nov to 6 Dec", "19 of 60 km" (planned only for a week to come), the sessions when held. */
export function weekPanel(w: BlockWeek): WeekPanel {
  const title = w.start ? `Week ${w.n} · ${rangeWords(w.start, w.end)}` : `Week ${w.n}`;
  const km = w.started && w.run != null
    ? w.km != null ? `${kmText(w.run)} of ${w.km} km` : `${kmText(w.run)} km run`
    : w.km != null ? `${w.km} km planned` : null;
  const sessions = w.held
    ? w.held.days.flatMap((d) => d.sessions.filter((s) => s.type !== 'rest').map((s) => `${DOW(d.dow)} ${s.title}`)).join(' · ') || 'Nothing planned'
    : null;
  return { title, km, sessions, spoken: [spoken(title), km, sessions].filter(Boolean).join('. ') };
}

/** The chart's name for a screen reader: the plan model's timeline summary, the planned range and this week's distance. */
export function chartSpoken(m: PlanModel, weeks: BlockWeek[]): string {
  const parts = [timelineSpoken(m)];
  const km = weeks.map((w) => w.km).filter((k): k is number => k != null);
  if (km.length === weeks.length && km.length) {
    const lo = Math.min(...km), hi = Math.max(...km);
    parts.push(lo === hi ? `Planned ${lo} km a week.` : `Planned ${lo} to ${hi} km a week.`);
  }
  const now = weeks.find((w) => w.current);
  if (now && now.run != null) parts.push(now.km != null ? `This week ${kmText(now.run)} of ${now.km} km so far.` : `This week ${kmText(now.run)} km so far.`);
  return parts.join(' ');
}

// -- the chart's geometry ------------------------------------------------------------------------

/** Heights in points: the flags lane, the bars, the gap, the phase strip and the week numbers under it. */
export const CHART = { flags: 26, bars: 130, gap: 8, strip: 16, axis: 20, yAxis: 26, bar: 0.64 } as const;
export const CHART_HEIGHT = CHART.flags + CHART.bars + CHART.gap + CHART.strip + CHART.axis;

/** A rough width of a 12 pt label: a strip or flag name is drawn only where the whole of it fits, never cut. */
export const labelWidth = (s: string): number => Math.ceil(s.length * 6.9);

/** The week numbers under the chart: 1, every 5th and the last, leaving out any that would sit on another. */
export function xLabels(weeks: number, slot: number, minGap = 20): number[] {
  const want = [1, ...Array.from({ length: Math.floor(weeks / 5) }, (_, i) => (i + 1) * 5), weeks].filter((n, i, a) => n >= 1 && a.indexOf(n) === i);
  const out: number[] = [];
  for (const n of [...want].reverse()) {
    if (!out.length || (out[out.length - 1] - n) * slot >= minGap) out.push(n);
  }
  return out.reverse();
}

export type StripSegment = { key: string; label: string; from: number; to: number; index: number; spokenName: string };

/** The phase strip: one segment per phase, or one for a plan that names none ("Plan from Garmin Coach"). */
export function stripSegments(m: PlanModel): StripSegment[] {
  if (m.phases.length) return m.phases.map((p) => ({ key: p.name, label: p.name, from: p.from, to: p.to, index: p.index, spokenName: p.name }));
  const one = singlePhase(m);
  return one ? [{ key: 'plan', label: one.title, from: 1, to: m.weeks, index: 0, spokenName: one.title }] : [];
}

/**
 * What a strip segment `width` points wide shows (the owner's answer, 3 Dec): the phase's full name where it fits, else its initial
 * ("E", "B", "P", "T", "R") where that fits, else nothing. Never a cut word.
 */
export function stripLabel(name: string, width: number): string | null {
  if (labelWidth(name) + 8 <= width) return name;
  const initial = name.trim().charAt(0).toUpperCase();
  return initial && labelWidth(initial) + 8 <= width ? initial : null;
}

/** A strip segment as a screen reader says it, whatever is drawn on it: always the full name and its weeks. */
export const stripSpoken = (s: Pick<StripSegment, 'spokenName' | 'from' | 'to'>): string =>
  `${s.spokenName}, ${s.from === s.to ? `week ${s.from}` : `weeks ${s.from} to ${s.to}`}`;

/** A race flag over its week: the goal race (the plan's own) and any other race the server names. */
export type RaceFlag = { week: number; label: string; goal: boolean };

export function raceFlags(m: PlanModel, plan: PlanSummary | null): RaceFlag[] {
  const out: RaceFlag[] = [];
  if (m.raceWeek) out.push({ week: m.raceWeek, label: plan?.name ?? 'Race day', goal: true });
  if (m.start) {
    for (const r of plan?.races ?? []) {
      if (!r || !/^\d{4}-\d{2}-\d{2}$/.test(r.date ?? '')) continue;
      const n = Math.floor(daysBetween(m.start, mondayOf(r.date)) / 7) + 1;
      if (n >= 1 && n <= m.weeks && n !== m.raceWeek) out.push({ week: n, label: r.name, goal: false });
    }
  }
  return out;
}
