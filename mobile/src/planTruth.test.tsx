// One plan, four surfaces. The onboarding reveal, Block, Trends and Today show the same weeks,
// phases, peak km and predicted time, in one format (3:20), because they read one object
// (features/plan/summary.ts). Loaded here from the one sample plan, and from one stored plan the
// server's engines made (garmin_mcp/domain/fixtures/plan_surfaces.json); and from a server that
// predates the object, where each screen shows the words it is given.
import { describe, expect, it, jest } from '@jest/globals';
import { render, screen, within } from '@testing-library/react-native';
import { readFileSync } from 'fs';
import { join } from 'path';

import { daysBetween, mondayOf } from './data/today';
import { addDays, finishTime } from './domain/format';
import { BlockView } from './features/plan/BlockView';
import type { PlanVM } from './features/plan/model';
import { planModel } from './features/plan/planModel';
import { hasSummary, predictedText, type PlanSummary } from './features/plan/summary';
import { TrendsView } from './features/plan/TrendsView';
import { RevealView } from './features/onboarding/views';
import type { Reveal } from './features/onboarding/model';
import { sampleReveal } from './features/sample/onboarding';
import { MIN_PLAN_WEEKS, samplePlan, setUpSamplePlan } from './features/sample/plan';
import { samplePlanVM } from './features/sample/planVM';
import { sampleRace } from './features/sample/race';
import { sampleToday } from './features/sample/today';
import type { TodayVM } from './features/today/model';
import { TodayView, type TodayActions } from './features/today/TodayView';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';

const FIXTURES = join(__dirname, '..', '..', 'garmin_mcp', 'domain', 'fixtures');
const fixture = <T,>(name: string) => (JSON.parse(readFileSync(join(FIXTURES, name), 'utf8')) as { cases: T }).cases;

const noop = jest.fn();
const actions = (): TodayActions => ({ signal: noop, recommended: noop, options: noop, how: noop, askWhy: noop, openSession: noop, refresh: noop });
const wrap = (children: React.ReactNode) => <ThemeProvider><FlagsProvider initial={DEFAULT_FLAGS}>{children}</FlagsProvider></ThemeProvider>;

/** What each surface says about the plan, read from what it draws. */
async function said(reveal: Reveal, plan: PlanVM, today: TodayVM) {
  await render(wrap(<RevealView r={reveal} coach={false} brand onSend={noop} />));
  const revealPhases = /^Phases: (.*)$/.exec(screen.getByTestId('phases').props.accessibilityLabel)![1];
  const out = {
    reveal: {
      kicker: screen.getByText(/^Step 3 of 3 · /).props.children as string,
      phases: revealPhases,
      predicted: screen.queryByTestId('predicted')?.props.accessibilityLabel as string | undefined,
      target: screen.queryByTestId('target')?.props.accessibilityLabel as string | undefined,
      volume: screen.getByTestId('volume').props.accessibilityLabel as string,
    },
  } as Record<string, any>;
  await screen.unmount();

  await render(wrap(<BlockView block={plan.block} plan={plan.plan} today={plan.today} onChange={noop} />));
  out.block = {
    bar: screen.getByTestId('block-timeline').props.accessibilityLabel as string,
    title: screen.getByTestId('block-title').props.children as string,
    now: screen.getByTestId('block-now').props.accessibilityLabel as string,
    // The coach line over the chart: "Volume builds to 77 km in week 22, then tapers for …" (only with a plan object).
    note: screen.queryByTestId('block-note') ? (within(screen.getByTestId('block-note')).getByText(/^Volume/).props.children as string).replace(/\u00a0/g, ' ') : undefined,
  };
  await screen.unmount();

  await render(wrap(<TrendsView vm={plan.trends} plan={plan.plan} onTrim={noop} />));
  const card = screen.queryByTestId('prediction');
  out.trends = card ? {
    today: within(card).getByLabelText(/^Today /).props.accessibilityLabel as string,
    target: within(card).queryByLabelText(/^Your target /)?.props.accessibilityLabel as string | undefined,
  } : null;
  await screen.unmount();

  await render(wrap(<TodayView vm={today} coach={false} brand fontScale={1} fresh={null} refreshing={false} error={null} actions={actions()} />));
  out.today = { kicker: (screen.getByTestId('kicker').props.children as string).replace(/\u00a0/g, ' '), title: screen.getAllByRole('header')[0].props.children as string };
  await screen.unmount();
  return out;
}

/** ", Build" (and ", race week") after "You are in week 12": the phase whose weeks hold this week, from the plan object's own fields. */
function held(s: PlanSummary): string {
  const phase = s.phases.find((p) => s.currentWeek >= p.from && s.currentWeek <= p.to)?.name;
  const race = s.raceWeek === s.currentWeek;
  return phase ? `, ${phase}${race ? ', race week' : ''}` : race ? ', race week' : '';
}

/** The numbers every surface must agree on, written the way a runner reads them. */
function expected(s: PlanSummary, today: string) {
  const phases = s.phases.map((p) => ({ name: p.name, weeks: p.to - p.from + 1, from: p.from, to: p.to }));
  return {
    revealPhases: phases.map((p) => `${p.name} ${p.weeks} weeks`).join(', '),
    // The timeline's whole spoken summary, written out here from the plan object's own fields.
    blockBar: [`Plan timeline, ${s.weeks} weeks.`, `${phases.map((p) => `${p.name} weeks ${p.from} to ${p.to}`).join(', ')}.`,
      s.currentWeek ? `You are in week ${s.currentWeek}${held(s)}.` : today < s.start ? `The plan starts ${s.startLabel}.` : 'The plan has finished.',
      s.peakWeek ? `Peak week is week ${s.peakWeek}.` : null, s.raceWeek ? `Race week is week ${s.raceWeek}.` : null].filter(Boolean).join(' '),
    now: s.currentWeek ? `This week, Week ${s.currentWeek} of ${s.weeks}` : today < s.start ? `This week, Starts ${s.startLabel}` : 'This week, Plan finished',
    peak: `${s.peakKm} km in week ${s.peakWeek}`,
    volume: `km in week 1 · peak ${s.peakKm}`,
    predicted: finishTime(s.predictedSeconds!),
    target: finishTime(s.targetSeconds!),
  };
}

const FORMAT = /^\d{1,2}:\d{2}$/;

function agree(out: Awaited<ReturnType<typeof said>>, s: PlanSummary, today: string) {
  const e = expected(s, today);
  // Weeks and phases: the reveal and Block draw the same ones.
  expect(out.reveal.phases).toBe(e.revealPhases);
  expect(out.reveal.kicker).toBe(`Step 3 of 3 · Your plan · ${s.weeks} weeks`);
  // The chart's name opens with the timeline's whole summary (then the planned km and this week's distance).
  expect(out.block.bar.startsWith(e.blockBar)).toBe(true);
  expect(out.block.now).toBe(e.now);
  expect(out.block.title).toContain(`${s.weeks} weeks`);
  // Peak km: the reveal, Block.
  expect(out.reveal.volume).toBe(`${e.volume}, ${s.startKm}`);
  expect(out.block.note).toContain(e.peak);
  // The predicted time: the same words on all three that say it, in one format.
  expect(out.reveal.predicted).toBe(`Predicted now, ${e.predicted}`);
  expect(out.reveal.target).toBe(`Target, ${e.target}`);
  expect(out.trends.today).toBe(`Today ${e.predicted}`);
  expect(out.trends.target).toBe(`Your target ${e.target}`);
  for (const t of [e.predicted, e.target]) expect(t).toMatch(FORMAT);
  // Today: the week it is, the same week and phase as Block's timeline says is now.
  if (s.currentWeek) {
    const phase = s.phases.find((p) => s.currentWeek >= p.from && s.currentWeek <= p.to)!.name;
    expect(out.today.kicker).toContain(`Week ${s.currentWeek} of ${s.weeks} · ${s.currentWeek === s.raceWeek ? 'Race week' : phase}`);
  }
}

const DAYS = ['2026-11-30', '2026-12-07', '2026-12-31', '2027-01-22', '2027-03-15', '2027-04-19', '2027-04-25'];

describe('the sample: one plan on all four surfaces', () => {
  it.each(DAYS)('on %s, once the runner has taken the plan the reveal showed', async (day) => {
    const race = sampleRace(day);
    // What "Looks right" does in sample mode (onboarding/source.ts): the plan shown is the plan the sample is.
    setUpSamplePlan(day);
    const reveal = sampleReveal({ kind: 'race', ...race }, day, false);
    const plan = samplePlanVM(day, false);
    const today = sampleToday(day, false);
    expect(hasSummary(plan.plan) && hasSummary(today.plan) && hasSummary(reveal.plan)).toBe(true);
    // One object: the three payloads hold equal plans.
    expect(plan.plan).toEqual(today.plan);
    expect(reveal.plan).toEqual(plan.plan);
    agree(await said(reveal, plan, today), plan.plan!, day);
  });
});

describe('the sample\'s onboarding is dated from the device, on any day', () => {
  it.each(DAYS)('on %s: the plan starts next Monday, runs to the race, and week 1 has not passed', (day) => {
    const next = addDays(mondayOf(day), 7);
    const reveal = sampleReveal({ kind: 'race', ...sampleRace(day) }, day, false);
    const plan = reveal.plan!;
    expect(plan.start >= next).toBe(true);
    expect(reveal.starts).toBe(plan.start);
    expect(reveal.week1.every((s) => s.date >= plan.start && s.date <= addDays(plan.start, 6))).toBe(true);
    expect(reveal.week1.length).toBeGreaterThan(0);
    // To the race's own week, the weeks counted from where it starts.
    expect(plan.raceDate).not.toBeNull();
    expect(plan.weeks).toBe(daysBetween(plan.start, mondayOf(plan.raceDate!)) / 7 + 1);
    expect(plan.phases[0].from).toBe(1);
    expect(plan.phases[plan.phases.length - 1].to).toBe(plan.weeks);
    expect(reveal.phases.reduce((n, p) => n + p.weeks, 0)).toBe(plan.weeks);
    expect(reveal.kicker).toBe(`Your plan · ${plan.weeks} weeks`);
    expect(reveal.because).toContain(`your ${plan.weeks} weeks`);
    expect(plan.currentWeek).toBe(0);
    expect(plan.peakKm).toBe(77);
    // The peak lies in Peak, the last of the weeks that build, and the race week is the last.
    const model = planModel(plan, day);
    expect(model.phases.find((p) => p.hasPeak)?.name).toBe('Peak');
    expect(model.raceWeek).toBe(plan.weeks);
    expect(reveal.predicted).toBe('3:20');
  });
  it('a plan that has begun is not what a new runner gets: its remaining weeks, with the first week\'s own distance', () => {
    const day = '2027-01-22';
    const demo = samplePlanVM(day, false).plan!;
    const reveal = sampleReveal({ kind: 'race', ...sampleRace(day) }, day, false).plan!;
    expect(demo.currentWeek).toBeGreaterThan(0);
    expect(reveal.weeks).toBeLessThan(demo.weeks);
    expect(reveal.raceDate).toBe(demo.raceDate);
    expect(reveal.peakKm).toBe(demo.peakKm);
    expect(reveal.predictedSeconds).toBe(demo.predictedSeconds);
    expect(reveal.startKm).toBe(Math.round(samplePlan(day).weeks[reveal.start === demo.start ? 0 : (daysBetween(demo.start, reveal.start) / 7)].km));
  });
  it('with the race close the plan is made for next year\'s', () => {
    const day = '2027-04-19';
    const reveal = sampleReveal({ kind: 'race', ...sampleRace(day) }, day, false).plan!;
    expect(reveal.raceDate! > '2027-06-01').toBe(true);
    expect(reveal.weeks).toBeGreaterThanOrEqual(MIN_PLAN_WEEKS);
  });
});

describe('one stored plan the server\'s engines made (plan_surfaces.json)', () => {
  const surfaces = fixture<{ reveal: PlanSummary; later: { today: string; plan: PlanSummary }[] }>('plan_surfaces.json');
  const onboarding = fixture<{ reveal: Reveal }>('onboarding.json');

  it('the reveal\'s plan and every later day\'s are one plan, and the surfaces say the same of it', async () => {
    for (const later of surfaces.later) {
      // Only the week it is changes between days.
      expect({ ...later.plan, currentWeek: 0 }).toEqual({ ...surfaces.reveal, currentWeek: 0 });
      // The strings an older client would show are deliberately different: the plan object is what is drawn.
      const reveal: Reveal = { ...onboarding.reveal, plan: surfaces.reveal, kicker: 'Your plan · 99 weeks', predicted: '9:99', startKm: 1, peakKm: 2 };
      const base = samplePlanVM('2026-12-14', false);
      const plan: PlanVM = { ...base, today: later.today, plan: later.plan, block: { ...base.block!, title: 'x weeks to y', peak: 'Peak week 1 · 1 km', totalWeeks: 3 },
        trends: { ...base.trends, prediction: { race: 'London', today: '9:99', target: '9:98', basis: '' } } };
      const today: TodayVM = { ...sampleToday('2026-12-14', false), plan: later.plan };
      const out = await said(reveal, plan, today);
      agree(out, later.plan, later.today);
      // A plan that hasn't started has no week to say.
      expect(/Week \d+ of/.test(out.today.kicker)).toBe(later.plan.currentWeek > 0);
    }
  });
});

describe('a server that predates the plan object', () => {
  it('each screen shows the words it is given: never the sample\'s', async () => {
    const day = '2027-01-22';
    const reveal = { ...sampleReveal({ kind: 'race', ...sampleRace(day) }, day, false), plan: undefined, kicker: 'Your plan · 12 weeks', predicted: '4:05', phases: [{ label: 'Base', weeks: 12 }] } as Reveal;
    const base = samplePlanVM(day, false);
    const plan: PlanVM = { ...base, plan: undefined, block: { ...base.block!, title: '12 weeks to Berlin', totalWeeks: 12, currentWeek: 3, phases: [{ name: 'Base', from: 1, to: 12, starts: 'now', focus: 'Easy' }],
      now: 'Week 3 of 12 · 40 km', peak: 'Peak week 8 · 55 km' }, trends: { ...base.trends, prediction: { race: 'Berlin', today: '4:05', target: '3:59', basis: 'from your runs' } } };
    const today: TodayVM = { ...sampleToday(day, false), plan: undefined, kicker: ['Fri 22 Jan', 'Week 3 of 12'], title: 'Berlin in 90 days' };
    const out = await said(reveal, plan, today);
    expect(out.reveal.kicker).toBe('Step 3 of 3 · Your plan · 12 weeks');
    expect(out.reveal.phases).toBe('Base 12 weeks');
    expect(out.reveal.predicted).toBe('Predicted now, 4:05');
    expect(out.block.title).toBe('12 weeks to Berlin');
    // An older server: the block's own strings (its peak lies in its one phase, so it is drawn), with no dates.
    expect(out.block.bar).toContain('Peak week is week 8.');
    expect(out.block.note).toBeUndefined();
    expect(out.trends.today).toBe('Today 4:05');
    expect(out.today.kicker).toBe('Fri 22 Jan · Week 3 of 12');
    expect(JSON.stringify(out)).not.toContain('London');
    expect(predictedText({ predictedSeconds: null, predicted: '4:05' } as PlanSummary)).toBe('4:05');
  });
});
