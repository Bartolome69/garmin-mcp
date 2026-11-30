/// <reference types="node" />
/**
 * @jest-environment node
 */
import { describe, expect, it } from '@jest/globals';
import { readFileSync } from 'fs';
import { join } from 'path';

import { defaultEfforts } from '../../domain/paces';
import { received, validate, type WorkoutV1 } from '../../domain/workout';
import {
  convertLength, CUSTOM_PACE, estimateWords, fromWorkout, HR, MAIN_DISTANCES, MAIN_TIMES, nearest, problemsOf, RECOVERY_DISTANCES, RECOVERY_TIMES,
  REP_DISTANCES, REP_TIMES, REPS, setRecoveryHow, setRecoveryOff, setRecoveryOn, setReps, setTarget, stepLength, targetKind, TEMPLATES, template, titleOf, toWorkout, totals,
  typeOf, WARM_DISTANCES, WARM_TIMES, type EditorState,
} from './editor';

const found = defaultEfforts();
const sent = (s: EditorState) => received(toWorkout(s, found));
const fixture = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', '..', 'garmin_mcp', 'domain', 'fixtures', 'workouts.json'), 'utf8')).cases.sessions as
  { key: string; editor: string | null; workout: WorkoutV1; received: WorkoutV1 }[];

describe('the ranges the chips offer', () => {
  it('reps 1 to 20', () => expect([REPS.min, REPS.max]).toEqual([1, 20]));
  it('rep length by distance: 100 m to 5 km, 100 m steps to 2 km, then 500 m', () => {
    expect([REP_DISTANCES[0], REP_DISTANCES[REP_DISTANCES.length - 1]]).toEqual([100, 5000]);
    expect(REP_DISTANCES).toContain(1200);
    expect(REP_DISTANCES.slice(19, 23)).toEqual([2000, 2500, 3000, 3500]);
  });
  it('rep length by time: 10 s to 60 min', () => {
    expect([REP_TIMES[0], REP_TIMES[REP_TIMES.length - 1]]).toEqual([10, 3600]);
    for (const t of [20, 60, 90, 360, 480, 1200]) expect(REP_TIMES).toContain(t);
  });
  it('a long run: 1 to 50 km, or 5 min to 4 h', () => {
    expect([MAIN_DISTANCES[0], MAIN_DISTANCES[MAIN_DISTANCES.length - 1]]).toEqual([1000, 50000]);
    expect([MAIN_TIMES[0], MAIN_TIMES[MAIN_TIMES.length - 1]]).toEqual([300, 14400]);
  });
  it('recovery by time or by distance', () => {
    expect([RECOVERY_TIMES[0], RECOVERY_TIMES[RECOVERY_TIMES.length - 1]]).toEqual([15, 600]);
    expect([RECOVERY_DISTANCES[0], RECOVERY_DISTANCES[RECOVERY_DISTANCES.length - 1]]).toEqual([100, 1000]);
  });
  it('warm-up and cool-down: 5 to 30 min or 0.5 to 5 km', () => {
    expect([WARM_TIMES[0], WARM_TIMES[WARM_TIMES.length - 1]]).toEqual([300, 1800]);
    expect([WARM_DISTANCES[0], WARM_DISTANCES[WARM_DISTANCES.length - 1]]).toEqual([500, 5000]);
  });
  it('heart rate and custom pace', () => {
    expect([HR.min, HR.max]).toEqual([90, 200]);
    expect([CUSTOM_PACE.min, CUSTOM_PACE.max, CUSTOM_PACE.step]).toEqual([150, 540, 5]);
  });
  it('a step moves to the next option, and stays at the ends', () => {
    expect(stepLength('rep', { by: 'distance', metres: 1000 }, 1)).toEqual({ by: 'distance', metres: 1100 });
    expect(stepLength('rep', { by: 'distance', metres: 100 }, -1)).toEqual({ by: 'distance', metres: 100 });
    expect(stepLength('rep', { by: 'distance', metres: 5000 }, 1)).toEqual({ by: 'distance', metres: 5000 });
    expect(stepLength('rep', { by: 'distance', metres: 1050 }, 1)).toEqual({ by: 'distance', metres: 1100 });
    expect(stepLength('rep', { by: 'time', seconds: 90 }, 1)).toEqual({ by: 'time', seconds: 120 });
    expect(nearest([1, 5, 9], 6)).toBe(5);
  });
  it('the toggle converts at the pace of the work', () => {
    expect(convertLength('rep', { by: 'distance', metres: 1000 }, 'time', 275)).toEqual({ by: 'time', seconds: 270 });
    expect(convertLength('rep', { by: 'time', seconds: 360 }, 'distance', 275)).toEqual({ by: 'distance', metres: 1300 });
  });
});

describe('the six templates', () => {
  const steps = (k: Parameters<typeof template>[0]) => sent(template(k)).steps;
  it('Intervals: 10 min warm-up, 5 × 1 km at threshold with 2 min jog, 10 min cool-down', () => {
    expect(steps('intervals')).toEqual([
      { type: 'warmup', duration_seconds: 600, pace: ['5:39', '6:23'] },
      { type: 'repeat', times: 5, steps: [{ type: 'interval', distance_meters: 1000, pace: ['4:30', '4:40'] }, { type: 'recovery', duration_seconds: 120 }] },
      { type: 'cooldown', duration_seconds: 600, pace: ['5:39', '6:23'] },
    ]);
    expect(titleOf(template('intervals'))).toBe('5 × 1 km at threshold');
  });
  it('Easy: 8 km easy, no warm-up or cool-down', () => {
    expect(steps('easy')).toEqual([{ type: 'interval', distance_meters: 8000, pace: ['5:39', '6:23'] }]);
    expect(titleOf(template('easy'))).toBe('Easy 8 km');
  });
  it('Tempo: 20 min at threshold between a warm-up and cool-down', () => {
    expect(steps('tempo').map((s) => s.type)).toEqual(['warmup', 'interval', 'cooldown']);
    expect(titleOf(template('tempo'))).toBe('20 min at threshold');
  });
  it('Long: 20 km easy; the faster finish is off until it is added', () => {
    expect(steps('long')).toEqual([{ type: 'interval', distance_meters: 20000, pace: ['5:39', '6:23'] }]);
    const on: EditorState = { ...template('long'), finish: { ...template('long').finish!, on: true } };
    expect(sent(on).steps).toHaveLength(2);
    expect(titleOf(on)).toBe('Long run 25 km, last 5 km at marathon pace');
  });
  it('Strides: 6 km easy, then 6 × 20 s by feel with a minute of walking', () => {
    expect(steps('strides')[1]).toEqual({ type: 'repeat', times: 6, steps: [
      { type: 'interval', duration_seconds: 20, open: true, note: 'Strides' }, { type: 'recovery', duration_seconds: 60, note: 'Walk' }] });
    expect(titleOf(template('strides'))).toBe('Easy 6 km + 6 strides');
  });
  it('Hills: 8 × 60 s uphill by feel with 90 s jog', () => {
    expect(steps('hills')[1]).toEqual({ type: 'repeat', times: 8, steps: [
      { type: 'interval', duration_seconds: 60, open: true, note: 'Uphill' }, { type: 'recovery', duration_seconds: 90 }] });
    expect(titleOf(template('hills'))).toBe('8 × 1 min hills');
  });
  it('every template can be sent as it is', () => {
    for (const k of TEMPLATES) expect(problemsOf(template(k), found)).toEqual([]);
  });
  it('types: easy and strides are easy, tempo, intervals and hills are quality, long is long', () => {
    expect(TEMPLATES.map((k) => typeOf(template(k)))).toEqual(['easy', 'tempo', 'intervals', 'long', 'easy', 'intervals']);
  });
});

describe('reps', () => {
  it('1 rep is never sent as a repeat', () => {
    const one = setReps(template('intervals'), 1);
    expect(sent(one).steps.some((s) => s.type === 'repeat')).toBe(false);
    expect(titleOf(one)).toBe('1 km at threshold');
  });
  it('stays between 1 and 20', () => {
    expect(setReps(template('intervals'), 0).set?.reps).toBe(1);
    expect(setReps(template('intervals'), 99).set?.reps).toBe(20);
  });
  it('a recovery can be taken off at 1 rep and comes back with 2', () => {
    const off = setRecoveryOff(setReps(template('intervals'), 1));
    expect(off.set?.recovery).toBeNull();
    expect(setReps(off, 2).set?.recovery).toEqual({ length: { by: 'time', seconds: 120 }, how: 'jog' });
    expect(setRecoveryOff(template('intervals')).set?.recovery).not.toBeNull();   // never at 5 reps
  });
  it('standing is by time only', () => {
    const distance = { ...template('intervals'), set: { ...template('intervals').set!, recovery: { length: { by: 'distance' as const, metres: 400 }, how: 'jog' as const } } };
    expect(setRecoveryHow(distance, 'stand').set?.recovery?.length.by).toBe('time');
    expect(sent(setRecoveryHow(template('intervals'), 'stand')).steps[1]).toMatchObject({ steps: [{}, { type: 'rest', duration_seconds: 120 }] });
  });
});

describe('the target', () => {
  const rep = (s: EditorState, t: Parameters<typeof setTarget>[2]) => (sent(setTarget(s, 'rep', t)).steps[1] as { steps: unknown[] }).steps[0];
  it('a word goes as that effort’s pace range, widened to the 10 s the watch gets', () => {
    expect(rep(template('intervals'), { kind: 'effort', effort: 'interval' })).toMatchObject({ pace: ['4:10', '4:20'] });
    expect(rep(template('intervals'), { kind: 'effort', effort: 'easy' })).toMatchObject({ pace: ['5:39', '6:23'] });
  });
  it('a custom pace goes as that pace, 5 s either side', () => {
    expect(rep(template('intervals'), { kind: 'pace', secondsPerKm: 245, effort: 'interval' })).toMatchObject({ pace: ['4:00', '4:10'] });
  });
  it('a heart rate goes as a pair or a cap', () => {
    expect(rep(template('intervals'), { kind: 'hr', low: 165, high: 175, effort: 'interval' })).toMatchObject({ hr: [165, 175] });
    expect(rep(template('intervals'), { kind: 'hr', low: null, high: 150, effort: 'interval' })).toMatchObject({ hr: { max: 150 } });
  });
  it('by feel is open: no alert on the watch', () => {
    expect(rep(template('intervals'), { kind: 'feel', effort: 'interval' })).toMatchObject({ open: true });
  });
  it('a heart rate not set yet is a problem that names the reps and the chip, and nothing is sent', () => {
    const s = setTarget(template('intervals'), 'rep', targetKind({ kind: 'effort', effort: 'threshold' }, 'hr', found));
    const p = problemsOf(s, found);
    expect(p.map((x) => x.message)).toEqual(['Set a heart rate for the reps.']);
    expect(p[0].fieldId).toBe('rep.target');
    expect(validate(toWorkout(s, found), { strict: true })).not.toEqual([]);
  });
  it('a heart rate range as wide as nothing is a problem that names the chip, and nothing is sent from the editor', () => {
    for (const [low, high] of [[150, 150], [90, 90], [160, 150]]) {
      const s = setTarget(template('intervals'), 'rep', { kind: 'hr', low, high, effort: 'threshold' });
      const p = problemsOf(s, found);
      expect(p.map((x) => x.message)).toEqual(['Make the heart rate range for the reps wider.']);
      expect(p[0].fieldId).toBe('rep.target');
    }
    expect(problemsOf(setTarget(template('intervals'), 'rep', { kind: 'hr', low: 150, high: 151, effort: 'threshold' }), found)).toEqual([]);
    // A cap has no bottom: it is not a range.
    expect(problemsOf(setTarget(template('intervals'), 'rep', { kind: 'hr', low: null, high: 90, effort: 'threshold' }), found)).toEqual([]);
    // One rep, and the long run's faster finish.
    const one = setTarget(setReps(template('intervals'), 1), 'rep', { kind: 'hr', low: 140, high: 140, effort: 'threshold' });
    expect(problemsOf(one, found).map((x) => x.path)).toEqual([[1]]);
    const long = setTarget({ ...template('long'), finish: { ...template('long').finish!, on: true } }, 'finish', { kind: 'hr', low: 150, high: 150, effort: 'marathon' });
    expect(problemsOf(long, found).map((x) => x.message)).toEqual(['Make the heart rate range for the faster finish wider.']);
  });
  it('a long run\'s faster finish is called that in the fix, not "rep 2"', () => {
    const long = { ...template('long'), finish: { ...template('long').finish!, on: true } };
    const p = problemsOf(setTarget(long, 'finish', targetKind({ kind: 'effort', effort: 'marathon' }, 'hr', found)), found);
    expect(p.map((x) => x.message)).toEqual(['Set a heart rate for the faster finish.']);
    expect(p[0].fieldId).toBe('finish.target');
  });
  it('switching the kind keeps the effort and starts a custom pace near the word’s middle', () => {
    const t = targetKind({ kind: 'effort', effort: 'threshold' }, 'pace', found);
    expect(t).toEqual({ kind: 'pace', effort: 'threshold', secondsPerKm: 275 });
  });
});

describe('totals', () => {
  it('Intervals: 10 min easy, 5 × 1 km at threshold with 2 min jog, 10 min easy', () => {
    const t = totals(template('intervals'), found);
    // Easy at 6:01 (its middle), a jog at 6:23 (the slow end), threshold at 4:34.5.
    const metres = 2 * (600 / 361) * 1000 + 5 * 1000 + 5 * (120 / 383) * 1000;
    const seconds = 2 * 600 + 5 * (274.5) + 5 * 120;
    expect(t.metres).toBeCloseTo(metres, 6);
    expect(t.seconds).toBeCloseTo(seconds, 6);
    expect(estimateWords(template('intervals'), found)).toBe('9.9 km · about 53 min');
  });
  it('change as reps change', () => {
    const five = totals(template('intervals'), found), six = totals(setReps(template('intervals'), 6), found);
    expect(six.metres).toBeGreaterThan(five.metres);
    expect(six.seconds).toBeGreaterThan(five.seconds);
  });
  it('a warm-up taken off comes off the totals', () => {
    const off = { ...template('intervals'), warmup: { ...template('intervals').warmup, on: false } };
    expect(totals(off, found).seconds).toBe(totals(template('intervals'), found).seconds - 600);
  });
});

describe('Edit: the reverse reading', () => {
  it.each(fixture.filter((s) => s.editor).map((s) => [s.key, s] as const))('%s is held by the editor and comes back exactly', (_k, s) => {
    const state = fromWorkout(s.received, found);
    expect(state).not.toBeNull();
    expect(state!.template).toBe(s.editor);
    expect(received(toWorkout(state!, found)).steps).toEqual(s.received.steps);
  });
  it.each(fixture.filter((s) => !s.editor).map((s) => [s.key, s] as const))('%s is shown read-only, never reshaped', (_k, s) => {
    expect(fromWorkout(s.received, found)).toBeNull();
  });
  it('Strides and Hills with 1 rep (a repeat of 1 is flattened) open again, with every recovery', () => {
    for (const key of ['strides', 'hills'] as const) {
      for (const how of [null, 'jog', 'walk', 'stand'] as const) {
        for (const [on, off] of [[true, true], [false, false]]) {
          let s = template(key);
          s = setReps(s, 1);
          s = how ? setRecoveryHow(setRecoveryOn(s), how) : setRecoveryOff(s);
          s = { ...s, warmup: { ...s.warmup, on }, cooldown: { ...s.cooldown, on: off } };
          const w = sent(s);
          expect(w.steps.some((x) => x.type === 'repeat')).toBe(false);
          const back = fromWorkout(w, found);
          expect([key, how, back?.template]).toEqual([key, how, key]);
          expect(received(toWorkout(back!, found)).steps).toEqual(w.steps);
          expect(back!.set!.reps).toBe(1);
        }
      }
    }
  });
  it('every template at every rep count rebuilds to the same steps', () => {
    for (const key of TEMPLATES) {
      for (let reps = 1; reps <= 20; reps++) {
        const s = setReps(template(key), reps);
        const w = sent(s);
        const back = fromWorkout(w, found);
        expect([key, reps, back !== null]).toEqual([key, reps, true]);
        expect(sent(back!).steps).toEqual(w.steps);
      }
    }
  });
  it('a long run that reads as easy keeps its type when it is a long run', () => {
    const w = sent(template('easy'));
    expect(fromWorkout(w, found)?.template).toBe('easy');
    expect(fromWorkout(w, found, 'long')?.template).toBe('long');
    expect(fromWorkout(sent(template('long')), found)?.template).toBe('long');
  });
});
