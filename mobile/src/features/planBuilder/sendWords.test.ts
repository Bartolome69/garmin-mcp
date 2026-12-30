import { describe, expect, it } from '@jest/globals';

import FIXTURE from './builder.fixture.json';
import type { Preview } from './model';
import { assistantNote, sendLine } from './sendWords';

const P = Object.values(FIXTURE.cases.plans)[0].preview as unknown as Preview;
describe('the words beside the last button', () => {
  it('say what the last button does: adds or replaces, how long and from when', () => {
    const p = (weeks: number, over = {}) => ({ preview: { ...P, weeks: P.weeks.slice(0, weeks) }, start: { date: '2027-01-25', said: 'Mon 25 Jan', note: '', picked: false, options: [] }, ...over });
    const add = { replacing: false, existing: null, where: 'your Garmin' };
    expect(sendLine(p(12), add)).toBe('This adds a 12-week plan to your Garmin from Mon 25 Jan.');
    expect(sendLine(p(8, { start: null }), { ...add, where: 'your Intervals.icu calendar' })).toBe('This adds an 8-week plan to your Intervals.icu calendar.');
    const replacing = { replacing: { count: 24, from: 'Mon 4 Jan' } };
    expect(sendLine(p(12, replacing), { ...add, replacing: true })).toBe('This replaces your upcoming plan workouts from Mon 4 Jan with a 12-week plan.');
    // Nothing of the old plan left from that day: nothing is replaced.
    expect(sendLine(p(12, { replacing: null }), { ...add, replacing: true })).toMatch(/^This adds /);
    const elsewhere = { elsewhere: { count: 1, first: 'Tue 26 Jan' } };
    expect(sendLine(p(12, elsewhere), { ...add, existing: 'replace' })).toBe('This adds a 12-week plan to your Garmin from Mon 25 Jan. It also takes off the run already on those days.');
    expect(sendLine(p(12, elsewhere), { ...add, existing: 'keep' })).toBe('This adds a 12-week plan to your Garmin from Mon 25 Jan.');
    expect(sendLine({}, add)).toBeNull();
    expect(assistantNote('your Garmin calendar')).toContain('You don’t need to finish this setup.');
  });
});
