// The plan model holds the invariants the owner asked for, for a 12-, 20- and 25-week plan: week
// numbers 1..M and unique, every week in exactly one phase, phases covering 1..M with no gap or
// overlap, Taper and the race week last, the peak week inside Peak (Build when there is no Peak) and
// the header's peak the plan's own, Week N the same as "Week N of M" for every week; and it is the
// twin of the server's plan frame (planFrames.fixture.json, written by scripts/domain_fixtures.py).
import { describe, expect, it } from '@jest/globals';

import { PERSONA_TODAY } from '../../testing/persona/today';
import { FRAME_PLANS, GARMIN_PLANS, LENGTHS, mondayOfWeek, oldBlock, planAt, planVM, withoutFrame, withoutPhases } from '../../testing/plans';
import { addDays } from '../../domain/format';
import { buildSnapshot } from '../widgets/snapshot';
import { kickerFor, kickerText } from '../today/model';
import FRAMES from './planFrames.fixture.json';
import {
  buildFrame, choosePeak, kmWords, nowValue, peakText, peakValue, phaseLine, phaseOfWeek, planFromBlock, planModel, planTitle, PURPOSE, purposeOf,
  pendingSummary, planSourceOf, rangeWords, raceNote, singlePhase, spoken, summaryLine, timelineSpoken, weekAt, weekHeading, weekLabel, weekNumberOf, weekOf, weekRangeWords, weekTitle,
} from './planModel';
import type { PlanSummary } from './summary';

type Case = {
  key: string; today: string; plan: PlanSummary;
  checks: { monday: string; n: number; phase: string | null }[];
  labels: { n: number; label: string }[];
  outside: { monday: string; label: string }[];
};
const RAW = (FRAMES as unknown as { cases: { cases: Case[]; purpose: Record<string, string>; raceWeek: string; ranges: { start: string; end: string; words: string }[];
  raceDays: { date: string; words: string }[] } }).cases;
const CASE = (m: number) => RAW.cases.find((c) => c.key === `w${m}`)!;

describe.each(LENGTHS)('a %i-week plan', (M) => {
  const c = CASE(M);
  const plan = c.plan;
  const model = planModel(plan, c.today);

  it('has weeks 1 to M, unique and consecutive, each on its own Monday', () => {
    expect(model.weeks).toBe(M);
    expect(model.weekList.map((w) => w.n)).toEqual(Array.from({ length: M }, (_, i) => i + 1));
    model.weekList.forEach((w, i) => expect(w.start).toBe(addDays(plan.start, 7 * i)));
    expect(new Set(model.weekList.map((w) => w.start)).size).toBe(M);
  });

  it('puts every week in exactly one phase, and the phases cover 1 to M with no gap or overlap', () => {
    expect(model.covered).toBe(true);
    for (const w of model.weekList) expect(model.phases.filter((p) => w.n >= p.from && w.n <= p.to)).toHaveLength(1);
    model.phases.forEach((p, i) => {
      expect(p.from).toBe(i ? model.phases[i - 1].to + 1 : 1);
      expect(p.weeks).toBe(p.to - p.from + 1);
    });
    expect(model.phases[model.phases.length - 1].to).toBe(M);
    // The week's own phase is the one that holds it.
    for (const w of model.weekList) expect(model.phases[w.phaseIndex].name).toBe(w.phase);
  });

  it('ends in Taper, and the race week is the last week, once', () => {
    expect(model.phases[model.phases.length - 1].name).toBe('Taper');
    expect(model.raceWeek).toBe(M);
    expect(model.weekList.filter((w) => w.race).map((w) => w.n)).toEqual([M]);
    expect(phaseOfWeek(model, M)?.hasRace).toBe(true);
    expect(weekLabel(model, M)).toBe(`Week ${M} of ${M} · Race week`);
    expect(raceNote(model)).toBe(`Race week is week ${M}, Sun 25 Apr.`);
    expect(model.raceDay).toBe('Sun 25 Apr');
  });

  it('has its peak week inside Peak, equal to the plan\'s, in the header and on the timeline', () => {
    const peak = model.peakWeek!;
    expect(peak).toBe(plan.peakWeek);
    expect(peak).toBeGreaterThanOrEqual(1);
    expect(peak).not.toBe(model.raceWeek);
    const holder = phaseOfWeek(model, peak)!;
    expect(holder.name).toBe(model.phases.some((p) => p.name === 'Peak') ? 'Peak' : 'Build');
    expect(holder.hasPeak).toBe(true);
    expect(model.phases.filter((p) => p.hasPeak)).toHaveLength(1);
    expect(model.weekList.filter((w) => w.peak).map((w) => w.n)).toEqual([peak]);
    expect(peakText(model)).toBe(`Peak week ${peak} · ${plan.peakKm} km`);
    expect(peakValue(model)).toBe(`Week ${peak} · ${plan.peakKm} km`);
    // It is the most kilometres in that phase, the latest on a tie.
    const km = model.weekList.filter((w) => w.phase === holder.name && !w.race).map((w) => w.km as number);
    expect(plan.peakKm).toBe(Math.max(...km));
    expect(model.weekList[peak - 1].km).toBe(plan.peakKm);
  });

  it('says the same week number and phase as the server for every Monday, and outside the plan', () => {
    expect(c.checks).toHaveLength(M + 2);
    for (const k of c.checks) {
      expect(weekNumberOf(model, k.monday)).toBe(k.n);
      expect(k.n ? phaseOfWeek(model, k.n)?.name ?? null : null).toBe(k.phase);
    }
    // Any day of a week is that week.
    expect(weekNumberOf(model, addDays(plan.start, 6))).toBe(1);
    expect(weekNumberOf(model, addDays(plan.start, 7 * M - 1))).toBe(M);
    expect(weekNumberOf(model, addDays(plan.start, 7 * M))).toBe(0);
    expect(weekNumberOf(model, addDays(plan.start, -1))).toBe(0);
  });

  it('writes the server\'s week labels and titles, inside the plan and out', () => {
    for (const l of c.labels) expect(weekLabel(model, l.n)).toBe(l.label);
    for (const o of c.outside) expect(weekTitle(model, o.monday)).toBe(o.label);
    expect(c.outside.map((o) => o.label)).toEqual(['Before your plan', 'After your plan']);
  });

  it('is the server\'s plan frame, rebuilt: phases, calendar, race week, peak and distances from one phase and one distance per week', () => {
    const built = buildFrame({ start: plan.start, phases: plan.calendar!.map((w) => w.phase), km: plan.calendar!.map((w) => w.km), raceDate: plan.raceDate });
    expect(built.phases).toEqual(plan.phases);
    expect(built.calendar).toEqual(plan.calendar);
    expect([built.raceWeek, built.peakWeek, built.peakKm, built.startKm, built.weeks]).toEqual([plan.raceWeek, plan.peakWeek, plan.peakKm, plan.startKm, plan.weeks]);
  });

  it('has weekly kilometre ranges that leave the race week out', () => {
    for (const p of model.phases) {
      expect(p.kmLow!).toBeLessThanOrEqual(p.kmHigh!);
      const body = model.weekList.filter((w) => w.n >= p.from && w.n <= p.to && !w.race).map((w) => w.km as number);
      expect([p.kmLow, p.kmHigh]).toEqual([Math.min(...body), Math.max(...body)]);
    }
  });

  it('is one frame for Week, Block, Today and the widget: this week\'s words are the same everywhere', () => {
    const now = plan.currentWeek;
    const here = weekLabel(model, now);
    expect(here).toMatch(new RegExp(`^Week ${now} of ${M} · \\w+`));
    // The Week tab's header for this week's Monday.
    expect(weekHeading(model, mondayOfWeek(plan, now), mondayOfWeek(plan, now), 'x').title).toBe(here);
    // Today's kicker.
    const vm = { ...PERSONA_TODAY, plan, kicker: [PERSONA_TODAY.kicker[0], weekOf(model)!] };
    expect(kickerText(kickerFor(vm)).replace(/ /g, ' ')).toContain(here);
    // The widget.
    const snap = buildSnapshot({ today: { data: vm, fetchedAt: 1 }, plus: true, now: Date.UTC(2027, 0, 22, 12) });
    expect(snap.week?.title).toBe(here);
    // The title of the block, and the one phase that is now.
    expect(planTitle(plan)).toBe(`${M} weeks to London Marathon`);
    expect(model.phases.filter((p) => p.current).map((p) => p.name)).toEqual([phaseOfWeek(model, now)!.name]);
    expect(nowValue(model)).toBe(`Week ${now} of ${M}`);
  });

  it('draws the same words from a server with no plan frame, with no distances it was not given', () => {
    const old = planModel(withoutFrame(plan), c.today);
    expect(old.source).toBe('phases');
    expect(old.covered).toBe(true);
    for (const k of c.checks) expect(weekNumberOf(old, k.monday)).toBe(k.n);
    for (const l of c.labels) expect(weekLabel(old, l.n)).toBe(l.label);
    expect(old.raceWeek).toBe(M);
    expect(old.phases.map((p) => [p.name, p.from, p.to, p.starts, p.ends])).toEqual(model.phases.map((p) => [p.name, p.from, p.to, p.starts, p.ends]));
    expect(old.phases.every((p) => p.kmLow === null && p.kmHigh === null)).toBe(true);
    expect(old.weekList.every((w) => w.km === null)).toBe(true);
  });
});

describe('the peak', () => {
  it('moved from the first of the maxima to the latest: week 17 of 20, in Peak, where the first-of-the-maxima rule said week 10 in Build', () => {
    expect(FRAME_PLANS[20].peakWeek).toBe(17);
    expect(CASE(20).plan.calendar![9].phase).toBe('Build');
    const bad = { ...planAt(20, 7), peakWeek: 10, peakKm: 77 };
    const m = planModel(withoutFrame(bad), '2027-01-22');
    // A peak that lies outside Peak is dropped, not drawn: no line, no mark, no phase that holds it.
    expect(m.peakWeek).toBeNull();
    expect(m.peakKm).toBeNull();
    expect(peakText(m)).toBeNull();
    expect(m.weekList.some((w) => w.peak)).toBe(false);
    expect(m.phases.some((p) => p.hasPeak)).toBe(false);
  });
  it('is chosen like the server: most kilometres in Peak, Build when there is none, any training week otherwise, never the race week, the latest on a tie', () => {
    expect(choosePeak(['Base', 'Peak', 'Peak', 'Peak', 'Taper'], [40, 80, 60, 80, 90], 5)).toBe(4);
    expect(choosePeak(['Base', 'Build', 'Build', 'Build', 'Taper'], [40, 70, 90, 60, 90], 5)).toBe(3);
    expect(choosePeak(['Base', 'Base', 'Base'], [40, 50, 50], null)).toBe(3);
    expect(choosePeak(['Base', 'Peak', 'Taper'], [40, 80, 90], 3)).toBe(2);
    // A distance not known for a candidate: no peak rather than a number that would change on the next read.
    expect(choosePeak(['Base', 'Peak', 'Peak', 'Taper'], [40, 80, null, 50], 4)).toBeNull();
    expect(choosePeak([], [], null)).toBeNull();
    // No week has a phase: a peak would sit inside nothing.
    expect(choosePeak([null, null, null, null], [40, 80, 60, 20], 4)).toBeNull();
  });
  it('is kept when it is in Peak, with no phase named Peak it is in Build, and a Base-only plan takes any week', () => {
    const base = { ...FRAME_PLANS[12], phases: [{ name: 'Base', from: 1, to: 12, starts: FRAME_PLANS[12].start }], peakWeek: 9, peakKm: 70 };
    expect(planModel(withoutFrame(base), '2027-03-05').peakWeek).toBe(9);
    const noPeak = { ...FRAME_PLANS[12], phases: [{ name: 'Build', from: 1, to: 12, starts: FRAME_PLANS[12].start }], peakWeek: 9, peakKm: 70 };
    expect(planModel(withoutFrame(noPeak), '2027-03-05').peakWeek).toBe(9);
    // Never the race week.
    expect(planModel(withoutFrame({ ...base, peakWeek: 12 }), '2027-03-05').peakWeek).toBeNull();
  });
});

describe('a plan with no dated race, and one that has not started or has finished', () => {
  const fit: PlanSummary = { ...FRAME_PLANS[12], name: null, raceDate: null, raceDay: null, raceWeek: null,
    phases: FRAME_PLANS[12].phases.filter((p) => p.name === 'Base' || p.name === 'Build').map((p) => ({ ...p, to: p.name === 'Build' ? 12 : p.to })),
    calendar: FRAME_PLANS[12].calendar!.map((w) => ({ ...w, phase: w.n <= 4 ? 'Base' : 'Build' })), peakWeek: 11, peakKm: 70 };
  it('has no race week, needs no Taper and says no race day', () => {
    const m = planModel(fit, '2027-03-05');
    expect(m.raceWeek).toBeNull();
    expect(m.raceDay).toBeNull();
    expect(m.weekList.some((w) => w.race)).toBe(false);
    expect(weekLabel(m, 12)).toBe('Week 12 of 12 · Build');
    expect(raceNote(m)).toBeNull();
    expect(planTitle(fit)).toBe('12 weeks of training');
  });
  it('knows before from after, from the day it is told', () => {
    const before = planModel(planAt(20, 0), '2026-11-30');
    expect([before.state, before.currentWeek]).toEqual(['before', 0]);
    expect(nowValue(before)).toBe('Starts Mon 7 Dec');
    expect(timelineSpoken(before)).toContain('The plan starts Mon 7 Dec.');
    const after = planModel(planAt(20, 0), '2027-04-27');
    expect(after.state).toBe('after');
    expect(nowValue(after)).toBe('Plan finished');
    expect(timelineSpoken(after)).toContain('The plan has finished.');
  });
});

describe('the Week header says what week is shown', () => {
  const plan = planAt(20, 7);
  const model = planModel(plan, '2027-01-22');
  const cur = mondayOfWeek(plan, 7);
  const head = (monday: string) => weekHeading(model, monday, cur, 'Server title');

  it('this week: its number and phase, labelled this week', () => {
    expect(head(cur)).toMatchObject({ title: 'Week 7 of 20 · Build', relative: 'this', isCurrent: true, delta: 0, relativeWord: null });
  });
  it('next and last week are said so, and any other week by its dates', () => {
    expect(head(addDays(cur, 7))).toMatchObject({ title: 'Week 8 of 20 · Build', relative: 'next', delta: 1, relativeWord: 'Next week' });
    expect(head(addDays(cur, -7))).toMatchObject({ title: 'Week 6 of 20 · Base', relative: 'last', delta: -1, relativeWord: 'Last week' });
    expect(head(addDays(cur, 14))).toMatchObject({ title: 'Week 9 of 20 · Build', relative: null, delta: 2, relativeWord: null });
    expect(summaryLine('25 Jan to 31 Jan · 0 of 53 km', head(addDays(cur, 7)))).toBe('Next week · 25 Jan to 31 Jan · 0 of 53 km');
    expect(summaryLine('11 to 17 Jan · 64 of 64 km', head(addDays(cur, -7)))).toBe('Last week · 11 to 17 Jan · 64 of 64 km');
    expect(summaryLine('1 to 7 Feb · 0 of 70 km', head(addDays(cur, 14)))).toBe('1 to 7 Feb · 0 of 70 km');
  });
  it('writes the range of a week in words, across a month and across a year', () => {
    expect(weekRangeWords('2027-01-04')).toBe('4 to 10 Jan');
    expect(weekRangeWords('2027-03-29')).toBe('29 Mar to 4 Apr');
    expect(weekRangeWords('2026-12-28')).toBe('28 Dec to 3 Jan');
    expect(weekRangeWords('2026-11-30')).toBe('30 Nov to 6 Dec');
    for (const r of RAW.ranges) expect(rangeWords(r.start, r.end)).toBe(r.words);
  });
  it('the race week is "Race week", and the weeks outside the plan are before and after it', () => {
    const last = mondayOfWeek(plan, 20);
    expect(head(last).title).toBe('Week 20 of 20 · Race week');
    expect(head(addDays(last, 7)).title).toBe('After your plan');
    expect(head(addDays(mondayOfWeek(plan, 1), -7)).title).toBe('Before your plan');
  });
  it('speaks the title with a pause for the dot', () => {
    expect(spoken('Week 7 of 20 · Build')).toBe('Week 7 of 20, Build');
  });
  it('an older server with no plan object: the title it sent, and the same relation to this week', () => {
    const h = weekHeading(null, addDays(cur, 7), cur, 'Week 8 · Build');
    expect(h).toMatchObject({ title: 'Week 8 · Build', relative: 'next', isCurrent: false });
  });
});

describe('the legend rows say a phase\'s weeks, days, weekly kilometres and purpose', () => {
  const plan = planAt(20, 7);
  const model = planModel(plan, '2027-01-22');
  it('one row of words per phase, in order', () => {
    expect(model.phases.map((p) => phaseLine(p, model))).toEqual([
      { title: 'Base', dates: 'Weeks 1 to 6 · 7 Dec to 17 Jan', km: '44 to 64 km/week', purpose: PURPOSE.Base, raceNote: null,
        spoken: 'Base, weeks 1 to 6, 7 Dec to 17 Jan, 44 to 64 km a week. Easy volume, one quality session a week.' },
      { title: 'Build', dates: 'Weeks 7 to 13 · 18 Jan to 7 Mar', km: '53 to 77 km/week', purpose: PURPOSE.Build, raceNote: null,
        spoken: 'Build, weeks 7 to 13, 18 Jan to 7 Mar, 53 to 77 km a week. Threshold and longer long runs. Now.' },
      { title: 'Peak', dates: 'Weeks 14 to 17 · 8 Mar to 4 Apr', km: '58 to 77 km/week', purpose: PURPOSE.Peak, raceNote: null,
        spoken: 'Peak, weeks 14 to 17, 8 Mar to 4 Apr, 58 to 77 km a week. The two longest runs, race-pace work.' },
      { title: 'Taper', dates: 'Weeks 18 to 20 · 5 to 25 Apr', km: '46 to 58 km/week', purpose: PURPOSE.Taper, raceNote: 'Race week is week 20, Sun 25 Apr.',
        spoken: 'Taper, weeks 18 to 20, 5 to 25 Apr, 46 to 58 km a week. Volume down, sharpness kept. Race week is week 20, Sun 25 Apr.' },
    ]);
  });
  it('says a single value when the range is one number, and nothing when it is not known', () => {
    expect(kmWords(60, 60)).toBe('60 km/week');
    expect(kmWords(55, 80)).toBe('55 to 80 km/week');
    expect(kmWords(null, 80)).toBeNull();
    expect(kmWords(undefined, undefined)).toBeNull();
  });
  it('the purpose is the server\'s line, else the fallback table (held equal to the server\'s), else none; never the name again', () => {
    expect(PURPOSE).toEqual(RAW.purpose);
    expect(purposeOf('Build', 'Race-pace work')).toBe('Race-pace work');
    expect(purposeOf('Build', 'Build')).toBe(PURPOSE.Build);
    expect(purposeOf('Build', '')).toBe(PURPOSE.Build);
    expect(purposeOf('Build', null)).toBe(PURPOSE.Build);
    expect(purposeOf('Endurance', null)).toBeNull();
    expect(purposeOf('Endurance', 'Endurance')).toBeNull();
  });
  it('the timeline\'s spoken summary is the whole picture in words', () => {
    expect(timelineSpoken(model)).toBe('Plan timeline, 20 weeks. Base weeks 1 to 6, Build weeks 7 to 13, Peak weeks 14 to 17, Taper weeks 18 to 20. '
      + 'You are in week 7, Build. Peak week is week 17. Race week is week 20.');
  });
});

describe('a server with less to say', () => {
  it('a plan with no phases at all draws weeks and no phase: nothing is invented', () => {
    const m = planModel(withoutPhases(planAt(25, 12)), '2027-01-22');
    expect(m.phases).toEqual([]);
    expect(m.covered).toBe(false);
    expect(m.weekList.every((w) => w.phase === null && w.phaseIndex === -1)).toBe(true);
    expect(weekLabel(m, 12)).toBe('Week 12 of 25');
    expect(timelineSpoken(m)).toBe('Plan timeline, 25 weeks. You are in week 12. Race week is week 25.');
    expect(peakText(m)).toBeNull();
  });
  it('a block with no plan object: its own weeks and phases, no dates, the peak it names only if it lies in Peak', () => {
    const plan = planAt(20, 7);
    const m = planFromBlock(oldBlock(plan))!;
    expect(m.source).toBe('block');
    expect([m.weeks, m.currentWeek, m.covered, m.start]).toEqual([20, 7, true, null]);
    expect(m.phases.map((p) => [p.name, p.from, p.to, p.starts, p.ends])).toEqual([['Base', 1, 6, '', ''], ['Build', 7, 13, '', ''], ['Peak', 14, 17, '', ''], ['Taper', 18, 20, '', '']]);
    // Its `focus` was the phase name again: no purpose line is made of it, the table's stands.
    expect(m.phases.map((p) => p.purpose)).toEqual([PURPOSE.Base, PURPOSE.Build, PURPOSE.Peak, PURPOSE.Taper]);
    expect(m.peakWeek).toBe(17);
    expect(peakText(m)).toBe('Peak week 17 · 77 km');
    expect(phaseLine(m.phases[1], m).dates).toBe('Weeks 7 to 13');
    expect(m.raceDay).toBe('Sun 25 Apr');
    expect(planFromBlock({ ...oldBlock(plan), peak: 'Peak week 10 · 77 km' })!.peakWeek).toBeNull();
    expect(planFromBlock({ ...oldBlock(plan), totalWeeks: 0 })).toBeNull();
  });
  it('weekAt and weekNumberOf are nothing outside the plan', () => {
    const m = planModel(planAt(12, 5), '2027-03-05');
    expect(weekAt(m, 0)).toBeNull();
    expect(weekAt(m, 13)).toBeNull();
    expect(weekLabel(m, 13)).toBe('');
    expect(weekNumberOf(planFromBlock(oldBlock(planAt(12, 5)))!, '2027-03-01')).toBe(0);
  });
});

describe('the plan view model for a week of a plan (testing/plans.ts)', () => {
  it('has the weeks around the current one, with the old server\'s titles', () => {
    const vm = planVM(planAt(20, 7));
    expect(vm.weeks.map((w) => w.title)).toEqual(['Week 6 · Base', 'Week 7 · Build', 'Week 8 · Build', 'Week 9 · Build', 'Week 10 · Build']);
  });
});

describe.each([['every week read', GARMIN_PLANS.read, 'gnp'], ['the last six weeks not read', GARMIN_PLANS.unread, 'gnpu']] as const)('a Garmin plan that names no phase, %s', (_name, plan, key) => {
  const c = RAW.cases.find((x) => x.key === key)!;
  const m = planModel(plan, c.today);

  it('has every week 1 to M, on its Monday, and claims no phase, no peak and no distance it was not given', () => {
    expect(m.weeks).toBe(25);
    expect(m.weekList.map((w) => w.n)).toEqual(Array.from({ length: 25 }, (_, i) => i + 1));
    expect(m.phases).toEqual([]);
    expect(m.covered).toBe(false);
    expect(m.weekList.every((w) => w.phase === null && w.phaseIndex === -1 && !w.peak)).toBe(true);
    expect(m.peakWeek).toBeNull();
    expect(peakText(m)).toBeNull();
    expect(peakValue(m)).toBeNull();
    expect(m.raceWeek).toBe(25);
    // A distance only where the server read the week.
    const known = key === 'gnp' ? 25 : 19;
    expect(m.weekList.filter((w) => w.km != null)).toHaveLength(known);
    expect(m.planSource).toBe('garmin');
  });

  it('titles every week "Week N of 25" with no phase, the race week and the weeks outside as the server does', () => {
    expect(weekLabel(m, 12)).toBe('Week 12 of 25');
    expect(weekTitle(m, mondayOfWeek(plan, 12))).toBe('Week 12 of 25');
    expect(weekTitle(m, mondayOfWeek(plan, 25))).toBe('Week 25 of 25 · Race week');
    expect(weekTitle(m, mondayOfWeek(plan, 0))).toBe('Before your plan');
    expect(weekTitle(m, mondayOfWeek(plan, 26))).toBe('After your plan');
    for (const l of c.labels) expect(weekLabel(m, l.n)).toBe(l.label);
    for (const o of c.outside) expect(weekTitle(m, o.monday)).toBe(o.label);
    // And the Week header says the same, for a far week too, with no phase after it.
    expect(weekHeading(m, mondayOfWeek(plan, 19), mondayOfWeek(plan, 12), '').title).toBe('Week 19 of 25');
  });

  it('has one legend row: the source, the weeks and days, the weekly distance only when every training week is known, and the race week', () => {
    const row = singlePhase(m)!;
    expect(row.title).toBe('Plan from Garmin Coach');
    expect(row.dates).toBe('Weeks 1 to 25 · 2 Nov to 25 Apr');
    expect(row.km).toBe(key === 'gnp' ? '34 to 98 km/week' : null);
    expect(row.raceNote).toBe('Race week is week 25, Sun 25 Apr.');
    expect(row.current).toBe(true);
    expect(row.spoken).toBe(`Plan from Garmin Coach. Weeks 1 to 25, 2 Nov to 25 Apr. ${key === 'gnp' ? '34 to 98 kilometres a week. ' : ''}Race week is week 25, Sun 25 Apr. This is your current phase.`);
    expect(timelineSpoken(m)).toBe('Plan timeline, 25 weeks. You are in week 12. Race week is week 25.');
    expect(nowValue(m)).toBe('Week 12 of 25');
  });

  it('has no single row for a plan that has phases', () => {
    expect(singlePhase(planModel(planAt(20, 7), '2027-01-22'))).toBeNull();
  });
});

describe('where a plan comes from', () => {
  it('is the server\'s source, else the id of a Garmin-led plan, else not known', () => {
    expect(planSourceOf({ id: 'garmin:LM', source: 'garmin' })).toBe('garmin');
    expect(planSourceOf({ id: 'abc', source: 'daash' })).toBe('daash');
    expect(planSourceOf({ id: 'garmin:LM' })).toBe('garmin');
    expect(planSourceOf({ id: 'sample-2027-04-25' })).toBe('daash');
    expect(planSourceOf({ id: null })).toBeNull();
    expect(planModel(withoutFrame(GARMIN_PLANS.read), '2027-01-22').planSource).toBe('garmin');
  });
  it('names the single row "Your plan" when it is not a Garmin one', () => {
    const own = planModel({ ...withoutPhases(planAt(25, 12)), id: 'x', source: 'daash' }, '2027-01-22');
    expect(singlePhase(own)!.title).toBe('Your plan');
    expect(singlePhase(own)!.km).toBeNull();
  });
});

describe('the second line of a week whose sessions are not here yet', () => {
  it('is its days and, when the plan knows it, its planned distance; never a count done', () => {
    const m = planModel(planAt(26, 13), '2027-01-22');
    expect(pendingSummary(m, mondayOfWeek(planAt(26, 13), 19))).toBe(`${weekRangeWords(mondayOfWeek(planAt(26, 13), 19))} · ${m.weekList[18].km} km planned`);
    expect(pendingSummary(m, addDays(planAt(26, 13).start, -7))).toBe(weekRangeWords(addDays(planAt(26, 13).start, -7)));
    expect(pendingSummary(planModel(GARMIN_PLANS.unread, '2027-01-22'), mondayOfWeek(GARMIN_PLANS.unread, 22))).toBe(weekRangeWords(mondayOfWeek(GARMIN_PLANS.unread, 22)));
    expect(pendingSummary(null, '2027-02-01')).toBe('1 to 7 Feb');
  });
});
