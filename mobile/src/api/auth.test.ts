// Signing in with Daash's own OAuth (PKCE, the auth session, the code for tokens), keeping
// the tokens in SecureStore, refreshing them (early, and once after a 401, one refresh at a
// time), and signing out. Against a stand-in browser, store and server.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';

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
  digestStringAsync: async (_alg: string, data: string, opts?: { encoding?: string }) =>
    (require('crypto') as typeof import('crypto')).createHash('sha256').update(data).digest(opts?.encoding === 'hex' ? 'hex' : 'base64'),
}));
// The browser: each test says how the sign-in ends. 'approve' comes back with a code and the state it was given.
let mockBrowser: 'approve' | 'deny' | 'cancel' | 'dismiss' | 'wrong-state' | 'throw' = 'approve';
const mockOpened: { url: string; redirect: string }[] = [];
let mockWhileOpen: (() => void) | null = null;
jest.mock('expo-web-browser', () => ({
  openAuthSessionAsync: async (url: string, redirect: string) => {
    mockOpened.push({ url, redirect });
    mockWhileOpen?.();
    const state = /[?&]state=([^&]+)/.exec(url)?.[1] ?? '';
    if (mockBrowser === 'throw') throw new Error('no browser');
    if (mockBrowser === 'cancel') return { type: 'cancel' };
    if (mockBrowser === 'dismiss') return { type: 'dismiss' };
    if (mockBrowser === 'deny') return { type: 'success', url: `${redirect}?error=access_denied&state=${state}` };
    if (mockBrowser === 'wrong-state') return { type: 'success', url: `${redirect}?code=c-1&state=someone-else` };
    return { type: 'success', url: `${redirect}?code=c-1&state=${state}` };
  },
}));

import { setAnalyticsSink } from '../analytics/analytics';
import { authorizeUrl, base64url, challengeFor, finishSignIn, PKCE_KEY, signIn, signInPending, SIGN_IN_WORDS } from './auth';
import { API_BASE, CLIENT_ID, queryOf, REDIRECT_URI } from './base';
import { ACCESS_KEY, clientConfig, getJson, NotSignedIn, Offline, postJson } from './client';
import { deleteAccount, signOut } from './session';
import { EXPIRES_KEY, forgetTokenCache, getFreshToken, readTokens, REFRESH_KEY, setTokens } from './tokens';

type Call = { url: string; method: string; headers: Record<string, string>; body: string | undefined };
type Reply = { status?: number; body?: unknown } | 'network';
let calls: Call[] = [];
// Replies by path: '/token', '/revoke', or an API path. Each is used once, in order.
let replies: Record<string, Reply[]> = {};

beforeEach(() => {
  mockStore.clear();
  forgetTokenCache();
  mockBrowser = 'approve';
  mockOpened.length = 0;
  calls = [];
  replies = {};
  clientConfig.sleep = async () => {};
  (globalThis as { fetch: unknown }).fetch = jest.fn(async (url: string, init: RequestInit = {}) => {
    const path = url.replace(API_BASE, '').split('?')[0];
    calls.push({ url, method: init.method ?? 'GET', headers: (init.headers ?? {}) as Record<string, string>, body: init.body as string | undefined });
    const r = replies[path]?.shift() ?? { status: 200, body: {} };
    if (r === 'network') throw new TypeError('Network request failed');
    const status = r.status ?? 200;
    return { status, ok: status < 400, json: async () => r.body ?? {} } as Response;
  });
});
afterEach(() => { jest.useRealTimers(); });

const TOKENS = { access_token: 'a-1', token_type: 'Bearer', expires_in: 3600, refresh_token: 'r-1', scope: 'garmin' };
const form = (body: string | undefined) => queryOf(`?${body ?? ''}`);
const tokenCalls = () => calls.filter((c) => c.url === `${API_BASE}/token`);

describe('PKCE', () => {
  it('base64url has no padding and the URL-safe alphabet (RFC 7636)', () => {
    expect(base64url(new Uint8Array([0xfb, 0xff]))).toBe('-_8');
    expect(base64url(new Uint8Array([1, 2, 3]))).toBe('AQID');
    expect(base64url(new Uint8Array(32))).toHaveLength(43);
  });
  it('the challenge is base64url(SHA-256(verifier)): RFC 7636 appendix B', async () => {
    expect(await challengeFor('dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk')).toBe('E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM');
  });
  it('authorize asks for a code for the app\'s first-party client, back to daash://, with S256 and the resource (as the web app does)', () => {
    const q = queryOf(authorizeUrl('chal', 'st'));
    expect(authorizeUrl('chal', 'st').startsWith(`${API_BASE}/authorize?`)).toBe(true);
    expect(q).toEqual({
      response_type: 'code', client_id: 'daash-app', redirect_uri: 'daash://oauth/callback', code_challenge: 'chal',
      code_challenge_method: 'S256', state: 'st', resource: `${API_BASE}/mcp`,
    });
    expect(CLIENT_ID).toBe('daash-app');
    expect(REDIRECT_URI).toBe('daash://oauth/callback');
  });
  it('the live server by default, so a build with no API variable still reaches it', () => {
    expect(API_BASE).toBe('https://mcp.garmin.daash.run');
  });
});

describe('signIn', () => {
  it('opens the auth session, swaps the code (with the verifier) for tokens, keeps them in SecureStore, and forgets the PKCE entry', async () => {
    replies['/token'] = [{ body: TOKENS }];
    const before = Date.now();
    await expect(signIn()).resolves.toBe('ok');
    expect(mockOpened).toHaveLength(1);
    expect(mockOpened[0].redirect).toBe('daash://oauth/callback');
    const asked = queryOf(mockOpened[0].url);
    expect(asked.state).toMatch(/^[A-Za-z0-9_-]{22}$/);
    const [t] = tokenCalls();
    expect(t.method).toBe('POST');
    expect(t.headers['Content-Type']).toBe('application/x-www-form-urlencoded');
    const sent = form(t.body);
    expect(sent).toMatchObject({ grant_type: 'authorization_code', code: 'c-1', redirect_uri: 'daash://oauth/callback', client_id: 'daash-app' });
    expect(sent.code_verifier).toMatch(/^[A-Za-z0-9_-]{43}$/);
    // The challenge the browser was given is the verifier's.
    expect(await challengeFor(sent.code_verifier)).toBe(asked.code_challenge);
    expect(mockStore.get(ACCESS_KEY)).toBe('a-1');
    expect(mockStore.get(REFRESH_KEY)).toBe('r-1');
    const expires = Number(mockStore.get(EXPIRES_KEY));
    expect(expires).toBeGreaterThanOrEqual(before + 3600_000);
    expect(expires).toBeLessThanOrEqual(Date.now() + 3600_000);
    expect(mockStore.has(PKCE_KEY)).toBe(false);
    // Signed in: every call now carries the new token.
    replies['/app/api/v1/today'] = [{ body: { date: '2026-11-27' } }];
    await getJson('/app/api/v1/today');
    expect(calls.at(-1)!.headers.Authorization).toBe('Bearer a-1');
  });
  it('keeps the pending sign-in in SecureStore while the browser is open (Android may stop the app)', async () => {
    let pendingWhileOpen: string | undefined;
    let pendingInProcess = false;
    mockWhileOpen = () => { pendingWhileOpen = mockStore.get(PKCE_KEY); pendingInProcess = signInPending(); };
    replies['/token'] = [{ body: TOKENS }];
    try {
      await signIn({ back: '/onboarding/paces' });
    } finally {
      mockWhileOpen = null;
    }
    expect(pendingInProcess).toBe(true);
    const p = JSON.parse(pendingWhileOpen!);
    expect(p).toMatchObject({ back: '/onboarding/paces' });
    expect(p.verifier).toHaveLength(43);
    expect(signInPending()).toBe(false);
  });
  it('two taps are one sign-in', async () => {
    replies['/token'] = [{ body: TOKENS }];
    const [a, b] = await Promise.all([signIn(), signIn()]);
    expect([a, b]).toEqual(['ok', 'ok']);
    expect(mockOpened).toHaveLength(1);
  });
  it.each([
    ['cancel', 'cancel'], ['dismiss', 'cancel'], ['deny', 'cancel'], ['wrong-state', 'error'], ['throw', 'error'],
  ] as const)('browser %s: %s, nothing stored, and nothing asked of /token', async (browser, answer) => {
    mockBrowser = browser;
    await expect(signIn()).resolves.toBe(answer);
    expect(tokenCalls()).toHaveLength(0);
    expect(mockStore.has(ACCESS_KEY)).toBe(false);
    expect(mockStore.has(PKCE_KEY)).toBe(false);
  });
  it('/token says no, or can\'t be reached: error, nothing stored', async () => {
    replies['/token'] = [{ status: 400, body: { error: 'invalid_grant' } }];
    await expect(signIn()).resolves.toBe('error');
    replies['/token'] = ['network'];
    await expect(signIn()).resolves.toBe('error');
    expect(mockStore.has(ACCESS_KEY)).toBe(false);
  });
  it('the launch funnel: native_signin_started and native_signin_result once per sign-in, with signIn()\'s own answer', async () => {
    const seen: [string, Record<string, unknown>][] = [];
    setAnalyticsSink((e, p) => { seen.push([e, p]); });
    try {
      replies['/token'] = [{ body: TOKENS }];
      await Promise.all([signIn(), signIn()]); // two taps, one sign-in
      mockBrowser = 'cancel';
      await signIn();
      mockBrowser = 'throw';
      await signIn();
    } finally {
      setAnalyticsSink(null);
    }
    expect(seen).toEqual([
      ['native_signin_started', {}], ['native_signin_result', { result: 'ok' }],
      ['native_signin_started', {}], ['native_signin_result', { result: 'cancel' }],
      ['native_signin_started', {}], ['native_signin_result', { result: 'error' }],
    ]);
  });
  it('the words for each ending', () => {
    expect(SIGN_IN_WORDS).toEqual({ cancel: 'Sign-in cancelled.', error: 'That sign-in didn’t complete. Try again.' });
  });
});

describe('finishing from the link (the app was restarted by it)', () => {
  const pending = (over: object = {}) => mockStore.set(PKCE_KEY, JSON.stringify({ verifier: 'v'.repeat(43), state: 's-1', startedAt: Date.now(), ...over }));
  it('finishes with the kept verifier, once: the same link again does nothing', async () => {
    pending();
    replies['/token'] = [{ body: TOKENS }];
    await expect(finishSignIn('daash://oauth/callback?code=c-9&state=s-1')).resolves.toBe('ok');
    expect(form(tokenCalls()[0].body)).toMatchObject({ code: 'c-9', code_verifier: 'v'.repeat(43) });
    await expect(finishSignIn('daash://oauth/callback?code=c-9&state=s-1')).resolves.toBe('error');
    expect(tokenCalls()).toHaveLength(1);
  });
  it('a link that isn\'t this phone\'s sign-in, or one too old, is refused', async () => {
    await expect(finishSignIn('daash://oauth/callback?code=c&state=s-1')).resolves.toBe('error');
    pending({ state: 'other' });
    await expect(finishSignIn('daash://oauth/callback?code=c&state=s-1')).resolves.toBe('error');
    pending({ startedAt: Date.now() - 61 * 60_000 });
    await expect(finishSignIn('daash://oauth/callback?code=c&state=s-1')).resolves.toBe('error');
    expect(tokenCalls()).toHaveLength(0);
  });
});

describe('tokens and refresh', () => {
  it('kept in memory: a request doesn\'t read SecureStore each time', async () => {
    await setTokens(TOKENS);
    mockStore.clear();   // the copy in memory is what's sent
    replies['/x'] = [{ body: {} }];
    await getJson('/x');
    expect(calls[0].headers.Authorization).toBe('Bearer a-1');
  });
  it('a token with under a minute left is refreshed before the request; the refresh token rotates', async () => {
    await setTokens({ ...TOKENS, expires_in: 30 });
    replies['/token'] = [{ body: { ...TOKENS, access_token: 'a-2', refresh_token: 'r-2' } }];
    replies['/x'] = [{ body: { ok: 1 } }];
    await expect(getJson('/x')).resolves.toEqual({ ok: 1 });
    expect(form(tokenCalls()[0].body)).toEqual({ grant_type: 'refresh_token', refresh_token: 'r-1', client_id: 'daash-app' });
    expect(calls.at(-1)!.headers.Authorization).toBe('Bearer a-2');
    expect([mockStore.get(ACCESS_KEY), mockStore.get(REFRESH_KEY)]).toEqual(['a-2', 'r-2']);
  });
  it('a 401: refresh once, then the same request again', async () => {
    await setTokens(TOKENS);
    replies['/x'] = [{ status: 401 }, { body: { ok: 2 } }];
    replies['/token'] = [{ body: { ...TOKENS, access_token: 'a-2', refresh_token: 'r-2' } }];
    await expect(postJson('/x', { a: 1 })).resolves.toEqual({ ok: 2 });
    const xs = calls.filter((c) => c.url.endsWith('/x'));
    expect(xs.map((c) => c.headers.Authorization)).toEqual(['Bearer a-1', 'Bearer a-2']);
    expect(xs[1].body).toBe(JSON.stringify({ a: 1 }));
  });
  it('a 401 again after the refresh: signed out (NotSignedIn), no third try', async () => {
    await setTokens(TOKENS);
    replies['/x'] = [{ status: 401 }, { status: 401 }];
    replies['/token'] = [{ body: { ...TOKENS, access_token: 'a-2' } }];
    await expect(getJson('/x')).rejects.toBeInstanceOf(NotSignedIn);
    expect(calls.filter((c) => c.url.endsWith('/x'))).toHaveLength(2);
    expect(tokenCalls()).toHaveLength(1);
  });
  it('one refresh at a time: requests that fail together share it (rotation retires the old refresh token)', async () => {
    await setTokens(TOKENS);
    replies['/a'] = [{ status: 401 }, { body: { a: 1 } }];
    replies['/b'] = [{ status: 401 }, { body: { b: 1 } }];
    replies['/token'] = [{ body: { ...TOKENS, access_token: 'a-2', refresh_token: 'r-2' } }];
    await expect(Promise.all([getJson('/a'), getJson('/b')])).resolves.toEqual([{ a: 1 }, { b: 1 }]);
    expect(tokenCalls()).toHaveLength(1);
  });
  it('the refresh refused (400 invalid_grant): the tokens go, NotSignedIn', async () => {
    await setTokens({ ...TOKENS, expires_in: 10 });
    replies['/token'] = [{ status: 400, body: { error: 'invalid_grant' } }];
    await expect(getJson('/x')).rejects.toBeInstanceOf(NotSignedIn);
    expect(await readTokens()).toBeNull();
    expect([ACCESS_KEY, REFRESH_KEY, EXPIRES_KEY].map((k) => mockStore.has(k))).toEqual([false, false, false]);
    expect(calls.filter((c) => c.url.endsWith('/x'))).toHaveLength(0);
  });
  it('a refresh that can\'t reach the server is Offline and never signs anyone out', async () => {
    await setTokens(TOKENS);
    replies['/x'] = [{ status: 401 }];
    replies['/token'] = ['network'];
    await expect(postJson('/x', {})).rejects.toBeInstanceOf(Offline);
    expect(mockStore.get(REFRESH_KEY)).toBe('r-1');
    // Early refresh offline: the token there is goes (and the request says what happened).
    await setTokens({ ...TOKENS, expires_in: 10 });
    replies['/token'] = ['network'];
    await expect(getFreshToken()).resolves.toBe('a-1');
    expect(mockStore.get(ACCESS_KEY)).toBe('a-1');
  });
  it('a refresh answer without a new refresh token keeps the old one', async () => {
    await setTokens(TOKENS);
    await setTokens({ access_token: 'a-3', expires_in: 3600 });
    expect(await readTokens()).toMatchObject({ access: 'a-3', refresh: 'r-1' });
  });
});

describe('sign out', () => {
  it('asks the server to forget the refresh token, then removes the tokens', async () => {
    await setTokens(TOKENS);
    await signOut(null);
    const revoke = calls.find((c) => c.url === `${API_BASE}/revoke`)!;
    expect(revoke.method).toBe('POST');
    expect(form(revoke.body)).toEqual({ token: 'r-1', client_id: 'daash-app' });
    expect(await readTokens()).toBeNull();
    expect(mockStore.size).toBe(0);
  });
  it('signs out on the phone even when the server can\'t be reached', async () => {
    await setTokens(TOKENS);
    replies['/revoke'] = ['network'];
    await signOut(null);
    expect(await readTokens()).toBeNull();
  });
  it('delete account: the web app\'s own route with the word typed, then signed out here; a refusal keeps the account', async () => {
    await setTokens(TOKENS);
    replies['/app/api/you/delete'] = [{ status: 409, body: { error: 'Garmin is busy. Try again in a minute.' } }];
    await expect(deleteAccount(null)).rejects.toThrow('Garmin is busy. Try again in a minute.');
    expect(await readTokens()).not.toBeNull();
    replies['/app/api/you/delete'] = [{ body: { message: 'Deleted.' } }];
    await expect(deleteAccount(null)).resolves.toBe('Deleted.');
    const del = calls.filter((c) => c.url === `${API_BASE}/app/api/you/delete`);
    expect(del.map((c) => [c.method, c.body])).toEqual([['POST', '{"confirm":"delete"}'], ['POST', '{"confirm":"delete"}']]);
    expect(await readTokens()).toBeNull();
  });
});
