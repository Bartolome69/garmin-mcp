// Plan · Week's numbers under the header (design N05): "19 of 60 km" and "1 of 2 hard", the session the
// ring marks as next, and a row's targets line. Every number comes from what the app holds: the week's
// typed totals when the server sends them, else the done sessions' own distances and the plan model's
// planned km. Nothing is parsed out of a sentence and nothing is invented: a number the app does not
// have is left out (null).
import { distance } from '../../domain/units';
import type { SessionType } from '../today/model';
import type { ExtraRun, PlanSession, PlanWeek } from './model';
import { weekAt, weekNumberOf, type PlanModel } from './planModel';

/** The sessions that count as hard in "N of M hard", as on the web: quality (tempo, intervals) and a race, not the long run. */
export const HARD_TYPES: readonly SessionType[] = ['tempo', 'intervals', 'race'];
export const isHard = (t: SessionType): boolean => HARD_TYPES.includes(t);

const round1 = (n: number): number => Math.round(n * 10) / 10;

/** The plan model's planned km for the week starting on `monday`; null when it does not know. */
export function plannedKmOf(model: PlanModel | null, monday: string): number | null {
  if (!model || !model.start) return null;
  const n = weekNumberOf(model, monday);
  return n ? weekAt(model, n)?.km ?? null : null;
}

export type WeekProgress = {
  /** Done km so far; null when the week's sessions are not held. */
  doneKm: number | null;
  /** Planned km; null when neither the server nor the plan model says. */
  plannedKm: number | null;
  /** Hard sessions done and planned; null when the week's sessions are not held or it has none. */
  hard: { done: number; planned: number } | null;
  /** Where the week is heading, when the server says and it isn't where the plan is. */
  headingKm: number | null;
};

export function weekProgress(week: PlanWeek | null, model: PlanModel | null, monday: string): WeekProgress {
  const plannedKm = week?.plannedKm ?? plannedKmOf(model, monday);
  if (!week || !week.days.length) return { doneKm: null, plannedKm, hard: null, headingKm: null };
  const sessions = week.days.flatMap((d) => d.sessions);
  const done = sessions.filter((s) => s.done && s.type !== 'rest');
  const doneKm = week.doneKm ?? round1(done.reduce((a, s) => a + (s.doneKm ?? s.distanceKm ?? 0), 0));
  const hardAll = sessions.filter((s) => isHard(s.type));
  const counted = hardAll.length ? { done: hardAll.filter((s) => s.done).length, planned: hardAll.length } : null;
  const hard = week.hard !== undefined ? week.hard : counted;
  return { doneKm, plannedKm, hard, headingKm: week.headingKm ?? null };
}

/** The bar's share, 0..1; null when either number is missing. */
export function progressShare(p: WeekProgress): number | null {
  if (p.doneKm == null || !p.plannedKm) return null;
  return Math.max(0, Math.min(1, p.doneKm / p.plannedKm));
}

/** "19 of 60 km" (or "60 km planned" before the week's sessions are here); null when nothing is known. */
export function progressKmWords(p: WeekProgress): string | null {
  if (p.doneKm != null && p.plannedKm != null) return `${fmtKm(p.doneKm)} of ${fmtKm(p.plannedKm)} km`;
  if (p.plannedKm != null) return `${fmtKm(p.plannedKm)} km planned`;
  if (p.doneKm != null) return `${fmtKm(p.doneKm)} km done`;
  return null;
}

/**
 * "on course for 76", after "53 of 79 km"; null with nothing to add. The figure carries no unit of its own, so
 * it is turned into the runner's here (unitText reads a number by the "km" after it).
 */
export function headingWords(p: WeekProgress): string | null {
  if (p.headingKm == null || p.doneKm == null || !p.plannedKm) return null;
  const words = fmtKm(distance(p.headingKm));
  // The same figure as the target beside it says nothing more.
  return words === fmtKm(distance(p.plannedKm)) ? null : `on course for ${words}`;
}

export const hardWords = (p: WeekProgress): string | null => (p.hard ? `${p.hard.done} of ${p.hard.planned} hard` : null);

export const fmtKm = (km: number): string => (Number.isInteger(km) ? String(km) : km.toFixed(1));

/** The session the ring marks: in this week, the first one not done, not rest, on today or later. */
export function nextSessionId(week: PlanWeek | null, today: string): string | null {
  // Only in the week that holds today: a week to come has no "next" yet.
  if (!week || !week.days.some((d) => d.date === today)) return null;
  for (const d of week.days) {
    if (d.date < today) continue;
    const s = d.sessions.find((x) => !x.done && x.type !== 'rest');
    if (s) return s.id;
  }
  return null;
}

/**
 * A row's targets line from the typed fields ("10.7 of 11.2 km · ~30 min · 115–140 bpm · 4:43/km"), or the server's
 * own `sub` when it sent none of them (an older server). Never parsed.
 */
export function targetsLine(s: PlanSession): string {
  const typed = s.minutes != null || s.paceText || s.hrText || s.doneKm != null;
  if (!typed) return s.sub;
  const km = s.doneKm != null && s.distanceKm != null ? `${fmtKm(s.doneKm)} of ${fmtKm(s.distanceKm)} km`
    : s.doneKm != null ? `${fmtKm(s.doneKm)} km` : s.distanceKm != null ? `${fmtKm(s.distanceKm)} km` : null;
  return [km, s.minutes != null ? `~${s.minutes} min` : null, s.hrText ?? null, s.paceText ?? null].filter(Boolean).join(' · ');
}

/**
 * A done session's line, as the web week has it: "10.1 of 10 km · 5:15/km", and with no distance "~27 min · 44m 42s done".
 * Null when the server sent neither pace nor time (an older one): the row then keeps its targets line.
 */
export function doneLine(s: PlanSession): string | null {
  if (!s.done || (!s.donePace && !s.doneTime)) return null;
  if (s.distanceKm == null) {
    return [s.plannedMinutes != null ? `~${s.plannedMinutes} min` : null, s.doneTime ? `${s.doneTime} done` : null].filter(Boolean).join(' · ') || null;
  }
  const km = s.plannedKm != null ? `${fmtKm(s.distanceKm)} of ${fmtKm(s.plannedKm)} km` : `${fmtKm(s.distanceKm)} km`;
  return [km, s.donePace].filter(Boolean).join(' · ');
}

/** The right-hand figure of a Next week row: "10 km", or "~27 min" for a session with no distance. */
export function nextWeekFigure(s: PlanSession): string | null {
  if (s.distanceKm != null) return `${fmtKm(s.distanceKm)} km`;
  if (s.minutes != null) return `~${s.minutes} min`;
  return null;
}

/** How far from the plan before Over or Short is drawn as off (server app.TONE_WITHIN): within 15% either way it is said, not coloured. */
export const TONE_WITHIN = 0.15;

export type OutcomeLine = { word: 'Over' | 'Short' | 'Missed'; detail: string | null; off: boolean };

/**
 * A run or missed session's outcome line, as the web week says it: "Over · 12.4 of 10 km", "Short · 4.8 of 6 km",
 * "Missed · 6 km planned". On target says nothing more (the done disc and the targets line already do). Null while
 * the session is to come or the server sent no outcome. `off`: beyond 15% of the plan (or missed), drawn in the
 * warning colour with its mark; nearer, the word alone.
 */
export function outcomeLine(s: PlanSession): OutcomeLine | null {
  const o = s.outcome;
  if (!o || o === 'on') return null;
  const planned = s.plannedKm ?? null;
  if (o === 'missed') return { word: 'Missed', detail: planned != null ? `${fmtKm(planned)} km planned` : null, off: true };
  const ran = s.distanceKm;
  const detail = doneLine(s) ?? (ran != null && planned != null ? `${fmtKm(ran)} of ${fmtKm(planned)} km` : null);
  const off = ran != null && planned ? Math.abs(ran / planned - 1) > TONE_WITHIN : true;
  return { word: o === 'over' ? 'Over' : 'Short', detail, off };
}

/** An extra run's line under its title: "5.3 km · Not on the plan · 28:40" (minutes when it has no distance). */
export function extraLine(x: ExtraRun): string {
  const amount = x.km != null ? `${fmtKm(x.km)} km` : x.minutes != null ? `${x.minutes} min` : null;
  return [amount, x.sub || null].filter(Boolean).join(' · ');
}
