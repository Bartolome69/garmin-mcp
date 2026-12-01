// The runner's Daash tokens: an access token (an hour) and a refresh token (a year,
// rotated each time it's used), from Daash's own OAuth server (/token). Kept in
// expo-secure-store (the iOS Keychain, the Android Keystore), with a copy in memory so a
// request doesn't read the store each time.
//
// Refreshing: before a request when the access token has under a minute left, and once
// after a 401 (api/client.ts). Only one refresh runs at a time, because rotation retires
// the refresh token the first one used. A refresh the server refuses (400 or 401:
// invalid_grant) means the runner is signed out, and the tokens go. A refresh that
// never reached the server is Offline and never signs anyone out.
import * as SecureStore from 'expo-secure-store';

import { API_BASE, CLIENT_ID, form } from './base';
import { ApiError, NotSignedIn, Offline, SERVER_TROUBLE, TimedOut } from './errors';

export const ACCESS_KEY = 'daash.access';
export const REFRESH_KEY = 'daash.refresh';
export const EXPIRES_KEY = 'daash.expires';

/** Refresh this long before the access token runs out. */
export const REFRESH_EARLY_MS = 60_000;
const TOKEN_TIMEOUT_MS = 15_000;

export type Tokens = { access: string; refresh: string | null; expiresAt: number | null };
/** What /token answers. */
export type TokenAnswer = { access_token: string; token_type?: string; expires_in?: number; refresh_token?: string; scope?: string };

// undefined: not read from the store yet. null: nobody signed in.
let cache: Tokens | null | undefined;
// Bumped on every write, so a slow first read never overwrites newer tokens.
let generation = 0;
let inflight: Promise<Tokens> | null = null;

// Who is told when a runner signs in or out (data/sample.ts decides sample data from it).
type AuthListener = (signedIn: boolean) => void;
const listeners = new Set<AuthListener>();
/** Tells `cb` whenever the phone gains or loses its tokens (sign-in, sign-out, a refusal). Returns how to stop. */
export function onAuthChange(cb: AuthListener): () => void {
  listeners.add(cb);
  return () => { listeners.delete(cb); };
}
const announce = (signedIn: boolean) => { for (const cb of [...listeners]) { try { cb(signedIn); } catch { /* a listener never breaks sign-in */ } } };

const read = (k: string) => SecureStore.getItemAsync(k).catch(() => null);
const write = async (k: string, v: string | null) => {
  if (v == null) await SecureStore.deleteItemAsync(k).catch(() => {});
  else await SecureStore.setItemAsync(k, v);
};

export async function readTokens(): Promise<Tokens | null> {
  if (cache !== undefined) return cache;
  const gen = generation;
  const [access, refresh, expires] = await Promise.all([read(ACCESS_KEY), read(REFRESH_KEY), read(EXPIRES_KEY)]);
  if (gen !== generation && cache !== undefined) return cache;
  const at = expires ? Number(expires) : NaN;
  cache = access ? { access, refresh: refresh || null, expiresAt: Number.isFinite(at) ? at : null } : null;
  return cache;
}

/** Keep what /token answered. A refresh answer without a new refresh token keeps the old one. */
export async function setTokens(answer: TokenAnswer, now = Date.now()): Promise<Tokens> {
  if (!answer || typeof answer.access_token !== 'string' || !answer.access_token) throw new ApiError(SERVER_TROUBLE, 200, true);
  const before = cache ?? null;
  const tokens: Tokens = {
    access: answer.access_token,
    refresh: typeof answer.refresh_token === 'string' && answer.refresh_token ? answer.refresh_token : before?.refresh ?? null,
    expiresAt: typeof answer.expires_in === 'number' && answer.expires_in > 0 ? now + answer.expires_in * 1000 : null,
  };
  generation += 1;
  cache = tokens;
  await write(ACCESS_KEY, tokens.access);
  await write(REFRESH_KEY, tokens.refresh);
  await write(EXPIRES_KEY, tokens.expiresAt == null ? null : String(tokens.expiresAt));
  announce(true);
  return tokens;
}

export async function clearTokens(): Promise<void> {
  generation += 1;
  cache = null;
  await Promise.all([write(ACCESS_KEY, null), write(REFRESH_KEY, null), write(EXPIRES_KEY, null)]);
  announce(false);
}

/** Tests only: forget the copy in memory, so the next read goes to the (stand-in) store. */
export function forgetTokenCache(): void {
  cache = undefined;
  generation += 1;
  inflight = null;
}

/** POST /token, form-encoded, with a timeout. Network trouble is Offline or TimedOut. */
export async function postToken(fields: Record<string, string>): Promise<{ status: number; ok: boolean; body: Record<string, unknown> }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TOKEN_TIMEOUT_MS);
  try {
    const res = await fetch(`${API_BASE}/token`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', Accept: 'application/json' },
      body: form(fields),
      signal: controller.signal,
    }).catch(() => { throw controller.signal.aborted ? new TimedOut() : new Offline(); });
    const body = await res.json().catch(() => ({})) as Record<string, unknown>;
    return { status: res.status, ok: res.ok, body };
  } finally {
    clearTimeout(timer);
  }
}

/** One refresh at a time: a second caller waits for the first one's answer. */
export function refreshTokens(): Promise<Tokens> {
  if (!inflight) {
    const p = doRefresh();
    inflight = p;
    p.then(() => {}, () => {}).finally(() => { if (inflight === p) inflight = null; });
  }
  return inflight;
}

async function doRefresh(): Promise<Tokens> {
  const t = await readTokens();
  if (!t?.refresh) throw new NotSignedIn();
  const used = t.refresh;
  const r = await postToken({ grant_type: 'refresh_token', refresh_token: used, client_id: CLIENT_ID });
  if (r.status === 400 || r.status === 401) {
    // Refused: signed out. Unless someone signed in again while this was asked.
    if ((cache ?? null)?.refresh === used) await clearTokens();
    throw new NotSignedIn();
  }
  if (!r.ok) throw new ApiError(SERVER_TROUBLE, r.status, true);
  return setTokens(r.body as unknown as TokenAnswer);
}

/**
 * The access token to send now, refreshed first when it has under a minute left. Null when
 * nobody is signed in. A refresh that can't reach the server sends the token there is: the
 * request then says what happened (offline, or a 401 and one more try).
 */
export async function getFreshToken(now = Date.now()): Promise<string | null> {
  const t = await readTokens();
  if (!t) return null;
  if (t.refresh && t.expiresAt != null && t.expiresAt - now < REFRESH_EARLY_MS) {
    try {
      return (await refreshTokens()).access;
    } catch (err) {
      if (err instanceof NotSignedIn) return (await readTokens())?.access ?? null;
      return t.access;
    }
  }
  return t.access;
}

/**
 * After a 401 sent with `sent`: whether a second try may help. Yes when the tokens changed
 * since (another request refreshed them), or a refresh worked. Throws NotSignedIn when the
 * server refused the refresh, Offline when it couldn't be asked.
 */
export async function recoverFrom401(sent: string): Promise<boolean> {
  const t = await readTokens();
  if (!t) return false;
  if (t.access !== sent) return true;
  if (!t.refresh) return false;
  await refreshTokens();
  return true;
}
