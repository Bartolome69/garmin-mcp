// The launch funnel (Dec 15, BAR-75): native_* events, known words only, once each, fire and forget.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, render } from '@testing-library/react-native';
import { router, Stack } from 'expo-router';
import { renderRouter, screen } from 'expo-router/testing-library';
import { Platform, Text } from 'react-native';
import type { AppStateStatus } from 'react-native';

import { setAnalyticsSink, track, type EventName, type EventProps } from './analytics';
import { watchAppOpens } from './appOpened';
import { INSTALL_KEY, installId, newInstallId, setInstallIdForTests, startInstall } from './install';
import { newAppSession, notePath, placeFor, resetScreensForTests, ScreenViews, sendPlace, viewFor } from './screens';
import { BEFORE_SIGN_IN, serverPayload, serverSink } from './serverSink';
import { NotSignedIn, Offline } from '../api/client';
import type { Proposal } from '../features/watch/model';
import { memoryStore } from '../features/watch/store';
import { FakeGarmin } from '../features/watch/transport';
import { useWatch, WatchProvider, type WatchContext } from '../features/watch/WatchProvider';
import { FlagsProvider } from '../flags/FlagsProvider';
import { DEFAULT_FLAGS } from '../flags/flags';

type Seen = [EventName, EventProps];
let seen: Seen[] = [];
const record = () => { seen = []; setAnalyticsSink((e, p) => { seen.push([e, p]); }); };
const named = (e: EventName) => seen.filter(([n]) => n === e).map(([, p]) => p);

beforeEach(() => { resetScreensForTests(); setInstallIdForTests(null); record(); });
afterEach(() => { setAnalyticsSink(null); setInstallIdForTests(null); });

describe('what each new event may carry', () => {
  const ok: [EventName, EventProps][] = [
    ['native_first_open', { platform: 'ios' }], ['native_first_open', { platform: 'android' }],
    ['native_signin_started', {}],
    ...(['ok', 'cancel', 'error'] as const).map((result): [EventName, EventProps] => ['native_signin_result', { result }]),
    ...(['welcome', 'goal', 'questions', 'paces', 'result', 'landed'] as const).map((step): [EventName, EventProps] => ['native_onboarding_step', { step }]),
    ...(['today', 'plan', 'progress', 'coach', 'you', 'session', 'run', 'confidence'] as const).map((s): [EventName, EventProps] => ['native_screen_viewed', { screen: s }]),
    ['native_watch_send', { result: 'ok', where: 'session' }], ['native_watch_send', { result: 'failed', where: 'today' }],
    ['native_coach_message_sent', {}],
  ];
  it.each(ok)('%s %j goes as it is', (event, props) => {
    expect(serverPayload(event, props)).toEqual({ name: event, properties: props });
  });
  it('anything else a caller adds is dropped: a name, an email, a message, a workout, a health value', () => {
    const extra = { name: 'Jo', email: 'jo@example.com', text: 'my knee hurts', workout: '6 × 800 m', pace: '4:10', heart_rate: 150, sleep: 6, hrv: 48, weight: 70, load: 400 };
    const p = serverPayload('native_watch_send', { result: 'ok', where: 'plan', ...extra });
    expect(p).toEqual({ name: 'native_watch_send', properties: { result: 'ok', where: 'plan' } });
    expect(serverPayload('native_coach_message_sent', extra)).toEqual({ name: 'native_coach_message_sent', properties: {} });
    expect(JSON.stringify([p])).not.toMatch(/Jo|example|knee|800|4:10|150/);
  });
  it('a word that is not one of the known ones sends nothing', () => {
    expect(serverPayload('native_screen_viewed', { screen: 'settings' })).toBeNull();
    expect(serverPayload('native_screen_viewed', { screen: '/plan/session/abc123' })).toBeNull();
    expect(serverPayload('native_onboarding_step', { step: 'reveal' })).toBeNull();
    expect(serverPayload('native_onboarding_step', { step: 'Half marathon in April' })).toBeNull();
    expect(serverPayload('native_signin_result', { result: 'maybe' })).toBeNull();
    expect(serverPayload('native_watch_send', { result: 'ok', where: 'coach' })).toBeNull();
    expect(serverPayload('native_watch_send', { result: 'ok' })).toBeNull();
    expect(serverPayload('native_first_open', { platform: 'web' })).toBeNull();
  });
});

describe('the sink', () => {
  const post = () => jest.fn(async (_path: string, _body: unknown, _init?: { headers?: Record<string, string> }): Promise<unknown> => ({ ok: true }));
  it('signed in: each event is posted once, with the install id so the server can join earlier events', () => {
    const p = post();
    serverSink(p, post(), () => 'abc123def4567890')('native_screen_viewed', { screen: 'today' });
    expect(p).toHaveBeenCalledTimes(1);
    expect(p).toHaveBeenCalledWith('/app/api/event', { name: 'native_screen_viewed', properties: { screen: 'today' } },
      { headers: { 'X-Daash-Install': 'abc123def4567890' } });
  });
  it('signed out: the sign-in funnel goes through the signed-out door under the install id; nothing else does', async () => {
    const refused = jest.fn(async (_path: string, _body: unknown, _init?: unknown): Promise<unknown> => { throw new NotSignedIn(); });
    const door = post();
    const sink = serverSink(refused, door, () => 'abc123def4567890');
    for (const e of BEFORE_SIGN_IN) sink(e, e === 'native_first_open' ? { platform: 'ios' } : e === 'native_signin_result' ? { result: 'cancel' } : e === 'native_onboarding_step' ? { step: 'welcome' } : {});
    sink('native_screen_viewed', { screen: 'today' });
    sink('native_coach_message_sent', {});
    sink('app_opened', { source: 'native' });
    await new Promise((r) => setTimeout(r, 0));
    expect(door.mock.calls.map(([path, body, init]) => [path, (body as { name: string }).name, init]))
      .toEqual(BEFORE_SIGN_IN.map((e) => ['/app/api/sign-in/native-event', e, { headers: { 'X-Daash-Install': 'abc123def4567890' } }]));
  });
  it('signed out with no install id, offline, or refused: dropped without a word, nothing waits', async () => {
    const refused = jest.fn(async (): Promise<unknown> => { throw new NotSignedIn(); });
    const offline = jest.fn(async (): Promise<unknown> => { throw new Offline(); });
    const door = jest.fn(async (): Promise<unknown> => { throw new Error('500'); });
    expect(() => serverSink(refused, door, () => null)('native_signin_started', {})).not.toThrow();
    expect(() => serverSink(offline, door, () => 'abc123def4567890')('native_signin_started', {})).not.toThrow();
    expect(() => serverSink(refused, door, () => 'abc123def4567890')('native_signin_started', {})).not.toThrow();
    await new Promise((r) => setTimeout(r, 0));
    expect(door).toHaveBeenCalledTimes(1); // only the signed-out one with an id, and its refusal is swallowed
  });
});

describe('native_first_open', () => {
  const kvStore = () => {
    const m = new Map<string, unknown>();
    return { m, get: async <T,>(k: string) => (m.get(k) as T) ?? null, set: async (k: string, v: unknown) => { m.set(k, v); } };
  };
  it('once, on the first launch after install, with the platform', async () => {
    const store = kvStore();
    await startInstall(store, async () => false, () => 'aaaabbbbccccdddd');
    await startInstall(store, async () => false, () => 'eeeeffff00001111');
    expect(named('native_first_open')).toEqual([{ platform: Platform.OS }]);
    expect(store.m.get(INSTALL_KEY)).toBe('aaaabbbbccccdddd');
    expect(installId()).toBe('aaaabbbbccccdddd');
  });
  it('a phone already in use (an update, not an install) gets an id and no first open', async () => {
    await startInstall(kvStore(), async () => true, () => 'aaaabbbbccccdddd');
    expect(named('native_first_open')).toEqual([]);
    expect(installId()).toBe('aaaabbbbccccdddd');
  });
  it('no database: no id, no event, no error', async () => {
    const broken = { get: async () => { throw new Error('no db'); }, set: async () => { throw new Error('no db'); } };
    await expect(startInstall(broken, async () => false)).resolves.toBeUndefined();
    expect(seen).toEqual([]);
    expect(installId()).toBeNull();
  });
  it('the id is letters and digits only, and random', () => {
    expect(newInstallId(new Uint8Array([0, 1, 254, 255]))).toBe('0001feff');
    expect(newInstallId(new Uint8Array(16).fill(171))).toMatch(/^[0-9a-f]{32}$/);
  });
});

describe('native_screen_viewed and native_onboarding_step', () => {
  it('names screens by fixed words, never an id from the path', () => {
    expect(['/today', '/plan', '/progress', '/coach', '/you', '/plan/session/s-91', '/today/run/123', '/plan/run/9', '/you/run/7'].map(viewFor))
      .toEqual([{ screen: 'today' }, { screen: 'plan' }, { screen: 'progress' }, { screen: 'coach' }, { screen: 'you' },
        { screen: 'session' }, { screen: 'run' }, { screen: 'run' }, { screen: 'run' }]);
    expect(['/onboarding', '/onboarding/goal', '/onboarding/questions', '/onboarding/paces', '/onboarding/result', '/onboarding/landed'].map(viewFor))
      .toEqual(['welcome', 'goal', 'questions', 'paces', 'result', 'landed'].map((step) => ({ step })));
    expect(['/onboarding/try', '/onboarding/reveal', '/you/memory', '/plan/move', '/watch/confirm', '/'].map(viewFor)).toEqual([null, null, null, null, null, null]);
  });
  it('once per screen per app session; a new session counts the screen showing again', () => {
    for (const p of ['/today', '/plan', '/today', '/plan/session/a', '/plan/session/b', '/today']) notePath(p);
    expect(named('native_screen_viewed')).toEqual([{ screen: 'today' }, { screen: 'plan' }, { screen: 'session' }]);
    newAppSession();
    notePath('/today');
    notePath('/plan');
    expect(named('native_screen_viewed')).toEqual([{ screen: 'today' }, { screen: 'plan' }, { screen: 'session' }, { screen: 'today' }, { screen: 'plan' }]);
  });
  it('a return after 30 minutes starts the new session; a cold start and a quick look away do not', () => {
    let now = 0;
    let push: (s: AppStateStatus) => void = () => {};
    const renew = jest.fn();
    watchAppOpens({ fire: () => {}, clock: () => now, listen: (on) => { push = on; return () => {}; }, renew });
    expect(renew).not.toHaveBeenCalled();
    push('background'); now += 60_000; push('active');
    expect(renew).not.toHaveBeenCalled();
    push('background'); now += 30 * 60_000; push('active');
    expect(renew).toHaveBeenCalledTimes(1);
  });
  it('where a watch send starts: Today, a session, else Plan; the confirm sheet keeps the screen under it', () => {
    expect(['/today', '/today/new-week', '/plan/session/x', '/plan', '/plan/builder', '/coach', '/progress', '/onboarding/reveal'].map(placeFor))
      .toEqual(['today', 'today', 'session', 'plan', 'plan', 'plan', 'plan', 'plan']);
    notePath('/today');
    notePath('/watch/confirm');
    expect(sendPlace()).toBe('today');
  });

  const Page = ({ name }: { name: string }) => <Text testID={`page-${name}`}>{name}</Text>;
  const tree = (enabled = true) => ({
    _layout: () => (<><Stack screenOptions={{ headerShown: false }} /><ScreenViews enabled={enabled} /></>),
    'onboarding/index': () => <Page name="welcome" />, 'onboarding/goal': () => <Page name="goal" />,
    'onboarding/paces': () => <Page name="paces" />, 'onboarding/questions': () => <Page name="questions" />,
    'onboarding/result': () => <Page name="result" />, 'onboarding/landed': () => <Page name="landed" />,
    'today/index': () => <Page name="today" />,
  });
  it('onboarding steps fire in order, each once, however often a screen draws again', async () => {
    await renderRouter(tree(), { initialUrl: '/onboarding' });
    for (const step of ['goal', 'paces', 'questions', 'result']) {
      await act(async () => { router.push(`/onboarding/${step}`); });
      await screen.findByTestId(`page-${step}`);
      // The same screen drawn again (its params change, the path doesn't): nothing new.
      await act(async () => { router.setParams({ n: '1' }); });
      await act(async () => { router.setParams({ n: '2' }); });
    }
    await act(async () => { router.back(); });
    await act(async () => { router.push('/onboarding/result'); });
    await act(async () => { router.replace('/onboarding/landed'); });
    await act(async () => { router.replace('/today'); });
    expect(named('native_onboarding_step').map((p) => p.step)).toEqual(['welcome', 'goal', 'paces', 'questions', 'result', 'landed']);
    expect(named('native_screen_viewed')).toEqual([{ screen: 'today' }]);
  });
  it('nothing is counted while the root says not to (sample data)', async () => {
    await renderRouter(tree(false), { initialUrl: '/onboarding' });
    expect(seen).toEqual([]);
  });
});

describe('native_watch_send', () => {
  let queue: WatchContext | null = null;
  function Probe() { queue = useWatch(); return null; }
  const proposal = (id: string, kind: 'add' | 'remove' = 'add'): Proposal => ({
    id, source: 'send', kicker: 'Send', title: '1 change', subtitle: '', days: [], load: null, rule: null, disclaimer: null, changesPlan: false,
    ops: [{ kind, sessionId: 's-1', date: '2026-12-16', dayLabel: 'Wed 16', what: '6 × 800 m at 3:45', withWhat: null, before: null, after: null }],
  });
  const mount = (garmin: FakeGarmin) => render(
    <FlagsProvider initial={DEFAULT_FLAGS}>
      <WatchProvider transport={garmin} store={memoryStore()} auto={false} pollEveryMs={0}><Probe /></WatchProvider>
    </FlagsProvider>,
  );
  const send = async (p: Proposal) => {
    await act(async () => { queue!.stage(p); });
    await act(async () => { queue!.confirm(p.id); });
    await act(async () => { await queue!.pump(); });
    await act(async () => { await queue!.pump(); });
  };
  it('once per confirmed send, ok, from where it was staged, and nothing about the workout', async () => {
    await mount(new FakeGarmin([], 'ok', 2));
    notePath('/plan/session/s-1');
    await send(proposal('a'));
    notePath('/today');
    await send(proposal('b'));
    expect(named('native_watch_send')).toEqual([{ result: 'ok', where: 'session' }, { result: 'ok', where: 'today' }]);
    expect(JSON.stringify(seen)).not.toMatch(/800|3:45|Wed/);
  });
  it('failed when Garmin says no, once, even if it is sent again later', async () => {
    const garmin = new FakeGarmin(['refused'], 'ok', 2);
    await mount(garmin);
    notePath('/plan');
    await send(proposal('c'));
    await act(async () => { queue!.resend(queue!.ops[0].id); await queue!.pump(); });
    expect(named('native_watch_send')).toEqual([{ result: 'failed', where: 'plan' }]);
  });
  it('a removal from the watch is not a send', async () => {
    await mount(new FakeGarmin([], 'ok', 2));
    await send(proposal('d', 'remove'));
    expect(named('native_watch_send')).toEqual([]);
  });
});

describe('track', () => {
  it('drops health-looking keys from the new events too, before any sink sees them', () => {
    track('native_watch_send', { result: 'ok', where: 'plan', pace: '4:00', readiness: 70, sleep_score: 80 });
    expect(seen).toEqual([['native_watch_send', { result: 'ok', where: 'plan' }]]);
  });
});
