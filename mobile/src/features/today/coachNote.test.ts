import { describe, expect, it } from '@jest/globals';

import DETAILS from '../run/runDetail.fixture.json';
import type { RunDetail } from '../run/model';
import { PERSONA_PLAN_OBJECT } from '../../testing/persona/planObject';
import { afterText, beforeText, coachNote, compactNote, noteContext } from './coachNote';
import { doneFromRun, todayRunId, todayType } from './todayRun';

const RUNS = (DETAILS as unknown as { cases: Record<string, RunDetail> }).cases;
const numbers = (s: string) => s.match(/\d+(?::\d\d)?(?:\.\d)?/g) ?? [];
/** Every number a note says, as the run's analysis has it somewhere. */
const fromRun = (text: string, d: RunDetail) => numbers(text).every((n) => JSON.stringify(d).includes(n));

describe('coach note before the run', () => {
  it('says what the session is for and how to run it, in two plain sentences', () => {
    const t = beforeText('intervals', { phase: 'Base' })!;
    expect(t).toBe('Short, quick reps keep your speed sharp while the volume builds. Run the reps evenly and jog the recoveries.');
    expect(t.split('. ').length).toBe(2);
    expect(coachNote('easy', {})).toEqual({ when: 'before', text: 'Easy running builds your aerobic base without adding fatigue. Keep it conversational; slower is fine.' });
  });
  it('says the race is near, with the plan’s own race and days, two weeks out or less', () => {
    expect(beforeText('tempo', { raceName: 'London', daysToRace: 9 })).toBe(
      'Threshold work raises the pace you can hold for a long time. London is 9 days away, so keep it controlled and save your legs.');
    expect(beforeText('tempo', { raceName: 'London', daysToRace: 30 })).toMatch(/not flat out/);
    expect(beforeText('long', { phase: 'Taper', daysToRace: 20 })).toMatch(/In the taper/);
  });
  it('has nothing to say for a session type it has no words for', () => {
    expect(coachNote('strength', {})).toBeNull();
    expect(coachNote(null, {})).toBeNull();
  });
  it('reads the phase and the race from the plan object', () => {
    const ctx = noteContext(PERSONA_PLAN_OBJECT, '2026-11-27');
    expect(ctx.phase).toBe('Base');
    expect(ctx.raceName).toBe(PERSONA_PLAN_OBJECT.name);
    expect(ctx.daysToRace).toBeGreaterThan(100);
    expect(noteContext(null, '2026-11-27')).toEqual({});
  });
});

describe('the coach’s take after the run (from the server’s analysis)', () => {
  /** The Done today card already says "8.0 km at 5:20 /km": the take never says them again. */
  const repeatsCard = (t: string, d: RunDetail) => {
    const km = d.stats.find((s) => s.l === (d.unit ?? 'km'))?.v;
    const pace = d.stats.find((s) => s.l.startsWith('/') && /avg/.test(s.l))?.v;
    return [km, pace].some((v) => v && t.includes(v));
  };
  it('a structured session: what the reps showed, then what the work is for', () => {
    const d = RUNS.sharpener_4x1km;
    const t = afterText(d)!;
    expect(t).toBe('Heart rate on rep 4 was 165, 7 bpm above the average of the reps before it. Threshold work like this raises the pace you can hold for a long time.');
    expect(fromRun(t, d)).toBe(true);
    expect(coachNote('intervals', {}, d, true)).toEqual({ when: 'after', text: t });
  });
  it('against the last session of its kind, in the server’s words, when it added no caveat', () => {
    const d = RUNS.sharpener_4x1km;
    const t = afterText({ ...d, compare: { ...d.compare!, note: undefined } })!;
    expect(t).toMatch(/^Quicker for a lower heart rate than on 25 Nov\. /);
  });
  it('an easy run: the server’s trend headline, never the distance and pace again', () => {
    const d = RUNS.easy_run;
    const t = afterText(d)!;
    expect(t).toBe('Easy running is getting quicker. Runs like this build your aerobic base without adding fatigue.');
    expect(repeatsCard(t, d)).toBe(false);
  });
  it('an easy run with no trend: its heart rate against the easy range', () => {
    const d = { ...RUNS.easy_run, easy_trend: undefined };
    expect(afterText(d)).toBe('Heart rate stayed inside your easy range of 120–145. Runs like this build your aerobic base without adding fatigue.');
    const high = { ...d, stats: d.stats.map((s) => (s.l === 'bpm avg' ? { ...s, v: '151' } : s)) };
    expect(afterText(high)).toMatch(/^Heart rate averaged 151, a little above your easy range of 120–145\./);
    const noRange = { ...d, stats: d.stats.map((s) => (s.l === 'bpm avg' ? { v: '126', l: 'bpm avg' } : s)) };
    expect(afterText(noRange)).toBe('Heart rate averaged 126. Runs like this build your aerobic base without adding fatigue.');
    for (const x of [d, high, noRange]) expect(repeatsCard(afterText(x)!, x)).toBe(false);
  });
  it('a session that stopped short says how many reps were run, and that the plan stands', () => {
    expect(afterText(RUNS.missed_session)).toBe('You ran 3 of 4 reps. One session doesn’t change the plan.');
  });
  it('a rep off its target is said with the server’s own words for it', () => {
    const d = RUNS.sharpener_4x1km;
    const rows = d.planned_and_run!.map((r) => (r.label === 'Rep 4' ? { ...r, soft: true as const, miss: 'slow' as const, miss_text: '3 s/km slower than range' } : r));
    expect(afterText({ ...d, planned_and_run: rows })).toBe('3 of 4 reps on target; rep 4 was 3 s/km slower than range. One session doesn’t change the plan.');
  });
  it('a race: how it unfolded and the recovery note, the first sentence of each, in the server’s words (its headline is the verdict)', () => {
    expect(afterText(RUNS.race_blowup)).toBe('The second half was 19 s/km slower than the first (4:10 /km, then 4:29). Keep the next few days easy: a day off, then short relaxed runs.');
    expect(afterText(RUNS.race_battersea_half)).not.toContain(RUNS.race_battersea_half.verdict);
  });
  it('every number in every fixture’s take is the server’s', () => {
    for (const d of Object.values(RUNS)) { const t = afterText(d); if (t) expect(fromRun(t, d)).toBe(true); }
  });
  it('with nothing more in the analysis it falls back to the purpose alone, never a number of its own', () => {
    const bare = { ...RUNS.easy_run, stats: [], km: undefined, planned_and_run: undefined, easy_trend: undefined } as RunDetail;
    expect(afterText(bare)).toBeNull();
    expect(coachNote('easy', {}, bare, true)).toEqual({ when: 'after', text: 'Easy running builds your aerobic base without adding fatigue.' });
    // Done, not read back yet: the purpose line only.
    expect(coachNote('long', {}, null, true)).toEqual({ when: 'after', text: 'The long run builds the endurance you need on race day.' });
  });
});

describe('the Plan card’s one line', () => {
  const today = '2026-11-27';
  it('is there for today’s session and the key sessions to come', () => {
    expect(compactNote({ type: 'easy', date: today, done: false }, today)).toBe('Conversational pace; slower is fine.');
    expect(compactNote({ type: 'intervals', date: '2026-11-29', done: false }, today)).toBe('Even reps, easy jogs between.');
    expect(compactNote({ type: 'long', date: '2026-11-29', done: false }, today)).toBe('Start slow, keep the effort even.');
  });
  it('is not there for an easy day to come, a done session, a past one or a rest day', () => {
    expect(compactNote({ type: 'easy', date: '2026-11-28', done: false }, today)).toBeNull();
    expect(compactNote({ type: 'tempo', date: today, done: true }, today)).toBeNull();
    expect(compactNote({ type: 'tempo', date: '2026-11-26', done: false }, today)).toBeNull();
    expect(compactNote({ type: 'rest', date: today, done: false }, today)).toBeNull();
  });
  it('says the race is near, counted to that session’s day', () => {
    expect(compactNote({ type: 'tempo', date: '2026-11-29', done: false }, today, { daysToRace: 10 })).toBe('Race in 8 days: keep it controlled.');
  });
  it('fits one phone row: short lines only', () => {
    for (const type of ['easy', 'recovery', 'long', 'tempo', 'intervals', 'race'] as const) {
      expect((compactNote({ type, date: today, done: false }, today) ?? '').length).toBeLessThanOrEqual(40);
    }
  });
});

describe('today’s run', () => {
  const week = (status: 'done' | 'planned', runId: string | null) => ({ doneKm: 0, plannedKm: 0, activeWeeks: 1,
    days: [{ date: '2026-12-04', letter: 'F', day: 4, type: 'easy' as const, label: 'Easy', status, today: true, runId }] });
  it('is the server’s match: Done today’s run, else today’s done day in the week strip', () => {
    expect(todayRunId({ done: { runId: 'a', time: '', title: '', summary: '', status: 'on_target' }, week: week('done', 'b') })).toBe('a');
    expect(todayRunId({ done: null, week: week('done', '123') })).toBe('123');
    expect(todayRunId({ done: null, week: week('planned', null) })).toBeNull();
    expect(todayType({ date: '2026-12-04', session: null, week: week('done', '1') })).toBe('easy');
  });
  it('fills Done today with the run’s own figures', () => {
    expect(doneFromRun(RUNS.easy_run, '9')).toEqual({ runId: '9', time: '08:00', title: 'Easy run 8 km', summary: '8.0 km at 5:20 /km', status: 'on_target', note: null });
    expect(doneFromRun(RUNS.sharpener_4x1km, '9').summary).toBe('8.8 km at 3:50 /km reps');
  });
});
