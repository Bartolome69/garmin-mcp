// The plan in one object: the weeks, phases, start, peak, race day and predicted time that
// the onboarding reveal, Block, Trends and Today all show, and the only words for them.
// The server sends it as `plan` on the reveal, on Plan and on Today (garmin_mcp/domain/
// onboarding.py summary()); a server from before it sends nothing, and each screen then
// shows the strings it is given. Sample data builds the same object from one generated
// plan (features/sample/), so the four surfaces cannot disagree.
//
// Everything a screen says about a week number, a phase, the peak or the race week is worked out
// from this object by ONE module, planModel.ts; nothing else computes them.
import { dayDate, finishTime } from '../../domain/format';

/**
 * A phase of the plan. name, from, to and starts are what every server sends; ends, kmLow, kmHigh and
 * purpose come with the plan frame (garmin_mcp/domain/plan_frame.py) and are absent from an older server.
 */
export type PlanPhase = {
  name: string; from: number; to: number; starts: string;
  /** The last day of the phase: its Sunday, or the race day itself when the race week is inside. */
  ends?: string;
  /** The least and most planned kilometres in a week of the phase (the race week left out); null when not all are known. */
  kmLow?: number | null; kmHigh?: number | null;
  /** The one line of what the phase is for; null for a label with no wording. */
  purpose?: string | null;
};

/** One row per week 1..weeks, from the server's plan frame. */
export type PlanCalendarWeek = {
  n: number; start: string; phase: string | null; km: number | null;
  /** Typed optional (no server sends it yet): the kilometres actually run that week, for a week that has started. Block fills its bar from it. */
  runKm?: number | null;
  /** Typed optional (no server sends it yet): what the week was planned at before the runner moved or eased sessions. Block draws a "was planned" tick at it. */
  plannedWas?: number | null;
};

/** Typed optional: another race in the plan (a tune-up), drawn as a flag over its week. The goal race is the plan's own name and date. */
export type PlanRace = { name: string; date: string };

export type PlanSummary = {
  id: string | null;
  /** Where the plan's weeks come from: a Garmin-led plan read from the calendar, or one Daash made. Absent from an older server (planSourceOf falls back to the id). */
  source?: 'garmin' | 'daash';
  /** The goal race ("London Marathon"); null for a fitness plan. */
  name: string | null;
  /** The race's own date and the day printed from it. Null with no dated race. */
  raceDate: string | null;
  raceDay: string | null;
  /** The Monday of week 1. */
  start: string;
  startLabel: string;
  weeks: number;
  /** 0 before week 1, else 1..weeks. */
  currentWeek: number;
  phases: PlanPhase[];
  /** Null when the plan's first week or its weeks' distances are not known (a Garmin plan read part way through). */
  startKm: number | null;
  peakKm: number | null;
  peakWeek: number | null;
  /** 1 when the server sends the plan frame (raceWeek, calendar and the phases' additive fields). Absent from an older server. */
  frame?: number;
  /** The week holding the race day; null with no dated race. */
  raceWeek?: number | null;
  calendar?: PlanCalendarWeek[];
  predicted: string | null;
  predictedSeconds: number | null;
  target: string | null;
  targetSeconds: number | null;
  basis: string | null;
  /** Typed optional (no server sends them yet): other races inside the plan, each a flag on Block's weekly km chart. */
  races?: PlanRace[] | null;
  /** Typed optional (no server sends it yet): Garmin's own race prediction ("3:24:10"), shown on Block as "Prediction · Garmin". */
  garminPrediction?: string | null;
  /**
   * Typed optional (no server sends it yet): why Garmin's prediction may be out of date, as the server words it ("no race since
   * Sep"). Progress shows it under "Garmin's estimate" only when present; the app never works it out.
   */
  garminNote?: string | null;
  /** Additive: the goal race's distance in km (the race the predicted and target times are for). Absent from an older server and from a plan Daash made. */
  raceKm?: number | null;
  /** Typed optional (no server sends it yet): the longest run inside the plan so far, in km. */
  longestRunKm?: number | null;
};

/** The predicted time, written the one way (finishTime) whenever its seconds are known. */
export const predictedText = (p: PlanSummary): string | null => (p.predictedSeconds != null ? finishTime(p.predictedSeconds) : p.predicted);
export const targetText = (p: PlanSummary): string | null => (p.targetSeconds != null ? finishTime(p.targetSeconds) : p.target);

/** The race day as its own date reads: "Sun 25 Apr". Null when the plan has no dated race. */
export const raceDayText = (p: PlanSummary): string | null => (p.raceDate ? dayDate(p.raceDate) : p.raceDay);

/** "Mon 7 Dec": when week 1 starts, printed from its date. */
export const startText = (p: PlanSummary): string => dayDate(p.start);

export const weeksLine = (p: PlanSummary): string => `Your plan · ${p.weeks} weeks`;

/** The phases as the reveal's bar draws them: a name and a number of weeks. */
export const phaseList = (p: PlanSummary): { label: string; weeks: number }[] => p.phases.map((ph) => ({ label: ph.name, weeks: ph.to - ph.from + 1 }));

/** Whether a payload carries a plan summary (an older server's doesn't). */
export function hasSummary(p: PlanSummary | null | undefined): p is PlanSummary {
  return !!p && typeof p === 'object' && typeof p.weeks === 'number' && Array.isArray(p.phases) && typeof p.start === 'string';
}

/**
 * The two times Trends' prediction card shows: from the plan object when the payload has one
 * (the same words as the reveal), else from the card's own seconds, else its text.
 */
export function predictionWords(
  p: { today: string; target: string | null; todaySeconds?: number | null; targetSeconds?: number | null },
  plan?: PlanSummary | null,
): { today: string; target: string | null } {
  const today = (plan && predictedText(plan)) ?? (p.todaySeconds != null ? finishTime(p.todaySeconds) : p.today);
  const target = (plan && targetText(plan)) ?? (p.targetSeconds != null ? finishTime(p.targetSeconds) : p.target);
  return { today, target };
}

/**
 * The goal race's distance in km: the server's `raceKm`, else read from the race's name ("London Marathon", "Big Half",
 * "Park 10K"); null when neither says (never guessed from a time).
 */
export function raceKmOf(s: Pick<PlanSummary, 'name'> & { raceKm?: number | null }): number | null {
  if (typeof s.raceKm === 'number' && s.raceKm > 0) return s.raceKm;
  const name = (s.name ?? '').toLowerCase();
  const n = /(?<![\d.])(\d+(?:\.\d+)?)\s*(km|k)\b/.exec(name);
  if (n) return Number(n[1]);
  if (/\bhalf\b/.test(name)) return 21.1;
  if (/marathon/.test(name)) return 42.2;
  return null;
}

/** "Marathon", "Half marathon", else the distance itself ("10 km", "15 km"). */
export function distanceWords(km: number): string {
  if (Math.abs(km - 42.2) <= 0.5) return 'Marathon';
  if (Math.abs(km - 21.1) <= 0.3) return 'Half marathon';
  const r = Math.round(km * 10) / 10;
  return `${Number.isInteger(r) ? r : r.toFixed(1)} km`;
}
