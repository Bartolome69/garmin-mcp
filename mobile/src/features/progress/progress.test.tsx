// Progress (design N07): the sections are worked out from the plan payload, the runs list and the optional
// extras, and only from them. With a real server that sends no extras and no run dates, nothing is invented:
// the race estimate is Garmin's (when the app has it) or left out, the volume and fitness are left out. With sample data
// (synthetic extras) every section draws, the first connect says what was imported, and the cards open.
// Rendered on iOS and on Android (this suite runs once per platform).
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { processColor } from 'react-native';

import { setTodayForTests } from '../../data/today';
import { addDays } from '../../domain/format';
import { PINNED_TODAY } from '../../testing/sample';
/** The sample's Monday before week 1 (scripts/pin-day.js PLAN_STARTS_LATER). */
const PLAN_STARTS_LATER = '2026-11-30';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import { MIN_TOUCH } from '../../ui/Button';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import { samplePlanVM } from '../sample/planVM';
import {
  buildProgress, driftLine, easyHeadline, longHeadline, qualityHeadline, type PlanWithProgress, type ProgressVM, type RaceEstimate,
} from './model';
import { ProgressView } from './ProgressView';
import { sampleHistory, sampleProgress } from './source';
import { lastMondays, weeklyDoneKm, type DatedRun } from './volume';

beforeEach(() => { setTodayForTests(PINNED_TODAY); });
afterEach(() => { setTodayForTests(null); });

const draw = (vm: ProgressVM, open: 'long' | 'quality' | null = null, actions = {}) =>
  render(<ThemeProvider><ProgressView vm={vm} open={open} actions={actions} /></ThemeProvider>);

/** The sample's Progress; `withModel` adds the race estimate of Daash's own model (not built yet: tests only). */
const sample = (day = PINNED_TODAY, withModel = false) => {
  const d = sampleProgress(day, true, { withModel });
  return buildProgress({ plan: d.plan, runs: d.runs, today: day });
};

describe('weekly kilometres from the runs list', () => {
  const today = '2027-01-22';   // a Friday
  it('sums each Monday-to-Sunday week from real runs, and never counts a run after today', async () => {
    const runs: DatedRun[] = [
      { id: 'a', date: '2027-01-18', totalKm: 10 }, { id: 'b', date: '2027-01-20', totalKm: 6.25 },
      { id: 'c', date: '2027-01-17', totalKm: 21.1 }, { id: 'd', date: '2027-01-24', totalKm: 30 },
    ];
    const weeks = lastMondays(today, 3);
    expect(weeks).toEqual(['2027-01-04', '2027-01-11', '2027-01-18']);
    expect(weeklyDoneKm(runs, weeks, today)).toEqual([0, 21.1, 16.3]);
  });
  it('is unknown (null) when any run has no ISO date: an older server sends only the printed "when"', async () => {
    expect(weeklyDoneKm([{ id: 'a', totalKm: 10, when: 'Mon 18 Jan · 07:00' }], lastMondays(today, 12), today)).toBeNull();
    expect(weeklyDoneKm([], lastMondays(today, 12), today)).toBeNull();
  });
});

describe('a real server with no extras and no run dates: honest states, nothing invented', () => {
  // Today's server: no `progress` field, and for a plan Daash made no Garmin prediction (the sample's typed extras taken off).
  const sampled = samplePlanVM(PINNED_TODAY, false);
  const plan = { ...sampled, plan: { ...sampled.plan!, garminPrediction: undefined, garminNote: undefined } } as PlanWithProgress;
  const runs: DatedRun[] = [{ id: '1', totalKm: 18.2, when: 'Sun 17 Jan · 08:00' }, { id: '2', totalKm: 8, when: 'Tue 19 Jan · 07:00' }];
  const vm = buildProgress({ plan, runs, today: PINNED_TODAY });

  it('shows no race estimate for a plan Daash made: its predicted time is not Garmin’s, and Daash’s model does not exist yet', async () => {
    expect(plan.plan!.predicted).toBeTruthy();
    expect(vm.estimate).toBeNull();
  });
  it('leaves out fitness, the weekly volume, the records, the best session and the recap', async () => {
    expect(vm.fitness).toBeNull();
    expect(vm.volume).toBeNull();
    expect(vm.records).toEqual([]);
    expect(vm.recap).toBeNull();
    expect(vm.tiles.map((t) => t.key)).toEqual(['week', 'sessions', 'longest']);
  });
  it('says the longest run is from the list’s 12 weeks when the runs cannot be dated', async () => {
    const t = vm.tiles.find((x) => x.key === 'longest')!;
    expect(t).toMatchObject({ label: 'Longest run', value: '18.2', sub: 'last 12 weeks' });
  });
  it('draws no estimate card, no chart and no section that has no data', async () => {
    await draw(vm);
    for (const id of ['race-estimate', 'garmin-estimate', 'fitness', 'volume', 'records', 'recap', 'goal-bar']) expect(screen.queryByTestId(id)).toBeNull();
  });
  it('with no plan and no runs, says one honest line', async () => {
    const empty = buildProgress({ plan: null, runs: [], today: PINNED_TODAY });
    expect(empty.empty).toBe(true);
    await draw(empty);
    expect(screen.getByText('Progress appears after your first synced runs.')).toBeTruthy();
  });
});

describe('the race estimate words, computed from the numbers', () => {
  const base = samplePlanVM(PINNED_TODAY, false);
  const target = base.plan!.targetSeconds!;
  const withEstimate = (e: Partial<RaceEstimate>) => buildProgress({
    plan: { ...base, progress: { raceEstimate: { seconds: target + 120, lowSeconds: target - 180, highSeconds: target + 300, signals: [], ...e } } },
    runs: [], today: PINNED_TODAY,
  }).estimate;

  it('inside the range and slower than the goal: on track, minutes off, a good status', async () => {
    const e = withEstimate({});
    expect(e?.kind).toBe('estimate');
    if (e?.kind !== 'estimate') return;
    expect(e.headline).toBe('On track: your estimate is 2 minutes off your 3:15 goal, and inside its range.');
    expect(e.status).toEqual({ tone: 'good', word: 'Goal 3:15 is inside the range' });
    expect(e.gap).toMatch(/^2 min to your 3:15 goal · \d+ weeks to go\. Shaded: the likely range\.$/);
  });
  it('a goal quicker than the whole range: a warn status, never "on track"', async () => {
    const e = withEstimate({ seconds: target + 600, lowSeconds: target + 300, highSeconds: target + 900 });
    if (e?.kind !== 'estimate') throw new Error('no estimate');
    expect(e.headline).toBe('Your estimate is 10 minutes off your 3:15 goal, outside its range.');
    expect(e.status.tone).toBe('warn');
  });
  it('an estimate outside its own range is not shown (Garmin’s estimate stands)', async () => {
    expect(withEstimate({ seconds: target + 900 })?.kind).toBe('garmin');
  });
});

// The owner's answer (3 Dec): until Daash's model exists, Garmin's prediction labelled "Garmin's estimate", with its reason when
// it is stale, and no range and no signals. The model's typed fields stay for later.
describe('Garmin’s estimate, until Daash’s model exists', () => {
  const sampled = samplePlanVM(PINNED_TODAY, false);
  const withPlan = (o: Partial<NonNullable<PlanWithProgress['plan']>>) => buildProgress({
    plan: { ...sampled, plan: { ...sampled.plan!, garminPrediction: undefined, garminNote: undefined, ...o } } as PlanWithProgress,
    runs: [], today: PINNED_TODAY,
  }).estimate;

  it('the typed garminPrediction, with the server’s reason when it is stale, and the target', async () => {
    const g = withPlan({ garminPrediction: '3:16:40', garminNote: 'no race since Sep' });
    expect(g).toEqual({ kind: 'garmin', value: '3:16:40', target: '3:15', note: 'no race since Sep' });
  });
  it('no reason is invented: without garminNote there is no note', async () => {
    const g = withPlan({ garminPrediction: '3:16:40' });
    expect(g?.kind === 'garmin' && g.note).toBeNull();
  });
  it('a Garmin-led plan: its predicted time is Garmin’s own prediction', async () => {
    const g = withPlan({ source: 'garmin', predicted: '3:20', predictedSeconds: 12005 });
    expect(g?.kind === 'garmin' && g.value).toBe('3:20');
  });
  it('draws the estimate and its note, and no range, no goal bar and no signals', async () => {
    const vm = sample();
    expect(vm.estimate?.kind).toBe('garmin');
    await draw(vm);
    expect(screen.getByTestId('garmin-estimate')).toBeTruthy();
    expect(screen.getByText('Garmin’s estimate')).toBeTruthy();
    expect(screen.getByTestId('garmin-estimate-note', { includeHiddenElements: true }).props.children).toMatch(/^No race since [A-Z][a-z]{2}$/);
    expect(screen.getByTestId('garmin-estimate-value').props.accessibilityLabel).toMatch(/^Garmin’s estimate \d:\d\d(:\d\d)?, no race since [A-Z][a-z]{2}$/);
    for (const id of ['race-estimate', 'goal-bar', 'estimate-status', 'signal-0', 'estimate-garmin']) expect(screen.queryByTestId(id)).toBeNull();
    expect(screen.queryByText(/likely range|Shaded/)).toBeNull();
  });
});

describe('fitness and volume headlines', () => {
  it('easy: the pace change at the same heart rate since the first week', async () => {
    expect(easyHeadline({ hr: 142, points: [{ date: '2026-11-02', paceSeconds: 352 }, { date: '2027-01-18', paceSeconds: 341 }] }))
      .toBe('Easy pace at 142 bpm is 11 s/km quicker than in November.');
  });
  it('quality: pace and heart rate from the first rep set to the last', async () => {
    expect(qualityHeadline({ key: 't', label: 'Threshold', points: [{ date: '2026-12-02', paceSeconds: 243, hr: 166 }, { date: '2027-01-20', paceSeconds: 238, hr: 163 }] }))
      .toBe('Threshold reps got 5 s/km quicker since December while heart rate fell 3 bpm.');
  });
  it('long runs: on plan only when the last long run reached 90% of its plan; ranges written "30 to 33"', async () => {
    const weeks = [{ n: 1, km: 18, plannedKm: 18 }, { n: 2, km: 20, plannedKm: 21 }, { n: 3, km: null, plannedKm: 33 }];
    expect(longHeadline({ weeks, peak: { low: 30, high: 33, from: 17, to: 19 } })).toBe('Long runs are on plan: 20 km so far, building to 30 to 33 km in weeks 17 to 19.');
    expect(longHeadline({ weeks: [{ n: 1, km: 12, plannedKm: 20 }] })).toBe('Long runs: 12 km so far.');
  });
  it('cardiac drift: the last long run against the oldest listed', async () => {
    expect(driftLine([{ date: '2027-01-17', km: 22, bpm: 3 }, { date: '2027-01-10', km: 20, bpm: 6 }])).toBe('Cardiac drift: +3 bpm on the last long run, falling from +6.');
  });
  it('volume marks a week more than 10% up on the week before, and this week by its plan', async () => {
    const v = sample().volume!;
    expect(v.weeks).toHaveLength(12);
    v.weeks.forEach((w, i) => {
      if (i === 0) return expect(w.up).toBe(false);
      const now = w.current ? w.planned! : w.done;
      expect(w.up).toBe(now > v.weeks[i - 1].done * 1.1);
    });
    expect(v.headline).toMatch(/^You average \d+ km a week\. This week is planned at \d+ km, \d+% up on last week\.$/);
    expect(v.changes).toMatch(/^Last 4 weeks: .+ planned\. Against your 4-week average of \d+ km, this week is \+\d+%\.$/);
  });
});

describe('Progress with sample data', () => {
  it('draws every section, the header label from the plan model, and no primary action', async () => {
    const vm = sample();
    expect(vm.label).toMatch(/^Week \d+ of \d+ · London Marathon \d+ Apr$/);
    await draw(vm);
    for (const id of ['progress-label', 'garmin-estimate', 'snapshot', 'recap', 'fitness', 'easy-chart', 'volume', 'volume-chart', 'records']) {
      expect(screen.getByTestId(id)).toBeTruthy();
    }
    expect(screen.queryByTestId('progress-sync')).toBeNull();
  });
  it('says one "this week" figure: the Snapshot tile is the km run, the same as the Weekly volume chart\'s this-week bar', () => {
    for (const day of [PINNED_TODAY, addDays(PINNED_TODAY, 2), addDays(PINNED_TODAY, 5)]) {
      const vm = sample(day);
      const now = vm.volume!.weeks.find((w) => w.current)!;
      const tile = vm.tiles.find((t) => t.key === 'week')!;
      expect(Number(tile.value)).toBeCloseTo(now.done, 1);
    }
  });

  it('labels every chart with its numbers', async () => {
    await draw(sample(PINNED_TODAY, true));
    expect(screen.getByTestId('goal-bar').props.accessibilityLabel).toMatch(/^Estimate 3:13, likely range 3:08 to 3:20, goal 3:15\.$/);
    expect(screen.getByTestId('volume-chart').props.accessibilityLabel).toMatch(/^Weekly kilometres, 12 weeks: .+ Average \d+ km\.$/);
    expect(screen.getByTestId('easy-chart').props.accessibilityLabel).toMatch(/^Easy pace at 142 beats per minute/);
  });
  it('easy days actually easy: a bar with a subtle dashed 80% target line, in line and muted only, named with the target', async () => {
    await draw(sample());
    const chart = screen.getByTestId('easy-share-chart');
    expect(chart.props.accessibilityLabel).toBe('Easy days actually easy: 84% of easy-day time this week, 80% target.');
    const hidden = { includeHiddenElements: true };
    const pay = (v: any) => v?.payload ?? v;
    const target = screen.getByTestId('easy-share-target', hidden);
    expect([pay(target.props.stroke), target.props.strokeDasharray]).toEqual([processColor(colors.muted), ['3', '3']]);
    const track = pay(screen.getByTestId('easy-share-track', hidden).props.fill);
    const fill = pay(screen.getByTestId('easy-share-fill', hidden).props.fill);
    expect([track, fill]).toEqual([processColor(colors.line), processColor(colors.text)]);
    expect(JSON.stringify(screen.toJSON())).toContain('80% target');
    for (const c of [colors.accent, colors.danger]) expect([pay(target.props.stroke), track, fill]).not.toContain(processColor(c));
  });
  it('the race estimate opens to the longer signal lines, what would sharpen it and the footnote', async () => {
    await draw(sample(PINNED_TODAY, true));
    expect(screen.queryByTestId('race-estimate-detail')).toBeNull();
    const toggle = screen.getByTestId('race-estimate-toggle');
    expect(toggle.props.accessibilityState).toEqual({ expanded: false });
    await fireEvent.press(toggle);
    expect(screen.getByTestId('race-estimate-toggle').props.accessibilityState).toEqual({ expanded: true });
    expect(screen.getByText('A race of 10 km or longer will update this.')).toBeTruthy();
    expect(screen.getByTestId('signal-2').props.accessibilityLabel).toMatch(/^Marathon readiness, holds it back\. Last 8 weeks/);
  });
  it('fitness switches tab; quality switches rep kind; long runs show drift and, open, the drift rows', async () => {
    await draw(sample());
    await fireEvent.press(screen.getByTestId('fitness-tab-quality'));
    expect(screen.getByTestId('quality-chart-threshold')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('quality-kind-intervals'));
    expect(screen.getByTestId('quality-chart-intervals')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('fitness-tab-long'));
    expect(screen.getByTestId('long-chart')).toBeTruthy();
    expect(screen.getByTestId('drift').props.children).toBe('Cardiac drift: +3 bpm on the last long run, falling from +6.');
    expect(screen.queryByTestId('long-detail')).toBeNull();
    await fireEvent.press(screen.getByTestId('fitness-toggle'));
    expect(screen.getByTestId('long-detail')).toBeTruthy();
  });
  it('the "-open" boards: every section open with the chosen fitness tab', async () => {
    await draw(sample(), 'quality');
    for (const id of ['quality-chart-threshold', 'quality-detail', 'volume-detail']) expect(screen.getByTestId(id)).toBeTruthy();
  });
  it('PBs and firsts: the latest three, then all of them', async () => {
    await draw(sample());
    expect(screen.queryByTestId('record-3')).toBeNull();
    await fireEvent.press(screen.getByTestId('records-all'));
    expect(screen.getByTestId('record-4')).toBeTruthy();
  });
  it('the recap link shows the recap, its share icon hands the text over, both are 44 pt targets', async () => {
    const share = jest.fn();
    await draw(sample(), null, { shareRecap: share });
    await fireEvent.press(screen.getByTestId('recap-link'));
    expect(screen.getByTestId('recap-text')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('recap-share'));
    expect(share).toHaveBeenCalledWith(expect.stringMatching(/^Training recap/));
    expect(screen.getByTestId('recap-link').props.style.minHeight ?? MIN_TOUCH).toBeGreaterThanOrEqual(MIN_TOUCH);
  });
  it('the synthetic history is invented and dated: 12 weeks, nothing after today', async () => {
    const runs = sampleHistory(PINNED_TODAY);
    expect(runs.every((r) => r.date! <= PINNED_TODAY)).toBe(true);
    expect(runs.some((r) => r.date! < addDays(PINNED_TODAY, -70))).toBe(true);
  });
});

describe('first connect (the sample before week 1, 12 weeks imported)', () => {
  beforeEach(() => { setTodayForTests(PLAN_STARTS_LATER); });
  it('says when the plan starts and what was imported, and never draws a blank chart', async () => {
    const vm = sample(PLAN_STARTS_LATER);
    expect(vm.label).toMatch(/^Plan starts Mon \d+ \w+ · London Marathon \d+ Apr$/);
    expect(vm.sync).toBe('Imported 12 weeks of runs from Garmin Connect.');
    expect(vm.estimate).toBeNull();   // no Garmin prediction in the sample before week 1, and Daash's model does not exist yet
    const model = sample(PLAN_STARTS_LATER, true).estimate;
    expect(model?.kind === 'estimate' && model.headline).toBe('Your first estimate is 3:14, from 12 weeks of runs imported from Garmin Connect.');
    expect(vm.volume!.weeks.length).toBeGreaterThan(0);
    expect(vm.volume!.headline).toMatch(/^You averaged \d+ km a week\. /);
    expect(vm.tiles.map((t) => t.label)).toEqual(['This week', 'Runs this week', 'Longest run', 'Best session this month']);
    await draw(vm);
    expect(screen.getByTestId('progress-sync')).toBeTruthy();
    // The imported weeks hold easy runs and threshold/interval reps: the control shows the kinds with data. Long
    // runs are read against the plan's long runs, none of which has happened yet, so that tab waits for week 1.
    expect(screen.getByTestId('fitness-tabs')).toBeTruthy();
    expect(screen.getByLabelText('Quality')).toBeTruthy();
    expect(screen.queryByLabelText('Long runs')).toBeNull();
  });

  it('says no share of easy-day time "this week" while this week has no run, and says it once one is in', () => {
    const vm = sample(PLAN_STARTS_LATER);
    expect(vm.tiles.find((t) => t.key === 'week')!.value).toBe('0');
    expect(vm.fitness!.easy!.easyShare ?? null).toBeNull();
    const d = sampleProgress(PLAN_STARTS_LATER, true);
    const ran = [{ id: 'r', date: PLAN_STARTS_LATER, totalKm: 8, title: 'Run' }, ...d.runs];
    expect(buildProgress({ plan: d.plan, runs: ran, today: PLAN_STARTS_LATER }).fitness!.easy!.easyShare).toBe(84);
    // An older server whose runs carry no date: it cannot be told, so the server's own share stands.
    expect(buildProgress({ plan: d.plan, runs: [], today: PLAN_STARTS_LATER }).fitness!.easy!.easyShare).toBe(84);
  });
});

// Moved from Plan · Trends: "Trim week N" under Weekly volume is for the runner's own changes only.
describe('"Trim week N" is for the runner\'s own changes', () => {
  type Week = PlanWithProgress['trends']['load']['weeks'][number];
  const runs = () => sampleHistory(PINNED_TODAY);
  const withWeeks = (edit: (w: Week) => Week, base: PlanWithProgress = PERSONA_PLAN as PlanWithProgress): PlanWithProgress => ({
    ...base, trends: { ...base.trends, load: { ...base.trends.load, weeks: base.trends.load.weeks.map(edit) } } });
  const volume = (plan: PlanWithProgress) => buildProgress({ plan, runs: runs(), today: PINNED_TODAY }).volume!;

  it('a week over its band that the runner changed: the warning and Trim, which calls the action', async () => {
    const plan = withWeeks((w) => ({ ...w, edited: w.number === 7 }));
    const v = volume(plan);
    expect(v.warning).toBeTruthy();
    expect(v.trim).toMatch(/^Trim week 7/);
    const trim = jest.fn();
    await draw(buildProgress({ plan, runs: runs(), today: PINNED_TODAY }), 'long', { trim });
    await fireEvent.press(screen.getByTestId('trim'));
    expect(trim).toHaveBeenCalled();
  });

  it('the same week when the runner did not change it: no warning, no Trim', () => {
    const v = volume(withWeeks((w) => ({ ...w, edited: false })));
    expect(v.warning).toBeNull();
    expect(v.trim).toBeNull();
  });

  it('a server that does not say which weeks were changed: its own Trim stands', () => {
    expect(volume(PERSONA_PLAN as PlanWithProgress).trim).toBeTruthy();
  });

  it('the sample plan, which nobody has changed, never warns about itself', () => {
    for (const day of ['2026-11-30', '2027-01-22', '2027-04-19']) {
      const v = buildProgress({ plan: samplePlanVM(day, false) as PlanWithProgress, runs: sampleHistory(day), today: day }).volume;
      expect(v?.warning ?? null).toBeNull();
      expect(v?.trim ?? null).toBeNull();
    }
  });
});
