// A race's date is the day on the calendar: "Sun 25 Apr" in London, in Los Angeles, in Auckland and in UTC,
// whichever side of a clock change it is on. This file asserts that in whatever zone the process runs
// in, and scripts/tz-check.js (npm run test:tz) runs it four times, once in each of those zones.
// Jest cannot change zone inside a process (a test that sets process.env.TZ moves nothing: the
// zone is fixed when the process starts), so the zone comes from the environment, and a probe
// checks the process really is in the zone it was asked for, so a silent fall back to UTC fails.
import { describe, expect, it } from '@jest/globals';

import { daysBetween, localToday, mondayOf } from '../data/today';
import { goalValid, parseRaceDate } from '../features/onboarding/model';
import FRAMES from '../features/plan/planFrames.fixture.json';
import { buildFrame, planModel, raceNote, rangeWords, weekRangeWords } from '../features/plan/planModel';
import { PERSONA_TODAY } from '../testing/persona/today';
import { FRAME_PLANS } from '../testing/plans';
import { buildSnapshot } from '../features/widgets/snapshot';
import { addDays, dayDate, DAYS, shortDate, weekday } from './format';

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
    for (const M of [12, 20, 25, 26] as const) {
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

// London 2027 is the one-off two-day edition: Saturday 24 and Sunday 25 April, both in British Summer Time. Whichever the runner
// enters is the date they see everywhere, in every zone, on either side of every clock change.
const SAT = '2027-04-24', SUN = '2027-04-25';
const RACES = [[SAT, 'Sat 24 Apr', 5], [SUN, 'Sun 25 Apr', 6]] as const;
const ISO = /^(\d{4})-(\d{2})-(\d{2})$/;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** The weekday of a date, worked out on its own (UTC midnight read with UTC fields), Monday first. */
const refWeekday = (iso: string): number => { const [, y, m, d] = ISO.exec(iso)!.map(Number); return (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7; };

describe.each(RACES)('the race on %s', (date, words, day) => {
  it('is that weekday, printed from the date as written, in every form a screen prints it', () => {
    expect(weekday(date)).toBe(day);
    expect(dayDate(date)).toBe(words);
    expect(shortDate(date)).toBe(words.slice(4));
    expect(DAYS[day]).toBe(words.slice(0, 3));
  });

  it('typed in any of the forms the goal step reads, is the same date and is valid until the day itself', () => {
    const [y, m, d] = date.split('-').map(Number);
    const typed = [date, `${d}/${m}/${y}`, `${String(d).padStart(2, '0')}/${String(m).padStart(2, '0')}/${y}`, `${d}.${m}.${y}`, `${d} ${MONTHS[m - 1]} ${y}`, `${words} ${y}`, `${words.slice(0, 3)}, ${d} ${MONTHS[m - 1].toLowerCase()} ${y}`];
    for (const t of typed) expect(parseRaceDate(t)).toBe(date);
    const goal = { kind: 'race', name: 'London Marathon', km: 42.195, date, target: null } as const;
    expect(goalValid(goal, addDays(date, -1))).toBe(true);
    expect(goalValid(goal, date)).toBe(false);
  });

  it('is the day the plan model, the race week, the last phase, the countdown and the widget all print', () => {
    const start = addDays(mondayOf(date), -7 * 19);
    const calendar = FRAME_PLANS[20].calendar!;
    const frame = buildFrame({ start, phases: calendar.map((w) => w.phase), km: calendar.map((w) => w.km), raceDate: date });
    const plan = { ...FRAME_PLANS[20], ...frame, start, raceDate: date, raceDay: dayDate(date), currentWeek: 7 };
    const m = planModel(plan, addDays(start, 42));
    expect(m.raceDay).toBe(words);
    expect(m.raceWeek).toBe(20);
    expect(raceNote(m)).toBe(`Race week is week 20, ${words}.`);
    expect(m.phases[m.phases.length - 1].ends).toBe(date);
    // The race week holds the race day whichever day of that week it is (Saturday or Sunday).
    expect(mondayOf(date)).toBe('2027-04-19');
    const [y, mo, d] = addDays(date, -10).split('-').map(Number);
    const snap = buildSnapshot({ today: { data: { ...PERSONA_TODAY, plan }, fetchedAt: 0 }, plus: true, now: new Date(y, mo - 1, d, 12, 0).getTime() });
    expect(snap.countdown).toMatchObject({ days: 10, date: words, raceDay: date });
  });
});

// Every date around the two race days and around every clock change (Europe/London, America/Los_Angeles and Pacific/Auckland all
// change in March, April, September, October or November), 20 days either side: what is entered is what is kept and what is shown.
const ANCHORS = [SAT, SUN, '2027-03-28', '2027-10-31', '2027-03-14', '2027-11-07', '2027-04-04', '2027-09-26'];
const AROUND = ANCHORS.flatMap((a) => Array.from({ length: 41 }, (_, i) => addDays(a, i - 20)));

describe('for every date around both races and every clock change, in this zone', () => {
  it('the date entered round-trips through every form, and every surface prints the same weekday and date', () => {
    const wrong: string[] = [];
    for (const date of AROUND) {
      const [y, m, d] = date.split('-').map(Number);
      const name = DAYS[refWeekday(date)];
      const expected = `${name} ${d} ${MONTHS[m - 1]}`;
      for (const typed of [date, `${d}/${m}/${y}`, `${d} ${MONTHS[m - 1]} ${y}`, `${expected} ${y}`]) {
        if (parseRaceDate(typed) !== date) wrong.push(`${typed} read as ${parseRaceDate(typed)}`);
      }
      if (dayDate(date) !== expected) wrong.push(`${date} printed ${dayDate(date)}, expected ${expected}`);
      if (weekday(date) !== refWeekday(date)) wrong.push(`${date} weekday ${weekday(date)}`);
      for (let n = 0; n <= 7; n++) if (daysBetween(addDays(date, -n), date) !== n) wrong.push(`${date} minus ${n} days`);
      if (addDays(addDays(date, 1), -1) !== date) wrong.push(`${date} plus one minus one`);
      if (mondayOf(date) !== addDays(date, -refWeekday(date))) wrong.push(`${date} Monday`);
      // The phone's own day, read late and early on that calendar day (a clock change is at night, never at these times).
      if (localToday(new Date(y, m - 1, d, 23, 27)) !== date) wrong.push(`${date} at 23:27 reads as ${localToday(new Date(y, m - 1, d, 23, 27))}`);
      if (localToday(new Date(y, m - 1, d, 0, 3)) !== date) wrong.push(`${date} at 00:03 reads as ${localToday(new Date(y, m - 1, d, 0, 3))}`);
      // The plan model for a race on that date.
      const start = addDays(mondayOf(date), -7 * 19);
      const calendar = FRAME_PLANS[20].calendar!;
      const frame = buildFrame({ start, phases: calendar.map((w) => w.phase), km: calendar.map((w) => w.km), raceDate: date });
      const plan = { ...FRAME_PLANS[20], ...frame, start, raceDate: date, raceDay: dayDate(date), currentWeek: 0 };
      const model = planModel(plan, addDays(start, -1));
      if (model.raceDay !== expected || model.raceWeek !== 20 || model.phases[3].ends !== date) wrong.push(`${date} plan model ${model.raceDay} week ${model.raceWeek} ends ${model.phases[3].ends}`);
      // The widget's countdown, from a clock at noon ten days before.
      const [ty, tm, td] = addDays(date, -10).split('-').map(Number);
      const snap = buildSnapshot({ today: { data: { ...PERSONA_TODAY, plan }, fetchedAt: 0 }, plus: true, now: new Date(ty, tm - 1, td, 12, 0).getTime() });
      if (snap.countdown?.days !== 10 || snap.countdown?.date !== expected || snap.countdown?.raceDay !== date) wrong.push(`${date} widget ${JSON.stringify(snap.countdown)}`);
    }
    expect(AROUND.length).toBe(328);
    expect(wrong).toEqual([]);
  });
});

describe('negative controls for both race dates: what would be a day out, in the zone where it is', () => {
  it.each(RACES)('%s as a local midnight written as UTC, and as a date string read as UTC and printed locally', (date, words, _day) => {
    const [y, m, d] = date.split('-').map(Number);
    const localThenUtc = new Date(y, m - 1, d).toISOString().slice(0, 10);
    const asUtcThenLocal = new Date(date).getDate();
    if (ZONE === 'Europe/London' || ZONE === 'Pacific/Auckland') expect(localThenUtc).toBe(addDays(date, -1));
    if (ZONE === 'America/Los_Angeles') expect(asUtcThenLocal).toBe(d - 1);
    if (ZONE === 'UTC') { expect(localThenUtc).toBe(date); expect(asUtcThenLocal).toBe(d); }
    // What the app does instead is the date as typed, in all four.
    expect(addDays(date, 0)).toBe(date);
    expect(dayDate(date)).toBe(words);
  });
});
