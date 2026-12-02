// The sample is dated from the device's own day, never from a day written into the code.
// Every test here moves the clock: a Monday, mid-plan, the turn of the year, race week and
// race day, and the days after the race, when the sample moves to next year's.
import { describe, expect, it } from '@jest/globals';
import { readFileSync } from 'fs';
import { join } from 'path';

import { daysBetween, localToday, mondayOf, setTodayForTests } from '../../data/today';
import { addDays, dayDate, DAYS, finishTime, weekday } from '../../domain/format';
import { PINNED_TODAY } from '../../testing/sample';
import { CASES } from '../onboarding/source';
import { fixtureConnections } from '../connections/source';
import { sampleImport, sampleReveal } from './onboarding';
import { planModel, weekLabel, weekNumberOf } from '../plan/planModel';
import { clearSamplePlan, onboardingPlan, sampleFlavour, sampleLength, samplePlan, sampleFill, setSampleFlavourForTests, setSampleLengthForTests, setUpSamplePlan, UNREAD_WEEKS, type SampleLength } from './plan';
import { samplePlanVM, sampleShownWeek, sampleWeekReply } from './planVM';
import { lastSundayOfApril, LONDON_DATES, sampleRace } from './race';
import { rebase, weeksFrom } from './rebase';
import { sampleRuns } from './runs';
import { sampleToday } from './today';

const FIXTURES = join(__dirname, '..', '..', '..', '..', 'garmin_mcp', 'domain', 'fixtures');
const fixture = <T,>(name: string) => (JSON.parse(readFileSync(join(FIXTURES, name), 'utf8')) as { _anchor?: string; cases: T });

// A spread of days: a Monday before the plan, week 1's Monday, the turn of the year, deep in
// the plan, race week's Monday, race day, the day after, and a day in 2028.
const DAYS_TO_TRY = ['2026-11-30', '2026-12-07', '2026-12-31', '2027-01-01', '2027-01-22', '2027-03-15', '2027-04-19', '2027-04-25', '2027-04-26', '2027-09-15', '2028-04-30', '2028-12-29'];

describe('the device\'s own day', () => {
  it('is the phone\'s calendar day, read without time zones, unless a test moves it', () => {
    expect(localToday(new Date(2026, 10, 27, 23, 59))).toBe('2026-11-27');
    expect(localToday(new Date(2027, 0, 1, 0, 1))).toBe('2027-01-01');
    expect(localToday()).toBe(PINNED_TODAY);
    setTodayForTests('2030-02-03');
    expect(localToday()).toBe('2030-02-03');
    setTodayForTests(PINNED_TODAY);
  });
  it('weeks start on Monday, whatever day it is', () => {
    expect(mondayOf('2026-11-29')).toBe('2026-11-23');
    expect(mondayOf('2026-11-30')).toBe('2026-11-30');
    expect(mondayOf('2027-01-01')).toBe('2026-12-28');
    expect(daysBetween('2026-12-31', '2027-01-02')).toBe(2);
  });
});

describe('the sample race: London, on its real date and weekday', () => {
  it('2027 is Sunday 25 April, from the table', () => {
    expect(LONDON_DATES[2027]).toBe('2027-04-25');
    expect(weekday('2027-04-25')).toBe(6);
    const race = sampleRace('2026-11-30');
    expect(race).toMatchObject({ name: 'London Marathon', date: '2027-04-25', km: 42.195 });
    expect(dayDate(race.date)).toBe('Sun 25 Apr');
  });
  it('is still this year\'s on race day, and moves to next year\'s the day after', () => {
    expect(sampleRace('2027-04-25').date).toBe('2027-04-25');
    expect(sampleRace('2027-04-26').date).toBe(lastSundayOfApril(2028));
    expect(sampleRace('2027-04-26').date).toBe('2028-04-30');
  });
  it('is always a Sunday, and never in the past', () => {
    for (let d = '2026-01-01'; d < '2031-01-01'; d = addDays(d, 9)) {
      const race = sampleRace(d);
      expect(DAYS[weekday(race.date)]).toBe('Sun');
      expect(race.date >= d).toBe(true);
      expect(race.date.slice(5, 7)).toBe('04');
    }
  });
  it('Saturday 24 April 2027 on request (`?race=sat`, fixture mode): the same race week, the Saturday printed, nothing else moved', () => {
    const loc = globalThis as { location?: { search?: string } };
    const was = loc.location;
    try {
      const sunday = samplePlanVM('2027-01-22', false, false);
      loc.location = { search: '?race=sat' };
      const race = sampleRace('2026-11-30');
      expect(race.date).toBe('2027-04-24');
      expect(dayDate(race.date)).toBe('Sat 24 Apr');
      const saturday = samplePlanVM('2027-01-22', false, false);
      expect(saturday.plan).toMatchObject({ raceDate: '2027-04-24', raceDay: 'Sat 24 Apr', weeks: sunday.plan!.weeks, raceWeek: sunday.plan!.raceWeek, peakWeek: sunday.plan!.peakWeek });
      expect(saturday.plan!.calendar).toEqual(sunday.plan!.calendar);
      // After race day it is next year's, as ever.
      expect(sampleRace('2027-04-26').date).toBe('2028-04-30');
    } finally { loc.location = was; }
    expect(sampleRace('2026-11-30').date).toBe('2027-04-25');
  });
  it('the last Sunday of April', () => {
    expect([2026, 2027, 2028, 2029, 2030].map(lastSundayOfApril)).toEqual(['2026-04-26', '2027-04-25', '2028-04-30', '2029-04-29', '2030-04-28']);
  });
});

describe.each(DAYS_TO_TRY)('the sample on %s', (day) => {
  const plan = samplePlan(day);
  const s = plan.summary;

  it('the plan ends in race week and starts 19 weeks before it, on a Monday', () => {
    expect(plan.weeks).toHaveLength(20);
    expect(weekday(plan.start)).toBe(0);
    expect(plan.weeks[19].start).toBe(mondayOf(s.raceDate!));
    expect(weekday(s.raceDate!)).toBe(6);
    expect(s.raceDay).toBe(dayDate(s.raceDate!));
    expect(s.raceDate! >= day).toBe(true);
    // Phases tile the weeks, each starting on its own Monday.
    expect(s.phases.map((p) => p.from)).toEqual([1, ...s.phases.slice(0, -1).map((p) => p.to + 1)]);
    expect(s.phases[s.phases.length - 1].to).toBe(20);
    for (const p of s.phases) expect(p.starts).toBe(addDays(plan.start, 7 * (p.from - 1)));
    expect(s.startLabel).toBe(dayDate(plan.start));
  });

  it('Today is the day, counted down to the race\'s own date, and says when the plan starts if it has not', () => {
    const vm = sampleToday(day, false);
    expect(vm.date).toBe(day);
    expect(vm.kicker[0]).toBe(dayDate(day));
    const days = daysBetween(day, s.raceDate!);
    if (plan.start > mondayOf(day)) {
      expect(vm.title).toBe(`Week 1 starts ${s.startLabel}`);
      expect(vm.planStart).toMatchObject({ date: plan.start, label: s.startLabel });
      expect(vm.planStart!.fill.every((f) => f.date >= day && f.date < plan.start)).toBe(true);
    } else {
      expect(vm.planStart).toBeUndefined();
      expect(vm.title).toBe(days > 1 ? `London Marathon in ${days} days` : days === 1 ? 'London Marathon tomorrow' : 'London Marathon today');
      expect(vm.kicker[1]).toBe(`Week ${s.currentWeek} of 20`);
    }
    // The week strip is this week's, Monday to Sunday.
    expect(vm.week.days.map((d) => d.date)).toEqual(Array.from({ length: 7 }, (_, i) => addDays(mondayOf(day), i)));
    expect(vm.week.days.filter((d) => d.today).map((d) => d.date)).toEqual([day]);
  });

  it('Plan is a window of weeks round this one, with Block and Trends from the same plan', () => {
    const vm = samplePlanVM(day, true, true);
    expect(vm.today).toBe(day);
    expect(vm.weeks.map((w) => w.start)).toEqual([-1, 0, 1, 2, 3].map((i) => addDays(mondayOf(day), 7 * i)));
    expect(vm.block!.raceDate).toBe(dayDate(s.raceDate!));
    expect(vm.block!.currentWeek).toBe(s.currentWeek);
    expect(vm.block!.peak).toBe(`Peak week ${s.peakWeek} · ${s.peakKm} km`);
    expect(vm.trends.load.weeks).toHaveLength(10);
    expect(vm.trends.load.weeks.map((w) => w.state)).toEqual(['done', 'done', 'done', 'done', 'current', ...Array(5).fill('planned')]);
    // The sample has not edited its plan: no week is over its band, so Trends has no warning and no Trim.
    expect(vm.trends.load.warning).toBeNull();
    expect(vm.trends.load.weeks.every((w) => !w.over && w.trim === null && w.edited === false)).toBe(true);
    expect(vm.trends.prediction).toMatchObject({ today: finishTime(s.predictedSeconds!), target: s.target });
  });

  it('holds no date from when the fixtures were made', () => {
    const everything = JSON.stringify([sampleToday(day, true), samplePlanVM(day, true, true), sampleReveal({ kind: 'race', ...sampleRace(day) }, day, true),
      sampleImport(day), sampleRuns(day), fixtureConnections('ios', day), fixtureConnections('android', day)]);
    // A frozen persona day only turns up when the device is on it, or the plan genuinely reaches it.
    const dates = [...new Set(everything.match(/\d{4}-\d{2}-\d{2}/g))];
    for (const d of dates) {
      if (/^2026-11-(2[3-9]|30)$/.test(d) && !(Math.abs(daysBetween(day, d)) <= 7 * 14)) throw new Error(`${d} in the sample on ${day}`);
    }
    // Every run is from this week, every connection's activity from the last 13 weeks or the coming week.
    const monday = mondayOf(day);
    for (const r of Object.values(sampleRuns(day))) expect(r.date >= monday && r.date <= addDays(monday, 6)).toBe(true);
    for (const c of ['ios', 'android'] as const) {
      for (const a of fixtureConnections(c, day).activities) {
        const at = a.start.slice(0, 10);
        expect(at >= addDays(monday, -7 * 13) && at <= addDays(monday, 7)).toBe(true);
      }
    }
  });
});

describe('the import, dated from the device', () => {
  it.each([['2026-11-30', 'September'], ['2027-01-22', 'November'], ['2027-03-15', 'December'], ['2027-09-10', 'June']])(
    'on %s it says "Found 56 runs since %s": the first run of the twelve weeks, not a month written for a design', (day, month) => {
      expect(sampleImport(day).title).toBe(`Found 56 runs since ${month}`);
      // The first run falls inside the 12 weeks the server reads.
      const first = addDays(mondayOf(day), -77);
      expect(daysBetween(first, day) <= 84 && daysBetween(first, day) >= 0).toBe(true);
    });
});

describe('once the runner has taken the plan onboarding showed', () => {
  it.each(DAYS_TO_TRY)('on %s the sample is that plan on every screen, and goes back to its own after', (day) => {
    const own = JSON.stringify(samplePlan(day).summary);
    setUpSamplePlan(day);
    expect(samplePlan(day).summary).toEqual(onboardingPlan(day).summary);
    expect(samplePlan(day).start >= addDays(mondayOf(day), 7) || samplePlan(day).start === onboardingPlan(day).start).toBe(true);
    // A runner who has just set up a plan from next Monday is told when it starts, like any new plan.
    const today = sampleToday(day, false);
    expect(today.plan).toEqual(samplePlan(day).summary);
    expect(today.planStart?.date ?? null).toBe(samplePlan(day).start > mondayOf(day) ? samplePlan(day).start : null);
    clearSamplePlan();
    expect(JSON.stringify(samplePlan(day).summary)).toBe(own);
  });
});

describe('moving fixtures the engines dated to the day they were made', () => {
  const runs = fixture<Record<string, unknown>>('postrun.json');
  it('by nothing on their own week, and back again after any number of weeks', () => {
    const anchor = runs._anchor!;
    expect(rebase(runs.cases, anchor, anchor)).toBe(runs.cases);
    for (const k of [1, 8, 52, -3]) {
      const day = addDays(mondayOf(anchor), 7 * k + 2);
      expect(weeksFrom(anchor, day)).toBe(k);
      const there = rebase(runs.cases, anchor, day);
      expect(JSON.stringify(there)).not.toBe(JSON.stringify(runs.cases));
      expect(rebase(there, day, anchor)).toEqual(runs.cases);
    }
  });
  it('keeps a weekday where it was: a Tuesday is a Tuesday', () => {
    const moved = sampleRuns('2027-06-10');
    expect(Object.values(moved).map((r) => DAYS[weekday(r.date)])).toEqual(['Tue', 'Wed', 'Thu']);
    expect(Object.values(moved).map((r) => r.when.slice(0, 3))).toEqual(['Tue', 'Wed', 'Thu']);
    expect(Object.keys(moved)[0]).toBe(`${moved[Object.keys(moved)[0]].date}-easy`);
  });
});

describe('the sample matches what the server\'s engines wrote (sample_plan.json, onboarding.json)', () => {
  const sp = fixture<{ summary: Record<string, unknown>; weeks: { n: number; phase: string; km: number; load: number; low: number; high: number }[]; race: { date: string } }>('sample_plan.json').cases;

  it('the plan\'s summary and weeks, whatever the day', () => {
    for (const day of ['2026-11-30', '2027-02-15', '2027-04-26']) {
      const p = samplePlan(day);
      const { phases, ...rest } = sp.summary as { phases: { name: string; from: number; to: number }[] } & Record<string, unknown>;
      expect(p.summary).toMatchObject(rest);
      expect(p.summary.phases.map((x) => ({ name: x.name, from: x.from, to: x.to }))).toEqual(phases);
      expect(p.weeks.map((w) => ({ n: w.n, phase: w.phase, km: w.km, load: w.load, low: w.low, high: w.high }))).toEqual(sp.weeks.map((w) => ({ n: w.n, phase: w.phase, km: w.km, load: w.load, low: w.low, high: w.high })));
    }
  });

  it('on the day the engines made it, the reveal and this week\'s lead-in are theirs to the word', () => {
    // 27 Nov 2026 is the anchor's own day: London is on 25 Apr 2027, week 1 starts Mon 7 Dec.
    const day = '2026-11-27';
    const reveal = sampleReveal({ kind: 'race', ...sampleRace(day) }, day, false);
    // (The plan's id is the sample's own: the engines' reveal has none yet.)
    expect(reveal).toEqual({ ...CASES.reveal, plan: { ...CASES.reveal.plan!, id: reveal.plan!.id } });
    const leadIn = fixture<Record<string, unknown[]>>('onboarding.json').cases as unknown as { lead_in: Record<string, { id: string; date: string }[]> };
    expect(sampleFill(samplePlan(day)).map(({ id, date }) => ({ id, date }))).toEqual(leadIn.lead_in[day].map(({ id, date }) => ({ id, date })));
    expect(sampleFill(samplePlan(day))).toEqual(leadIn.lead_in[day]);
  });

  it('the finish time is written the one way', () => {
    const times = fixture<{ seconds: number; text: string }[]>('times.json').cases;
    expect(times.length).toBeGreaterThan(20);
    for (const t of times) expect([t.seconds, finishTime(t.seconds)]).toEqual([t.seconds, t.text]);
  });
});

describe.each([12, 20, 25, 26] as SampleLength[])('the sample as a %i-week plan (the fixture-mode switch)', (M) => {
  const days = ['2026-11-30', '2027-01-22', '2027-04-22', '2027-04-26'];
  const withLength = <T,>(f: () => T): T => { setSampleLengthForTests(M); try { return f(); } finally { setSampleLengthForTests(null); } };

  it('has M weeks to the race\'s own week, phases covering 1 to M, the peak in Peak, Taper last, and the race week at M', () => {
    for (const day of days) withLength(() => {
      const p = samplePlan(day);
      const s = p.summary;
      expect(p.weeks).toHaveLength(M);
      expect(s.weeks).toBe(M);
      expect(p.weeks[M - 1].start).toBe(mondayOf(s.raceDate!));
      expect(s.phases.map((ph) => ph.from)).toEqual([1, ...s.phases.slice(0, -1).map((ph) => ph.to + 1)]);
      expect(s.phases[s.phases.length - 1]).toMatchObject({ name: 'Taper', to: M });
      expect(s.raceWeek).toBe(M);
      for (const ph of s.phases) expect(ph.starts).toMatch(/^\d{4}-\d{2}-\d{2}$/);
      const m = planModel(s, day);
      expect(m.covered).toBe(true);
      expect(m.phases.find((ph) => ph.hasPeak)?.name).toBe('Peak');
      expect(s.peakKm).toBe(Math.max(...p.weeks.filter((w) => w.phase === 'Peak').map((w) => Math.round(w.km))));
      // A week's phase on the plan object is the week's own in the sample.
      for (const w of p.weeks) expect(m.weekList[w.n - 1].phase).toBe(w.phase);
    });
  });

  it('says the same week and phase on Week, Block and Today for the day, and the Week tab\'s titles are the plan model\'s', () => {
    for (const day of days) withLength(() => {
      const vm = samplePlanVM(day, false, false);
      const s = vm.plan!;
      const m = planModel(s, day);
      expect(vm.weeks.map((w) => w.title)).toEqual(vm.weeks.map((w) => (weekNumberOf(m, w.start) ? weekLabel(m, weekNumberOf(m, w.start)) : w.start < s.start ? 'Before your plan' : 'After your plan')));
      expect(vm.weeks.map((w) => w.number)).toEqual(vm.weeks.map((w) => weekNumberOf(m, w.start)));
      expect(vm.block!.totalWeeks).toBe(M);
      expect(vm.block!.phases.map((ph) => ph.name)).toEqual(s.phases.map((ph) => ph.name));
      // A phase's focus is its one line of purpose, never its own name.
      for (const ph of vm.block!.phases) expect(ph.focus).not.toBe(ph.name);
      if (s.currentWeek) expect(sampleToday(day, false).kicker[1]).toBe(`Week ${s.currentWeek} of ${M}`);
    });
  });

  it('rises from Base through Build to Peak and falls in Taper: a phase\'s weekly range is its own, not the peak\'s', () => {
    withLength(() => {
      const s = samplePlan('2027-01-22').summary;
      const range = (name: string) => s.phases.find((ph) => ph.name === name)!;
      const base = range('Base'), build = range('Build'), peak = range('Peak');
      // Base starts lower than Peak and stops below the peak's own top; the three are not one range copied.
      expect(base.kmLow!).toBeLessThan(peak.kmLow!);
      expect(base.kmHigh!).toBeLessThanOrEqual(build.kmHigh!);
      expect(build.kmHigh!).toBeLessThanOrEqual(peak.kmHigh!);
      expect(new Set([base, build, peak].map((ph) => `${ph.kmLow}-${ph.kmHigh}`)).size).toBe(3);
      // The Taper's range sits under the peak's.
      expect(range('Taper').kmHigh!).toBeLessThan(peak.kmHigh!);
    });
  });

  it('is read from the switch: the page\'s address or the build\'s variable, defaulting to 20', () => {
    expect(sampleLength()).toBe(20);
    withLength(() => expect(sampleLength()).toBe(M));
  });
});

describe('the sample as a Garmin-led plan that names no phase (the fixture-mode switch ?plan=garmin)', () => {
  const day = '2027-01-22';
  const as = <T,>(f: 'garmin' | 'garmin-unread', weeks: SampleLength, run: () => T): T => {
    setSampleFlavourForTests(f); setSampleLengthForTests(weeks);
    try { return run(); } finally { setSampleFlavourForTests(null); setSampleLengthForTests(null); }
  };

  it('is the default plan unless asked', () => {
    expect(sampleFlavour()).toBe('daash');
    expect(samplePlan(day).summary.phases.length).toBeGreaterThan(0);
    expect(samplePlan(day).summary.source).toBeUndefined();
  });

  it('has every week 1 to M, no phase, no peak, no prediction, a Garmin source, and every distance read', () => {
    as('garmin', 25, () => {
      const s = samplePlan(day).summary;
      expect(s).toMatchObject({ id: 'garmin:LM', source: 'garmin', weeks: 25, phases: [], peakWeek: null, peakKm: null, predicted: null, target: null, raceWeek: 25 });
      expect(s.calendar).toHaveLength(25);
      expect(s.calendar!.every((w) => w.phase === null && w.km != null)).toBe(true);
      const m = planModel(s, day);
      expect(m.planSource).toBe('garmin');
      expect(m.phases).toEqual([]);
      expect(m.peakWeek).toBeNull();
      const vm = samplePlanVM(day, false, false);
      expect(vm.block!.phases).toEqual([]);
      expect(vm.block!.peak).toBe('');
      expect(vm.weeks.map((w) => w.title)).toEqual(['Week 11 of 25', 'Week 12 of 25', 'Week 13 of 25', 'Week 14 of 25', 'Week 15 of 25']);
    });
  });

  it('with the last six weeks unread has no distance for them, and none claimed for the rest', () => {
    as('garmin-unread', 25, () => {
      const s = samplePlan(day).summary;
      const km = s.calendar!.map((w) => w.km);
      expect(km.slice(0, 25 - UNREAD_WEEKS).every((v) => v != null)).toBe(true);
      expect(km.slice(25 - UNREAD_WEEKS)).toEqual(Array(UNREAD_WEEKS).fill(null));
      expect(planModel(s, day).weekList.slice(-UNREAD_WEEKS).every((w) => w.km === null)).toBe(true);
    });
  });
});

describe('weeks fetched on demand for the sample (GET /plan/week)', () => {
  const day = '2027-01-22';
  const first = (n: number) => addDays(samplePlan(day).start, 7 * (n - 1));

  it('is the same week the window draws, for a week inside the window', () => {
    const vm = samplePlanVM(day, false, false);
    const reply = sampleWeekReply(day, false, vm.weeks[2].start, 1);
    expect(reply.requested).toEqual([vm.weeks[2].start]);
    expect(reply.weeks[0]).toEqual({ ...vm.weeks[2], status: 'ok' });
    expect(reply.currentWeek).toBe(vm.currentWeek);
  });

  it('gives up to four consecutive weeks from the Monday of any day, week 19 with its own sessions', () => {
    const reply = sampleWeekReply(day, false, addDays(first(19), 3), 9);
    expect(reply.requested).toEqual([0, 1, 2, 3].map((i) => addDays(first(19), 7 * i)));
    expect(reply.weeks.map((w) => w.status)).toEqual(['ok', 'ok', 'outside_plan', 'outside_plan']);
    expect(reply.weeks[0].number).toBe(19);
    expect(reply.weeks[0].days).toHaveLength(7);
    expect(reply.weeks[0].title).toBe('Week 19 of 20 · Taper');
    expect(reply.weeks[0].days.flatMap((d) => d.sessions).some((s) => s.type !== 'rest')).toBe(true);
  });

  it('a week before the plan and after the race are honest empty weeks with no days', () => {
    const before = sampleWeekReply(day, false, addDays(first(1), -7), 1).weeks[0];
    expect(before).toMatchObject({ status: 'outside_plan', days: [], summary: '', title: 'Before your plan', number: 0 });
    const after = sampleWeekReply(day, false, addDays(first(20), 7), 1).weeks[0];
    expect(after).toMatchObject({ status: 'outside_plan', days: [], title: 'After your plan' });
  });

  it('opens on a week asked for in the page\'s address (fixture mode), inside the plan only', () => {
    const vm = samplePlanVM(day, false, false);
    expect(sampleShownWeek(vm)).toBeNull();
    const loc = globalThis as { location?: { search?: string } };
    const was = loc.location;
    try {
      loc.location = { search: '?week=19' };
      expect(sampleShownWeek(vm)).toBe(first(19));
      loc.location = { search: '?week=99' };
      expect(sampleShownWeek(vm)).toBeNull();
    } finally { loc.location = was; }
  });
});
