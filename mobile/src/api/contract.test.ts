// Every source against the live API contract (docs/native-app/API_INVENTORY.md, milestone 13):
// the method, path, query and body it sends, signed in, and the contract-shaped answer it
// reads back, as a release build on the preview channel (no fixture fallback to hide a miss).
import { afterAll, beforeAll, beforeEach, describe, expect, it, jest } from '@jest/globals';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import { API_BASE, clientConfig, getJson, ReconnectNeeded } from './client';
import { forgetTokenCache } from './tokens';
import { setChannelForTests, setDevBuildForTests } from '../data/sample';
import CONNECTIONS from '../features/connections/connections.fixture.json';
import { fetchConnections, sendChanges } from '../features/connections/source';
import { importRuns, makePlan, CASES as ONBOARDING } from '../features/onboarding/source';
import { PERSONA_PLAN } from '../features/plan/fixture';
import { planSource } from '../features/plan/source';
import { fetchEntitlement } from '../features/plus/source';
import RUNS from '../features/run/runs.fixture.json';
import { runListSource, runSource } from '../features/run/source';
import { PERSONA_TODAY } from '../features/today/fixture';
import { todaySource } from '../features/today/source';
import { fixtureProposal, proposalSource } from '../features/watch/proposals';
import type { WatchOp } from '../features/watch/queue';
import { SendFailure, serverTransport } from '../features/watch/transport';
import { parseFlags } from '../flags/flags';

type Call = { path: string; method: string; headers: Record<string, string>; body: unknown };
let calls: Call[] = [];
let answer: { status?: number; body: unknown } = { body: {} };

beforeAll(() => { setDevBuildForTests(false); setChannelForTests('preview'); });
afterAll(() => { setDevBuildForTests(null); setChannelForTests(undefined); });
beforeEach(() => {
  mockStore.clear();
  mockStore.set('daash.access', 'tok');
  forgetTokenCache();
  calls = [];
  answer = { body: {} };
  clientConfig.sleep = async () => {};
  (globalThis as { fetch: unknown }).fetch = jest.fn(async (url: string, init: RequestInit = {}) => {
    calls.push({
      path: url.replace(API_BASE, ''), method: init.method ?? 'GET', headers: (init.headers ?? {}) as Record<string, string>,
      body: init.body ? JSON.parse(init.body as string) : undefined,
    });
    const status = answer.status ?? 200;
    return { status, ok: status < 400, json: async () => answer.body } as Response;
  });
});
const last = () => calls[calls.length - 1];
const reply = (body: unknown, status = 200) => { answer = { body, status }; };

describe('reads', () => {
  it('Today: GET /app/api/v1/today (and ?coach=1), the TodayVM as it comes', async () => {
    reply(PERSONA_TODAY);
    await expect(todaySource(false)()).resolves.toEqual(PERSONA_TODAY);
    expect(last()).toMatchObject({ path: '/app/api/v1/today', method: 'GET', headers: { Authorization: 'Bearer tok', 'X-Daash-Layout': 'native' } });
    await todaySource(true)();
    expect(last().path).toBe('/app/api/v1/today?coach=1');
  });
  it('Plan: GET /app/api/v1/plan with ?coach=1 and ?plus=1 as asked', async () => {
    reply(PERSONA_PLAN);
    await expect(planSource(false, false)()).resolves.toEqual(PERSONA_PLAN);
    expect(last().path).toBe('/app/api/v1/plan');
    await planSource(true, true)();
    expect(last().path).toBe('/app/api/v1/plan?coach=1&plus=1');
    await planSource(false, true)();
    expect(last().path).toBe('/app/api/v1/plan?plus=1');
  });
  it('a run: GET /app/api/v1/runs/{Garmin activity id}, the RunVM as it comes', async () => {
    const vm = (RUNS as unknown as { cases: Record<string, unknown> }).cases['2026-11-25-intervals'];
    reply(vm);
    await expect(runSource('12345678901', false)()).resolves.toEqual(vm);
    expect(last().path).toBe('/app/api/v1/runs/12345678901');
    await runSource('a/b', true)();
    expect(last().path).toBe('/app/api/v1/runs/a%2Fb?coach=1');
  });
  it('Activities: GET /app/api/v1/runs, a bare array, newest first', async () => {
    const list = [{ id: '12345678901', when: 'Wed 25 Nov · 06:30', typeLabel: 'Intervals', type: 'intervals', title: '6 × 800 m', totalKm: 10.2, duration: '57:04' }];
    reply(list);
    await expect(runListSource()()).resolves.toEqual(list);
    expect(last()).toMatchObject({ path: '/app/api/v1/runs', method: 'GET' });
  });
  it('Connections: GET /app/api/v1/connections, the ConnectionsVM as it comes', async () => {
    const vm = (CONNECTIONS as unknown as { cases: { android: unknown } }).cases.android;
    reply(vm);
    await expect(fetchConnections()).resolves.toEqual(vm);
    expect(last().path).toBe('/app/api/v1/connections');
  });
  it('flags: GET /app/api/features ({} or {"chat": true}) read by parseFlags', async () => {
    reply({ chat: true });
    const raw = await getJson<unknown>('/app/api/features');
    expect(last().path).toBe('/app/api/features');
    expect(parseFlags(raw).coach_enabled).toBe(true);
    expect(parseFlags({}).coach_enabled).toBe(false);
  });
  it('entitlements: {tier: "free"} reads as Free', async () => {
    reply({ tier: 'free' });
    await expect(fetchEntitlement()).resolves.toMatchObject({ tier: 'free' });
    expect(last().path).toBe('/app/api/v1/entitlements');
  });
  it('Garmin\'s session gone: 409 {code: "reconnect_needed", provider} is ReconnectNeeded, on any route', async () => {
    reply({ error: 'Garmin needs you to sign in again.', code: 'reconnect_needed', provider: 'Garmin' }, 409);
    await expect(todaySource(false)()).rejects.toBeInstanceOf(ReconnectNeeded);
    await expect(importRuns()).rejects.toBeInstanceOf(ReconnectNeeded);
  });
});

describe('onboarding', () => {
  it('import: POST /app/api/v1/onboarding/import {}, the PaceResult as it comes', async () => {
    reply(ONBOARDING.import);
    await expect(importRuns()).resolves.toEqual(ONBOARDING.import);
    expect(last()).toMatchObject({ path: '/app/api/v1/onboarding/import', method: 'POST', body: {}, headers: { 'Content-Type': 'application/json' } });
  });
  it('plan: POST /app/api/v1/onboarding/plan {answers, basis, goal, coach}, the Reveal as it comes', async () => {
    reply(ONBOARDING.reveal);
    const goal = { kind: 'race' as const, name: 'London Marathon', date: '2027-04-24', km: 42.195, target: '3:15' };
    await expect(makePlan(ONBOARDING.import, goal, false)).resolves.toEqual(ONBOARDING.reveal);
    expect(last()).toMatchObject({ path: '/app/api/v1/onboarding/plan', method: 'POST' });
    expect(last().body).toEqual({ answers: ONBOARDING.import.answers, basis: ONBOARDING.import.basis, goal, coach: false });
    // A fitness goal sends goal: null.
    reply(ONBOARDING.reveal_fit);
    await makePlan(ONBOARDING.questions, { kind: 'fit' }, true);
    expect(last().body).toEqual({ answers: ONBOARDING.questions.answers, basis: ONBOARDING.questions.basis, goal: null, coach: true });
  });
  it('a bad answer: 400 {error} in the server\'s words, not retried', async () => {
    reply({ error: 'Pick a race date after today.' }, 400);
    await expect(makePlan(ONBOARDING.import, { kind: 'fit' }, false)).rejects.toThrow('Pick a race date after today.');
    expect(calls).toHaveLength(1);
  });
});

describe('proposals', () => {
  it.each([
    [{ kind: 'easier' as const }],
    [{ kind: 'rest' as const }],
    [{ kind: 'swap' as const }],
    [{ kind: 'life' as const, reason: 'unwell' as const, since: '2026-11-27' }],
    [{ kind: 'trim' as const, week: '2026-11-30' }],
  ])('POST /app/api/v1/plan/propose %j, the Proposal as it comes', async (req) => {
    const p = fixtureProposal(req, false) ?? fixtureProposal({ kind: 'easier' }, false)!;
    reply(p);
    await expect(proposalSource(false)(req)).resolves.toEqual(p);
    expect(last()).toMatchObject({ path: '/app/api/v1/plan/propose', method: 'POST', body: req });
    await proposalSource(true)(req);
    expect(last().path).toBe('/app/api/v1/plan/propose?coach=1');
  });
});

describe('the watch', () => {
  const op = (over: Partial<WatchOp> = {}): WatchOp => ({
    id: 'p-easier@1:0', batch: 'p-easier@1', kind: 'add', sessionId: 'ob-2026-12-01', date: '2026-12-01', dayLabel: 'Tue 1', what: 'Easy 8 km',
    withWhat: null, before: null, after: null, state: 'sending', attempts: 0, nextAttemptAt: null, error: null, createdAt: 1, updatedAt: 1,
    sentAt: null, onWatchAt: null, ...over,
  });
  const t = serverTransport({ provider: 'Garmin', device: null, syncedAt: null });
  const workout = { schema: 'daash.workout.v1' as const, name: 'Easy 8 km', sport: 'running', steps: [{ type: 'interval', duration: { km: 8 } }] };

  it('ops: POST /app/api/v1/watch/ops {id, kind, session_id, date, workout}; {synced: false} is accepted', async () => {
    reply({ synced: false });
    await expect(t.send(op({ workout }))).resolves.toEqual({ synced: false });
    expect(last()).toMatchObject({ path: '/app/api/v1/watch/ops', method: 'POST' });
    expect(last().body).toEqual({ id: 'p-easier@1:0', kind: 'add', session_id: 'ob-2026-12-01', date: '2026-12-01', workout });
    // Without a workout (a move or a remove), none is sent.
    reply({ synced: true });
    await expect(t.send(op({ kind: 'remove', sessionId: 'g123' }))).resolves.toEqual({ synced: true });
    expect(last().body).toEqual({ id: 'p-easier@1:0', kind: 'remove', session_id: 'g123', date: '2026-12-01' });
  });
  it('ops: {refused} in words; 4xx {error} refused; 502 {watch_failed} is retried by the queue (offline)', async () => {
    reply({ refused: 'This change has expired. Start again from the plan.' });
    await expect(t.send(op())).rejects.toEqual(new SendFailure('refused', 'This change has expired. Start again from the plan.'));
    reply({ error: 'That workout is gone from Garmin Connect.' }, 400);
    await expect(t.send(op())).rejects.toMatchObject({ kind: 'refused', detail: 'That workout is gone from Garmin Connect.' });
    reply({ error: 'Garmin didn\'t answer.', watch_failed: true }, 502);
    await expect(t.send(op())).rejects.toMatchObject({ kind: 'offline' });
    reply({ error: 'x', code: 'reconnect_needed', provider: 'Garmin' }, 409);
    await expect(t.send(op())).rejects.toMatchObject({ kind: 'refused', detail: 'Garmin needs you to sign in again. Reconnect in You, then resend.' });
    // A write is never retried by the client itself.
    expect(calls).toHaveLength(4);
  });
  it('synced: POST /app/api/v1/watch/synced {ids}, the ids the watch has', async () => {
    reply({ synced: ['a@1:0'] });
    await expect(t.synced([op({ id: 'a@1:0' }), op({ id: 'a@1:1' })])).resolves.toEqual(['a@1:0']);
    expect(last()).toMatchObject({ path: '/app/api/v1/watch/synced', method: 'POST', body: { ids: ['a@1:0', 'a@1:1'] } });
  });
});

describe('connections changes', () => {
  it('priority {order} and keep-apart {pairs}, best effort', async () => {
    reply({ ok: true });
    await expect(sendChanges({ priority: ['garmin'], keptApart: [['a', 'b']] })).resolves.toBe(true);
    expect(calls.map((c) => [c.path, c.body])).toEqual([
      ['/app/api/v1/connections/priority', { order: ['garmin'] }],
      ['/app/api/v1/connections/keep-apart', { pairs: [['a', 'b']] }],
    ]);
    reply({ error: 'Not found' }, 404);
    await expect(sendChanges({ priority: ['garmin'] })).resolves.toBe(false);
  });
});
