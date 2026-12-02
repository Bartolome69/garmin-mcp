// A race's date is the day on the calendar: "Sun 25 Apr" in London, in Los Angeles, in Auckland and in UTC,
// whichever side of a clock change it is on. This file asserts that in whatever zone the process runs
// in, and scripts/tz-check.js (npm run test:tz) runs it four times, once in each of those zones.
// Jest cannot change zone inside a process (a test that sets process.env.TZ moves nothing: the
// zone is fixed when the process starts), so the zone comes from the environment, and a probe
// checks the process really is in the zone it was asked for, so a silent fall back to UTC fails.
import { describe, expect, it } from '@jest/globals';

import { daysBetween, localToday, mondayOf } from '../data/today';
import FRAMES from '../features/plan/planFrames.fixture.json';
import { planModel, raceNote, rangeWords, weekRangeWords } from '../features/plan/planModel';
import { PERSONA_TODAY } from '../testing/persona/today';
import { FRAME_PLANS } from '../testing/plans';
import { buildSnapshot } from '../features/widgets/snapshot';
import { addDays, dayDate, shortDate, weekday } from './format';

/** What a process in each zone must report: the offset (minutes west of UTC) in January and in July. */
const OFFSETS: Record<string, [number, number]> = {
  UTC: [0, 0],
  'Europe/London': [0, -60],
  'America/Los_Angeles': [480, 420],
  'Pacific/Auckland': [-780, -720],
};
const ZONE = process.env.DAASH_TZ_EXPECT;

describe('the zone this process runs in', () => {
  it('is the one it was asked to run in (a silent fall back to UTC would make every other test here empty)', () => {
    if (!ZONE) return; // `npm test` runs wherever it runs; test:tz sets the zone
    expect([new Date(2027, 0, 15).getTimezoneOffset(), new Date(2027, 6, 15).getTimezoneOffset()]).toEqual(OFFSETS[ZONE]);
  });
});

describe('a race date is printed from the date and nothing else', () => {
  const days = (FRAMES as unknown as { cases: { raceDays: { date: string; words: string }[] } }).cases.raceDays;

  it('a Sunday in British Summer Time, on the day the clocks change, and in Greenwich Mean Time', () => {
    expect(dayDate('2027-04-25')).toBe('Sun 25 Apr');
    expect(dayDate('2027-03-28')).toBe('Sun 28 Mar');
    expect(dayDate('2027-02-21')).toBe('Sun 21 Feb');
    expect(dayDate('2026-10-25')).toBe('Sun 25 Oct');
    expect(dayDate('2027-10-31')).toBe('Sun 31 Oct');
    for (const d of days) expect(dayDate(d.date)).toBe(d.words);
    // Sundays, bar the one-off Saturday of the London weekend (Sat 24 Apr 2027): Monday first, so 6 and 5.
    for (const d of days) expect(weekday(d.date)).toBe(d.date === '2027-04-24' ? 5 : 6);
  });

  it('a week and a month are counted in calendar days across the clock changes', () => {
    // Spring forward (Sun 28 Mar 2027 in London, Sun 14 Mar in Los Angeles), fall back (Sun 31 Oct, Sun 7 Nov), Auckland's (Sun 4 Apr, Sun 26 Sep).
    for (const from of ['2027-03-27', '2027-03-13', '2027-04-03', '2027-10-30', '2027-11-06', '2027-09-25']) {
      for (let n = -3; n <= 8; n++) {
        const to = addDays(from, n);
        expect(daysBetween(from, to)).toBe(n);
        expect(addDays(to, -n)).toBe(from);
        expect(to).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      }
    }
    expect(addDays('2027-03-27', 1)).toBe('2027-03-28');
    expect(addDays('2027-03-28', 1)).toBe('2027-03-29');
    expect(addDays('2027-10-30', 2)).toBe('2027-11-01');
    expect(addDays('2026-12-31', 1)).toBe('2027-01-01');
    expect(mondayOf('2027-04-25')).toBe('2027-04-19');
    expect(mondayOf('2027-03-28')).toBe('2027-03-22');
    expect(mondayOf('2027-10-31')).toBe('2027-10-25');
    expect(weekday('2027-03-29')).toBe(0);
  });

  it('every Monday of a plan across the clock change is a Monday, seven days on from the last', () => {
    let monday = '2027-03-08';
    for (let i = 0; i < 12; i++) {
      expect(weekday(monday)).toBe(0);
      expect(daysBetween(monday, addDays(monday, 7))).toBe(7);
      monday = addDays(monday, 7);
    }
    expect(weekRangeWords('2027-03-22')).toBe('22 to 28 Mar');
    expect(weekRangeWords('2027-03-29')).toBe('29 Mar to 4 Apr');
    expect(weekRangeWords('2027-10-25')).toBe('25 to 31 Oct');
    expect(rangeWords('2026-12-28', '2027-01-03')).toBe('28 Dec to 3 Jan');
    expect(shortDate('2027-04-25')).toBe('25 Apr');
  });

  it('the plan model, the race week and the widget say the same Sunday', () => {
    for (const M of [12, 20, 25] as const) {
      const m = planModel(FRAME_PLANS[M], '2027-01-22');
      expect(m.raceDay).toBe('Sun 25 Apr');
      expect(raceNote(m)).toBe(`Race week is week ${M}, Sun 25 Apr.`);
      expect(m.phases[m.phases.length - 1].ends).toBe('2027-04-25');
    }
    const snap = buildSnapshot({ today: { data: { ...PERSONA_TODAY, plan: FRAME_PLANS[20] }, fetchedAt: 0 }, plus: true, now: Date.UTC(2027, 0, 22, 12) });
    expect(snap.countdown).toMatchObject({ date: 'Sun 25 Apr', raceDay: '2027-04-25' });
  });

  it('the phone\'s own day is its calendar day, however late or early in the evening it is read', () => {
    expect(localToday(new Date(2027, 3, 25, 0, 5))).toBe('2027-04-25');
    expect(localToday(new Date(2027, 3, 25, 23, 55))).toBe('2027-04-25');
    expect(localToday(new Date(2027, 2, 28, 0, 30))).toBe('2027-03-28');
  });
});

describe('the patterns that give the wrong day (a negative control, so this file is worth running in four zones)', () => {
  it('a date string read as UTC midnight and printed in local time, or a local midnight written as UTC, is a day out in some zones', () => {
    const asUtcThenLocal = new Date('2027-04-25').getDay(); // Sunday is 0
    const localThenUtc = new Date(2027, 3, 25).toISOString().slice(0, 10);
    if (ZONE === 'America/Los_Angeles') expect(asUtcThenLocal).not.toBe(0);
    if (ZONE === 'Europe/London' || ZONE === 'Pacific/Auckland') expect(localThenUtc).not.toBe('2027-04-25');
    if (ZONE === 'UTC') { expect(asUtcThenLocal).toBe(0); expect(localThenUtc).toBe('2027-04-25'); }
    // What the app does instead is right in all of them.
    expect(dayDate('2027-04-25')).toBe('Sun 25 Apr');
    expect(addDays('2027-04-24', 1)).toBe('2027-04-25');
  });
});
