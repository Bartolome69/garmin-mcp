// A fresh install of the preview APK, end to end against the live API's contract: a release
// build on the preview channel, nobody signed in, the real sources, API client, sign-in and
// watch transport, with only the network (fetch), the browser's auth session, the secure
// store and the device crypto standing in. Welcome → goal → Connect Garmin (Daash's sign-in,
// back with tokens) → the import → the plan → week 1 through the confirm sheet → landed → Today.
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
let server: { importAnswer: unknown; planAnswer: unknown } = { importAnswer: CASES.import, planAnswer: CASES.reveal };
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
  if (method === 'POST' && path === '/app/api/v1/watch/ops') return json({ synced: false });
  if (method === 'POST' && path === '/app/api/v1/watch/synced') return json({ synced: JSON.parse(String(init.body)).ids });
  if (method === 'GET' && path === '/app/api/v1/today') return json(PERSONA_TODAY);
  if (method === 'GET' && path === '/app/api/v1/plan') return json(PERSONA_PLAN);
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
    '(tabs)/plan/_layout': PlanLayout, '(tabs)/plan/index': PlanIndex,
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
  server = { importAnswer: CASES.import, planAnswer: CASES.reveal };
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
