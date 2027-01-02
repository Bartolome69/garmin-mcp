// The macro tiles' rules (tiles.ts), on made-up runs. TODAY is a Tuesday; the finished weeks are the Mondays before it.
import { describe, expect, it } from '@jest/globals';
import { addDays } from '../../domain/format';
import { avgRun, diffWords, easyHard, longShare, shareLimit, type EffortRun } from './tiles';

const TODAY = '2026-12-22';
const LAST_MONDAY = '2026-12-14';
const monday = (weeksBack: number) => addDays(LAST_MONDAY, -7 * weeksBack);

/** zones: shares of the run's time (made up), or null for none. */
type Day = { d: number; km: number; pace?: number; hr?: number | null; zones?: number[] | null; type?: string };
/** One week of runs, `weeksBack` finished weeks ago (0 = last week). */
function week(weeksBack: number, days: Day[]): EffortRun[] {
  return days.map((x, i) => {
    const seconds = Math.round(x.km * (x.pace ?? 330));
    return { id: `${weeksBack}-${i}`, date: addDays(monday(weeksBack), x.d), totalKm: x.km, seconds, type: x.type ?? 'easy',
      avgHr: x.hr === undefined ? 140 : x.hr, zones: x.zones === null ? null : (x.zones ?? [0.4, 0.5, 0.05, 0.05, 0]).map((z) => z * seconds) };
  });
}
const steady = (weeksBack: number, over: Partial<Day> = {}): EffortRun[] =>
  week(weeksBack, [{ d: 1, km: 10, ...over }, { d: 2, km: 10, ...over }, { d: 3, km: 10, ...over }, { d: 4, km: 8, ...over }, { d: 6, km: 18, ...over }]);
const weeks = (n: number, f: (w: number) => EffortRun[]) => Array.from({ length: n }, (_, w) => f(w)).flat();

describe('Your average run', () => {
  it('is every run’s pace and heart rate over the last 4 finished weeks, against the 4 before', () => {
    const runs = [...weeks(4, (w) => steady(w, { pace: 300, hr: 140 })), ...weeks(4, (w) => steady(w + 4, { pace: 303, hr: 141 }))];
    const a = avgRun(runs, TODAY)!;
    expect(a.paceKm).toBeCloseTo(300, 0);
    expect(a.hr).toBe(140);
    expect(a.diff).toEqual({ paceS: -3, hr: -1 });
    expect(a.tone).toBe('text');   // about 1.7% more pace per beat: inside the 3% it wanders by on its own
    expect(a.note).toBe('Steady pace per heartbeat');
  });
  it('turns green past 3% more pace per heartbeat, amber past 3% less', () => {
    const better = [...weeks(4, (w) => steady(w, { pace: 300, hr: 140 })), ...weeks(4, (w) => steady(w + 4, { pace: 315, hr: 142 }))];
    expect(avgRun(better, TODAY)).toMatchObject({ tone: 'good', note: '6% more pace per heartbeat' });
    const worse = [...weeks(4, (w) => steady(w, { pace: 315, hr: 145 })), ...weeks(4, (w) => steady(w + 4, { pace: 300, hr: 140 }))];
    expect(avgRun(worse, TODAY)).toMatchObject({ tone: 'warn', note: '8% less pace per heartbeat. Tired, ill or hot weather?' });
  });
  it('is pace only when heart rate covers under 70% of the running time, and never compares heart rates then', () => {
    const runs = [...weeks(4, (w) => steady(w, { hr: null })), ...weeks(4, (w) => steady(w + 4))];
    const a = avgRun(runs, TODAY)!;
    expect(a.hr).toBeNull();
    expect(a.diff!.hr).toBeNull();
    expect(a.trend).toEqual([]);
    expect(a.note).toBe('Pace only: no heart rate on most runs.');
  });
  it('needs 3 runs in the last 4 weeks, and 3 in the 4 before to compare', () => {
    expect(avgRun(week(0, [{ d: 1, km: 5 }, { d: 3, km: 5 }]), TODAY)).toBeNull();
    expect(avgRun(weeks(4, steady), TODAY)!.diff).toBeNull();
  });
  it('leaves out this week’s runs, so a half-done week never moves it', () => {
    const runs = [...weeks(8, steady), { id: 'now', date: TODAY, totalKm: 10, seconds: 2400, avgHr: 175, type: 'race' }];
    expect(avgRun(runs, TODAY)!.hr).toBe(140);
  });
  it('says the change in the runner’s unit', () => {
    expect(diffWords({ paceS: -2, hr: -1 }, false)).toBe('vs the 4 weeks before: 2 s/km quicker, 1 bpm lower');
    expect(diffWords({ paceS: 5, hr: 0 }, true)).toBe('vs the 4 weeks before: 8 s/mi slower, same heart rate');
    expect(diffWords({ paceS: 0, hr: null }, false)).toBe('vs the 4 weeks before: same pace');
  });
});

describe('Easy / hard', () => {
  it('is time in heart-rate zones: 1 and 2 easy, 3 between, 4 and 5 hard', () => {
    expect(easyHard(weeks(4, steady), TODAY)).toEqual({ kind: 'zones', easy: 90, mid: 5, hard: 5, tone: 'text', note: 'By heart rate zone. Aim: about 80 / 20' });
  });
  it('turns amber under 70% easy', () => {
    const hard = weeks(4, (w) => steady(w, { zones: [0.27, 0.28, 0.18, 0.27, 0] }));
    expect(easyHard(hard, TODAY)).toMatchObject({ easy: 55, tone: 'warn', note: 'Under 70% easy. Most runs should feel easy.' });
  });
  it('without zones counts hard sessions a week by type, never an 80 / 20 split from a guess', () => {
    const runs = weeks(4, (w) => week(w, [{ d: 1, km: 10, zones: null }, { d: 2, km: 10, zones: null, type: w % 2 ? 'tempo' : 'intervals' },
      { d: 4, km: 10, zones: null, type: w === 0 ? 'race' : 'easy' }, { d: 6, km: 18, zones: null, type: 'long' }]));
    expect(easyHard(runs, TODAY)).toEqual({ kind: 'sessions', perWeek: 1.5, weeks: [1, 1, 1, 2], starts: ['2026-11-23', '2026-11-30', '2026-12-07', '2026-12-14'], note: 'No heart rate zones, so no 80 / 20 split' });
    // Some runs have them (so the Easy tab can speak of this week's), too few to split four weeks by.
    const few = runs.map((r, i) => (i === runs.length - 1 ? { ...r, zones: [600, 600, 0, 0, 0] } : r));
    expect(easyHard(few, TODAY)).toMatchObject({ kind: 'sessions', note: 'Zones on too few runs for an 80 / 20 split' });
  });
  it('leaves the tile out with neither zones nor types', () => {
    const runs = weeks(4, steady).map(({ zones, type, ...r }) => r);
    expect(easyHard(runs, TODAY)).toBeNull();
  });
});

describe('Long run share', () => {
  it('is the longest run’s share of each week, averaged over the last 4 finished weeks', () => {
    expect(longShare(weeks(4, steady), TODAY)).toMatchObject({ pct: 32, perWeek: 5, limit: 40, tone: 'text', note: 'In range for 5 runs a week' });
  });
  it('moves the amber line with runs a week: 40% at 5 or more, 45% at 4, 50% at 3 or fewer', () => {
    expect([6, 5, 4, 3, 2].map(shareLimit)).toEqual([40, 40, 45, 50, 50]);
    const three = weeks(4, (w) => week(w, [{ d: 1, km: 6 }, { d: 3, km: 6 }, { d: 6, km: 14 }]));
    expect(longShare(three, TODAY)).toMatchObject({ pct: 54, perWeek: 3, tone: 'warn',
      note: 'High for 3 runs a week. Above 50% one run carries too much of the week.' });
  });
  it('leaves a race week out: a half marathon is most of its week', () => {
    const runs = [...week(0, [{ d: 1, km: 6 }, { d: 2, km: 6 }, { d: 3, km: 6 }, { d: 5, km: 21.1, type: 'race' }]), ...weeks(3, (w) => steady(w + 1))];
    const s = longShare(runs, TODAY)!;
    expect(s.weeks[3]).toMatchObject({ share: 21.1 / 39.1, race: true, longKm: 21.1 });
    expect(s).toMatchObject({ pct: 32, tone: 'text', note: 'In range for 5 runs a week. Race week left out.' });
  });
  it('needs two ordinary weeks', () => {
    expect(longShare(steady(0), TODAY)).toBeNull();
  });
});
