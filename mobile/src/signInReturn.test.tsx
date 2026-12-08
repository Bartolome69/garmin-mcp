// daash://oauth/callback, the sign-in coming back: taken by the sign-in waiting in this
// process (the router stays put), or, when Android restarted the app for the link,
// finished by app/oauth/callback.tsx from what SecureStore kept, then on to the step that asked.
import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { renderRouter, screen } from 'expo-router/testing-library';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));
let mockPending = false;
jest.mock('./api/auth', () => ({ ...(jest.requireActual('./api/auth') as object), signInPending: () => mockPending }));

import { isSignInLink, redirectSystemPath } from './app/+native-intent';
import { backTo } from './app/oauth/callback';
import { API_BASE } from './api/client';
import { forgetTokenCache } from './api/tokens';
import { fixtureConnections } from './features/connections/source';
import { app } from './testing/screens';

const TOKENS = { access_token: 'a-1', token_type: 'Bearer', expires_in: 3600, refresh_token: 'r-1' };
let tokenCalls: string[] = [];
beforeEach(() => {
  mockStore.clear();
  forgetTokenCache();
  mockPending = false;
  tokenCalls = [];
  (globalThis as { fetch: unknown }).fetch = jest.fn(async (url: string, init: RequestInit = {}) => {
    if (url === `${API_BASE}/token`) {
      tokenCalls.push(String(init.body));
      return { status: 200, ok: true, json: async () => TOKENS } as Response;
    }
    // A signed-in phone asks the server (no sample): Connections as the engine writes it.
    if (url === `${API_BASE}/app/api/v1/connections`) return { status: 200, ok: true, json: async () => fixtureConnections() } as Response;
    return { status: 404, ok: false, json: async () => ({ error: 'Not found' }) } as Response;
  });
});

describe('+native-intent', () => {
  it('recognises the sign-in link, however the router is handed it', () => {
    for (const p of ['daash://oauth/callback?code=c&state=s', '/oauth/callback?code=c', 'oauth/callback']) expect(isSignInLink(p)).toBe(true);
    for (const p of ['daash://today', '/oauth/callbacks', '/you/connections']) expect(isSignInLink(p)).toBe(false);
  });
  it('while the sign-in waits in this process, the router stays where it is; otherwise the link opens the callback screen', () => {
    mockPending = true;
    expect(redirectSystemPath({ path: 'daash://oauth/callback?code=c&state=s', initial: false })).toBeNull();
    expect(redirectSystemPath({ path: 'daash://oauth/callback?code=c&state=s', initial: true })).toBe('daash://oauth/callback?code=c&state=s');
    mockPending = false;
    expect(redirectSystemPath({ path: 'daash://oauth/callback?code=c&state=s', initial: false })).toBe('daash://oauth/callback?code=c&state=s');
    expect(redirectSystemPath({ path: '/today', initial: false })).toBe('/today');
  });
});

describe('the callback screen after a restart', () => {
  it('finishes the sign-in from SecureStore, once, and goes back to the step that asked', async () => {
    mockStore.set('daash.pkce', JSON.stringify({ verifier: 'v'.repeat(43), state: 's-1', startedAt: Date.now(), back: '/you/connections' }));
    await renderRouter(app('dark', false), { initialUrl: '/oauth/callback?code=c-1&state=s-1' });
    expect(await screen.findByTestId('connections')).toBeTruthy();
    expect(tokenCalls).toHaveLength(1);
    expect(tokenCalls[0]).toMatch(/grant_type=authorization_code&code=c-1&redirect_uri=daash%3A%2F%2Foauth%2Fcallback&client_id=daash-app&code_verifier=v{43}/);
    expect(mockStore.get('daash.access')).toBe('a-1');
    expect(mockStore.has('daash.pkce')).toBe(false);
  });
  it('a link this phone didn\'t start (or a denied sign-in): says so, with Continue, and nothing is stored', async () => {
    await renderRouter(app('dark', false), { initialUrl: '/oauth/callback?code=c-1&state=s-1' });
    expect((await screen.findByTestId('oauth-problem')).props.children).toBe('That sign-in didn’t complete. Try again.');
    expect(tokenCalls).toHaveLength(0);
    mockStore.set('daash.pkce', JSON.stringify({ verifier: 'v'.repeat(43), state: 's-1', startedAt: Date.now() }));
    await renderRouter(app('dark', false), { initialUrl: '/oauth/callback?error=access_denied&state=s-1' });
    expect((await screen.findByTestId('oauth-problem')).props.children).toBe('Sign-in cancelled.');
    expect(mockStore.has('daash.access')).toBe(false);
    expect(screen.getByTestId('button-Continue')).toBeTruthy();
  });
  it('goes only to the screens that start a sign-in', () => {
    expect(['/today', '/onboarding/paces', '/onboarding/reveal', '/you/connections'].map(backTo)).toEqual(['/today', '/onboarding/paces', '/onboarding/reveal', '/you/connections']);
    expect(backTo('https://example.com')).toBe('/');
    expect(backTo(undefined)).toBe('/');
  });
});
