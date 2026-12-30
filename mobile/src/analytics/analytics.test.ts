// What the app counts and sends (Dec 4): app_opened and coach_opened, to Daash's own server, as known
// words only. Nothing a person typed, no name, no health value; opens counted per session, not per render.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import type { AppStateStatus } from 'react-native';

import { setAnalyticsSink, track, type EventProps } from './analytics';
import { AWAY_MS, watchAppOpens } from './appOpened';
import { serverPayload, serverSink, YOU_ROWS } from './serverSink';

afterEach(() => setAnalyticsSink(null));

describe('what goes to the server', () => {
  it('app_opened and coach_opened carry one known word each', () => {
    expect(serverPayload('app_opened', { source: 'native' })).toEqual({ name: 'app_opened', properties: { source: 'native' } });
    for (const entry of ['today', 'plan', 'run', 'tab']) {
      expect(serverPayload('coach_opened', { entry })).toEqual({ name: 'coach_opened', properties: { entry } });
    }
  });
  it('a word that is not one of the known ones sends nothing: better a gap than text from a person', () => {
    expect(serverPayload('coach_opened', { entry: 'How did my long run go on Sunday?' })).toBeNull();
    expect(serverPayload('coach_opened', {})).toBeNull();
    expect(serverPayload('app_opened', { source: 'somewhere else' })).toBeNull();
  });
  it('run_purpose_seen carries a purpose the server knows, or none, and never a title', () => {
    expect(serverPayload('run_purpose_seen', { kind: 'none', title: 'Tuesday with Sam' })).toEqual({ name: 'run_purpose_seen', properties: { kind: 'none' } });
    expect(serverPayload('run_purpose_seen', { kind: 'Tuesday with Sam' })).toBeNull();
  });
  it('anything else a caller adds is dropped, whatever it is', () => {
    const p = serverPayload('coach_opened', { entry: 'today', text: 'my knee hurts', hrv: 52, pace: '5:10', name: 'Jo' });
    expect(p).toEqual({ name: 'coach_opened', properties: { entry: 'today' } });
    expect(JSON.stringify(p)).not.toMatch(/knee|52|5:10|Jo/);
  });
  it('a row tapped on You goes as its one word, and a row that is not one of them does not go', () => {
    for (const row of YOU_ROWS) expect(serverPayload('you_row_tapped', { row })).toEqual({ name: 'you_row_tapped', properties: { row } });
    expect(serverPayload('you_row_tapped', { row: 'my knee hurts' })).toBeNull();
  });
  it('events the server does not know are not sent at all', () => {
    expect(serverPayload('share_session', { source: 'session' })).toBeNull();
    expect(serverPayload('today_share_tapped', { source: 'today_card' })).toBeNull();
  });
});

describe('the sink', () => {
  it('posts the payload to /app/api/event, once, and nothing else', () => {
    const post = jest.fn(async (_path: string, _body: unknown) => ({ ok: true }));
    serverSink(post)('coach_opened', { entry: 'plan' });
    serverSink(post)('share_session', { source: 'today_card' });
    expect(post).toHaveBeenCalledTimes(1);
    expect(post).toHaveBeenCalledWith('/app/api/event', { name: 'coach_opened', properties: { entry: 'plan' } });
  });
  it('a refusal, a signed-out phone or no network is dropped without a word', async () => {
    const post = jest.fn(async (_path: string, _body: unknown): Promise<unknown> => { throw new Error('offline'); });
    expect(() => serverSink(post)('app_opened', { source: 'native' })).not.toThrow();
    await Promise.resolve();
    expect(post).toHaveBeenCalledTimes(1);
  });
  it('track still drops health-looking keys before any sink sees them', () => {
    const seen: EventProps[] = [];
    setAnalyticsSink((_e, p) => { seen.push(p); });
    track('coach_opened', { entry: 'today', readiness: 'low', pace: '5:10', heart_rate: 140, hrv: 50 });
    expect(seen).toEqual([{ entry: 'today' }]);
  });
  it('a sink that throws never breaks the app', () => {
    setAnalyticsSink(() => { throw new Error('boom'); });
    expect(() => track('app_opened', { source: 'native' })).not.toThrow();
  });
});

describe('app_opened: once per session, not per render', () => {
  const setup = () => {
    let now = 1_000_000;
    let push: (s: AppStateStatus) => void = () => {};
    const fire = jest.fn();
    const stop = jest.fn();
    const off = watchAppOpens({ fire, clock: () => now, listen: (on) => { push = on; return stop; } });
    return { fire, stop, off, push: (s: AppStateStatus) => push(s), wait: (ms: number) => { now += ms; } };
  };
  it('counts the cold start', () => {
    const t = setup();
    expect(t.fire).toHaveBeenCalledTimes(1);
  });
  it('a quick look away and back does not count again', () => {
    const t = setup();
    t.push('background'); t.wait(5 * 60 * 1000); t.push('active');
    expect(t.fire).toHaveBeenCalledTimes(1);
  });
  it('coming back after 30 minutes or more counts once', () => {
    const t = setup();
    t.push('inactive'); t.push('background'); t.wait(AWAY_MS); t.push('active'); t.push('active');
    expect(t.fire).toHaveBeenCalledTimes(2);
    t.push('background'); t.wait(AWAY_MS + 1); t.push('active');
    expect(t.fire).toHaveBeenCalledTimes(3);
  });
  it('29 minutes is not enough, and the clock restarts at each leaving', () => {
    const t = setup();
    t.push('background'); t.wait(AWAY_MS - 60_000); t.push('active');
    t.push('background'); t.wait(AWAY_MS - 60_000); t.push('active');
    expect(t.fire).toHaveBeenCalledTimes(1);
  });
  it('stopping lets go of the listener', () => {
    const t = setup();
    t.off();
    expect(t.stop).toHaveBeenCalledTimes(1);
  });
});
