// The server's own answers (tests/fixtures/progress_answers.json, made by scripts/progress_fixture.py from the real payload
// code; CI checks it is up to date) through this app's calculations and through the web app's bundle of them
// (garmin_mcp/app/progress-core.js): the same view model and the same words, in kilometres and in miles.
// Then the same answers drawn by the native screen.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { readFileSync } from 'fs';
import { join } from 'path';

import ANSWERS from '../../../../tests/fixtures/progress_answers.json';
import { setTodayForTests } from '../../data/today';
import * as units from '../../domain/units';
import { ThemeProvider } from '../../theme/ThemeProvider';
import * as model from './model';
import { ProgressView } from './ProgressView';
import { progressData, type ProgressData } from './source';

type Answer = ProgressData & { today: string };
type Core = typeof model & Pick<typeof units, 'setUnits' | 'unitText'>;
const cases = Object.entries(ANSWERS as unknown as Record<string, Answer>);
const full = (ANSWERS as unknown as Record<string, Answer>)['plan and history'];

/** The committed bundle, run as the browser would: its exports, by name. */
const web: Core = (() => {
  const src = readFileSync(join(__dirname, '../../../../garmin_mcp/app/progress-core.js'), 'utf8');
  const names = [...src.matchAll(/^export const (\w+) = /gm)].map((m) => m[1]);
  return new Function(`${src.replace(/^export const /gm, 'const ')}\nreturn { ${names.join(', ')} };`)() as Core;
})();
const native = { ...model, setUnits: units.setUnits, unitText: units.unitText } as Core;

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
    expect(screen.getByTestId('coming-quality').props.accessibilityLabel).toMatch(/0 of 3 sessions of one kind so far\.$/);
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
