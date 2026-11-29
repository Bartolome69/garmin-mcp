// A fresh install of the preview APK, end to end against the live API's contract: a release
// build on the preview channel, nobody signed in, the real sources, API client, sign-in and
// watch transport, with only the network (fetch), the browser's auth session, the secure
// store and the device crypto standing in. Welcome → goal → Connect Garmin (Daash's sign-in,
// back with tokens) → the import → the plan → week 1 through the confirm sheet → landed → Today.
// Then Easier on a planned session, through the confirm sheet, to the one watch operation the
// server takes for it, and the session as the server has it afterwards.
import { afterAll, beforeAll, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { Stack } from 'expo-router';
import { act, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));
jest.mock('expo-crypto', () => ({
  CryptoDigestAlgorithm: { SHA256: 'SHA-256' },
  CryptoEncoding: { BASE64: 'base64', HEX: 'hex' },
  getRandomBytes: (n: number) => new Uint8Array((require('crypto') as typeof import('crypto')).randomBytes(n)),
  digestStringAsync: async (_a: string, data: string) => (require('crypto') as typeof import('crypto')).createHash('sha256').update(data).digest('base64'),
}));
// The browser: Daash's /authorize, then Garmin's sign-in, then back to the app with a code.
const mockAuthorized: string[] = [];
jest.mock('expo-web-browser', () => ({
  openAuthSessionAsync: async (url: string, redirect: string) => {
    mockAuthorized.push(url);
    const state = /[?&]state=([^&]+)/.exec(url)?.[1] ?? '';
    return { type: 'success', url: `${redirect}?code=live-code&state=${state}` };
  },
}));
const mockAsk = jest.fn(async () => 'granted' as const);
jest.mock('./features/onboarding/notify', () => ({ askNotifications: () => mockAsk() }));

import Index from './app/index';
import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import CrewIndex from './app/(tabs)/crew/index';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import PlanSession from './app/(tabs)/plan/session/[id]';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import YouLayout from './app/(tabs)/you/_layout';
import YouIndex from './app/(tabs)/you/index';
import OnboardingLayout from './app/onboarding/_layout';
import OnboardingGoal from './app/onboarding/goal';
import OnboardingIndex from './app/onboarding/index';
import OnboardingLanded from './app/onboarding/landed';
import OnboardingPaces from './app/onboarding/paces';
import OnboardingQuestions from './app/onboarding/questions';
import OnboardingResult from './app/onboarding/result';
import OnboardingReveal from './app/onboarding/reveal';
import OnboardingTry from './app/onboarding/try';
import WatchConfirm from './app/watch/confirm';
import { API_BASE, clientConfig } from './api/client';
import { forgetTokenCache } from './api/tokens';
import { resolveSampleData, setChannelForTests, setDevBuildForTests, setSampleDataForTests } from './data/sample';
import { DbContext } from './db/DbContext';
import { kv } from './db/kv';
import { migratedNodeDb } from './db/testing/nodeDb';
import type { Db } from './db/types';
import { ONBOARDED_KEY } from './features/onboarding/OnboardingProvider';
import { localToday } from './features/onboarding/model';
import { paces } from './domain/paces';
import type { PlanSession as PlanRow, PlanVM, StepItem } from './features/plan/model';
import { CASES } from './features/onboarding/source';
import { PERSONA_PLAN } from './features/plan/fixture';
import { PERSONA_TODAY } from './features/today/fixture';
import { memoryStore } from './features/watch/store';
import { serverTransport } from './features/watch/transport';
import { useWatch, WatchProvider, type WatchContext } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';

type Call = { method: string; path: string; auth: string | undefined; body: string | undefined };
let calls: Call[] = [];
type Server = { importAnswer: unknown; planAnswer: unknown; plan: PlanVM; adjusted: unknown[]; refuseAdjust: string | null;
  /** The plan the server answers with lags behind a change it took (not caught up yet). */
  lagPlan: boolean; /** A /watch/ops call that hasn't answered yet: the op stays sending. */ holdOps: boolean };
const fresh = (): Server => ({ importAnswer: CASES.import, planAnswer: CASES.reveal, plan: PERSONA_PLAN, adjusted: [], refuseAdjust: null,
  lagPlan: false, holdOps: false });
let server: Server = fresh();
/** /watch/ops calls held unanswered (holdOps), to answer when the test says. */
let held: Array<() => void> = [];

// The server's Easier / Harder (garmin_mcp/native.py): only an adjust:<sid>:<step> replace for that
// session, on its day, step ±1 to ±3, with no workout (the server re-steps the targets itself), for
// a session it said was adjustable. It answers {synced: false}, and its next plan has the new
// version under a new id, named as the app named it, with the re-stepped targets, not adjustable.
const ADJUST_ID = /^adjust:([A-Za-z0-9._-]{1,80}):(-?[1-3])$/;
const sessionsOf = (vm: PlanVM) => vm.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions));
function adjustOp(body: { id: string; kind: string; session_id: string; date: string; workout?: unknown }) {
  const m = ADJUST_ID.exec(body.id.split('@')[0]);
  const s = sessionsOf(server.plan).find((x) => x.id === body.session_id);
  if (!m || m[1] !== body.session_id || body.kind !== 'replace' || 'workout' in body || !s || s.date !== body.date) {
    return { refused: 'That change isn’t one Daash can send.' };
  }
  if (server.refuseAdjust || !s.detail?.adjustable) return { refused: server.refuseAdjust ?? 'This session has no pace targets to change.' };
  const step = Number(m[2]);
  const zn = paces(server.plan.basis!.raceKm, server.plan.basis!.raceSeconds, { step }).zones;
  const restep = (items: StepItem[]): StepItem[] => items.map((it) => (it.kind === 'repeat' ? { ...it, steps: restep(it.steps) as typeof it.steps }
    : it.target.kind === 'pace' && it.target.zone ? { ...it, target: { ...it.target, range: zn[it.target.zone] } } : it));
  const made: PlanRow = { ...s, id: 'g9001', title: `${s.title}, ${2 * Math.abs(step)}% ${step < 0 ? 'easier' : 'harder'}`,
    watch: { state: 'changed_pending_sync', at: null }, detail: { ...s.detail, steps: restep(s.detail.steps), adjustable: false } };
  server.adjusted.push(body);
  if (server.lagPlan) return { synced: false };
  server.plan = { ...server.plan, weeks: server.plan.weeks.map((w) => ({ ...w, days: w.days.map((d) => ({ ...d,
    sessions: d.sessions.map((x) => (x.id === s.id ? made : x)) })) })) };
  return { synced: false };
}
const TOKENS = { access_token: 'live-access', token_type: 'Bearer', expires_in: 3600, refresh_token: 'live-refresh', scope: 'garmin' };

/** The live API, as the contract has it: everything under /app/api needs the bearer token /token issued. */
function liveApi(url: string, init: RequestInit = {}) {
  const method = init.method ?? 'GET';
  const path = url.replace(API_BASE, '').split('?')[0];
  const headers = (init.headers ?? {}) as Record<string, string>;
  calls.push({ method, path, auth: headers.Authorization, body: init.body as string | undefined });
  const json = (body: unknown, status = 200) => Promise.resolve({ status, ok: status < 400, json: async () => body } as Response);
  if (path === '/token') {
    const form = String(init.body);
    if (/grant_type=authorization_code/.test(form) && /code=live-code/.test(form) && /code_verifier=[A-Za-z0-9_-]{43}/.test(form)) return json(TOKENS);
    return json({ error: 'invalid_grant' }, 400);
  }
  if (path.startsWith('/app/api/') && headers.Authorization !== 'Bearer live-access') return json({ error: 'Sign in' }, 401);
  if (method === 'POST' && path === '/app/api/v1/onboarding/import') return json(server.importAnswer);
  if (method === 'POST' && path === '/app/api/v1/onboarding/plan') return json(server.planAnswer);
  if (method === 'POST' && path === '/app/api/v1/watch/ops') {
    const body = JSON.parse(String(init.body));
    if (server.holdOps) return new Promise<Response>((done) => { held.push(() => { done(json(adjustOp(body))); }); });
    return json(String(body.id).startsWith('adjust:') ? adjustOp(body) : { synced: false });
  }
  if (method === 'POST' && path === '/app/api/v1/watch/synced') return json({ synced: JSON.parse(String(init.body)).ids });
  if (method === 'GET' && path === '/app/api/v1/today') return json(PERSONA_TODAY);
  if (method === 'GET' && path === '/app/api/v1/plan') return json(server.plan);
  if (method === 'GET' && path === '/app/api/features') return json({});
  return json({ error: 'Not found' }, 404);
}

let queue: WatchContext | null = null;
function Probe() { queue = useWatch(); return null; }

function app(db: Db) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <DbContext.Provider value={db}>
      <ThemeProvider initial="dark">
        <FlagsProvider initial={DEFAULT_FLAGS}>
          <WatchProvider transport={serverTransport({ provider: 'Garmin', device: null, syncedAt: null })} store={memoryStore()} auto={false} pollEveryMs={0}>
            <Probe />
            {children ?? <Stack screenOptions={{ headerShown: false }} />}
          </WatchProvider>
        </FlagsProvider>
      </ThemeProvider>
    </DbContext.Provider>
  );
  return {
    _layout: () => <Root />,
    index: Index,
    'onboarding/_layout': OnboardingLayout, 'onboarding/index': OnboardingIndex, 'onboarding/try': OnboardingTry,
    'onboarding/goal': OnboardingGoal, 'onboarding/paces': OnboardingPaces, 'onboarding/questions': OnboardingQuestions,
    'onboarding/result': OnboardingResult, 'onboarding/reveal': OnboardingReveal, 'onboarding/landed': OnboardingLanded,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout, '(tabs)/today/index': TodayIndex,
    '(tabs)/plan/_layout': PlanLayout, '(tabs)/plan/index': PlanIndex, '(tabs)/plan/session/[id]': PlanSession,
    '(tabs)/coach/index': CoachIndex, '(tabs)/crew/index': CrewIndex,
    '(tabs)/you/_layout': YouLayout, '(tabs)/you/index': YouIndex,
    'watch/confirm': WatchConfirm,
  };
}

const press = async (testID: string) => { await fireEvent.press(await screen.findByTestId(testID)); };
const type = async (testID: string, text: string) => { await fireEvent.changeText(await screen.findByTestId(testID), text); };
const pump = async () => { await act(async () => { await queue!.pump(); }); };
const RACE_DAY = localToday(new Date(Date.now() + 150 * 86_400_000));
const WEEK = CASES.reveal.week1;
const api = (path: string) => calls.filter((c) => c.path === path);

let db: Db;
beforeAll(() => { setDevBuildForTests(false); setChannelForTests('preview'); setSampleDataForTests(null); });
afterAll(() => { setDevBuildForTests(null); setChannelForTests(undefined); });
beforeEach(async () => {
  mockStore.clear();
  forgetTokenCache();
  mockAuthorized.length = 0;
  mockAsk.mockClear();
  calls = [];
  server = fresh();
  clientConfig.sleep = async () => {};
  (globalThis as { fetch: unknown }).fetch = jest.fn(liveApi);
  db = await migratedNodeDb();
  expect(await resolveSampleData()).toBe(false);
});

describe('a fresh preview install against the live API', () => {
  it('welcome → goal → Connect Garmin signs in → import → plan → week 1 confirmed → on the watch → Today', async () => {
    await renderRouter(app(db), { initialUrl: '/' });

    // The new-runner flow, not sample data.
    expect(await screen.findByTestId('welcome')).toBeTruthy();
    expect(screen.queryByTestId('sample-data')).toBeNull();
    await press('button-Set up my plan');

    // Step 1: the goal.
    await screen.findByTestId('ob-goal');
    await type('race-name', 'London Marathon');
    await type('race-date', RACE_DAY);
    await type('race-target', '3:15');
    await press('button-Continue');

    // Step 2: not connected yet, so Connect Garmin signs in first (no request without a token).
    await screen.findByTestId('ob-paces');
    expect(calls).toHaveLength(0);
    await press('button-Connect Garmin');

    // Daash's sign-in in the browser, for the app's client, back to daash://; then the code for tokens.
    expect(await screen.findByTestId('ob-result')).toBeTruthy();
    expect(mockAuthorized).toHaveLength(1);
    expect(mockAuthorized[0]).toMatch(new RegExp(`^${API_BASE.replace(/\./g, '\\.')}/authorize\\?response_type=code&client_id=daash-app&redirect_uri=daash%3A%2F%2Foauth%2Fcallback&`));
    expect(api('/token')).toHaveLength(1);
    expect(mockStore.get('daash.access')).toBe('live-access');
    expect(mockStore.get('daash.refresh')).toBe('live-refresh');
    expect(mockStore.has('daash.pkce')).toBe(false);
    // Then the import, signed in, without another tap.
    expect(api('/app/api/v1/onboarding/import')).toEqual([{ method: 'POST', path: '/app/api/v1/onboarding/import', auth: 'Bearer live-access', body: '{}' }]);
    expect(screen.getByText('Found 56 runs since September')).toBeTruthy();
    await press('button-Looks right');

    // The reveal: the server's plan from the answers and the goal. Nothing written to Garmin.
    expect(await screen.findByTestId('ob-reveal')).toBeTruthy();
    const [plan] = api('/app/api/v1/onboarding/plan');
    expect(JSON.parse(plan.body!)).toEqual({
      answers: CASES.import.answers, basis: CASES.import.basis, coach: false,
      goal: { kind: 'race', name: 'London Marathon', date: RACE_DAY, km: 42.195, target: '3:15' },
    });
    expect(api('/app/api/v1/watch/ops')).toHaveLength(0);
    await press('button-Send week 1 to my watch');

    // Only through the confirm sheet.
    const sheet = within(await screen.findByTestId('confirm-sheet'));
    expect(sheet.getByText(`${WEEK.length} changes on your watch`)).toBeTruthy();
    expect(api('/app/api/v1/watch/ops')).toHaveLength(0);
    await fireEvent.press(sheet.getByTestId(`button-Confirm and send ${WEEK.length} changes`));
    expect(await screen.findByTestId('landed-waiting')).toBeTruthy();

    // The queue sends each confirmed op to the server, with the workout the reveal issued.
    await pump();
    const ops = api('/app/api/v1/watch/ops').map((c) => JSON.parse(c.body!));
    expect(ops.map((o) => [o.kind, o.session_id, o.date])).toEqual(WEEK.map((s) => ['add', s.id, s.date]));
    expect(ops.map((o) => o.workout)).toEqual(WEEK.map((s) => s.workout));
    expect(new Set(ops.map((o) => o.id)).size).toBe(WEEK.length);
    expect(api('/app/api/v1/watch/ops').every((c) => c.auth === 'Bearer live-access')).toBe(true);

    // The watch synced: the first workout landed, then the one notification ask, then Today.
    await pump();
    expect(api('/app/api/v1/watch/synced').length).toBeGreaterThan(0);
    expect(await screen.findByTestId('success-check')).toBeTruthy();
    await press('button-Not now');
    expect(await screen.findByTestId('today')).toBeTruthy();
    expect(await kv(db).get(ONBOARDED_KEY)).toBe(true);
    expect(api('/app/api/v1/today').every((c) => c.auth === 'Bearer live-access')).toBe(true);
    expect(screen.queryByTestId('sample-data')).toBeNull();
  });

  it('the four questions, then the plan: Connect Garmin at the reveal signs in and makes it', async () => {
    server.planAnswer = CASES.reveal_questions;
    await renderRouter(app(db), { initialUrl: '/onboarding/goal' });
    await screen.findByTestId('ob-goal');
    await press('goal-fit');
    await press('button-Continue');
    await press('questions');
    for (const id of ['exp-regular', 'days-4', 'weekly-30to50']) await press(id);
    await press('button-Continue');
    await press('button-Looks right');
    // Signed out: no request was made; the reveal says to connect.
    expect(await screen.findByText('Connect Garmin to make your plan')).toBeTruthy();
    expect(api('/app/api/v1/onboarding/plan')).toHaveLength(0);
    await press('button-Connect Garmin');
    expect(await screen.findByTestId('ob-reveal')).toBeTruthy();
    expect(api('/token')).toHaveLength(1);
    const [plan] = api('/app/api/v1/onboarding/plan');
    expect(plan.auth).toBe('Bearer live-access');
    expect(JSON.parse(plan.body!).goal).toBeNull();
  });

  it('a missing endpoint shows the honest error, never sample numbers', async () => {
    mockStore.set('daash.access', 'live-access');
    forgetTokenCache();
    server.importAnswer = undefined;
    (globalThis as { fetch: unknown }).fetch = jest.fn((url: string, init: RequestInit = {}) =>
      (url.includes('/onboarding/import') ? Promise.resolve({ status: 404, ok: false, json: async () => ({ error: 'Not found' }) } as Response) : liveApi(url, init)));
    await renderRouter(app(db), { initialUrl: '/onboarding/paces' });
    await press('button-Import my runs');
    expect((await screen.findByTestId('import-problem')).props.accessibilityLabel).toBe('Couldn’t read your runs just now. Try again, or answer 4 questions instead.');
    expect(screen.queryByTestId('ob-result')).toBeNull();
  });
});

describe('Easier on a session, against the live API', () => {
  const SID = '2026-12-02-intervals';
  const signedIn = () => { mockStore.set('daash.access', 'live-access'); forgetTokenCache(); };
  const ops = () => api('/app/api/v1/watch/ops').map((c) => JSON.parse(c.body!));
  const openSession = async () => {
    await renderRouter(app(db), { initialUrl: `/plan/session/${SID}` });
    expect(await screen.findByText('10 × 400 m')).toBeTruthy();
  };

  it('Easier → Send to watch → the confirm sheet → one adjust replace, no workout → the server\'s new version', async () => {
    signedIn();
    await openSession();
    // The server said this session can be re-stepped, from the plan's basis.
    expect(screen.getByTestId('adjust')).toBeTruthy();
    expect(screen.getByText('Based on your 10K of 43:30 (12 Oct)')).toBeTruthy();
    expect(within(screen.getByTestId('repeat')).getByText('4:03–4:10')).toBeTruthy();

    // Easier: the shared engine re-steps the targets on the phone. Nothing is sent.
    await press('button-Easier');
    expect(screen.getByText('Based on your 10K of 43:30 (12 Oct) · Easier by 2%')).toBeTruthy();
    expect(within(screen.getByTestId('repeat')).getByText('4:08–4:15')).toBeTruthy();
    await press('button-Send to watch');

    // Only through the confirm sheet.
    const sheet = within(await screen.findByTestId('confirm-sheet'));
    expect(sheet.getByText('pace /km, 2% easier')).toBeTruthy();
    expect(sheet.getByText('the version on your watch')).toBeTruthy();
    expect(ops()).toHaveLength(0);
    await fireEvent.press(sheet.getByTestId('button-Confirm and send'));
    await pump();

    // Exactly the one operation the server takes for it: a replace on that session's day, no workout.
    expect(ops()).toHaveLength(1);
    const [op] = ops();
    expect(op).toEqual({ id: expect.stringMatching(new RegExp(`^adjust:${SID}:-1@\\d+:0$`)), kind: 'replace', session_id: SID, date: '2026-12-02' });
    expect('workout' in op).toBe(false);
    expect(api('/app/api/v1/watch/ops')[0].auth).toBe('Bearer live-access');
    expect(server.adjusted).toHaveLength(1);
    // New targets, not something new on the watch: no "Remove from watch" offer for it.
    expect(queue!.toast).toBeNull();

    // The plan is asked again, and the screen follows the session to its new version: the
    // server's re-stepped targets, its name for it, and no Easier / Harder on a stepped copy.
    expect(await screen.findByText('10 × 400 m, 2% easier')).toBeTruthy();
    expect(api('/app/api/v1/plan').length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByTestId('session-missing')).toBeNull();
    expect(screen.queryByTestId('adjust')).toBeNull();
    expect(within(screen.getByTestId('repeat')).getByText('4:08–4:15')).toBeTruthy();
    // A second send would be a new change, never the same one again.
    expect(ops()).toHaveLength(1);
  });

  it.each([
    ['the session isn\'t adjustable', { ...PERSONA_PLAN, weeks: PERSONA_PLAN.weeks.map((w) => ({ ...w, days: w.days.map((d) => ({ ...d,
      sessions: d.sessions.map((s) => (s.id === SID && s.detail ? { ...s, detail: { ...s.detail, adjustable: false } } : s)) })) })) }],
    ['the plan has no basis to step from', { ...PERSONA_PLAN, basis: null }],
  ])('no Easier / Harder where %s', async (_why, plan) => {
    signedIn();
    server.plan = plan;
    await openSession();
    expect(screen.queryByTestId('adjust')).toBeNull();
    expect(screen.queryByTestId('button-Easier')).toBeNull();
    expect(screen.queryByTestId('button-Harder')).toBeNull();
  });

  it('the server refuses it in words: shown on the session, not retried, nothing else sent', async () => {
    signedIn();
    server.refuseAdjust = 'This session has no pace targets to change.';
    await openSession();
    await press('button-Harder');
    await press('button-Send to watch');
    await fireEvent.press(within(await screen.findByTestId('confirm-sheet')).getByTestId('button-Confirm and send'));
    await pump();
    expect(ops().map((o) => o.id)).toEqual([expect.stringMatching(new RegExp(`^adjust:${SID}:1@\\d+:0$`))]);
    expect(await screen.findByText('Not sent. Garmin said no: This session has no pace targets to change.')).toBeTruthy();
    expect(screen.getByText('Nothing changed on your watch.')).toBeTruthy();
    await pump();
    expect(ops()).toHaveLength(1);
    expect(server.adjusted).toHaveLength(0);
    // A refusal ends that change: Easier / Harder are there again.
    expect(screen.getByTestId('adjust')).toBeTruthy();
  });

  it.each([
    ['while the first is still sending', { holdOps: true }],
    ['once it went through, before the plan has the new version', { lagPlan: true }],
  ])('one Easier / Harder at a time: no second one %s', async (_why, how) => {
    signedIn();
    held = [];
    Object.assign(server, how);
    await openSession();
    await press('button-Easier');
    await press('button-Send to watch');
    await fireEvent.press(within(await screen.findByTestId('confirm-sheet')).getByTestId('button-Confirm and send'));
    // Held: the queue's send is under way and Garmin hasn't answered.
    let sending: Promise<void> | null = null;
    if (server.holdOps) { sending = queue!.pump(); await act(async () => { for (let i = 0; i < 50; i++) await Promise.resolve(); }); }
    else await pump();
    expect(held).toHaveLength(server.holdOps ? 1 : 0);
    // Still the old session on screen, and nothing to step or send again.
    expect(await screen.findByText('10 × 400 m')).toBeTruthy();
    expect(screen.queryByTestId('adjust')).toBeNull();
    expect(screen.queryByTestId('button-Easier')).toBeNull();
    expect(screen.queryByTestId('button-Harder')).toBeNull();
    expect(screen.queryByTestId('button-Send changes')).toBeNull();
    if (sending) {
      expect(screen.getByText(/^Sending to /)).toBeTruthy();
      // Garmin answers the one change.
      await act(async () => { held.forEach((f) => f()); await sending; });
    }
    await pump();
    expect(server.adjusted).toHaveLength(1);
    expect(api('/app/api/v1/watch/ops').filter((c) => JSON.parse(c.body!).id.startsWith('adjust:'))).toHaveLength(1);
  });
});
