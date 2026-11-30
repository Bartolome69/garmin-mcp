/// <reference types="node" />
/**
 * @jest-environment node
 */
// The app's twins answer exactly as the server's engines do: every case in
// garmin_mcp/domain/fixtures/ was written by the Python engines
// (scripts/domain_fixtures.py), and must come out the same here.
import { describe, expect, it } from '@jest/globals';
import { readFileSync } from 'fs';
import { join } from 'path';

import { checkMove, clashes, type PlanSession } from './backToBack';
import { finishTime } from './format';
import { defaultEfforts, defaultPaces, efforts, paces, paceRangeWords } from './paces';

const fixture = <T,>(name: string): T[] =>
  JSON.parse(readFileSync(join(__dirname, '..', '..', '..', 'garmin_mcp', 'domain', 'fixtures', name), 'utf8')).cases;

type PaceCase = { race_km: number; race_seconds: number; race_date: string | null; step: number;
  zones: Record<string, [number, number]>; basis: string; efforts?: Record<string, [number, number]> };
type ClashCase = { plan: string; sessions: PlanSession[]; move: { id: string; to: string } | null; clashes: string[] };

describe('paces match the server', () => {
  const cases = fixture<PaceCase>('paces.json');
  it(`all ${cases.length} cases`, () => {
    expect(cases.length).toBeGreaterThan(30);
    for (const c of cases) {
      const p = paces(c.race_km, c.race_seconds, { raceDate: c.race_date, step: c.step });
      expect({ basis: p.basis, zones: p.zones }).toEqual({ basis: c.basis, zones: c.zones });
    }
  });
  it('the editor’s five efforts match the server', () => {
    const withEfforts = cases.filter((c) => c.efforts);
    expect(withEfforts.length).toBeGreaterThan(5);
    for (const c of withEfforts) expect(efforts(c.race_km, c.race_seconds)).toEqual(c.efforts);
  });
  it('a 10K of 45:00 gives easy 5:39–6:23, marathon 4:51–4:57, threshold 4:32–4:37, interval 4:11–4:19, rep 4:00–4:04', () => {
    expect(defaultEfforts()).toEqual({ easy: [339, 383], marathon: [291, 297], threshold: [272, 277], interval: [251, 259], rep: [240, 244] });
  });
  it('defaults to a 10K of 45:00 before a watch is connected', () => {
    expect(defaultPaces().basis).toBe('Based on your 10K of 45:00');
    expect(paceRangeWords(defaultPaces().zones['10k'])).toBe('4:27–4:33 /km');
  });
});

describe('back-to-back matches the server', () => {
  const cases = fixture<ClashCase>('backtoback.json');
  it(`all ${cases.length} cases`, () => {
    expect(cases.filter((c) => c.clashes.length).length).toBeGreaterThan(10);
    for (const c of cases) {
      const got = c.move ? checkMove(c.sessions, c.move.id, c.move.to) : clashes(c.sessions);
      expect({ plan: c.plan, move: c.move, clashes: got.map((x) => x.message) })
        .toEqual({ plan: c.plan, move: c.move, clashes: c.clashes });
    }
  });
});

describe('finish times are written the way the server writes them', () => {
  // One formatter for a predicted or target time (3:20, 24:38), shared by every screen.
  const cases = fixture<{ seconds: number; text: string }>('times.json');
  it(`all ${cases.length} cases`, () => {
    expect(cases.length).toBeGreaterThan(20);
    for (const c of cases) expect([c.seconds, finishTime(c.seconds)]).toEqual([c.seconds, c.text]);
  });
  it('an hour and over is h:mm with the seconds dropped, never rounded up; under an hour is m:ss', () => {
    expect([12007, 12059, 3600, 3599.4, 3599.5, 1478].map(finishTime)).toEqual(['3:20', '3:20', '1:00', '59:59', '1:00', '24:38']);
  });
});
