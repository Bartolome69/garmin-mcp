// The plan builder's rules (model.ts), against the sample runner the server's own engine made (builder.fixture.json).
import { afterEach, describe, expect, it } from '@jest/globals';

import { serverPayload } from '../../analytics/serverSink';
import { setUnits } from '../../domain/units';
import FIXTURE from './builder.fixture.json';
import {
  addRace, chartSpoken, coachPrefill, elsewhereWords, pickRace, freshAnswers, goalRace, landing, raceProblem, replaceLine, sendLine, assistantNote, sendable, setDays, setInjury, setTier, stepKm,
  timeLeft, toggleOut, twoGoals, usableDraft, type Inputs, type Preview,
} from './model';

const I = FIXTURE.cases.inputs as unknown as Inputs;
const P = Object.values(FIXTURE.cases.plans)[0].preview as unknown as Preview;
const fresh = () => freshAnswers(I);
afterEach(() => { setUnits('km'); });

describe('the answers', () => {
  it('start from the runner’s own numbers and main race, with no start picked: the soonest Monday', () => {
    const a = fresh();
    expect(a).toMatchObject({ avg_km: 32, longest_km: 14, days: 4, long_day: 6 });
    expect(goalRace(a, I)?.name).toBe('Harbour Half');
    expect(sendable(a, I).start ?? null).toBeNull();
    expect(sendable({ ...a, start: '2027-01-04' }, I).start).toBe('2027-01-04');
  });
  it('two A races close together are named, and making the early one a B settles it', () => {
    const a = setTier(fresh(), I, 'g0', 'A');
    const two = twoGoals(a);
    if (two) expect(twoGoals(setTier(a, I, two.early.id, 'B'))).toBeNull();
    expect(a.races.filter((r) => r.tier === 'A').length).toBeGreaterThan(0);
  });
  it('days off never leave fewer days than were asked for', () => {
    let a = setDays(fresh(), 6);
    a = toggleOut(a, 0)!;
    expect(a.out).toEqual([0]);
    expect(toggleOut(a, 1)).toBeNull();
    expect(toggleOut(a, 0)!.out).toEqual([]);
  });
  it('the long run moves off a day that is ruled out', () => {
    const a = toggleOut(setDays(fresh(), 3), 6)!;
    expect(a.out).toContain(6);
    expect(a.long_day).not.toBe(6);
  });
  it('a niggle takes Build more away', () => {
    expect(setInjury({ ...fresh(), amount: 'more' }, 'niggle').amount).not.toBe('more');
  });
  it('a race is checked before it is added, and becomes one of the races', () => {
    expect(raceProblem('', '2027-04-11', 'half', 21.1, I)).toBeTruthy();
    expect(raceProblem('City Half', null, 'half', 21.1, I)).toBeTruthy();
    expect(raceProblem('City Half', '2027-04-11', 'half', 21.1, I)).toBeNull();
    expect(addRace(fresh(), I, { id: 'u1', name: 'City Half', date: '2027-04-11', dist: 'half', km: 21.1 }).races.map((r) => r.name)).toContain('City Half');
  });
  it('a step of a number is a whole km, or a whole mile on miles', () => {
    expect(stepKm(32, 1, 250)).toBe(33);
    expect(stepKm(0, -1, 250)).toBe(0);
    setUnits('mi');
    expect(Math.round(stepKm(32, 1, 250) / 1.609344)).toBe(21);
  });
});

describe('from the Coach', () => {
  it('a race it names by its day is the goal; one without a day is asked for', () => {
    const named = coachPrefill(fresh(), I, { dist: '10k', date: '2027-01-24' }, 'u1');
    expect(goalRace(named.answers, I)?.name).toBe('Riverside 10K');
    expect(named.ask).toBeNull();
    const added = coachPrefill(fresh(), I, { dist: 'half', date: '2027-04-11', name: 'City Half' }, 'u1');
    expect(goalRace(added.answers, I)?.name).toBe('City Half');
    expect(coachPrefill(fresh(), I, { dist: 'half', month: '2027-05', name: 'City Half' }, 'u1').ask).toEqual({ name: 'City Half', dist: 'half', month: '2027-05' });
  });
});

describe('from Today’s race card', () => {
  it('that race is the goal and the main one before it a build-up race; one not on the calendar changes nothing', () => {
    const i = { ...I, races: (I.races ?? []).map((r, n) => ({ ...r, key: `k${n}` })) };
    const a = freshAnswers(i);
    const other = a.races.find((r) => r.tier !== 'A' && r.date >= I.starts)!;
    const got = pickRace(a, i, other.key!)!;
    expect(goalRace(got, i)?.key).toBe(other.key);
    expect(got.races.filter((r) => r.tier === 'A')).toHaveLength(1);
    expect(pickRace(a, i, 'gone')).toBeNull();
  });
});

describe('the words', () => {
  it('say what a replaced plan loses, and that the weeks before a later start stay', () => {
    expect(replaceLine({ count: 24, from: 'Mon 30 Nov' }, fresh())).toBe('Replaces the 24 sessions of your current plan from Mon 30 Nov. Weeks you’ve already run stay.');
    expect(replaceLine({ count: 1, from: 'Mon 4 Jan' }, { ...fresh(), start: '2027-01-04' })).toBe('Replaces the 1 session of your current plan from Mon 4 Jan. Everything before then stays.');
  });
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
  it('the chart is said in one line', () => {
    expect(chartSpoken(P)).toMatch(/^Weekly distance over 15 weeks: 32 km in week 1, up to 51 km in week 13\. You run 32 km a week now\. Race weeks? /);
  });
  it('runs from somewhere else are asked about only when both would go on', () => {
    expect(elsewhereWords({ elsewhere: { count: 3, first: 'Tue 1 Dec' } } as never, 'your Garmin calendar')?.ask).toBe(true);
    expect(elsewhereWords({}, 'your Garmin calendar')).toBeNull();
  });
  it('how long is left comes from how fast it has gone, and says when it is slow', () => {
    const c = { at: 0, from: 0, last: 20, moved: 10000 };
    expect(timeLeft({ state: 'sending', sent: 20, total: 40 }, c, 10000)).toBe('About 10 seconds left');
    expect(timeLeft({ state: 'sending', sent: 20, total: 40 }, c, 31000)).toBe('Taking longer than usual');
  });
});

describe('after the send', () => {
  it('Today when the first run is within the week; the plan’s first week when it starts later or replaces one', () => {
    expect(landing({ state: 'done', first_date: '2026-12-01' }, '2026-11-27')).toEqual({ to: 'today' });
    expect(landing({ state: 'done', first_date: '2027-01-05' }, '2026-11-27')).toEqual({ to: 'plan', week: '2027-01-04' });
    expect(landing({ state: 'done', first_date: '2026-12-01', replaced: true }, '2026-11-27')).toEqual({ to: 'plan', week: '2026-11-30' });
  });
});

describe('a draft', () => {
  const at = Date.UTC(2026, 10, 27);
  const d = { starts: I.starts, replace: false, answers: { ...fresh(), reached: 4 }, at };
  it('is picked up for two weeks, for the same start and the same kind of build', () => {
    expect(usableDraft(d, I, false, at + 86400000)?.reached).toBe(4);
    expect(usableDraft(d, I, true, at)).toBeNull();
    expect(usableDraft(d, I, false, at + 15 * 86400000)).toBeNull();
    expect(usableDraft({ ...d, starts: '2026-11-23' }, I, false, at)).toBeNull();
    expect(usableDraft({ ...d, answers: fresh() }, I, false, at)).toBeNull();
  });
});

describe('what is counted', () => {
  it('known words only: a race’s name, a distance run or a time never goes', () => {
    expect(serverPayload('build_action', { action: 'start', step: '3', weeks: 5, name: 'Harbour Half' }))
      .toEqual({ name: 'build_action', properties: { action: 'start', step: '3', weeks: 5 } });
    expect(serverPayload('build_step', { step: '7', from: 'plan', replace: 'no', days: 4, style: 'balanced', amount: 'build', dist: 'half', goal: '1:48', avg_km: 32 }))
      .toEqual({ name: 'build_step', properties: { step: '7', from: 'plan', replace: 'no', days: 4, style: 'balanced', amount: 'build', dist: 'half' } });
    expect(serverPayload('build_opened', { from: 'somewhere', step: '1', resumed: 'no', replace: 'no', typed: 'no' })).toBeNull();
    expect(serverPayload('build_action', { action: 'start', step: '3', weeks: 400 })).toEqual({ name: 'build_action', properties: { action: 'start', step: '3' } });
  });
});
