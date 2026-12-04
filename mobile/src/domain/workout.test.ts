/// <reference types="node" />
/**
 * @jest-environment node
 */
// daash.workout.v1 on the device is held to the server's answers: the same validation
// messages, the same final steps, the same Garmin JSON, and the same sessions read back
// (garmin_mcp/domain/fixtures/workouts.json, written by scripts/domain_fixtures.py).
// The sessions are the round trip: v1 to Garmin's format and back.
import { describe, expect, it } from '@jest/globals';
import { readFileSync } from 'fs';
import { join } from 'path';

import { fromGarmin, garminWorkout, paceBounds, received, stepLines, validate, type StepLine, type WorkoutV1 } from './workout';

type Session = { key: string; title: string; editor: string | null; workout: WorkoutV1; received: WorkoutV1; garmin: unknown; back: WorkoutV1; lines: StepLine[] };
type Invalid = { key: string; strict: boolean; workout: unknown; problems: unknown[] };
type Named = Invalid & { names: { path: number[]; name: string }[] };
const fixture = JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'garmin_mcp', 'domain', 'fixtures', 'workouts.json'), 'utf8')).cases as {
  sessions: Session[]; validation: Invalid[]; validationNamed: Named[]; paceBounds: { pace: unknown; bounds: [number, number] }[];
};

const named = fixture.validationNamed;
const seconds = (p: unknown) => { const [m, x] = String(p).split(':').map(Number); return m * 60 + x; };

describe('15+ real sessions, v1 to Garmin and back', () => {
  it('has the sessions the owner listed', () => {
    expect(fixture.sessions.length).toBeGreaterThanOrEqual(15);
    const keys = fixture.sessions.map((s) => s.key);
    for (const k of ['strides', '6x800', '3x2k_threshold', '5x1k', '2x6min_tempo', 'progression', 'long_mp_finish', 'hill_reps', 'fartlek',
      'pyramid', '400s_on_time', 'cruise_intervals', 'easy_hr_cap', 'recovery_run', 'race_pace_blocks']) expect(keys).toContain(k);
  });

  it.each(fixture.sessions.map((s) => [s.key, s] as const))('%s', (_key, s) => {
    const r = received(s.workout);
    expect(r).toEqual(s.received);
    expect(received(r)).toEqual(r);                         // doing it twice changes nothing
    expect(validate(r)).toEqual([]);
    const garmin = garminWorkout(r);
    expect(garmin).toEqual(s.garmin);                       // what is uploaded, field for field
    expect(fromGarmin(garmin)).toEqual(s.back);             // and read back
    expect(fromGarmin(garmin)).toEqual(r);
    expect(stepLines(r).map((l) => l.text)).toEqual(s.lines.map((l) => l.text));
    // Every pace the watch gets is at least 10 s/km wide.
    const widths: number[] = [];
    const walk = (steps: WorkoutV1['steps']) => steps.forEach((st) => {
      if (st.type === 'repeat') walk(st.steps);
      else if (Array.isArray(st.pace)) widths.push(seconds(st.pace[1]) - seconds(st.pace[0]));
    });
    walk(r.steps);
    for (const w of widths) expect(w).toBeGreaterThanOrEqual(10);
  });
});

describe('validation says what to fix', () => {
  it.each(fixture.validation.map((v) => [v.key, v] as const))('%s', (_key, v) => {
    expect(validate(v.workout, { strict: v.strict })).toEqual(v.problems);
  });
  it.each(named.map((v) => [v.key, v] as const))('%s: a step the caller names is named in the fix', (_key, v) => {
    expect(validate(v.workout, { strict: v.strict, names: v.names })).toEqual(v.problems);
  });
  it('a long run\'s faster finish is "rep 2" to the count, and "the faster finish" to the editor', () => {
    const v = named.find((x) => x.key === 'finish_no_hr')!;
    expect(validate(v.workout, { strict: true }).map((p) => p.message)).toEqual(['Set a heart rate for rep 2.']);
    expect(validate(v.workout, { strict: true, names: v.names }).map((p) => p.message)).toEqual(['Set a heart rate for the faster finish.']);
  });
  it('a rep with no pace is named', () => {
    const v = fixture.validation.find((x) => x.key === 'rep_3_no_pace')!;
    expect(validate(v.workout, { strict: true }).map((p) => p.message)).toEqual(['Set a pace for rep 3.']);
  });
  it('received refuses a workout with a problem, never a partial one', () => {
    const v = fixture.validation.find((x) => x.key === 'no_end')!;
    expect(() => received(v.workout)).toThrow('Set a length for the reps.');
  });
});

describe('a pace range under 10 s goes on the watch as its centre, 5 s either side', () => {
  it.each(fixture.paceBounds.map((c) => [JSON.stringify(c.pace), c] as const))('%s', (_label, c) => {
    expect(paceBounds(c.pace)).toEqual(c.bounds);
  });
  it('threshold for a 10K of 45:00 reads 4:32–4:37 in the editor and 4:30–4:40 on the watch', () => {
    expect(paceBounds(['4:32', '4:37'])).toEqual([270, 280]);
  });
});
