// The signed-in API client (build prompt, section 0: the existing Daash backend).
//
// Errors come back typed, so each screen can say the right thing:
//   NotSignedIn      no token, or the server said 401: sign in again
//   ReconnectNeeded  Daash is fine but Garmin wants the runner to sign in again
//   Offline          the request never reached Daash (no network)
//   TimedOut         Daash didn't answer in time
//   ApiError         Daash answered with an error, with its status and whether a retry may help
//
// Reads (GET) retry by themselves with backoff when a retry may help (offline, timed
// out, 429, 5xx). Writes (POST) never retry here: the one write that reaches the watch
// goes through the watch queue, which retries the confirmed operation itself, so a
// retry can never send something the runner didn't confirm.
//
// The tokens come from Daash's own sign-in (api/auth.ts) and refresh by themselves
// (api/tokens.ts): early when the access token is about to run out, and once after a 401.
import { localToday, localZone } from '../data/today';
import { API_BASE } from './base';
import { identityHeaders } from './identity';
import { ApiError, NotSignedIn, Offline, ReconnectNeeded, SERVER_TROUBLE, TimedOut } from './errors';
import { getFreshToken, readTokens, recoverFrom401 } from './tokens';
import { hydrateUnits, noteUnits } from './unitsMemory';

export { API_BASE } from './base';
export { ACCESS_KEY } from './tokens';
export { ApiError, NotSignedIn, Offline, ReconnectNeeded, TimedOut } from './errors';

/** Delays between a read's tries. Tests swap sleep for a stand-in. */
export const clientConfig = {
  retryDelaysMs: [400, 1200],
  sleep: (ms: number) => new Promise<void>((r) => setTimeout(r, ms)),
};

/** The stored access token, or null when nobody is signed in on this phone. */
export async function accessToken(): Promise<string | null> {
  try { return (await readTokens())?.access ?? null; } catch { return null; }
}

export async function getJson<T>(path: string, init?: { timeoutMs?: number; fresh?: boolean; tries?: number; headers?: Record<string, string> }): Promise<T> {
  // fresh: a pull to refresh, which asks the server not to answer from its cache. tries: fewer tries than the default, for a read a screen waits on.
  return request<T>(path, { timeoutMs: init?.timeoutMs, tries: init?.tries, headers: init?.fresh || init?.headers ? { ...(init.fresh ? { 'X-Daash-Fresh': '1' } : {}), ...init.headers } : undefined });
}

export async function postJson<T>(path: string, body: unknown, init?: { timeoutMs?: number; headers?: Record<string, string> }): Promise<T> {
  return request<T>(path, { method: 'POST', body, timeoutMs: init?.timeoutMs, headers: init?.headers });
}

/** A delete: like a write, never retried here. */
export async function deleteJson<T>(path: string, init?: { timeoutMs?: number }): Promise<T> {
  return request<T>(path, { method: 'DELETE', timeoutMs: init?.timeoutMs });
}

export const mayRetry = (err: unknown) => err instanceof Offline || err instanceof TimedOut || (err instanceof ApiError && err.retryable);

async function request<T>(path: string, opts: Opts): Promise<T> {
  const tries = (opts.method ?? 'GET') === 'GET' ? Math.min(opts.tries ?? Infinity, clientConfig.retryDelaysMs.length + 1) : 1;
  for (let i = 0; ; i++) {
    try {
      return await once<T>(path, opts);
    } catch (err) {
      if (i + 1 >= tries || !mayRetry(err)) throw err;
      await clientConfig.sleep(clientConfig.retryDelaysMs[i]);
    }
  }
}

/** The phone's time zone, when it gives one (never an empty header). */
export function zoneHeader(): Record<string, string> {
  const zone = localZone();
  return zone ? { 'X-Daash-Timezone': zone } : {};
}

type Opts = { method?: string; body?: unknown; timeoutMs?: number; tries?: number; headers?: Record<string, string> };

async function once<T>(path: string, opts: Opts, retried = false): Promise<T> {
  const { method = 'GET', body, timeoutMs = 15000, headers } = opts;
  const token = await getFreshToken();
  if (!token) throw new NotSignedIn();
  void hydrateUnits();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${API_BASE}${path}`, {
      method,
      // X-Daash-Today: the phone's own date, so the server works out "today" for the runner's day (it uses it within a day of its own clock);
      // X-Daash-Timezone: its zone, which the server falls back to when the date is missing or off.
      headers: { Authorization: `Bearer ${token}`, 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday(), ...zoneHeader(), ...identityHeaders(), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}), ...headers },
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    }).catch(() => { throw controller.signal.aborted ? new TimedOut() : new Offline(); });
    // The runner's own unit (miles or km), said on every answer (domain/units.ts turns what is drawn).
    noteUnits(typeof res.headers?.get === 'function' ? res.headers.get('X-Daash-Units') : null);
        const answer = await res.json().catch(() => ({})) as { error?: string; code?: string; provider?: string } & Record<string, unknown>;
    if (res.status === 401) {
      // Once: refresh (or pick up tokens another request just refreshed), then try again.
      if (!retried && await recoverFrom401(token)) return await once<T>(path, opts, true);
      throw new NotSignedIn();
    }
    // An expired Garmin login answers 409 {code: "reconnect_needed", provider}.
    if (answer.code === 'reconnect_needed') throw new ReconnectNeeded(answer.provider ?? 'Garmin');
    if (res.status === 429) throw new ApiError('Daash is busy. Trying again shortly.', 429, true);
    if (res.status >= 500) throw new ApiError(SERVER_TROUBLE, res.status, true, answer);
    if (!res.ok || answer.error) throw new ApiError(answer.error ?? SERVER_TROUBLE, res.status, false, answer);
    return answer as T;
  } finally {
    clearTimeout(timer);
  }
}
