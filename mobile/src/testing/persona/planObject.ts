// TESTS ONLY. The persona's plan in one object, as the server sends it with Plan and Today: a
// 25-week marathon plan from Mon 2 Nov 2026 to London on Sun 25 Apr 2027, read from the plan
// frame fixture (garmin_mcp/domain/fixtures/plan_frames.json: Base 1 to 8, Build 9 to 17, Peak 18
// to 22, Taper 23 to 25), on Fri 27 Nov, week 4. The persona's block is derived from the same plan
// model the screens use, so no number here is written twice.
import FRAMES from '../../features/plan/planFrames.fixture.json';
import type { BlockVM, Phase } from '../../features/plan/model';
import { peakText, planModel } from '../../features/plan/planModel';
import type { PlanSummary } from '../../features/plan/summary';

type Case = { key: string; today: string; plan: PlanSummary };
const CASES = (FRAMES as unknown as { cases: { cases: Case[] } }).cases.cases;
/** The fixture's 12-, 20-, 25- and 26-week plan objects, by length. */
export const FRAME_PLANS: Record<12 | 20 | 25 | 26, PlanSummary> = {
  12: CASES.find((c) => c.key === 'w12')!.plan,
  20: CASES.find((c) => c.key === 'w20')!.plan,
  25: CASES.find((c) => c.key === 'w25')!.plan,
  26: CASES.find((c) => c.key === 'w26')!.plan,
};

/** A Garmin-led plan whose workouts name no phase: every distance read (`gnp`), or the last six weeks not read (`gnpu`: no distance for them). Week 12 of 25. */
export const GARMIN_PLANS = {
  read: CASES.find((c) => c.key === 'gnp')!.plan,
  unread: CASES.find((c) => c.key === 'gnpu')!.plan,
};

/** The persona's plan on Fri 27 Nov 2026: week 4 of 25. */
export const PERSONA_PLAN_OBJECT: PlanSummary = {
  ...FRAME_PLANS[25], id: 'persona', name: 'London', currentWeek: 4,
  predicted: '3:20', predictedSeconds: 12040, target: '3:15', targetSeconds: 11700, basis: 'From your 10K of 43:30',
};

/** The block as the server writes it for a plan: a phase's `focus` is its purpose line. */
export function blockOf(plan: PlanSummary, now: string): BlockVM {
  const model = planModel(plan, '2026-11-27');
  const phases: Phase[] = model.phases.map((p) => ({ name: p.name, from: p.from, to: p.to, starts: p.starts, ends: p.ends, kmLow: p.kmLow, kmHigh: p.kmHigh, focus: p.purpose ?? '', purpose: p.purpose }));
  return { title: `${plan.weeks} weeks to ${plan.name}`, raceDate: model.raceDay ?? '', totalWeeks: plan.weeks, currentWeek: plan.currentWeek, phases, now, peak: peakText(model) ?? '' };
}
