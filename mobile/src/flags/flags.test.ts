import { describe, expect, it } from '@jest/globals';
import { DEFAULT_FLAGS, parseFlags, tabsFor } from './flags';

describe('tabs', () => {
  it('are four with coach_enabled off (Today, Plan, Progress, You), and nothing mentions a Coach', () => {
    expect(tabsFor({ coach_enabled: false })).toEqual(['today', 'plan', 'progress', 'you']);
  });
  it('are five with coach_enabled on: Today, Plan, Progress, Coach, You', () => {
    expect(tabsFor({ coach_enabled: true })).toEqual(['today', 'plan', 'progress', 'coach', 'you']);
  });
  it('have no Crew tab until the app can read crew data', () => {
    for (const coach_enabled of [true, false]) expect(tabsFor({ coach_enabled })).not.toContain('crew');
  });
});

describe('flags from the server', () => {
  it('default to coach off (until the server answers) and garmin only; no plan tier and no message limit are flags', () => {
    expect(DEFAULT_FLAGS.coach_enabled).toBe(false);
    expect(Object.keys(DEFAULT_FLAGS)).not.toContain('plus');
    expect(Object.keys(DEFAULT_FLAGS)).not.toContain('coach_daily_limit');
    expect(DEFAULT_FLAGS.providers).toEqual({ garmin: true });
  });
  it('turn the Coach on for anyone the server answers for (every signed-in person), whatever the pilot says', () => {
    expect(parseFlags({ chat: true }).coach_enabled).toBe(true);
    expect(parseFlags({ coach: true }).coach_enabled).toBe(true);
    // Everyone outside the old pilot: the deprecated plus alone, or nothing at all.
    expect(parseFlags({}).coach_enabled).toBe(true);
    expect(parseFlags({ plus: true }).coach_enabled).toBe(true);
  });
  it("read the pilot's own answer as on: coach there is the top bar's question (an object), not a boolean", () => {
    // What /app/api/features answered for an allowlisted person (garmin_mcp/chat_pilot.py api_features): it read as off.
    expect(parseFlags({ chat: true, coach: { text: 'How is my training going this week?' }, plus: true }).coach_enabled).toBe(true);
  });
  it('turn it off only on an explicit coach_enabled false (a server off switch)', () => {
    expect(parseFlags({ coach_enabled: false }).coach_enabled).toBe(false);
    expect(parseFlags({ coach_enabled: 'no' }).coach_enabled).toBe(true);
  });
  it('keep defaults for anything missing or malformed', () => {
    const f = parseFlags({ coach: 'yes', plus: true, coach_daily_limit: 3, readiness: { loadRatioHigh: 1.4, sleepShortHours: 'x' },
      merge: { startWithinSeconds: 90 }, providers: { garmin: true, coros: 'soon' } });
    expect(f.coach_enabled).toBe(true);
    expect(f).not.toHaveProperty('plus');
    expect(f).not.toHaveProperty('coach_daily_limit');
    expect(f.readiness.loadRatioHigh).toBe(1.4);
    expect(f.readiness.sleepShortHours).toBe(1);
    expect(f.merge).toEqual({ startWithinSeconds: 90, distanceWithinPct: 2 });
    expect(f.providers).toEqual({ garmin: true, coros: false });
    expect(parseFlags(null)).toBe(DEFAULT_FLAGS);
  });
});

describe('session_adjust', () => {
  // The session screen's Easier / Harder row is out of the app (milestone 14); the flag brings it back in one line.
  it('is off by default, and on only when the server says exactly true', () => {
    expect(DEFAULT_FLAGS.session_adjust).toBe(false);
    expect(parseFlags({}).session_adjust).toBe(false);
    expect(parseFlags({ session_adjust: 'yes' }).session_adjust).toBe(false);
    expect(parseFlags({ session_adjust: 1 }).session_adjust).toBe(false);
    expect(parseFlags({ session_adjust: true }).session_adjust).toBe(true);
  });
});
