// The plan in one object: the weeks, phases, start, peak, race day and predicted time that
// the onboarding reveal, Block, Trends and Today all show, and the only words for them.
// The server sends it as `plan` on the reveal, on Plan and on Today (garmin_mcp/domain/
// onboarding.py summary()); a server from before it sends nothing, and each screen then
// shows the strings it is given. Sample data builds the same object from one generated
// plan (features/sample/), so the four surfaces cannot disagree.
import { dayDate, finishTime, shortDate } from '../../domain/format';

export type PlanPhase = { name: string; from: number; to: number; starts: string };

export type PlanSummary = {
  id: string | null;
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
  startKm: number;
  peakKm: number;
  peakWeek: number;
  predicted: string | null;
  predictedSeconds: number | null;
  target: string | null;
  targetSeconds: number | null;
  basis: string | null;
};

/** The predicted time, written the one way (finishTime) whenever its seconds are known. */
export const predictedText = (p: PlanSummary): string | null => (p.predictedSeconds != null ? finishTime(p.predictedSeconds) : p.predicted);
export const targetText = (p: PlanSummary): string | null => (p.targetSeconds != null ? finishTime(p.targetSeconds) : p.target);

/** The race day as its own date reads: "Sun 25 Apr". Null when the plan has no dated race. */
export const raceDayText = (p: PlanSummary): string | null => (p.raceDate ? dayDate(p.raceDate) : p.raceDay);

/** "Mon 7 Dec": when week 1 starts, printed from its date. */
export const startText = (p: PlanSummary): string => dayDate(p.start);

export const weeksLine = (p: PlanSummary): string => `Your plan · ${p.weeks} weeks`;
export const peakLine = (p: PlanSummary): string => (p.peakWeek ? `Peak week ${p.peakWeek} · ${p.peakKm} km` : '');
/** "Week 7 of 20", or null before week 1. */
export const weekOf = (p: PlanSummary): string | null => (p.currentWeek > 0 ? `Week ${p.currentWeek} of ${p.weeks}` : null);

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

/** A phase's start as a runner reads it: "18 Jan" from an ISO date, and any other words (an older server's "now", "4 Jan") as they are. */
export const startsWords = (starts: string): string => (/^\d{4}-\d{2}-\d{2}$/.test(starts) ? shortDate(starts) : starts);
