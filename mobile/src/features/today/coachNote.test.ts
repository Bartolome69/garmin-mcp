import { describe, expect, it } from '@jest/globals';

import DETAILS from '../run/runDetail.fixture.json';
import type { RunDetail } from '../run/model';
import { PERSONA_PLAN_OBJECT } from '../../testing/persona/planObject';
import { afterText, beforeText, coachNote, compactNote, noteContext } from './coachNote';
import { doneFromRun, todayRunId, todayType } from './todayRun';

const RUNS = (DETAILS as unknown as { cases: Record<string, RunDetail> }).cases;
const TAKES = (DETAILS as unknown as { takes: Record<string, string> }).takes;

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

describe('the coach’s take after the run', () => {
  it('is the server’s words, as sent (garmin_mcp/run_take.py)', () => {
    const d = { ...RUNS.easy_run, take: TAKES.easy_run };
    expect(TAKES.easy_run).toMatch(/quicker than your easy runs a month ago/);
    expect(afterText(d)).toBe(TAKES.easy_run);
    expect(coachNote('easy', {}, d, true)).toEqual({ when: 'after', text: TAKES.easy_run });
  });
  it('is nothing when the server had nothing to say or the run isn’t read back yet, never a filler line', () => {
    expect(afterText(RUNS.easy_run)).toBeNull();
    expect(coachNote('easy', {}, RUNS.easy_run, true)).toBeNull();
    expect(coachNote('long', {}, null, true)).toBeNull();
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
