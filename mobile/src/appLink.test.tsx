// Open in Daash links opened by the app itself (Android App Links, iOS Universal Links, Dec 18):
// +native-intent.tsx turns https://…/app/#/<route>?login=<code> into /link, which spends the code
// at /app/api/sign-in/handoff and opens the screen the link was for, signed in.
import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import { redirectSystemPath } from './app/+native-intent';
import { forgetSpending } from './app/link';
import { API_BASE } from './api/client';
import { allowedTo, linkPath, nativeRoute, parseAppLink } from './api/handoff';
import { forgetTokenCache } from './api/tokens';
import { setSampleDataForTests } from './data/sample';
import { fixtureConnections } from './features/connections/source';
import { app } from './testing/screens';

const HOST = 'https://mcp.garmin.daash.run';
type Call = { url: string; body: Record<string, unknown> };
let calls: Call[] = [];
let handoffAnswer: { status: number; body: Record<string, unknown> } = { status: 200, body: {} };

beforeEach(() => {
  mockStore.clear();
  forgetTokenCache();
  forgetSpending();
  setSampleDataForTests(null, false);
  calls = [];
  handoffAnswer = { status: 200, body: { access_token: 'a-9', refresh_token: 'r-9', client_id: 'daash-app' } };
  (globalThis as { fetch: unknown }).fetch = jest.fn(async (url: string, init: RequestInit = {}) => {
    const body = init.body ? JSON.parse(String(init.body)) as Record<string, unknown> : {};
    if (url === `${API_BASE}/app/api/sign-in/handoff`) {
      calls.push({ url, body });
      return { status: handoffAnswer.status, ok: handoffAnswer.status < 300, json: async () => handoffAnswer.body } as Response;
    }
    if (url === `${API_BASE}/app/api/sign-in/fresh`) {
      calls.push({ url, body });
      return { status: 200, ok: true, json: async () => ({ ok: true, said: 'Done. A fresh link is on its way to your email.' }) } as Response;
    }
    if (url === `${API_BASE}/app/api/v1/connections`) return { status: 200, ok: true, json: async () => fixtureConnections() } as Response;
    return { status: 404, ok: false, json: async () => ({ error: 'Not found' }) } as Response;
  });
});

describe('reading a link to the web app', () => {
  it('takes the code, where it was given and the screen, from the part after #', () => {
    expect(parseAppLink(`${HOST}/app/#/plan?login=abcDEF123_-xyz&week=2026-12-14&focus=2026-12-18&source=card&tool=get_session`))
      .toEqual({ to: '/plan', code: 'abcDEF123_-xyz', source: 'card' });
    expect(parseAppLink(`${HOST}/app/#/run/18273645?login=c0de1234&source=card`)).toEqual({ to: '/today/run/18273645', code: 'c0de1234', source: 'card' });
    expect(parseAppLink(`${HOST}/app/#/coach?login=c0de1234&source=chat`)).toEqual({ to: '/coach', code: 'c0de1234', source: 'chat' });
    expect(parseAppLink(`${HOST}/app/#/today?login=c0de1234&source=welcome_email&link=d0_open`))
      .toEqual({ to: '/today', code: 'c0de1234', source: 'welcome_email', link: 'd0_open' });
  });
  it('opens Today for the bare app, and a dated session on Plan (the app\'s sessions go by id)', () => {
    expect(parseAppLink(`${HOST}/app`)).toEqual({ to: '/today' });
    expect(parseAppLink(`${HOST}/app/`)).toEqual({ to: '/today' });
    expect(parseAppLink(`${HOST}/app/#/session/2026-12-18?login=c0de1234`)).toEqual({ to: '/plan', code: 'c0de1234' });
    expect(nativeRoute('nonsense/thing')).toBe('/today');
  });
  it('is only for /app: the sign-in pages and the API are never taken', () => {
    for (const u of [`${HOST}/authorize?x=1`, `${HOST}/connect`, `${HOST}/app/api/v1/plan`, `${HOST}/`, 'daash://today', '/today'])
      expect(parseAppLink(u)).toBeNull();
  });
  it('drops a code or source that isn\'t the right shape, and the app\'s own Back hints', () => {
    expect(parseAppLink(`${HOST}/app/#/plan?login=a%20b&source=<x>`)).toEqual({ to: '/plan' });
    expect(parseAppLink(`${HOST}/app/#/plan?from=plan`)).toEqual({ to: '/plan' });
  });
  it('goes only to the screens a link can name', () => {
    expect(['/today', '/plan', '/coach', '/progress', '/you', '/today/run/123'].map(allowedTo)).toEqual(['/today', '/plan', '/coach', '/progress', '/you', '/today/run/123']);
    expect(allowedTo('/you/sign-out')).toBe('/today');
    expect(allowedTo('https://example.com')).toBe('/today');
    expect(allowedTo(undefined)).toBe('/today');
  });
});

describe('+native-intent with an https link', () => {
  it('becomes /link with the code and the screen; other links are left alone', () => {
    const p = redirectSystemPath({ path: `${HOST}/app/#/plan?login=c0de1234&source=card`, initial: true });
    expect(p).toBe(linkPath({ to: '/plan', code: 'c0de1234', source: 'card' }));
    expect(p).toBe('/link?to=%2Fplan&code=c0de1234&source=card');
    expect(redirectSystemPath({ path: `${HOST}/authorize?x=1`, initial: false })).toBe(`${HOST}/authorize?x=1`);
    expect(redirectSystemPath({ path: '/today', initial: false })).toBe('/today');
  });
});

describe('the link screen', () => {
  it('signed out: spends the code once, keeps the tokens and opens the screen the link named', async () => {
    await renderRouter(app('dark', false), { initialUrl: '/link?to=%2Fyou&code=c0de1234&source=card' });
    await waitFor(() => expect(screen).toHavePathname('/you'));
    expect(calls).toEqual([{ url: `${API_BASE}/app/api/sign-in/handoff`, body: { code: 'c0de1234', app: 'native', source: 'card' } }]);
    expect(mockStore.get('daash.access')).toBe('a-9');
    expect(mockStore.get('daash.refresh')).toBe('r-9');
  });
  it('signed in already: the code is only spent, and the app goes there', async () => {
    mockStore.set('daash.access', 'mine');
    setSampleDataForTests(null, true);
    await renderRouter(app('dark', false), { initialUrl: '/link?to=%2Fyou&code=c0de1234' });
    await waitFor(() => expect(screen).toHavePathname('/you'));
    expect(calls[0].body).toEqual({ code: 'c0de1234', app: 'native', signed_in: true });
    expect(mockStore.get('daash.access')).toBe('mine');
  });
  it('an expired link with no fresh offer: just Sign in', async () => {
    handoffAnswer = { status: 401, body: { error: 'That link from the chat has expired: they last 15 minutes.', result: 'expired' } };
    await renderRouter(app('dark', false), { initialUrl: '/link?to=%2Fplan&code=c0de5678' });
    expect((await screen.findByTestId('app-link-problem')).props.children).toBe('That link from the chat has expired: they last 15 minutes.');
    expect(screen.queryByTestId('button-Email me a fresh link')).toBeNull();
    expect(screen.getByTestId('button-Sign in')).toBeTruthy();
  });
  // Last: pressing Email me a fresh link leaves the next render of the router waiting in this file.
  it('a spent link says so and offers a fresh one by email; nothing is stored', async () => {
    handoffAnswer = { status: 401, body: { error: 'That link from the chat has already been used.', result: 'used', fresh: true } };
    await renderRouter(app('dark', false), { initialUrl: '/link?to=%2Fplan&code=c0de1234' });
    expect((await screen.findByTestId('app-link-problem')).props.children).toBe('That link from the chat has already been used.');
    expect(mockStore.has('daash.access')).toBe(false);
    fireEvent.press(screen.getByTestId('button-Email me a fresh link'));
    expect((await screen.findByTestId('app-link-fresh-said')).props.children).toBe('Done. A fresh link is on its way to your email.');
    expect(calls[1]).toEqual({ url: `${API_BASE}/app/api/sign-in/fresh`, body: { code: 'c0de1234' } });
    expect(screen.getByTestId('button-Sign in')).toBeTruthy();
  });
});
