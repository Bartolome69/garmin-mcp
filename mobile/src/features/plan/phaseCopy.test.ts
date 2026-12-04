// Block's phase cards (phaseCopy.ts): templates per phase type, filled only from the plan's own numbers.
import { describe, expect, it } from '@jest/globals';

import { FRAME_PLANS } from '../../testing/plans';
import { PINNED_TODAY } from '../../testing/sample';
import { blockWeeks } from './blockModel';
import { firstSentence, goalOf, phaseCopy, phaseFacts, successOf, typicalOf, type PhaseFacts } from './phaseCopy';
import { planModel, type PhaseInfo, type PlanModel } from './planModel';
import type { PlanSummary } from './summary';

const plan = FRAME_PLANS[20];
const model = planModel(plan, PINNED_TODAY);
const weeks = blockWeeks(model);
const copyOf = (name: string, m: PlanModel = model, p: PlanSummary | null = plan) =>
  phaseCopy(m.phases.find((x) => x.name === name)!, m, p, blockWeeks(m), PINNED_TODAY);

const facts = (over: Partial<PhaseFacts>): PhaseFacts => ({
  kind: null, raceKm: null, target: null, kmLow: null, kmHigh: null, kmPartial: false, kmWeeks: 4,
  longLow: null, longHigh: null, quality: null, hasLong: false, ...over,
});

describe('phase copy for a marathon plan', () => {
  it('fills each phase from the plan: its weeks, days, weekly km and the target', () => {
    for (const p of model.phases) {
      const c = copyOf(p.name);
      expect(c.weeks).toBe(p.from === p.to ? `Week ${p.from}` : `Weeks ${p.from} to ${p.to}`);
      expect(c.goal).toBeTruthy();
      expect(c.goalLine).toBe(firstSentence(c.goal));
      expect(c.spoken.startsWith(`${p.name}, ${c.weeks.toLowerCase()}`)).toBe(true);
      if (p.kmLow != null && p.kmHigh != null && p.kmLow !== p.kmHigh) expect(c.typical).toContain(`${p.kmLow} to ${p.kmHigh} km a week`);
    }
    expect(copyOf('Build').goal).toBe(`Get faster at marathon effort. Threshold work and longer long runs raise the pace you can hold, towards your ${plan.target} goal.`);
    expect(copyOf('Peak').goal).toMatch(/fuelling and kit practice\.$/);
  });

  it('says progress and what is next only for the phase you are in', () => {
    const now = model.phases.find((p) => p.current)!;
    const c = copyOf(now.name);
    expect(c.progress).toMatch(new RegExp(`^Week ${model.currentWeek - now.from + 1} of ${now.weeks}`));
    expect(c.next).toMatch(/^Next: /);
    expect(c.spoken.endsWith('Now.')).toBe(true);
    for (const p of model.phases.filter((x) => !x.current)) {
      expect(copyOf(p.name).progress).toBeNull();
      expect(copyOf(p.name).next).toBeNull();
    }
  });

  it('the last phase names the race week', () => {
    const last = model.phases[model.phases.length - 1];
    expect(copyOf(last.name).raceNote).toMatch(/^Race week is week \d+, /);
  });
});

describe('phase copy for a non-marathon plan', () => {
  const half: PlanSummary = { ...plan, name: 'Riverside Half', raceKm: 21.1, target: '1:32', targetSeconds: 5520 };
  const m = planModel(half, PINNED_TODAY);
  it('Build and Peak talk about the race it is for, not a marathon', () => {
    expect(copyOf('Build', m, half).goal).toBe('Get faster at half marathon effort. Threshold and interval work raise the pace you can hold, towards your 1:32 goal.');
    expect(copyOf('Peak', m, half).goal).toBe('Rehearse race day. Race-pace sessions and your longest runs, with kit practice.');
    expect(copyOf('Peak', m, half).success).toMatch(/^Race-pace sessions feel controlled/);
    for (const p of m.phases) expect(copyOf(p.name, m, half).spoken).not.toMatch(/at marathon effort|fuelling/);
  });
  it('a 10 km plan says 10 km', () => {
    expect(goalOf(facts({ kind: 'build', raceKm: 10 }), null)).toBe('Get faster at 10 km effort. Threshold and interval work raise the pace you can hold.');
  });
});

describe('missing data: nothing invented', () => {
  it('no km, no shapes: no typical week, and signals without figures', () => {
    const f = facts({ kind: 'base' });
    expect(typicalOf(f)).toBeNull();
    expect(goalOf(f, null)).toBe('Build the aerobic engine. Mostly easy running so your body handles more volume without getting hurt.');
    expect(successOf(f)).toBe('Easy runs feel easy at a steady heart rate.');
    expect(successOf(facts({ kind: 'endurance' }))).toBe('Long runs grow week by week and the day after still feels easy.');
  });
  it('quality only when known: one quality session from the weeks held', () => {
    const f = facts({ kind: 'base', quality: 1, hasLong: true, longLow: 16, longHigh: 22, kmLow: 34, kmHigh: 57 });
    expect(goalOf(f, null)).toMatch(/One quality session keeps some speed\.$/);
    expect(typicalOf(f)).toBe('1 quality session + 1 long run · long run 16 to 22 km · 34 to 57 km a week');
  });
  it('partly known weeks say "so far" and leave the peak km out of the signal', () => {
    const f = facts({ kind: 'base', kmLow: 30, kmHigh: 40, kmPartial: true });
    expect(typicalOf(f)).toBe('30 to 40 km a week so far');
    expect(successOf(f)).toBe('Easy runs feel easy at a steady heart rate.');
  });
  it('a phase name the app does not know: its own purpose, no template', () => {
    expect(goalOf(facts({}), 'Strides and hills')).toBe('Strides and hills');
    expect(goalOf(facts({}), null)).toBeNull();
    expect(successOf(facts({}))).toBeNull();
  });
  it('no plan object (an older server): no target and no race distance in the copy', () => {
    const now = model.phases.find((p) => p.current)!;
    const f = phaseFacts(now, model, null, new Map());
    expect(f.target).toBeNull();
    expect(f.raceKm).toBeNull();
    expect(phaseCopy(now, model, null, weeks, PINNED_TODAY).goal).not.toMatch(/towards your/);
  });
});

describe('a Taper that is only the race week', () => {
  // The owner-style plan: its phase line has no Taper weeks, so plan_frame makes the race week the Taper, and
  // build_frame leaves the race week out of a phase's km range (kmLow/kmHigh null). The row still shows its days and km.
  const M = model.raceWeek!;
  const race = model.weekList.find((w) => w.n === M)!;
  const taper: PhaseInfo = { ...model.phases[model.phases.length - 1], name: 'Taper', from: M, to: M, weeks: 1, kmLow: null, kmHigh: null, starts: race.start, ends: race.end, current: false, hasRace: true };
  const m: PlanModel = { ...model, phases: [...model.phases.slice(0, -1).map((p) => (p.to >= M ? { ...p, to: M - 1 } : p)), taper] };
  it('reads its km from the race week and shows its dates', () => {
    const c = phaseCopy(taper, m, plan, blockWeeks(m), PINNED_TODAY);
    expect(c.weeks).toBe(`Week ${M}`);
    expect(c.dates).toBeTruthy();
    if (race.km != null) expect(c.typical).toBe(`${race.km} km planned`);
    expect(c.raceNote).toMatch(new RegExp(`^Race week is week ${M}, `));
  });
  it('with no km known for the race week: dates only, no figure', () => {
    const bare: PlanModel = { ...m, weekList: m.weekList.map((w) => (w.n === M ? { ...w, km: null } : w)) };
    const c = phaseCopy(taper, bare, plan, blockWeeks(bare), PINNED_TODAY);
    expect(c.dates).toBeTruthy();
    expect(c.typical).toBeNull();
  });
});
