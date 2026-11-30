/// <reference types="node" />
/**
 * @jest-environment node
 */
import { describe, expect, it } from '@jest/globals';
import { readFileSync } from 'fs';
import { join } from 'path';

import { defaultEfforts } from '../../domain/paces';
import { received, type WorkoutV1 } from '../../domain/workout';
import type { PlanVM } from '../plan/model';
import type { WatchOp } from '../watch/queue';
import { setLength, setReps, template, toWorkout } from './editor';
import { baselineOf, guardrailLine, loadOf, loadOfState, type Baseline, type Load } from './guardrail';

const found = defaultEfforts();
const none: Baseline = { loads: [], longestKm: null };
const loadsOf = (...threshold: number[]): Baseline => ({ loads: threshold.map((t) => ({ work: { threshold: t }, km: 8 })), longestKm: 12 });

describe('what a workout asks, by effort', () => {
  it('5 × 2 km at threshold is 5 × 2 km at 4:34.5 of threshold work', () => {
    const w = received(toWorkout(setLength(template('intervals'), 'rep', { by: 'distance', metres: 2000 }), found));
    expect(loadOf(w, found).work).toEqual({ threshold: 5 * 2 * 275 });          // as the watch gets it: 4:30–4:40
    const state = setLength(template('intervals'), 'rep', { by: 'distance', metres: 2000 });
    expect(loadOfState(state, found).work).toEqual({ threshold: 5 * 2 * 274.5 });
  });
  it('easy is never counted as quality', () => {
    expect(loadOf(received(toWorkout(template('easy'), found)), found).work).toEqual({});
    expect(loadOfState(template('long'), found).work).toEqual({});
  });
  it('hills and strides, by feel, count as the effort the template keeps', () => {
    expect(loadOfState(template('hills'), found).work.interval).toBe(8 * 60);
  });
});

describe('volume against the usual', () => {
  // Two sessions at 1000 s of threshold: the usual is 1000.
  it.each([
    [1389, null],
    [1400, 'About half as much again as your usual threshold volume'],
    [1749, 'About half as much again as your usual threshold volume'],
    [1750, 'About double your usual threshold volume'],
    [2499, 'About double your usual threshold volume'],
    [2500, 'About three times your usual threshold volume'],
    [3499, 'About three times your usual threshold volume'],
    [3500, 'More than three times your usual threshold volume'],
  ])('%s s against 1000 s: %s', (mine, line) => {
    expect(guardrailLine({ work: { threshold: mine }, km: 10 }, loadsOf(1000, 1000), null)).toBe(line);
  });

  it('the median, not the biggest or the mean', () => {
    expect(guardrailLine({ work: { threshold: 1500 }, km: 10 }, loadsOf(500, 1000, 5000), null)).toBe('About half as much again as your usual threshold volume');
  });

  it('5 × 2 km at threshold against a plan whose tempos are 3 × 8 min: about double', () => {
    const tempo = 3 * 8 * 60;
    const load = loadOfState(setLength(template('intervals'), 'rep', { by: 'distance', metres: 2000 }), found);
    expect(guardrailLine(load, loadsOf(tempo, tempo), null)).toBe('About double your usual threshold volume');
  });

  it('needs at least two sessions with that effort: one is not a usual', () => {
    expect(guardrailLine({ work: { threshold: 5000 }, km: 10 }, { loads: [{ work: { threshold: 1000 }, km: 8 }], longestKm: 20 }, null)).toBeNull();
  });

  it('speaks of the hardest effort that stands out', () => {
    const base: Baseline = { loads: [1, 2].map(() => ({ work: { threshold: 1000, rep: 100 }, km: 8 })), longestKm: null };
    expect(guardrailLine({ work: { threshold: 3000, rep: 400 }, km: 10 }, base, null)).toBe('More than three times your usual rep volume');
    expect(guardrailLine({ work: { threshold: 3000, rep: 120 }, km: 10 }, base, null)).toBe('About three times your usual threshold volume');
  });
});

describe('distance against the longest run lately', () => {
  const long = (km: number): Baseline => ({ loads: [], longestKm: km });
  it.each([
    [32.4, null],
    [32.5, 'About a quarter longer than your longest run lately (26 km)'],
    [38.9, 'About a quarter longer than your longest run lately (26 km)'],
    [39, 'About half as long again as your longest run lately (26 km)'],
    [49.3, 'About half as long again as your longest run lately (26 km)'],
    [49.4, 'About double your longest run lately (26 km)'],
  ])('%s km against 26 km: %s', (km, line) => {
    expect(guardrailLine({ work: {}, km }, long(26), null)).toBe(line);
  });
  it('a longest run under 5 km is no baseline', () => {
    expect(guardrailLine({ work: {}, km: 20 }, long(4), null)).toBeNull();
  });
});

describe('with nothing to compare against: caps on one session', () => {
  const cap = (e: keyof Load['work'], minutes: number) => guardrailLine({ work: { [e]: minutes * 60 }, km: 10 }, none, null);
  it('threshold over 60 min, interval over 30, rep over 15', () => {
    expect(cap('threshold', 60)).toBeNull();
    expect(cap('threshold', 75)).toBe('A lot of threshold for one session: about 75 min');
    expect(cap('interval', 30)).toBeNull();
    expect(cap('interval', 31)).toBe('A lot of interval for one session: about 31 min');
    expect(cap('rep', 16)).toBe('A lot of rep for one session: about 16 min');
  });
  it('not once there is something to compare against', () => {
    expect(guardrailLine({ work: { threshold: 75 * 60 }, km: 10 }, { loads: [], longestKm: 20 }, null)).toBeNull();
  });
});

describe('one line, and the back-to-back check takes its place first', () => {
  it('the rule is the line, and the volume line is not added to it', () => {
    const rule = 'Two hard days in a row: Wed intervals and Thu tempo would be back to back. You can still save it.';
    expect(guardrailLine({ work: { threshold: 5000 }, km: 40 }, loadsOf(1000, 1000), rule)).toBe(rule);
  });
  it('nothing stands out: no line at all', () => {
    expect(guardrailLine({ work: { threshold: 1000 }, km: 10 }, loadsOf(1000, 1000), null)).toBeNull();
  });
});

describe('the baseline: the plan, and what this phone sent in the last six weeks', () => {
  const NOW = Date.parse('2026-11-27T08:00:00Z');
  const workout = (km: number): WorkoutV1 => received(toWorkout(setLength(template('intervals'), 'rep', { by: 'distance', metres: km * 1000 }), found));
  const session = (id: string, km: number, extra: Record<string, unknown> = {}) => ({
    id, date: '2026-12-01', type: 'tempo', typeLabel: 'Tempo', title: 't', sub: '', distanceKm: km, done: false, watch: null,
    detail: { meta: '', structure: [], legend: [], steps: [], adjustable: false, workout: workout(2) }, ...extra,
  });
  const vm = (sessions: unknown[]) => ({ weeks: [{ days: [{ sessions }] }] }) as unknown as PlanVM;
  const op = (sessionId: string, daysAgo: number, km = 12): WatchOp => ({
    id: sessionId, batch: 'b', kind: 'add', sessionId, date: '2026-12-02', dayLabel: '', what: '', withWhat: null, before: null,
    after: { id: sessionId, date: '', type: 'tempo', typeLabel: '', title: '', sub: '', distanceKm: km }, workout: workout(2),
    state: 'on_watch', attempts: 1, nextAttemptAt: null, error: null, createdAt: 0, updatedAt: 0, sentAt: NOW - daysAgo * 864e5, onWatchAt: null,
  });

  it('counts the plan’s sessions that carry steps, not the done ones or the one being edited', () => {
    const b = baselineOf(vm([session('a', 10), session('b', 26, { done: true, detail: null }), session('c', 12)]), [], found, { replacingId: 'c', now: NOW });
    expect(b.loads).toHaveLength(1);
    expect(b.longestKm).toBe(26);          // a done run still says how long a run is lately
  });
  it('counts what this phone sent in the last six weeks, once, and not what the plan already shows', () => {
    const b = baselineOf(vm([session('a', 10)]), [op('x', 3), op('y', 50), op('a', 2), op('z', 41, 30)], found, { now: NOW });
    expect(b.loads).toHaveLength(3);        // a (plan), x and z (sent); y is older than six weeks, a's op is the same session
    expect(b.longestKm).toBe(30);
  });
  it('no plan and nothing sent: no baseline', () => {
    expect(baselineOf(null, [], found, { now: NOW })).toEqual({ loads: [], longestKm: null });
  });
});

describe('the guardrail reads numbers and nothing else', () => {
  it('guardrail.ts imports neither the Coach nor the API', () => {
    const src = readFileSync(join(__dirname, 'guardrail.ts'), 'utf8');
    expect(src).not.toMatch(/from '[^']*\/(coach|api)\//);
  });
  it('setReps is the only thing a rep count does to the load', () => {
    const five = loadOfState(template('intervals'), found).work.threshold!;
    expect(loadOfState(setReps(template('intervals'), 10), found).work.threshold).toBe(five * 2);
  });
});
