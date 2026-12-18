// A screen's data, offline first (build prompt, sections 3 and 7): the last copy
// from the device draws at once, then the server's answer replaces it. A failed
// refresh keeps what's there and says so; nothing ever spins over content.
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';

import { NotSignedIn, Offline, ReconnectNeeded, TimedOut } from '../api/client';

/** Why the last refresh failed, so a screen can say the right thing. */
export type FailureKind = 'offline' | 'reconnect' | 'signedOut' | 'server';

export function failureKind(err: unknown): FailureKind {
  if (err instanceof ReconnectNeeded) return 'reconnect';
  if (err instanceof NotSignedIn) return 'signedOut';
  if (err instanceof Offline || err instanceof TimedOut) return 'offline';
  return 'server';
}

/** Which provider wants a new sign-in, when that's why a refresh failed (the server's 409 names it). */
export const failureProvider = (err: unknown): string | null => (err instanceof ReconnectNeeded ? err.provider : null);

export type Cached<T> = { data: T; fetchedAt: number };
export type ResourceStore<T> = { load(): Promise<Cached<T> | null>; save(value: Cached<T>): Promise<void> };

export type Resource<T> = {
  data: T | null;
  fetchedAt: number | null;
  refreshing: boolean;
  /** The first refresh has ended, with an answer or a failure (the cached copy, if any, is drawn before this). */
  settled?: boolean;
  error: string | null;        // the last refresh failed; data (if any) is the cached copy
  failure: FailureKind | null; // why it failed
  /** With failure 'reconnect': the provider the server named ("Garmin"), so a banner never names one the runner hasn't connected. */
  provider: string | null;
  /** fresh: a pull to refresh, or a run another screen just saw (data/runsSeen.ts): the server answers from Garmin, not its cache. */
  refresh: (opts?: RefreshOptions) => Promise<void>;
};

export type RefreshOptions = { fresh?: boolean };

export type ResourceOptions = {
  /** False until what the fetch depends on is known (the database, say): nothing is read or fetched before then. */
  enabled?: boolean;
  /**
   * Which variant of the data this is (Plan's "plan:coach" or "plan:plain"). When it changes,
   * that variant's cached copy replaces what's drawn, a fetch for the old one that
   * is still on its way is kept under the old variant only, and the new one is
   * asked for as soon as that fetch ends.
   */
  key?: string;
  /**
   * Ask again whenever the app comes back to the foreground (Today and Plan: a phone left
   * overnight shows today, not yesterday). One refresh at a time, as always.
   */
  foreground?: boolean;
};

export function useResource<T>(fetcher: (opts?: RefreshOptions) => Promise<T>, store?: ResourceStore<T>, now: () => number = Date.now, opts: ResourceOptions = {}): Resource<T> {
  const { enabled = true, key, foreground = false } = opts;
  const [state, setState] = useState<{ data: T | null; fetchedAt: number | null; error: string | null; failure: FailureKind | null; provider: string | null }>(
    { data: null, fetchedAt: null, error: null, failure: null, provider: null });
  const [refreshing, setRefreshing] = useState(false);
  const [settled, setSettled] = useState(false);
  const busy = useRef(false);
  // A refresh asked for while one for another variant was on its way: runs when that one ends.
  const pending = useRef(false);
  // A fresh read asked for while another was on its way (whose answer may be from before the run synced): runs when that one ends.
  const pendingFresh = useRef(false);
  // The variant the fetch on its way is for, and the variant of what's drawn.
  const inFlight = useRef<string | undefined>(undefined);
  const drawn = useRef<string | undefined>(undefined);
  // The latest fetcher, store and clock, read when a refresh runs: a new function
  // each render must not start a new refresh each render.
  const latest = useRef({ fetcher, store, now, key, enabled });
  latest.current = { fetcher, store, now, key, enabled };

  const refresh = useCallback(async (opts?: RefreshOptions): Promise<void> => {
    if (!latest.current.enabled) return;
    if (busy.current) {
      if (latest.current.key !== inFlight.current) pending.current = true;
      if (opts?.fresh) { pending.current = true; pendingFresh.current = true; }
      return;
    }
    busy.current = true;
    const target = { key: latest.current.key, store: latest.current.store };
    inFlight.current = target.key;
    setRefreshing(true);
    try {
      const data = await latest.current.fetcher(opts?.fresh ? { fresh: true } : undefined);
      const value = { data, fetchedAt: latest.current.now() };
      if (latest.current.key !== target.key) {
        // The variant changed on the way: keep this one where it belongs, and ask for the new one.
        pending.current = true;
        await target.store?.save(value).catch(() => {});
      } else {
        drawn.current = target.key;
        setState({ ...value, error: null, failure: null, provider: null });
        await latest.current.store?.save(value).catch(() => {});
      }
    } catch (err) {
      if (latest.current.key === target.key) {
        setState((s) => ({ ...s, error: err instanceof Error ? err.message : 'Couldn\u2019t reach Daash', failure: failureKind(err), provider: failureProvider(err) }));
      } else {
        pending.current = true;
      }
    } finally {
      busy.current = false;
      setRefreshing(false);
      setSettled(true);
    }
    if (pending.current) {
      const fresh = pendingFresh.current;
      pending.current = false;
      pendingFresh.current = false;
      await refresh(fresh ? { fresh } : undefined);
    }
  }, []);

  // On mount, and when the store or variant changes (the database opening or the Coach
  // switching): the cached copy first, then the server.
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    (async () => {
      const cached = await store?.load().catch(() => null);
      // What's drawn stays unless it's another variant's, or there's nothing yet.
      if (live && cached) {
        const other = drawn.current !== key;
        drawn.current = key;
        setState((s) => (s.data && !other ? s : { data: cached.data, fetchedAt: cached.fetchedAt, error: null, failure: null, provider: null }));
      }
      if (live) await refresh();
    })();
    return () => { live = false; };
  }, [store, refresh, enabled, key]);

  useEffect(() => {
    if (!foreground) return;
    const sub = AppState.addEventListener('change', (s) => { if (s === 'active') refresh(); });
    return () => sub.remove();
  }, [foreground, refresh]);

  return { ...state, refreshing, settled, refresh };
}
