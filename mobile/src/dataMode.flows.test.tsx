// One switch for sample data (data/sample.ts), end to end. A phone in sample mode (a
// development build or Expo Go with nobody signed in) signs in: from that moment every screen is
// the runner's own. Nothing of the sample is left anywhere: no screen, no "Sample data" badge, no
// cache entry under any key, no Coach thread, no stand-in Garmin; an endpoint that can't answer
// shows its own error and never the sample. Signing out turns the sample back on, and none of the
// runner's own data stays on the phone.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { Stack } from 'expo-router';
import { act, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import YouLayout from './app/(tabs)/you/_layout';
import YouActivities from './app/(tabs)/you/activities';
import YouConnections from './app/(tabs)/you/connections';
import YouIndex from './app/(tabs)/you/index';
import { API_BASE, clientConfig } from './api/client';
import { signOut } from './api/session';
import { forgetTokenCache, setTokens } from './api/tokens';
import { sampleData, setSampleDataForTests } from './data/sample';
import { localToday } from './data/today';
import { DbContext } from './db/DbContext';
import { migratedNodeDb } from './db/testing/nodeDb';
import type { Db } from './db/types';
import { defaultCoachApi } from './features/coach/source';
import { FakeCoach } from './features/coach/fake';
import { sampleRace } from './features/sample/race';
import { defaultTransport, WatchProvider } from './features/watch/WatchProvider';
import { FakeGarmin } from './features/watch/transport';
import { EntitlementsProvider } from './features/plus/EntitlementsProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { AppFrame, SessionGate } from './ui/SessionGate';
import { selectPlanTab } from './testing/screens';
import { PERSONA_PLAN } from './testing/persona/plan';
import { PERSONA_TODAY } from './testing/persona/today';

// -- the runner's own account, as the server answers for it --------------------------------------

const RACE = 'Berlin Marathon';
const REAL_TODAY = { ...PERSONA_TODAY, title: 'Berlin Marathon in 60 days', kicker: ['Fri 27 Nov', 'Week 9 of 16'],
  plan: { id: 'real', name: RACE, raceDate: '2027-01-26', raceDay: 'Tue 26 Jan', start: '2026-10-05', startLabel: 'Mon 5 Oct', weeks: 16, currentWeek: 9,
    phases: [{ name: 'Base', from: 1, to: 8, starts: '2026-10-05' }, { name: 'Build', from: 9, to: 16, starts: '2026-11-30' }],
    startKm: 31, peakKm: 52, peakWeek: 14, predicted: '3:42', predictedSeconds: 13320, target: '3:40', targetSeconds: 13200, basis: 'From your 10K of 49:30' } };
const REAL_PLAN = { ...PERSONA_PLAN,
  block: { ...PERSONA_PLAN.block!, title: '16 weeks to Berlin Marathon', raceDate: 'Tue 26 Jan', totalWeeks: 16, currentWeek: 9, now: 'Week 9 of 16 · 44 km', peak: 'Peak week 14 · 52 km' },
  trends: { ...PERSONA_PLAN.trends, prediction: { race: RACE, today: '3:42', target: '3:40', basis: 'From your 10K of 49:30' } },
  plan: REAL_TODAY.plan };
const REAL_RUNS = [{ id: 'g-real-1', when: 'Thu 26 Nov · 18:05', typeLabel: 'Easy', type: 'easy', title: 'Real easy run', totalKm: 7.3, duration: '41:00' }];
const REAL_CONNECTIONS = { providers: [{ key: 'garmin', name: 'Garmin', route: 'direct', state: 'live', status: 'Connected to Garmin · Forerunner 55', caps: [], reads: 'Activities', reconnectUrl: null }],
  priority: ['garmin'], activities: [], keptApart: [], merges: [] };

type Call = { method: string; path: string; auth: string | undefined };
let calls: Call[] = [];
let broken: string[] = [];

function server(url: string, init: RequestInit = {}) {
  const path = url.replace(API_BASE, '').split('?')[0];
  const headers = (init.headers ?? {}) as Record<string, string>;
  calls.push({ method: init.method ?? 'GET', path, auth: headers.Authorization });
  const json = (body: unknown, status = 200) => Promise.resolve({ status, ok: status < 400, json: async () => body } as Response);
  if (broken.includes(path)) return json({ error: 'Something went wrong' }, 500);
  if (path === '/app/api/features') return json({ chat: true });
  if (path === '/app/api/v1/today') return json(REAL_TODAY);
  if (path === '/app/api/v1/plan') return json(REAL_PLAN);
  if (path === '/app/api/v1/runs') return json(REAL_RUNS);
  if (path === '/app/api/v1/connections') return json(REAL_CONNECTIONS);
  if (path === '/app/api/chat') return json({ messages: [{ id: 1, role: 'user', text: 'My own question', status: 'sent', at: Math.floor(Date.now() / 1000) }], starters: [] });
  return json({ error: 'Not found' }, 404);
}

function routes(db: Db) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <DbContext.Provider value={db}>
      <ThemeProvider initial="dark">
        <SessionGate>
          <FlagsProvider initial={DEFAULT_FLAGS}>
            <EntitlementsProvider>
              <WatchProvider auto={false} pollEveryMs={0}>
                <AppFrame>{children ?? <Stack screenOptions={{ headerShown: false }} />}</AppFrame>
              </WatchProvider>
            </EntitlementsProvider>
          </FlagsProvider>
        </SessionGate>
      </ThemeProvider>
    </DbContext.Provider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout, '(tabs)/today/index': TodayIndex,
    '(tabs)/plan/_layout': PlanLayout, '(tabs)/plan/index': PlanIndex,
    '(tabs)/coach/index': CoachIndex,
    '(tabs)/you/_layout': YouLayout, '(tabs)/you/index': YouIndex, '(tabs)/you/connections': YouConnections, '(tabs)/you/activities': YouActivities,
  };
}

const kvRows = async (db: Db) => (await db.all<{ key: string; value: string }>('SELECT key, value FROM kv')).filter((r) => r.key !== 'appearance' && r.key !== 'cache.schema');
/** Every word and label on the screen (the rendered tree itself is circular, so it is walked). */
function words(node: unknown, out: string[] = []): string[] {
  if (node == null) return out;
  if (typeof node === 'string') { out.push(node); return out; }
  if (Array.isArray(node)) { node.forEach((n) => words(n, out)); return out; }
  const n = node as { props?: Record<string, unknown>; children?: unknown };
  for (const k of ['accessibilityLabel', 'testID']) if (typeof n.props?.[k] === 'string') out.push(n.props[k] as string);
  return words(n.children, out);
}
const tree = () => words(screen.toJSON()).join('\n');
const signIn = () => act(async () => { await setTokens({ access_token: 'real-access', refresh_token: 'real-refresh', expires_in: 3600 }); });

// Everything the sample says that no real runner's account does.
const SAMPLE_MARKERS = ['London Marathon', 'Sample data', 'sample-banner', 'Found 56 runs'];

let db: Db;
const realFetch = global.fetch;
const retries = clientConfig.retryDelaysMs;
beforeEach(async () => {
  clientConfig.retryDelaysMs = [];
  mockStore.clear();
  forgetTokenCache();
  setSampleDataForTests(null);
  calls = [];
  broken = [];
  db = await migratedNodeDb();
  global.fetch = jest.fn(async (url: unknown, init?: RequestInit) => server(String(url), init)) as unknown as typeof fetch;
});
afterEach(() => { global.fetch = realFetch; clientConfig.retryDelaysMs = retries; setSampleDataForTests(null); forgetTokenCache(); });

describe('a phone showing the sample signs in', () => {
  it('replaces all of it: no sample number, cache entry or badge on any tab, then error states rather than the sample', async () => {
    expect(sampleData()).toBe(true);
    // Plan is the tab in front (Plan's own controls take no touches while another tab is); every tab is drawn.
    await renderRouter(routes(db), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await screen.findByTestId('today');

    // While it shows: the sample, dated from the device, with its badge, written nowhere on the phone.
    expect(screen.getByTestId('sample-banner')).toBeTruthy();
    expect(tree()).toContain(sampleRace(localToday()).name);
    await selectPlanTab('Block');
    expect(await screen.findByTestId('block')).toBeTruthy();
    expect(await kvRows(db)).toEqual([]);
    expect(defaultCoachApi()).toBeInstanceOf(FakeCoach);
    expect(defaultTransport()).toBeInstanceOf(FakeGarmin);
    expect(calls).toEqual([]);

    // Signs in: the mode turns off at once, and every tab asks the server.
    await signIn();
    expect(sampleData()).toBe(false);
    await waitFor(() => expect(tree()).toContain('Berlin Marathon in 60 days'));
    await waitFor(() => expect(screen.queryByTestId('sample-banner')).toBeNull());
    expect(screen.queryAllByTestId('sample-data')).toEqual([]);
    await selectPlanTab('Block');
    await waitFor(() => expect(tree()).toContain('16 weeks to Berlin Marathon'));
    for (const tab of ['Block', 'Trends', 'Week'] as const) {
      await selectPlanTab(tab);
      for (const marker of SAMPLE_MARKERS) expect(tree()).not.toContain(marker);
      if (tab === 'Trends') {
        await waitFor(() => expect(tree()).toContain('3:42'));
        expect(tree()).not.toContain('3:20');
      }
    }

    // The Coach and the watch are the account's: the server's Coach, the server's transport.
    expect(defaultCoachApi()).not.toBeInstanceOf(FakeCoach);
    expect(defaultTransport()).not.toBeInstanceOf(FakeGarmin);

    // What the phone kept is the runner's own, never a sample under the same key.
    const kept = JSON.stringify(await kvRows(db));
    expect(kept).toContain('Berlin');
    for (const marker of SAMPLE_MARKERS) expect(kept).not.toContain(marker);
    expect(calls.every((c) => c.auth === undefined || c.auth === 'Bearer real-access')).toBe(true);
  });

  it('an endpoint that fails shows that screen\'s error, never the sample', async () => {
    await renderRouter(routes(db), { initialUrl: '/today' });
    await screen.findByTestId('today');
    broken = ['/app/api/v1/today', '/app/api/v1/plan'];
    await signIn();
    await waitFor(() => expect(screen.queryAllByTestId('today-error').length + screen.queryAllByTestId('plan-error').length).toBeGreaterThan(0));
    expect(screen.queryByTestId('sample-banner')).toBeNull();
    for (const marker of SAMPLE_MARKERS) expect(tree()).not.toContain(marker);
    expect(screen.queryByTestId('today')).toBeNull();
    for (const marker of SAMPLE_MARKERS) expect(JSON.stringify(await kvRows(db))).not.toContain(marker);
  });

  it('signing out brings the sample back, and none of the runner\'s data stays on the phone', async () => {
    await signIn();
    await renderRouter(routes(db), { initialUrl: '/today' });
    await waitFor(() => expect(tree()).toContain('Berlin Marathon in 60 days'));
    expect(JSON.stringify(await kvRows(db))).toContain('Berlin');
    await act(async () => { await signOut(db); });
    expect(sampleData()).toBe(true);
    await waitFor(() => expect(screen.queryByTestId('sample-banner')).toBeTruthy());
    await waitFor(() => expect(tree()).toContain(sampleRace(localToday()).name));
    expect(tree()).not.toContain('Berlin');
    expect(await kvRows(db)).toEqual([]);
  });
});
