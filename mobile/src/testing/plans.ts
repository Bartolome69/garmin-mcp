// TESTS ONLY. Plans of 12, 20, 25 and 26 weeks, and what a screen is handed for them, for the tests
// that hold Week, Block, Today and the Coach to one plan model: the plan objects are the plan
// frame fixture's (garmin_mcp/domain/fixtures/plan_frames.json, invented plans to a Sunday race in
// London), a Plan view model with a week for any Monday of them, and the older servers' shapes
// (a plan object with no frame, a block with no plan object, a Garmin plan with no phases).
import { daysBetween } from '../data/today';
import { addDays, DAYS, parseDate } from '../domain/format';
import type { BlockVM, PlanDay, PlanVM, PlanWeek } from '../features/plan/model';
import { planModel, weekRangeWords } from '../features/plan/planModel';
import type { PlanSummary } from '../features/plan/summary';
import { blockOf, FRAME_PLANS, GARMIN_PLANS } from './persona/planObject';

export { FRAME_PLANS, GARMIN_PLANS };
export const LENGTHS = [12, 20, 25, 26] as const;

/** The plan object as the fixture has it, with this week set to week `n` (0 outside the plan). */
export const planAt = (weeks: 12 | 20 | 25 | 26, n: number): PlanSummary => ({ ...FRAME_PLANS[weeks], currentWeek: n });

/** The Monday of week `n` of a plan (week 0 is the Monday before week 1; week M + 1 the Monday after the last). */
export const mondayOfWeek = (plan: PlanSummary, n: number): string => addDays(plan.start, 7 * (n - 1));

/** An older server's plan object: no frame, no calendar, no race week, and no additive fields on its phases. */
export function withoutFrame(plan: PlanSummary): PlanSummary {
  const { frame: _f, raceWeek: _r, calendar: _c, ...rest } = plan;
  return { ...rest, phases: plan.phases.map((p) => ({ name: p.name, from: p.from, to: p.to, starts: p.starts })) };
}

/** A Garmin plan read part way through whose workouts name no phase, with NO distance for any week (the strictest case). `GARMIN_PLANS` are the two the server really sends: distances where read, none where not. */
export function withoutPhases(plan: PlanSummary): PlanSummary {
  return {
    ...plan, phases: [], peakWeek: null, peakKm: null, startKm: null,
    calendar: (plan.calendar ?? []).map((w) => ({ ...w, phase: null, km: null })),
  };
}

const week = (monday: string, title: string): PlanWeek => {
  const days: PlanDay[] = Array.from({ length: 7 }, (_, i) => {
    const date = addDays(monday, i);
    return { date, dow: DAYS[i].toUpperCase(), day: parseDate(date).d, today: false, sessions: [] };
  });
  return { start: monday, number: 0, title, summary: `${weekRangeWords(monday)} · 0 of 0 km`, days };
};

/**
 * The Plan view model for a plan on week `n`: the window of five weeks (the one before, this one, three after), each with a
 * title as an OLDER server wrote it ("Week 7 · Build"), so a screen that draws the plan model's own title is told from one
 * that draws the server's. `block` is the server's block for the plan (its own strings), or null.
 */
export function planVM(plan: PlanSummary, opts: { block?: boolean; plan?: boolean } = {}): PlanVM {
  const model = planModel(plan, plan.currentWeek > 0 ? addDays(plan.start, 7 * (plan.currentWeek - 1)) : plan.start);
  const current = plan.currentWeek > 0 ? mondayOfWeek(plan, plan.currentWeek) : addDays(plan.start, -7);
  const weeks = [-1, 0, 1, 2, 3].map((i) => {
    const monday = addDays(current, 7 * i);
    const n = daysBetween(plan.start, monday) / 7 + 1;
    const phase = n >= 1 && n <= plan.weeks ? model.weekList[n - 1].phase : null;
    return week(monday, n >= 1 && n <= plan.weeks ? `Week ${n} · ${phase ?? 'Base'}` : i === 0 ? 'This week' : 'Week of ...');
  });
  return {
    today: current,
    currentWeek: current,
    weeks,
    block: opts.block === false ? null : blockOf(plan, plan.currentWeek > 0 ? `Week ${plan.currentWeek} of ${plan.weeks} · 54 km` : `Starts ${plan.startLabel}`),
    trends: { load: { weeks: [], caption: '', warning: null }, prediction: null, trend: null },
    basis: null,
    plan: opts.plan === false ? null : plan,
  };
}

/** The block as an OLDER server wrote it: its phases' `focus` is the phase name again, and their starts are words. */
export function oldBlock(plan: PlanSummary): BlockVM {
  const b = blockOf(plan, plan.currentWeek > 0 ? `Week ${plan.currentWeek} of ${plan.weeks} · 54 km` : `Starts ${plan.startLabel}`);
  return { ...b, phases: b.phases.map((p) => ({ name: p.name, from: p.from, to: p.to, starts: p.from === 1 ? 'now' : '4 Jan', focus: p.name })) };
}
