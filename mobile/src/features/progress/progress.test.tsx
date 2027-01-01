// Progress (design N07): the sections are worked out from the plan payload, the runs list and the optional
// extras, and only from them. With a real server that sends no extras and no run dates, nothing is invented:
// the race estimate is Garmin's (when the app has it) or left out, the volume and fitness are left out. With sample data
// (synthetic extras) every section draws, the first connect says what was imported, and the cards open.
// Rendered on iOS and on Android (this suite runs once per platform).
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { setUnits } from '../../domain/units';
import { processColor, StyleSheet } from 'react-native';

import { setTodayForTests } from '../../data/today';
import { addDays } from '../../domain/format';
import { PINNED_TODAY } from '../../testing/sample';
/** The sample's Monday before week 1 (scripts/pin-day.js PLAN_STARTS_LATER). */
const PLAN_STARTS_LATER = '2026-11-30';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/calm';
import { MIN_TOUCH } from '../../ui/Button';
import { CHART_FALLBACK_WIDTH } from '../../ui/chart';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import { samplePlanVM } from '../sample/planVM';
import {
  against, buildProgress, insightLine, judgeWeek, weekLine, type VolumeWeek, consistencyLine, distanceWords, driftLine, easyHeadline, longHeadline, plausibleFinish, qualityHeadline, raceKmOf,
  easyPointText, loadWeekText, longSpoken, longWeekText, planWeekText, repPointText, volumeWeekText, type PlanWithProgress, type ProgressVM, type RaceEstimate,
} from './model';
import { ProgressView } from './ProgressView';
import { sampleHistory, sampleProgress } from './source';
import { dateFromWhen, lastMondays, weeklyDoneKm, type DatedRun } from './volume';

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
  // Neither a `date` nor a `when` that reads as a day (an older server's printed "Sun 17 Jan" is read: see dateFromWhen).
  const runs: DatedRun[] = [{ id: '1', totalKm: 18.2, when: 'Morning run' }, { id: '2', totalKm: 8 }];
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
    expect(vm.tiles.map((t) => t.key)).toEqual(['longest']);   // the macro tiles need dated runs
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
    expect(g).toEqual({ kind: 'garmin', value: '3:16:40', target: '3:15', note: 'no race since Sep', distance: 'Marathon' });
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
    expect(screen.getByTestId('garmin-estimate-value').props.accessibilityLabel).toMatch(/^Garmin’s marathon estimate \d:\d\d(:\d\d)?, no race since [A-Z][a-z]{2}$/);
    expect(screen.getByTestId('garmin-estimate-distance')).toHaveTextContent('Marathon');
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
    // The stats row's spoken form: the 4-week base, the 10% build, and this week's plan against the base (never "so far").
    expect(v.headline).toMatch(/^You averaged \d+ km a week over the last 4 weeks\. A 10% build is \d+ km\. This week's plan is \d+(\.\d)? km, \d+% more than that average\.$/);
  });
  it('volume headline: this week\'s plan against the km run last week, never last week\'s plan', () => {
    expect(against(75, 44.5, 'the 44.5 km you ran last week')).toBe('69% more than the 44.5 km you ran last week');
    expect(against(40, 44.5, 'the 44.5 km you ran last week')).toBe('10% less than the 44.5 km you ran last week');
    expect(against(44.6, 44.5, 'the 44.5 km you ran last week')).toBe('the same as the 44.5 km you ran last week');
  });
  it('the card (option D): base, 10% build and this week\'s plan on top, the band, one line, and plan reached', async () => {
    const vm = sample();
    const v = vm.volume!;
    const four = v.weeks.filter((w) => !w.current).slice(-4);
    expect(v.base).toEqual({ km: Math.round(four.reduce((a, w) => a + w.done, 0) / 4 * 10) / 10, weeks: 4 });
    expect(v.build).toBeCloseTo(v.base!.km * 1.1, 1);
    expect(v.thisWeek!.planned).toBe(v.weeks.find((w) => w.current)!.planned);
    expect(v.hits!.marks.length).toBeLessThanOrEqual(6);
    await draw(vm);
    for (const id of ['volume-stats', 'volume-line', 'volume-hits']) expect(screen.getByTestId(id)).toBeTruthy();
    expect(screen.getByText(v.line!.text)).toBeTruthy();
    expect(screen.queryByText(/so far/)).toBeNull();   // no this-week progress here: Plan shows that
  });
  it('this week is judged against the 4-week base: light, steady, over, big, and back toward a recent level', () => {
    expect(judgeWeek(70, 43.5, 49, 44)).toEqual({ planned: 70, pct: 61, tone: 'big' });
    expect(judgeWeek(52, 43.5, 49, 44)).toEqual({ planned: 52, pct: 20, tone: 'over' });     // +20%: over a 10% build, not a big step
    expect(judgeWeek(60, 43.5, 55, 44)).toEqual({ planned: 60, pct: 38, tone: 'over' });     // only 9% on last week's run
    expect(judgeWeek(47, 43.5, 49, 44)).toEqual({ planned: 47, pct: 8, tone: 'steady' });
    expect(judgeWeek(32, 43.5, 49, 44)).toEqual({ planned: 32, pct: -26, tone: 'light' });
    expect(judgeWeek(65, 43.5, 40, 66)).toEqual({ planned: 65, pct: 49, tone: 'return' });   // 66 km weeks earlier in the 12
    const base = { km: 43.5, weeks: 4 };
    expect(weekLine(judgeWeek(70, 43.5, 49, 44), base, 44)).toBe('This week\'s plan is 61% above your 4-week average. A 10% build would be about 48 km.');
    expect(weekLine(judgeWeek(52, 43.5, 49, 44), base, 44)).toBe('This week\'s plan is 20% above your 4-week average, a little more than a 10% build.');
    expect(weekLine(judgeWeek(47, 43.5, 49, 44), base, 44)).toBe('A steady week: the plan is within 10% of your 4-week average.');
    expect(weekLine(judgeWeek(32, 43.5, 49, 44), base, 44)).toBe('A lighter week: the plan is 26% under your 4-week average.');
    expect(weekLine(judgeWeek(65, 43.5, 40, 66), base, 66)).toBe('The plan takes you back toward the 66 km weeks you ran recently.');
    expect(weekLine(judgeWeek(30, 25, 25, 0), { km: 25, weeks: 1 }, 0)).toBe('This week\'s plan is 20% above last week, a little more than a 10% build.');
  });
  it('the insight line: a run of rises, then a cutback, then a steady stretch', () => {
    const wk = (done: number, i: number): VolumeWeek => ({ start: addDays('2026-11-02', 7 * i), done, planned: null, current: false, up: false, change: null, target: null });
    const weeks = (...km: number[]) => km.map(wk);
    expect(insightLine(weeks(40, 44, 48, 53))).toBe('Up 3 weeks in a row, about 10% a week. A lighter week soon would let it sink in.');
    expect(insightLine(weeks(40, 44, 48, 38))).toBe('Last week was a lighter week, 21% down on the one before.');
    expect(insightLine(weeks(50, 48, 52, 49))).toBe('Steady: your last 4 weeks were all within 10% of 50 km.');
    expect(insightLine(weeks(30, 50, 40, 46))).toBeNull();
    expect(insightLine(weeks(30))).toBeNull();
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
  it('shows the macro tiles, not this week (Plan shows the week): average run, easy / hard, long run share, longest', async () => {
    const vm = sample(PINNED_TODAY);
    expect(vm.tiles.map((t) => t.key).slice(0, 4)).toEqual(['average', 'split', 'share', 'longest']);
    expect(vm.tiles.find((t) => t.key === 'week' || t.key === 'sessions')).toBeUndefined();
    await draw(vm);
    expect(screen.getByTestId('tile-average')).toHaveTextContent(/Your average run\d:\d\d \/kmat \d+ bpm · last 4 weeks/);
    expect(screen.getByTestId('tile-average-diff')).toHaveTextContent(/^vs the 4 weeks before: \d+ s\/km quicker, same heart rate$/);
    expect(screen.getByTestId('tile-split')).toHaveTextContent(/Easy \/ hard\d+ \/ \d+/);
    expect(screen.getByTestId('tile-share-note')).toHaveTextContent(/^In range for 4 runs a week$/);
  });

  it('the longest run: its day, time and pace, a bar to the plan’s longest run, and a tap opens the run', async () => {
    const vm = sample(PINNED_TODAY);
    const t = vm.tiles.find((x) => x.key === 'longest')!;
    expect(t.runId).toMatch(/^history-/);
    expect(t.sub).toMatch(/^\d+ [A-Z][a-z]{2} · \d+:\d\d(:\d\d)? · \d:\d\d\u00a0\/km$/);
    expect(t.note!.text).toMatch(/^Plan builds to 32 km in week \d+$/);
    expect(t.viz).toEqual({ kind: 'goal', done: expect.any(Number) });
    const openRun = jest.fn();
    await draw(vm, null, { openRun });
    const tile = screen.getByTestId('tile-longest');
    expect(tile.props.accessibilityRole).toBe('button');
    expect(tile.props.accessibilityHint).toBe('Opens the run');
    expect(screen.getByTestId('tile-viz-goal')).toBeTruthy();
    await fireEvent.press(tile);
    expect(openRun).toHaveBeenCalledWith(t.runId);
  });
  it('the longest run leaves out races, says when it matches the plan’s longest, and is not a button without the action', async () => {
    const d = sampleProgress(PINNED_TODAY, true);
    const runs = [...d.runs, { id: 'race', date: d.runs[d.runs.length - 1].date, totalKm: 42.2, type: 'race' }];
    const vm = buildProgress({ plan: { ...d.plan!, longRun: { km: 10, week: 3, date: PINNED_TODAY } }, runs, today: PINNED_TODAY });
    const t = vm.tiles.find((x) => x.key === 'longest')!;
    expect(t.runId).not.toBe('race');
    expect(t.note).toEqual({ text: 'As long as your plan’s longest run', tone: 'text' });
    expect(t.viz).toEqual({ kind: 'goal', done: 1 });
    const none = buildProgress({ plan: { ...d.plan!, longRun: null }, runs: d.runs, today: PINNED_TODAY }).tiles.find((x) => x.key === 'longest')!;
    expect([none.note, none.viz]).toEqual([null, null]);
    await draw(vm);
    expect(screen.getByTestId('tile-longest').props.accessibilityRole).toBeUndefined();
  });

  it('labels every chart with its numbers', async () => {
    await draw(sample(PINNED_TODAY, true));
    expect(screen.getByTestId('goal-bar').props.accessibilityLabel).toMatch(/^Estimate 3:13, likely range 3:08 to 3:20, goal 3:15\.$/);
    expect(screen.getByTestId('volume-chart').props.accessibilityLabel).toMatch(/^Weekly kilometres, 12 weeks: .+ Average \d+ km over \d+ weeks\. (All \d+|\d+ of the \d+) weeks you had a plan for reached 80% of their planned km\.$/);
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
  it('best of the last 12 weeks: the first three, then all of them, and never called a PB', async () => {
    await draw(sample());
    expect(screen.queryByTestId('record-3')).toBeNull();
    await fireEvent.press(screen.getByTestId('records-all'));
    expect(screen.getByTestId('record-3')).toBeTruthy();
    expect(screen.getByText('Best of the last 12 weeks')).toBeTruthy();
    expect(screen.getByText(/^Week of \d+ \w+$/)).toBeTruthy();
    expect(JSON.stringify(screen.toJSON())).not.toMatch(/\bPBs?\b|personal best/i);
  });
  it('the recap link shows the recap, its share icon hands the text over, both are 44 pt targets', async () => {
    const share = jest.fn();
    await draw(sample(), null, { shareRecap: share });
    await fireEvent.press(screen.getByTestId('recap-link'));
    expect(screen.getByTestId('recap-text')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('recap-share'));
    expect(share).toHaveBeenCalledWith(expect.stringMatching(/^[A-Z][a-z]+: 172 km in 15 runs/));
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
    expect(vm.volume!.headline).toMatch(/^You averaged \d+ km a week over the last \d+ weeks\. /);
    expect(vm.tiles.map((t) => t.label)).toEqual(['Your average run', 'Easy / hard', 'Long run share', 'Longest run', 'Best session this month']);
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

describe('runs with no ISO date: the day read from the printed "when"', () => {
  it('reads "Tue 19 Jan · 07:00" as the day on or before today whose weekday agrees', async () => {
    expect(dateFromWhen('Tue 19 Jan · 07:00', '2027-01-22')).toBe('2027-01-19');
    // Across the new year: December is last year's.
    expect(dateFromWhen('Mon 28 Dec · 18:10', '2027-01-04')).toBe('2026-12-28');
  });
  it('never guesses: a weekday that does not agree, a day in the future or words that are not a day give null', async () => {
    expect(dateFromWhen('Wed 19 Jan · 07:00', '2027-01-22')).toBeNull();
    expect(dateFromWhen('Morning run', '2027-01-22')).toBeNull();
    expect(dateFromWhen(undefined, '2027-01-22')).toBeNull();
    expect(dateFromWhen('Fri 30 Feb · 07:00', '2027-03-22')).toBeNull();
  });
  it('an older server that prints only "when": the weekly volume draws from those days', async () => {
    const sampled = samplePlanVM(PINNED_TODAY, false);
    const runs: DatedRun[] = [{ id: '1', totalKm: 18.2, when: 'Sun 17 Jan · 08:00' }, { id: '2', totalKm: 8, when: 'Tue 19 Jan · 07:00' }];
    const vm = buildProgress({ plan: sampled as PlanWithProgress, runs, today: PINNED_TODAY });
    expect(vm.volume?.weeks.map((w) => [w.start, w.done])).toEqual([['2027-01-11', 18.2], ['2027-01-18', 8]]);
  });
});

describe('the race estimate names the goal race’s distance', () => {
  const base = samplePlanVM(PINNED_TODAY, false);
  const garminPlan = (p: Partial<NonNullable<PlanWithProgress['plan']>>) => buildProgress({
    plan: { ...base, plan: { ...base.plan!, source: 'garmin', garminPrediction: undefined, garminNote: undefined, ...p } } as PlanWithProgress,
    runs: [], today: PINNED_TODAY,
  }).estimate;
  it('the distance from the server’s raceKm, else from the race’s name, never from a time', async () => {
    expect(raceKmOf({ name: 'London', raceKm: 42.2 })).toBe(42.2);
    expect(raceKmOf({ name: 'London Marathon' })).toBe(42.2);
    expect(raceKmOf({ name: 'Big Half' })).toBe(21.1);
    expect(raceKmOf({ name: 'Park 10K' })).toBe(10);
    expect(raceKmOf({ name: 'London' })).toBeNull();
    expect([42.195, 21.1, 10, 5, 15].map(distanceWords)).toEqual(['Marathon', 'Half marathon', '10 km', '5 km', '15 km']);
  });
  it('a marathon plan shows the marathon’s prediction and target, labelled "Marathon"', async () => {
    const g = garminPlan({ name: 'London', raceKm: 42.2, predicted: '2:52', predictedSeconds: 10320, target: '2:45', targetSeconds: 9900 });
    expect(g).toEqual({ kind: 'garmin', value: '2:52', target: '2:45', note: null, distance: 'Marathon' });
  });
  it('a half-marathon plan: the half’s times, labelled "Half marathon"', async () => {
    const g = garminPlan({ name: 'Spring Half', raceKm: 21.1, predicted: '1:24', predictedSeconds: 5040, target: '1:21', targetSeconds: 4860 });
    expect(g).toMatchObject({ value: '1:24', target: '1:21', distance: 'Half marathon' });
  });
  it('a half’s times sent for a marathon (an older server reading the wrong race) are left out, never shown as the marathon’s', async () => {
    expect(plausibleFinish(5040, 42.2)).toBe(false);
    expect(plausibleFinish(10320, 42.2)).toBe(true);
    expect(garminPlan({ name: 'London', raceKm: 42.2, predicted: '1:24', predictedSeconds: 5040, target: '1:21', targetSeconds: 4860 })).toBeNull();
    // A believable prediction with an unbelievable target: the prediction stays, the target goes.
    expect(garminPlan({ name: 'London', raceKm: 42.2, predicted: '2:52', predictedSeconds: 10320, target: '1:21', targetSeconds: 4860 }))
      .toMatchObject({ value: '2:52', target: null });
  });
  it('with no distance known, no label and no check (nothing guessed)', async () => {
    const g = garminPlan({ name: 'London', raceKm: undefined, predicted: '2:52', predictedSeconds: 10320 });
    expect(g).toMatchObject({ value: '2:52', distance: null });
  });
});

/** The words drawn inside one chart (an SVG text keeps them in a prop, not as text a query can find). */
function drawn(tree: unknown, id: string): string[] {
  type Node = { props?: { testID?: string; content?: string | null }; children?: unknown[] | null };
  const all = (n: unknown): Node[] => Array.isArray(n) ? n.flatMap(all) : n && typeof n === 'object' ? [n as Node, ...all((n as Node).children ?? [])] : [];
  const chart = all(tree).find((n) => n.props?.testID === id);
  return all(chart).flatMap((n) => n.props?.content ? [n.props.content] : []);
}

describe('weekly volume consistency, the plan strip and training load', () => {
  it('each planned week carries its 80% target; the line counts the finished weeks that reached it', async () => {
    const v = sample().volume!;
    for (const w of v.weeks) expect(w.target).toBe(w.planned != null ? Math.round(w.planned * 8) / 10 : null);
    const finished = v.weeks.filter((w) => !w.current && w.target != null);
    const hit = finished.filter((w) => w.done >= w.target!).length;
    expect(v.consistency).toBe(hit === finished.length
      ? `All ${hit} weeks you had a plan for reached 80% of their planned km.`
      : `${hit} of the ${finished.length} weeks you had a plan for reached 80% of their planned km.`);
  });
  it('the consistency line says it counts only the weeks that had a plan', () => {
    expect(consistencyLine(3, 3)).toBe('All 3 weeks you had a plan for reached 80% of their planned km.');
    expect(consistencyLine(2, 3)).toBe('2 of the 3 weeks you had a plan for reached 80% of their planned km.');
    expect(consistencyLine(1, 1)).toBe('The one week you had a plan for reached 80% of its planned km.');
    expect(consistencyLine(0, 1)).toBe('The one week you had a plan for came in under 80% of its planned km.');
    expect(consistencyLine(0, 0)).toBeNull();
  });
  it('tapping a week shows its km above the chart; tapping it again clears it', async () => {
    const vm = sample();
    const v = vm.volume!;
    await draw(vm);
    // The chart draws at CHART_FALLBACK_WIDTH in tests: the y labels take 26, the weeks share the rest. Tap mid-column.
    const slot = (CHART_FALLBACK_WIDTH - 26) / v.weeks.length;
    const tap = (i: number) => fireEvent.press(screen.getByTestId('volume-weeks'), { nativeEvent: { locationX: 26 + slot * (i + 0.5) } });
    expect(screen.getByTestId('volume-readout', { includeHiddenElements: true })).toHaveTextContent('Tap a bar to see that week');
    const onChart = () => drawn(screen.toJSON(), 'volume-chart');
    const before = onChart();
    const i = v.weeks.findIndex((w) => !w.current && w.planned != null);
    const wk = v.weeks[i];
    await tap(i);
    expect(screen.getByTestId('volume-readout', { includeHiddenElements: true })).toHaveTextContent(volumeWeekText(wk));
    // Its km run is on top of its bar too, in the same figures.
    expect(onChart()).toContain(volumeWeekText(wk).match(/· ([\d.]+) km run/)![1]);
    expect(volumeWeekText(wk)).toMatch(/^Week of \d{1,2} [A-Z][a-z]{2} · [\d.]+ km run of [\d.]+ planned · [+−]\d+% on the week before$/);
    const now = v.weeks.findIndex((w) => w.current);
    await tap(now);
    expect(screen.getByTestId('volume-readout', { includeHiddenElements: true })).toHaveTextContent(/^This week · [\d.]+ km run so far of [\d.]+ planned · plan [+−]\d+% on last week$/);
    // This week's planned bar keeps its planned km on top, not a second number.
    expect(onChart()).toEqual(before);
    await tap(now);
    expect(screen.getByTestId('volume-readout', { includeHiddenElements: true })).toHaveTextContent('Tap a bar to see that week');
  });
  it('long runs: names its axes, a tapped bar says its week, and a race week is a bar, not a gap', async () => {
    const long = { weeks: [
      { n: 1, start: '2026-11-30', km: 21.3, plannedKm: 22 }, { n: 2, start: '2026-12-07', km: null, plannedKm: 24 },
      { n: 3, start: '2026-12-14', km: null, plannedKm: null, race: { title: 'City Half', km: 21.1 } }, { n: 4, start: '2026-12-21', km: null, plannedKm: null },
      { n: 5, start: '2026-12-28', km: 42.4, plannedKm: null, race: { title: null, km: 42.2 } },
    ] };
    expect(long.weeks.map((w) => longWeekText(long, w))).toEqual([
      'Week 1, 30 Nov · 21.3 km run of 22 planned', 'Week 2, 7 Dec · 24 km planned', 'Week 3, 14 Dec · City Half, 21.1 km',
      'Week 4, 21 Dec · no long run', 'Week 5, 28 Dec · Race, 42.4 km run']);
    expect(longSpoken(long)).toContain('week 3 race, 21.1 planned; week 5 42.4 run, race.');
    await draw({ ...sample(), fitness: { long } }, 'long');
    const words = () => drawn(screen.toJSON(), 'long-chart');
    expect(words()).toEqual(expect.arrayContaining(['Longest run each week, km', 'Week of your plan']));
    const slot = (CHART_FALLBACK_WIDTH - 24) / 5, readout = () => screen.getByTestId('long-readout', { includeHiddenElements: true });
    const tap = (i: number) => fireEvent.press(screen.getByTestId('long-weeks'), { nativeEvent: { locationX: 24 + slot * (i + 0.5) } });
    expect(readout()).toHaveTextContent('Tap a bar to see that week');
    await tap(2);
    expect(readout()).toHaveTextContent('Week 3, 14 Dec · City Half, 21.1 km');
    expect(words()).toContain('21.1');
    await tap(2);
    expect(readout()).toHaveTextContent('Tap a bar to see that week');
  });
  it('quality: a tap picks the nearest session and says its pace and heart rate', async () => {
    const vm = sample();
    await draw(vm, 'quality');
    const points = vm.fitness!.quality!.kinds[0].points;
    const readout = () => screen.getByTestId('quality-readout', { includeHiddenElements: true });
    const tap = (x: number) => fireEvent.press(screen.getByTestId('quality-points'), { nativeEvent: { locationX: x } });
    await tap(CHART_FALLBACK_WIDTH - 2);
    expect(readout()).toHaveTextContent(repPointText(points[points.length - 1]));
    await tap(44);
    expect(readout()).toHaveTextContent(repPointText(points[0]));
    expect(repPointText(points[0])).toMatch(/^\d+ [A-Z][a-z]{2} · \d:\d\d \/km at \d+ bpm$/);
    await fireEvent.press(screen.getByTestId('quality-kind-intervals'));
    expect(readout()).toHaveTextContent('Tap a dot to see that session');
  });
  it('for a runner on miles, the numbers on top of the bars are miles', async () => {
    setUnits('mi');
    try {
      const vm = sample(), v = vm.volume!;
      await draw(vm);
      const slot = (CHART_FALLBACK_WIDTH - 26) / v.weeks.length;
      const i = v.weeks.findIndex((w) => !w.current && w.planned != null);
      await fireEvent.press(screen.getByTestId('volume-weeks'), { nativeEvent: { locationX: 26 + slot * (i + 0.5) } });
      const words = drawn(screen.toJSON(), 'volume-chart');
      const current = v.weeks.find((w) => w.current)!;
      expect(words).toContain(volumeWeekText(v.weeks[i]).match(/· ([\d.]+) mi run/)![1]);
      expect(words).toContain(volumeWeekText(current).match(/of ([\d.]+) planned/)![1]);
    } finally { setUnits('km'); }
  });
  it('a week with no plan reads its km alone', () => {
    expect(volumeWeekText({ start: '2026-09-21', done: 52.34, planned: null, current: false, up: false, change: null, target: null })).toBe('Week of 21 Sep · 52.3 km run');
    expect(volumeWeekText({ start: '2026-09-28', done: 47.6, planned: null, current: false, up: false, change: -9, target: null })).toBe('Week of 28 Sep · 47.6 km run · −9% on the week before');
  });
  it('no week with a plan: no target and no consistency line', async () => {
    const runs: DatedRun[] = [{ id: '1', totalKm: 10, date: '2027-01-12' }, { id: '2', totalKm: 12, date: '2027-01-19' }];
    const v = buildProgress({ plan: null, runs, today: PINNED_TODAY }).volume!;
    expect(v.weeks.every((w) => w.target == null)).toBe(true);
    expect(v.consistency).toBeNull();
  });
  it('the plan strip: the plan’s phases, this week and the next phase, from the plan model', async () => {
    const p = sample().plan!;
    expect(p.segments.map((s) => s.label)).toEqual(['Base', 'Build', 'Peak', 'Taper']);
    expect(p.title).toMatch(/^Week \d+ of \d+ · Build$/);
    expect(p.next).toMatch(/^Peak starts [A-Z][a-z]{2} \d{1,2} [A-Z][a-z]{2}\.$/);
    await draw(sample());
    expect(screen.getByTestId('plan-strip').props.accessibilityLabel).toBe(p.spoken);
    expect(p.spoken).toContain(`Base weeks 1 to ${p.segments[0].to}`);
  });
  it('the plan strip: a bar a week of planned km; a tapped week says its km and longest run, and the link opens it in Plan', async () => {
    const openWeek = jest.fn(), vm = sample(), bars = vm.plan!.bars!;
    expect(bars).toHaveLength(vm.plan!.weeks);
    await draw(vm, null, { openWeek });
    await fireEvent.press(screen.getByTestId('plan-open-week'));
    expect(openWeek).toHaveBeenLastCalledWith(bars[vm.plan!.current - 1].start);
    const i = bars.length - 3;
    await fireEvent.press(screen.getByTestId('plan-weeks'), { nativeEvent: { locationX: (CHART_FALLBACK_WIDTH / bars.length) * (i + 0.5) } });
    expect(screen.getByTestId('plan-readout', { includeHiddenElements: true })).toHaveTextContent(planWeekText(bars[i]));
    expect(screen.getByText(`See week ${i + 1} in Plan`)).toBeTruthy();
    await fireEvent.press(screen.getByTestId('plan-open-week'));
    expect(openWeek).toHaveBeenLastCalledWith(bars[i].start);
    expect(planWeekText({ n: 18, start: '2027-03-01', km: 84, long: { km: 32, race: false } })).toBe('Week 18, 1 Mar · 84 km, longest 32 km');
    expect(planWeekText({ n: 20, start: '2027-03-15', km: 74, long: { km: 21.1, race: true } })).toBe('Week 20, 15 Mar · 74 km, race 21.1 km');
    expect(planWeekText({ n: 21, start: '2027-03-22', km: null, long: null })).toBe('Week 21, 22 Mar · nothing planned yet');
  });
  it('every line above a chart keeps its room, picked or not, so the bars never move', async () => {
    await draw(sample());
    const room = (id: string) => StyleSheet.flatten(screen.getByTestId(`${id}-room`, { includeHiddenElements: true }).props.style).minHeight;
    for (const id of ['plan-readout', 'volume-readout', 'load-readout']) expect(room(id)).toBeGreaterThanOrEqual(42);
    expect(room('easy-readout')).toBeGreaterThanOrEqual(21);
  });
  it('training load, easy pace: a tapped week in words', async () => {
    const vm = sample(), l = vm.load!, e = vm.fitness!.easy!;
    await draw(vm);
    const i = l.weeks.findIndex((w) => w.state === 'planned');
    await fireEvent.press(screen.getByTestId('load-weeks'), { nativeEvent: { locationX: 30 + ((CHART_FALLBACK_WIDTH - 30) / l.weeks.length) * (i + 0.5) } });
    expect(screen.getByTestId('load-readout', { includeHiddenElements: true })).toHaveTextContent(loadWeekText(l.weeks[i]));
    const w = { starts: '2026-12-07', number: 3, load: 333, low: 300, high: 366, state: 'done' as const, over: false, trim: null };
    expect([w, { ...w, load: 380 }, { ...w, load: 200, state: 'planned' as const }, { ...w, number: null, low: null }].map(loadWeekText)).toEqual([
      'Week 3, 7 Dec · load 333, in band 300 to 366', 'Week 3, 7 Dec · load 380, over band 300 to 366', 'Week 3, 7 Dec · plan 200, under band 300 to 366', 'Week of 7 Dec · load 333']);
    await fireEvent.press(screen.getByTestId('easy-points'), { nativeEvent: { locationX: CHART_FALLBACK_WIDTH } });
    expect(screen.getByTestId('easy-readout', { includeHiddenElements: true })).toHaveTextContent(easyPointText(e.points[e.points.length - 1]));
  });
  it('long run share: a tapped bar turns the tile into that week, and again back', async () => {
    const vm = sample(), t = vm.tiles.find((x) => x.key === 'share')!;
    const bars = t.viz?.kind === 'bars' ? t.viz.bars : [];
    await draw(vm);
    await fireEvent.press(within(screen.getByTestId('tile-share')).getByTestId('tile-bar-1'));
    expect(screen.getByTestId('tile-share-sub')).toHaveTextContent(bars[1].week.sub);
    expect(bars[1].week.sub).toMatch(/^[\d.]+ km of [\d.]+ km, week of \d+ [A-Z][a-z]{2}$/);
    await fireEvent.press(within(screen.getByTestId('tile-share')).getByTestId('tile-bar-1'));
    expect(screen.getByTestId('tile-share-sub')).toHaveTextContent('of the week, last 4 weeks');
  });
  it('training load: each week against its band, the count said in words', async () => {
    const vm = sample();
    const l = vm.load!;
    const done = l.weeks.filter((w) => w.state === 'done' && w.low != null);
    expect(done.length).toBeGreaterThan(0);
    expect(l.headline).toMatch(/load band/);
    await draw(vm);
    expect(screen.getByTestId('load-chart').props.accessibilityLabel).toBe(l.spoken);
  });
  it('no band anywhere: no load card', async () => {
    const sampled = samplePlanVM(PINNED_TODAY, false);
    const plan = { ...sampled, trends: { ...sampled.trends, load: { ...sampled.trends.load, weeks: sampled.trends.load.weeks.map((w) => ({ ...w, low: null, high: null })) } } };
    expect(buildProgress({ plan: plan as PlanWithProgress, runs: [], today: PINNED_TODAY }).load).toBeNull();
  });
});
