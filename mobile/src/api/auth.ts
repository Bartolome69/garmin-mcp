// Signing in: Daash's own OAuth 2.1 sign-in (the same as the web app's, garmin_mcp/app/app.js
// signIn), with Garmin's sign-in behind it. Connecting Garmin is the account: a new runner
// is made by the same /connect flow the web app uses.
//
//   1. A PKCE verifier and state, kept in SecureStore ('daash.pkce') so the sign-in can
//      finish even if Android stops the app while the browser is open (app/oauth/callback.tsx).
//   2. /authorize in an auth session (expo-web-browser), for the app's first-party client
//      'daash-app' with redirect daash://oauth/callback: no consent page, Garmin's sign-in.
//   3. The browser comes back to daash://oauth/callback?code=…&state=…; the code and the
//      verifier go to /token for an access token (an hour) and a refresh token (a year).
//
// signIn() answers 'ok', 'cancel' (the runner backed out, or said no) or 'error'.
import * as Crypto from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';
import * as WebBrowser from 'expo-web-browser';

import { track } from '../analytics/analytics';
import { API_BASE, CLIENT_ID, form, queryOf, REDIRECT_URI } from './base';
import { ApiError, SERVER_TROUBLE } from './errors';
import { postToken, setTokens, type TokenAnswer } from './tokens';

export { REDIRECT_URI } from './base';
export const PKCE_KEY = 'daash.pkce';
/** A sign-in started longer ago than this can't finish (the server's codes are short-lived anyway). */
// The server keeps a sign-in request for an hour (oauth.PENDING_TTL, Dec 20), so this matches it.
export const PENDING_TTL_MS = 60 * 60_000;

export type SignInResult = 'ok' | 'cancel' | 'error';
export const SIGN_IN_WORDS: Record<Exclude<SignInResult, 'ok'>, string> = {
  cancel: 'Sign-in cancelled.',
  error: 'That sign-in didn’t complete. Try again.',
};

/** Where to go once a sign-in finishes after the app was restarted by its link. */
export type Pending = { verifier: string; state: string; startedAt: number; back?: string };

// The sign-in under way in this process, if any: a second tap joins it.
let current: Promise<SignInResult> | null = null;

/** Whether this process is waiting on a sign-in (its link back is handled by signIn itself). */
export function signInPending(): boolean {
  return current != null;
}

const B64 = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';

/** base64url without padding (RFC 7636's encoding for the verifier and the challenge). */
export function base64url(bytes: Uint8Array): string {
  let out = '';
  for (let i = 0; i < bytes.length; i += 3) {
    const n = (bytes[i] << 16) | ((bytes[i + 1] ?? 0) << 8) | (bytes[i + 2] ?? 0);
    out += B64[(n >> 18) & 63] + B64[(n >> 12) & 63];
    if (i + 1 < bytes.length) out += B64[(n >> 6) & 63];
    if (i + 2 < bytes.length) out += B64[n & 63];
  }
  return out;
}

/** Standard base64 (what expo-crypto digests to) as base64url without padding. */
export const urlSafe = (b64: string) => b64.replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');

export async function challengeFor(verifier: string): Promise<string> {
  return urlSafe(await Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, verifier, { encoding: Crypto.CryptoEncoding.BASE64 }));
}

export function authorizeUrl(challenge: string, state: string): string {
  return `${API_BASE}/authorize?${form({
    response_type: 'code', client_id: CLIENT_ID, redirect_uri: REDIRECT_URI, code_challenge: challenge,
    code_challenge_method: 'S256', state, resource: `${API_BASE}/mcp`,
  })}`;
}

async function readPending(): Promise<Pending | null> {
  try {
    const raw = await SecureStore.getItemAsync(PKCE_KEY);
    const p = raw ? JSON.parse(raw) as Pending : null;
    return p && typeof p.verifier === 'string' && typeof p.state === 'string' ? p : null;
  } catch {
    return null;
  }
}
const dropPending = () => SecureStore.deleteItemAsync(PKCE_KEY).catch(() => {});

/** Whether a sign-in was started on this phone and could still finish (read by the callback screen). */
export async function pendingSignIn(now = Date.now()): Promise<Pending | null> {
  const p = await readPending();
  return p && now - p.startedAt < PENDING_TTL_MS ? p : null;
}

/**
 * Sign in. `back` is where the app goes if Android restarts it to finish the sign-in
 * (the screen that asked); in the usual case the caller carries on from the answer.
 */
export function signIn(opts: { back?: string } = {}): Promise<SignInResult> {
  if (!current) {
    // The launch funnel (Dec 15): a sign-in started, and its answer, once each. A second tap joins this one and says nothing.
    track('native_signin_started');
    const p = run(opts.back).then((r) => { track('native_signin_result', { result: r }); return r; });
    current = p;
    p.finally(() => { if (current === p) current = null; });
  }
  return current;
}

async function run(back?: string): Promise<SignInResult> {
  let url: string;
  try {
    const verifier = base64url(Crypto.getRandomBytes(32));
    const state = base64url(Crypto.getRandomBytes(16));
    const challenge = await challengeFor(verifier);
    const pending: Pending = { verifier, state, startedAt: Date.now(), ...(back ? { back } : {}) };
    await SecureStore.setItemAsync(PKCE_KEY, JSON.stringify(pending));
    url = authorizeUrl(challenge, state);
  } catch {
    return 'error';
  }
  let answer: WebBrowser.WebBrowserAuthSessionResult;
  try {
    answer = await WebBrowser.openAuthSessionAsync(url, REDIRECT_URI);
  } catch {
    await dropPending();
    return 'error';
  }
  if (answer.type !== 'success') {
    // Backed out (cancel), or the browser was closed for us (dismiss).
    await dropPending();
    return 'cancel';
  }
  return finishSignIn(answer.url);
}

/**
 * The browser came back to daash://oauth/callback: check the state against the sign-in this
 * phone started, then swap the code for tokens. The pending entry goes first, so a link can
 * only ever be used once.
 */
export async function finishSignIn(url: string, now = Date.now()): Promise<SignInResult> {
  const saved = await readPending();
  await dropPending();
  const q = queryOf(url);
  if (q.error) return q.error === 'access_denied' ? 'cancel' : 'error';
  if (!saved || !q.code || !q.state || q.state !== saved.state || now - saved.startedAt >= PENDING_TTL_MS) return 'error';
  try {
    await exchangeCode(q.code, saved.verifier);
    return 'ok';
  } catch {
    return 'error';
  }
}

/** The authorization code and its verifier, for tokens. Throws when /token says no. */
export async function exchangeCode(code: string, verifier: string): Promise<void> {
  const r = await postToken({ grant_type: 'authorization_code', code, redirect_uri: REDIRECT_URI, client_id: CLIENT_ID, code_verifier: verifier });
  if (!r.ok) throw new ApiError(typeof r.body.error_description === 'string' ? r.body.error_description : SERVER_TROUBLE, r.status, false);
  await setTokens(r.body as unknown as TokenAnswer);
}

/** Best effort: the server forgets the refresh token. Signing out on the phone never waits on it. */
export async function revoke(refreshToken: string, timeoutMs = 5000): Promise<void> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    await fetch(`${API_BASE}/revoke`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: form({ token: refreshToken, client_id: CLIENT_ID }),
      signal: controller.signal,
    });
  } catch {
    // Offline or slow: the token runs out on its own, and it's gone from this phone.
  } finally {
    clearTimeout(timer);
  }
}
