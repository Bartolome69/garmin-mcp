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
import { localToday, localZone } from '../data/today';
import CONNECTIONS from '../features/connections/connections.fixture.json';
import { fetchConnections, sendChanges } from '../features/connections/source';
import { importRuns, makePlan, CASES as ONBOARDING } from '../features/onboarding/source';
import { PERSONA_PLAN } from '../testing/persona/plan';
import { planSource, weekSource } from '../features/plan/source';
import { fetchRemovalPreview, postRemovePlan, type RemovalPreview } from '../features/plan/removePlan';
import { progressSource } from '../features/progress/source';
import { activityListSource, runSource } from '../features/run/source';
import { analysedRuns } from '../features/sample/runs';
import { PERSONA_TODAY } from '../testing/persona/today';
import { todaySource } from '../features/today/source';
import { applyNot100, loadNot100, undoNot100, WatchFailed } from '../features/today/not100';
import { findSession, numbersOf as planNumbers, type PlanVM } from '../features/plan/model';
import { numbersOf as runNumbers, type RunResponse } from '../features/run/model';
import { numbersOf as todayNumbers, type TodayVM } from '../features/today/model';
import { fixtureProposal, proposalSource, sendProposal } from '../features/watch/proposals';
import { confirmOps, type WatchOp } from '../features/watch/queue';
import { SendFailure, serverTransport } from '../features/watch/transport';
import { parseFlags } from '../flags/flags';
import { coachText } from '../features/coach/lines';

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
    expect(last()).toMatchObject({ path: '/app/api/v1/today', method: 'GET', headers: { Authorization: 'Bearer tok', 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday() } });
    await todaySource(true)();
    expect(last().path).toBe('/app/api/v1/today?coach=1');
  });
  it('Plan: GET /app/api/v1/plan, the same full payload for everyone (no plus=1: Plus is gone), with ?coach=1 when the Coach is on', async () => {
    reply(PERSONA_PLAN);
    await expect(planSource(false)()).resolves.toEqual(PERSONA_PLAN);
    expect(last().path).toBe('/app/api/v1/plan');
    await planSource(true)();
    expect(last().path).toBe('/app/api/v1/plan?coach=1');
  });
  it('Progress: one read, GET /app/api/v1/progress, with ?coach=1 when the Coach is on; plan, runs and what is missing', async () => {
    reply({ today: '2027-01-22', plan: PERSONA_PLAN, runs: [{ id: '1', totalKm: 8, date: '2027-01-20' }], missing: ['runs'] });
    await expect(progressSource(false)()).resolves.toEqual({ plan: PERSONA_PLAN, runs: [{ id: '1', totalKm: 8, date: '2027-01-20' }], missing: ['runs'] });
    expect(calls.map((c) => c.path)).toEqual(['/app/api/v1/progress']);
    calls = [];
    await progressSource(true)();
    expect(calls.map((c) => c.path)).toEqual(['/app/api/v1/progress?coach=1']);
  });
  it('Progress on a server without that route (404) reads the plan and the runs, as it did; any other failure is a failure', async () => {
    reply({ error: 'Not found' }, 404);
    await expect(progressSource(false)()).rejects.toMatchObject({ status: 404 });
    expect(calls.map((c) => c.path)).toEqual(['/app/api/v1/progress', '/app/api/v1/plan', '/app/api/v1/runs']);
    calls = [];
    reply({ error: 'reconnect', code: 'reconnect_needed' }, 409);
    await expect(progressSource(false)()).rejects.toBeTruthy();
    expect(calls.map((c) => c.path)).toEqual(['/app/api/v1/progress']);
  });
  it('no request the app makes carries plus (the server ignores it; nothing asks for it any more)', async () => {
    reply(PERSONA_PLAN);
    await Promise.all([planSource(false)(), planSource(true)(), progressSource(false)(), progressSource(true)(),
      weekSource(false)('2027-03-01', 1), weekSource(true)('2027-03-01', 1)]);
    expect(calls.length).toBeGreaterThan(5);
    expect(calls.filter((c) => /[?&]plus\b/.test(c.path))).toEqual([]);
  });
  it('Plan weeks on demand: GET /app/api/v1/plan/week?start=&count= (&coach=1), the reply as it comes, with the same headers', async () => {
    const week = { today: '2027-01-22', currentWeek: '2027-01-18', requested: ['2027-03-01'], weeks: [{ start: '2027-03-01', number: 19, title: 'Week 19 of 26 · Peak', summary: '', days: [], status: 'ok' }] };
    reply(week);
    await expect(weekSource(false)('2027-03-01', 1)).resolves.toEqual(week);
    expect(last()).toMatchObject({ path: '/app/api/v1/plan/week?start=2027-03-01&count=1', method: 'GET', headers: { Authorization: 'Bearer tok', 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday() } });
    await weekSource(true)('2027-03-01', 3);
    expect(last().path).toBe('/app/api/v1/plan/week?start=2027-03-01&count=3&coach=1');
    // The window's own route is unchanged.
    await planSource(false)();
    expect(last().path).toBe('/app/api/v1/plan');
  });
  it('Plan weeks on demand: an older server answers 404, which is a failed week and not a retry; a server error is tried twice at most', async () => {
    reply({ error: 'Not found' }, 404);
    await expect(weekSource(false)('2027-03-01', 1)).rejects.toMatchObject({ status: 404, retryable: false });
    expect(calls).toHaveLength(1);
    calls = [];
    reply({}, 503);
    await expect(weekSource(false)('2027-03-01', 1)).rejects.toMatchObject({ status: 503 });
    expect(calls).toHaveLength(2);
  });
  it('a run: GET /app/api/v1/runs/{Garmin activity id}?detail=1, {id, detail} as it comes', async () => {
    const res = { id: '5002', detail: analysedRuns().sharpener_4x1km };
    reply(res);
    await expect(runSource('5002')()).resolves.toEqual(res);
    expect(last()).toMatchObject({ path: '/app/api/v1/runs/5002?detail=1&strength=1&ride=1', method: 'GET' });
    await runSource('a/b')();
    expect(last().path).toBe('/app/api/v1/runs/a%2Fb?detail=1&strength=1&ride=1');
    await runSource('5002', true)();
    expect(last().path).toBe('/app/api/v1/runs/5002?detail=1&strength=1&ride=1&coach=1');
  });
  it('a run from a server that does not know ?detail=1: the older shape as it comes, with no detail to draw', async () => {
    const older = { id: '5002', title: '6 × 800 m', when: 'Wed 25 Nov · 06:30', typeLabel: 'Intervals', type: 'intervals', totalKm: 11.2, duration: '57:04' };
    reply(older);
    const got = await runSource('5002')();
    expect(got).toEqual(older);
    expect(got.detail).toBeUndefined();
  });
  it('Activities: GET /app/api/v1/runs?sport=all, a bare array, newest first', async () => {
    const list = [{ id: '12345678901', when: 'Wed 25 Nov · 06:30', typeLabel: 'Intervals', type: 'intervals', title: '6 × 800 m', totalKm: 10.2, duration: '57:04' }];
    reply(list);
    await expect(activityListSource()()).resolves.toEqual(list);
    expect(last()).toMatchObject({ path: '/app/api/v1/runs?sport=all', method: 'GET' });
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
    // The Coach is on for every signed-in person: an answer without chat turns it on too.
    expect(parseFlags({}).coach_enabled).toBe(true);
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
  const workout = { schema: 'daash.workout.v1' as const, name: 'Easy 8 km', sport: 'running' as const, steps: [{ type: 'interval' as const, distance_meters: 8000, pace: ['5:39', '6:23'] as [string, string] }] };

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
  it('ops: a workout with a step missing something is refused in words, without a call', async () => {
    const before = calls.length;
    const broken = { ...workout, steps: [{ type: 'interval' as const, pace: ['5:39', '6:23'] as [string, string] }] };
    await expect(t.send(op({ workout: broken }))).rejects.toEqual(new SendFailure('refused', 'Set a length for the run.'));
    expect(calls.length).toBe(before);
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

// The server's Coach lines (garmin_mcp/coach_lines.py): one words-only field added to a payload
// that is otherwise finished. Absent with the Coach off; with it on, always there, a string or
// null (a timeout, the guard, the cap). Sources hand each through as it comes; every number in
// the payload is the same either way, and a screen draws the line only through coachText.
describe('the Coach\'s lines', () => {
  const TODAY_LINE = 'Sleep was 2h under your usual and HRV is below your range. The tempo is your only hard day left this week.';
  it('Today ?coach=1: readiness.coachLine, a string or null; nothing else in the payload changes', async () => {
    for (const coachLine of [TODAY_LINE, null]) {
      const on: TodayVM = { ...PERSONA_TODAY, readiness: { ...PERSONA_TODAY.readiness!, coachLine } };
      reply(on);
      const got = await todaySource(true)();
      expect(last().path).toBe('/app/api/v1/today?coach=1');
      expect(got).toEqual(on);
      expect(todayNumbers(got)).toEqual(todayNumbers(PERSONA_TODAY));
      const { coachLine: _line, ...rest } = got.readiness!;
      expect(rest).toEqual(PERSONA_TODAY.readiness);
    }
    expect('coachLine' in PERSONA_TODAY.readiness!).toBe(false);
    expect(coachText(TODAY_LINE)).toBe(TODAY_LINE);
    expect(coachText(null)).toBeNull();
  });
  it('Plan ?coach=1: detail.coachNote on each detailed session, a string or null; sub, km, meta and steps the same', async () => {
    let i = 0;
    const on: PlanVM = { ...PERSONA_PLAN, weeks: PERSONA_PLAN.weeks.map((w) => ({ ...w, days: w.days.map((d) => ({ ...d, sessions: d.sessions.map((s) =>
      (s.detail ? { ...s, detail: { ...s.detail, coachNote: i++ % 2 ? null : 'Short reps keep your speed ticking over while the volume builds.' } } : s)) })) })) };
    reply(on);
    const got = await planSource(true)();
    expect(last().path).toBe('/app/api/v1/plan?coach=1');
    expect(got).toEqual(on);
    expect(planNumbers(got)).toEqual(planNumbers(PERSONA_PLAN));
    const details = got.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions.map((s) => s.detail))).filter((d) => d != null);
    expect(details.length).toBeGreaterThan(1);
    expect(details.every((d) => d.coachNote === null || typeof d.coachNote === 'string')).toBe(true);
  });
  it('propose ?coach=1: coachNote at the top, a string or null; the rule and the disclaimer stay as they were', async () => {
    const plain = fixtureProposal({ kind: 'easier' }, false)!;
    for (const coachNote of ['An easy run today keeps the week’s rhythm. Tomorrow and Sunday stay as planned.', null]) {
      reply({ ...plain, coachNote });
      const got = await proposalSource(true)({ kind: 'easier' });
      expect(last().path).toBe('/app/api/v1/plan/propose?coach=1');
      expect(got.coachNote).toBe(coachNote);
      expect([got.rule, got.disclaimer, got.ops, got.load]).toEqual([plain.rule, plain.disclaimer, plain.ops, plain.load]);
    }
  });
  it('onboarding plan {coach: true}: the reveal\'s coachNote, a string or null; its numbers the same', async () => {
    for (const coachNote of ['Base is long because your weeks have been steady. Threshold work comes in with Build.', null]) {
      reply({ ...ONBOARDING.reveal, coachNote });
      const got = await makePlan(ONBOARDING.import, { kind: 'fit' }, true);
      expect((last().body as { coach: boolean }).coach).toBe(true);
      const { coachNote: note, ...rest } = got;
      expect(note).toBe(coachNote);
      expect(rest).toEqual(ONBOARDING.reveal);
    }
  });
  it('a run with the server\'s Coach on: detail.coach is the question, asked for with ?coach=1; the run\'s numbers the same', async () => {
    const detail = analysedRuns().sharpener_4x1km;
    const ask = { text: 'How did my run on Tue 1 Dec (Sharpener 4 × 1 km) go against the plan?', context: { activity_id: 5002, date: '2026-12-01' } };
    for (const coach of [ask, undefined]) {
      reply({ id: '5002', detail: coach ? { ...detail, coach } : detail });
      const got = await runSource('5002', !!coach)();
      expect(last().path).toBe(`/app/api/v1/runs/5002?detail=1&strength=1&ride=1${coach ? '&coach=1' : ''}`);
      expect(got.detail?.coach).toEqual(coach);
      expect(runNumbers(got)).toEqual(runNumbers({ id: '5002', detail } as RunResponse));
    }
  });
  it('a line the server should never send is still not drawn: the phone\'s guard drops it', () => {
    expect(coachText('Your legs felt heavy because your HRV dropped.')).toBeNull();
    expect(coachText('')).toBeNull();
  });
});

// Easier / Harder on a session (garmin_mcp/native.py): the server says which sessions it can
// re-step (detail.adjustable, with the plan's basis), and takes the device-built change as one
// confirmed replace with no workout: the server re-steps the targets itself, with the same engine.
describe('Easier / Harder', () => {
  const ADJUST_ID = /^adjust:([A-Za-z0-9._-]{1,80}):(-?[1-3])@\d+:0$/; // the server's ADJUST_ID, with the batch's @ms:0
  const sessions = PERSONA_PLAN.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions));
  const tempo = sessions.find((s) => s.id === '2026-12-02-intervals')!;

  it('Plan: detail.adjustable is the server\'s, per session, with the basis it re-steps from', async () => {
    const off = sessions.find((s) => s.detail && !s.detail.adjustable)!;
    reply(PERSONA_PLAN);
    const got = await planSource(false)();
    expect(got.basis).toEqual({ raceKm: 10, raceSeconds: 2610, raceDate: '2026-10-12' });
    expect(findSession(got, tempo.id)!.detail!.adjustable).toBe(true);
    expect(findSession(got, off.id)!.detail!.adjustable).toBe(false);
  });
  it.each([-1, 1, -3, 3])('step %i: POST /watch/ops {id: "adjust:<sid>:<step>@<ms>:0", kind: "replace", session_id, date}, no workout', async (step) => {
    const p = sendProposal(tempo, step, 'pace /km');
    expect(p).toMatchObject({ id: `adjust:${tempo.id}:${step}`, source: 'adjust', changesPlan: false });
    const [op] = confirmOps(p.ops, `${p.id}@1764230400000`, 1764230400000);
    reply({ synced: false });
    const t = serverTransport({ provider: 'Garmin', device: null, syncedAt: null });
    await expect(t.send(op)).resolves.toEqual({ synced: false });
    expect(last()).toMatchObject({ path: '/app/api/v1/watch/ops', method: 'POST' });
    expect(last().body).toEqual({ id: `adjust:${tempo.id}:${step}@1764230400000:0`, kind: 'replace', session_id: tempo.id, date: tempo.date });
    const m = ADJUST_ID.exec((last().body as { id: string }).id)!;
    expect([m[1], Number(m[2])]).toEqual([tempo.id, step]);
    // The new title is the server's name for the new version, word for word.
    expect(op.after!.title).toBe(`${tempo.title}, ${2 * Math.abs(step)}% ${step < 0 ? 'easier' : 'harder'}`);
  });
  it('a session with nothing to re-step: {refused} in the server\'s words, not retried', async () => {
    const [op] = confirmOps(sendProposal(tempo, -1).ops, `adjust:${tempo.id}:-1@1`, 1);
    reply({ refused: 'This session has no pace targets to change.' });
    const t = serverTransport({ provider: 'Garmin', device: null, syncedAt: null });
    await expect(t.send(op)).rejects.toEqual(new SendFailure('refused', 'This session has no pace targets to change.'));
    expect(calls).toHaveLength(1);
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

describe('Remove this plan', () => {
  const preview: RemovalPreview = { removable: true, reason: null, calendarSessions: 5, from: '2027-01-22', to: '2027-01-31',
    plannedSessions: 40, keptPast: 18, notFromDaash: 1 };
  it('what it would take off: GET /app/api/v1/plan/remove, signed in, the answer as it comes', async () => {
    reply(preview);
    await expect(fetchRemovalPreview()).resolves.toEqual(preview);
    expect(last()).toMatchObject({ path: '/app/api/v1/plan/remove', method: 'GET', body: undefined,
      headers: { Authorization: 'Bearer tok', 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday() } });
  });
  it('an older server answers 404: null (no Remove offered), never an error', async () => {
    reply({ error: 'Not available yet.' }, 404);
    await expect(fetchRemovalPreview()).resolves.toBeNull();
  });
  it('a preview the server fails is an error (the app then offers no Remove)', async () => {
    reply({ error: 'Garmin didn\'t answer just now. Try again in a moment.' }, 502);
    await expect(fetchRemovalPreview()).rejects.toMatchObject({ status: 502 });
  });
  it('removing: POST /app/api/v1/plan/remove {"confirm": "remove"}, once, never retried by the client', async () => {
    const done = { ...preview, removed: true, partial: false, failedSessions: 0, failedWorkouts: 0, message: 'Plan removed.' };
    reply(done);
    await expect(postRemovePlan()).resolves.toEqual(done);
    expect(last()).toMatchObject({ path: '/app/api/v1/plan/remove', method: 'POST', body: { confirm: 'remove' },
      headers: { Authorization: 'Bearer tok', 'Content-Type': 'application/json' } });
    calls = [];
    reply({ error: 'Daash couldn\'t load this just now. Try again in a moment.' }, 500);
    await expect(postRemovePlan()).rejects.toMatchObject({ status: 500 });
    expect(calls).toHaveLength(1);
  });
});

// Not feeling 100% (the web app's routes, ported to Today's card on 4 Dec 2026): the server words the choices and makes the change.
describe('Not feeling 100%', () => {
  const sheet = { date: '2026-12-06', name: 'Long run 12 km', schedule_id: 77, day: 'Sunday', title: 'Not feeling 100%?',
    sub: 'Busy, tired or a bit flat? Pick what fits. Nothing changes until you confirm.',
    options: [{ choice: 'lighter', label: 'Lighter run', said: "Sunday's 12 km becomes 9.6 km, at the same pace." }] };
  it('the choices: GET /app/api/not100/{day}?from=today&schedule_id=&prominent=1, signed in, the answer as it comes', async () => {
    reply(sheet);
    await expect(loadNot100('2026-12-06', 77, { prominent: true })).resolves.toEqual(sheet);
    expect(last()).toMatchObject({ path: '/app/api/not100/2026-12-06?from=today&schedule_id=77&prominent=1', method: 'GET',
      headers: { Authorization: 'Bearer tok', 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday(), 'X-Daash-Timezone': localZone() } });
  });
  it('the change: POST /app/api/not100/{day} {choice, schedule_id, days}, once; 502 {watch_failed} is WatchFailed, nothing changed', async () => {
    const done = { message: '3 sessions off for 3 days.', watch: [], watch_said: 'Removed from your watch.', undo: [{ put: { workout_id: 1, date: '2026-12-06' } }], sessions: 3 };
    reply(done);
    await expect(applyNot100('2026-12-06', { choice: 'days_off', schedule_id: 77, days: 3 })).resolves.toEqual(done);
    expect(last()).toMatchObject({ path: '/app/api/not100/2026-12-06', method: 'POST', body: { choice: 'days_off', schedule_id: 77, days: 3 },
      headers: { 'X-Daash-Today': localToday(), 'X-Daash-Timezone': localZone() } });
    calls = [];
    reply({ error: "Couldn't update your watch.", watch_failed: true, detail: 'Nothing changed. Try again in a moment.' }, 502);
    const err = await applyNot100('2026-12-06', { choice: 'lighter', schedule_id: 77 }).catch((e) => e);
    expect(err).toBeInstanceOf(WatchFailed);
    expect([err.message, err.detail]).toEqual(["Couldn't update your watch.", 'Nothing changed. Try again in a moment.']);
    expect(calls).toHaveLength(1);
    reply({ error: 'Already changed. Back to the original first.' }, 409);
    await expect(applyNot100('2026-12-06', { choice: 'lighter', schedule_id: 77 })).rejects.toMatchObject({ status: 409, message: 'Already changed. Back to the original first.' });
  });
  it('the phone sends its own date and its zone on all three, so the server works out the runner\'s day, not its own (Seoul at 07:00 is still yesterday in UTC)', async () => {
    expect(localZone()).toMatch(/^[A-Za-z_]+(\/[A-Za-z_+\-0-9]+)*$/);
    reply(sheet); await loadNot100('2026-12-06', 77, { from: 'session' });
    reply({ message: 'ok', watch: [], undo: [], sessions: 1 }); await applyNot100('2026-12-06', { choice: 'skip', schedule_id: 77 });
    reply({ message: 'Back as it was.' }); await undoNot100([]);
    for (const c of calls) expect(c.headers).toMatchObject({ 'X-Daash-Today': localToday(), 'X-Daash-Timezone': localZone() });
    expect(calls.map((c) => c.path.split('?')[0])).toEqual(['/app/api/not100/2026-12-06', '/app/api/not100/2026-12-06', '/app/api/not100-undo']);
  });
  it('Undo: POST /app/api/not100-undo {undo}, the steps the change answered with', async () => {
    reply({ message: 'Back as it was.', watch_said: 'Updated on your watch. Arrives at next sync.' });
    await expect(undoNot100([{ put: { workout_id: 1, date: '2026-12-06' } }])).resolves.toMatchObject({ message: 'Back as it was.' });
    expect(last()).toMatchObject({ path: '/app/api/not100-undo', method: 'POST', body: { undo: [{ put: { workout_id: 1, date: '2026-12-06' } }] } });
  });
});
