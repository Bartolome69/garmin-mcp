// The server's own answers (tests/fixtures/progress_answers.json, made by scripts/progress_fixture.py from the real payload
// code; CI checks it is up to date) through this app's calculations and through the web app's bundle of them
// (garmin_mcp/app/progress-core.js): the same view model and the same words, in kilometres and in miles.
// Then the same answers drawn by the native screen.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { Linking } from 'react-native';
import { readFileSync } from 'fs';
import { join } from 'path';

import ANSWERS from '../../../../tests/fixtures/progress_answers.json';
import DEEPER from '../../../../tests/fixtures/progress_deeper.json';
import { setTodayForTests } from '../../data/today';
import * as units from '../../domain/units';
import { ThemeProvider } from '../../theme/ThemeProvider';
import * as deeper from './deeper';
import * as model from './model';
import { ProgressView } from './ProgressView';
import { progressData, type ProgressData } from './source';

type Answer = ProgressData & { today: string };
type Core = typeof model & typeof deeper & Pick<typeof units, 'setUnits' | 'unitText'>;
const cases = Object.entries(ANSWERS as unknown as Record<string, Answer>);
const full = (ANSWERS as unknown as Record<string, Answer>)['plan and history'];

/** The committed bundle, run as the browser would: its exports, by name. */
const web: Core = (() => {
  const src = readFileSync(join(__dirname, '../../../../garmin_mcp/app/progress-core.js'), 'utf8');
  const names = [...src.matchAll(/^export const (\w+) = /gm)].map((m) => m[1]);
  return new Function(`${src.replace(/^export const /gm, 'const ')}\nreturn { ${names.join(', ')} };`)() as Core;
})();
const native = { ...model, ...deeper, setUnits: units.setUnits, unitText: units.unitText } as Core;

/** Everything a screen says of an answer: the view model, then each headline, label and spoken chart, in the runner's units. */
function said(c: Core, a: Answer) {
  const vm = c.buildProgress({ plan: a.plan, runs: a.runs, missing: a.missing, today: a.today });
  const f = vm.fitness, v = vm.volume, words: unknown[] = [];
  if (f?.easy) words.push(c.easyHeadline(f.easy), c.easySpoken(f.easy), c.paceGrid(f.easy.points.map((p) => p.paceSeconds)));
  f?.quality?.kinds.forEach((k) => words.push(c.qualityHeadline(k), c.qualitySpoken(k), c.hrGrid(k.points.map((p) => p.hr))));
  if (f?.long) words.push(c.longHeadline(f.long), c.longSpoken(f.long), c.longTicks(f.long), f.long.drift && c.driftLine(f.long.drift));
  if (v) words.push(v.headline, c.volumeSpoken(v), c.volumeStats(v), c.volumeKey(v), c.volumeNote(v), c.volumeTicks(v.weeks), v.weeks.map(c.volumeWeekText));
  words.push(vm.tiles.map(c.tileFigures), vm.records.map((r) => [r.title, c.unitText(r.value), c.recordWhen(r)]), vm.recap && c.unitText(vm.recap.text));
  words.push(vm.coming.map(c.comingSpoken));
  // The screens pass each of these through unitText.
  const shown = (w: unknown): unknown => (typeof w === 'string' ? c.unitText(w) : Array.isArray(w) ? w.map(shown) : w && typeof w === 'object' ? Object.fromEntries(Object.entries(w).map(([k, x]) => [k, shown(x)])) : w);
  return JSON.parse(JSON.stringify({ vm, words: shown(words), seen: c.sectionsSeen(vm, { confidence: false, strength: false }) }));
}
const both = (unit: 'km' | 'mi') => { native.setUnits(unit); web.setUnits(unit); };
afterEach(() => { both('km'); setTodayForTests(null); });

describe('the web app and this one, from the same answer', () => {
  it.each(cases)('%s: the same view model and the same words, in km and in miles', (_name, a) => {
    for (const unit of ['km', 'mi'] as const) {
      both(unit);
      expect(said(web, a)).toEqual(said(native, a));
    }
  });
  it('the full answer fills every section, so the comparison is of something', () => {
    const { vm, words } = said(web, full);
    expect([vm.fitness.easy, vm.fitness.quality, vm.fitness.long, vm.volume, vm.load, vm.recap, vm.plan].every(Boolean)).toBe(true);
    expect(vm.records.length).toBeGreaterThan(1);
    expect(words.length).toBeGreaterThan(12);
    both('mi');
    expect(JSON.stringify(said(web, full).words)).not.toMatch(/\d ?km\b|\/km/);
  });
});

const draw = (a: Partial<Answer>, actions = {}) => {
  setTodayForTests(full.today);
  const d = progressData(a);
  return render(<ThemeProvider><ProgressView vm={model.buildProgress({ ...d, today: full.today })} open={null} actions={actions} /></ThemeProvider>);
};

describe('real-shaped answers on the native screen', () => {
  it('draws the sections with real extras, and says which fitness tab was opened by its word alone', async () => {
    const fitnessTab = jest.fn();
    await draw(full, { fitnessTab });
    expect(screen.getByText('Easy pace at 140 bpm is 21 s/km quicker than in September.')).toBeTruthy();
    expect(screen.getByText(model.RECORDS_TITLE)).toBeTruthy();
    expect(screen.queryByText(/\bPB\b|all.time/i)).toBeNull();
    await fireEvent.press(screen.getByText('Quality'));
    expect(fitnessTab.mock.calls).toEqual([['quality']]);
  });
  it('no plan: the long runs go by date, with dated ticks and nothing said of a plan', () => {
    const vm = model.buildProgress({ ...progressData((ANSWERS as unknown as Record<string, Answer>)['history, no plan']), today: full.today });
    const l = vm.fitness!.long!;
    expect(l.byDate).toBe(true);
    expect(model.longHeadline(l)).toBe('Your longest run in the last 12 weeks is 17 km.');
    expect(model.longTicks(l).map((t) => t.label)).toEqual(['28 Sep', '26 Oct', '23 Nov']);
    expect(model.longSpoken(l)).not.toMatch(/plan/i);
  });
  it('three runs: this week and the longest one; no average, no band and no trend', () => {
    const vm = model.buildProgress({ ...progressData((ANSWERS as unknown as Record<string, Answer>)['three runs, no plan']), today: full.today });
    expect(vm.volume).toMatchObject({ headline: '27.9 km so far this week.', base: null });
    expect(model.volumeNote(vm.volume!)).toBe('Bars are the km you ran.');
    expect([vm.fitness, vm.recap, vm.load, vm.plan]).toEqual([null, null, null, null]);
    expect(vm.records.map((r) => r.title)).toEqual(['Longest run']);
  });
  it('what there is not enough for yet is listed with how close it is, and gone once everything shows', async () => {
    const few = (ANSWERS as unknown as Record<string, Answer>)['three runs, no plan'];
    await draw(few);
    expect(screen.getByTestId('coming')).toBeTruthy();
    expect(screen.getByTestId('coming-easy').props.accessibilityLabel).toMatch(/1 of 4 weeks so far\.$/);
    expect(screen.getByTestId('coming-quality').props.accessibilityLabel).toMatch(/1 of 3 sessions of one kind so far\.$/);
    // Three runs already, all this week: the averages only wait for it to finish.
    expect(screen.getByTestId('coming-averages').props.accessibilityLabel).toMatch(/From Monday, when this week is finished\.$/);
    expect(model.buildProgress({ ...progressData(full), today: full.today }).coming).toEqual([]);
  });
  it('an older server that does not say what is to come: no list, and nothing guessed', () => {
    const few = (ANSWERS as unknown as Record<string, Answer>)['three runs, no plan'];
    const { coming: _, ...older } = few.plan!.progress!;
    expect(model.buildProgress({ plan: { ...few.plan!, progress: older }, runs: few.runs, today: few.today }).coming).toEqual([]);
  });
  it('waiting on heart rate, or on something this app does not know: said so, or left out', () => {
    const plan = { ...full.plan!, progress: { coming: [{ key: 'easy', have: 0, need: 4, why: 'heart_rate' }, { key: 'new', have: 0, need: 1 }] } };
    const [row, ...rest] = model.buildProgress({ plan, runs: full.runs, today: full.today }).coming;
    expect(row).toMatchObject({ key: 'easy', dots: null });
    expect(row.text).toMatch(/Needs runs recorded with heart rate\.$/);
    expect(rest).toEqual([]);
  });
  it('the runs could not be read: says so, never "after your first synced runs"', async () => {
    await draw({ plan: { ...full.plan!, progress: {} }, runs: [], missing: ['runs'] });
    expect(screen.getByTestId('progress-problem')).toBeTruthy();
    expect(screen.queryByText(model.EMPTY_WORDS)).toBeNull();
  });
  it('what an older app kept on the phone, or an answer short of a part, still reads', () => {
    expect(progressData({ plan: full.plan, runs: full.runs })).toEqual({ plan: full.plan, runs: full.runs });
    expect(progressData(null)).toEqual({ plan: null, runs: [] });
    expect(progressData({ plan: null, runs: 'x', missing: 'runs' } as never)).toEqual({ plan: null, runs: [] });
  });
  it('what is counted is yes or no for each section, and nothing about the runner', () => {
    for (const [, a] of cases) {
      const seen = model.sectionsSeen(model.buildProgress({ ...progressData(a), today: a.today }), { confidence: true, strength: false });
      expect(Object.values(seen).every((v) => typeof v === 'boolean')).toBe(true);
      expect(Object.keys(seen).every((k) => /^has_[a-z]+$/.test(k))).toBe(true);
    }
  });
});

// -- what Daash Pro adds: the same runner, in every state ----------------------------------------------------------------

type Case = { on: string; deeper: deeper.Deeper };
const states = Object.entries(DEEPER as unknown as Record<string, Case>);
const withDeeper = (c: Case): Answer => ({ ...(ANSWERS as unknown as Record<string, Answer>)[c.on], deeper: c.deeper });

/** Everything either app can say of the deeper view: every range, chart and bar, in the runner's units. */
function saidDeeper(c: Core, a: Answer) {
  const vm = c.buildProgress({ plan: a.plan, runs: a.runs, missing: a.missing, today: a.today, deeper: a.deeper as never });
  const words: unknown[] = [vm.week], d = vm.deeper;
  if (d?.hint) words.push(c.hintParts(d.hint));
  if (d?.locked) words.push(d.sections, d.card);
  if (d && !d.locked) for (const s of d.sections) {
    if (s.key === 'trends') for (const r of c.trendRanges(s.weeks)) {
      for (const t of c.TRENDS) { const bars = c.trendBars(s.weeks, r.key, t.key, a.today); words.push(r.label, t.label, c.trendHeadline(bars, t.key), c.trendNote(bars, t.key), c.trendSpoken(bars, t.key), c.trendTicks(bars), bars.map((b) => c.trendBarText(b, t.key))); }
      if (s.pace) words.push(c.steadyNote(s.pace), s.pace.line, c.paceInRange(s.pace, r.key, a.today).map(c.steadyPointText));
    }
    if (s.key === 'estimate') words.push(s.wait ?? [c.estimateSpoken(s), s.points!.map(c.estimatePointText), c.alongWeeks(s.points!), c.estimateGrid(s.points!, s.goal?.seconds ?? null).map(c.estimateAxis)]);
    if (s.key === 'records') words.push(c.bestSince(s), s.rows.map((r) => [r.label, r.value, c.bestWhen(r)]));
    if (s.key === 'recaps') words.push(s.months.map((m) => [m.title, c.recapFigures(m), m.text]));
    if (s.key === 'balance') words.push(s.spans.map((x) => [c.spanTitle(x), c.sharesWords(x), x.line]), c.targetTitle(s), c.sharesWords(s.target), c.BALANCE_NOTE);
  }
  const shown = (w: unknown): unknown => (typeof w === 'string' ? c.unitText(w) : Array.isArray(w) ? w.map(shown) : w && typeof w === 'object' ? Object.fromEntries(Object.entries(w).map(([k, x]) => [k, shown(x)])) : w);
  return JSON.parse(JSON.stringify(shown(words)));
}

describe('the deeper view, in both apps', () => {
  it.each(states)('%s: the same sections, figures and words, in km and in miles', (_name, c) => {
    for (const unit of ['km', 'mi'] as const) {
      both(unit);
      expect(saidDeeper(web, withDeeper(c))).toEqual(saidDeeper(native, withDeeper(c)));
    }
  });
  it('miles are miles all the way through', () => {
    both('mi');
    expect(JSON.stringify(saidDeeper(web, withDeeper(states.find(([n]) => n === 'pro, long history')![1])))).not.toMatch(/\d ?km\b|\/km/);
  });
});

describe('the deeper view on the native screen', () => {
  const show = async (name: string, actions = {}) => {
    const c = states.find(([n]) => n === name)![1], a = withDeeper(c);
    setTodayForTests(a.today);
    const vm = model.buildProgress({ ...progressData(a), today: a.today, deeper: a.deeper as never });
    await render(<ThemeProvider><ProgressView vm={vm} actions={actions} /></ThemeProvider>);
    return c.deeper;
  };
  const SECTIONS = ['trends', 'estimate', 'records', 'recaps', 'balance'];

  it.each(states)('%s: its sections and nothing else', async (name, c) => {
    await show(name);
    const there = c.deeper.sections.map((s) => s.key);
    expect(SECTIONS.filter((k) => screen.queryByTestId(`deeper-${c.deeper.locked ? 'locked-' : ''}${k}`))).toEqual(SECTIONS.filter((k) => there.includes(k)));
    expect(SECTIONS.filter((k) => screen.queryByTestId(`deeper-${c.deeper.locked ? '' : 'locked-'}${k}`))).toEqual([]);
  });
  it.each(states)('%s: no price, nothing to buy and no link to it', async (name) => {
    await show(name);
    expect(JSON.stringify(screen.toJSON())).not.toMatch(/£|\$\d|subscribe|upgrade|\bbuy\b|stripe|per month|a month\b/i);
    const pro = screen.queryByTestId('deeper-pro');
    if (pro) expect(JSON.stringify(screen.toJSON())).toContain('See your full progress with Daash Pro');
  });
  it('Free sees each title with the runner’s own line, and keeps every section there was', async () => {
    const d = await show('free, long history');
    if (!d.locked) throw new Error('not locked');
    for (const s of d.sections) { expect(screen.getByText(s.title)).toBeTruthy(); expect(screen.getByText(s.headline)).toBeTruthy(); }
    for (const id of ['week', 'volume', 'fitness', 'load', 'records']) expect(screen.getByTestId(id)).toBeTruthy();
    expect(screen.queryByTestId('trend-chart')).toBeNull();
  });
  it('the range picker changes the bars, and says which range', async () => {
    const rangeChanged = jest.fn();
    await show('pro, long history', { rangeChanged });
    const before = screen.getByTestId('trend-headline').props.children;
    await fireEvent.press(screen.getByTestId('trend-range-all'));
    expect(rangeChanged).toHaveBeenCalledWith('all');
    expect(screen.getByTestId('trend-headline').props.children).not.toEqual(before);
    await fireEvent.press(screen.getByTestId('trend-long'));
    expect(screen.getByText(/^Your longest run was/)).toBeTruthy();
  });
  it('a record opens its run, and every month can be read', async () => {
    const openRun = jest.fn();
    const d = await show('pro, long history', { openRun });
    if (d.locked) throw new Error('locked');
    const rows = (d.sections.find((s) => s.key === 'records') as deeper.RecordsSection).rows, months = (d.sections.find((s) => s.key === 'recaps') as deeper.RecapsSection).months;
    const r = rows.find((x) => x.runId)!;
    await fireEvent.press(screen.getByTestId(`best-${r.key}`));
    expect(openRun).toHaveBeenCalledWith(r.runId);
    expect(screen.queryByTestId(`recap-${months[months.length - 1].month}`)).toBeNull();
    await fireEvent.press(screen.getByTestId('recaps-all'));
    expect(screen.getByTestId(`recap-${months[months.length - 1].month}`)).toBeTruthy();
  });
  it('little history with a goal: when the trend appears, and the way to import older runs', async () => {
    const openURL = jest.spyOn(Linking, 'openURL').mockResolvedValue(true as never);
    const c = states.find(([n]) => n === 'pro, little history')![1], a = withDeeper(c), d = c.deeper as Extract<deeper.Deeper, { locked: false }>;
    const more = { locked: false, sections: [{ key: 'estimate', title: 'Goal estimate trend', wait: 'Your trend appears after 3 weeks of running.', have: 1, need: 3 }, ...d.sections],
      hint: { text: 'Your trends fill in as you run. Import older runs with a Garmin CSV.', href: 'https://example.test/history' } };
    setTodayForTests(a.today);
    await render(<ThemeProvider><ProgressView vm={model.buildProgress({ ...progressData(a), today: a.today, deeper: more as never })} /></ThemeProvider>);
    expect(screen.getByText('Your trend appears after 3 weeks of running.')).toBeTruthy();
    expect(screen.getByText('1 of 3 weeks')).toBeTruthy();
    expect(screen.queryByTestId('estimate-chart')).toBeNull();
    expect(screen.getByText('Your trends fill in as you run.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('deeper-import'));
    expect(openURL).toHaveBeenCalledWith('https://example.test/history');
    openURL.mockRestore();
  });
});
