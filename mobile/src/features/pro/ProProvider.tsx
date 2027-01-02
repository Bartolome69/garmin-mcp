// What this runner has of Daash Pro, for every screen: the last answer at once, then the server's, on opening and whenever
// the app comes back to the foreground. Asking is also what starts a trial: the server starts it the first time they open
// the app (garmin_mcp/pro.py). A failed ask keeps what's there.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { onAuthChange } from '../../api/tokens';
import { parsePro, type Pro, type TrialCard } from './pro';

export type ProStore = { load(): Promise<unknown | null>; save(raw: unknown): Promise<void> };
/** Asks the server; resolves null when it can't (signed out, offline, an older server). */
export type ProFetcher = () => Promise<unknown | null>;
export type CardAction = 'seen' | 'closed';

type ProState = {
  pro: Pro | null;
  refresh: () => Promise<void>;
  /** A trial card came into view, or was closed: told to the server once each, and a closed one goes. */
  card: (kind: TrialCard['kind'], action: CardAction) => void;
  /** Sign out: nothing of this runner's is left for the next one. */
  reset: () => void;
};
const ProContext = createContext<ProState>({ pro: null, refresh: async () => {}, card: () => {}, reset: () => {} });

export function ProProvider({ children, store, fetcher, tell, initial = null }: {
  children: ReactNode; store?: ProStore; fetcher?: ProFetcher; initial?: Pro | null;
  tell?: (kind: TrialCard['kind'], action: CardAction) => Promise<unknown>;
}) {
  const [pro, setPro] = useState<Pro | null>(initial);
  const busy = useRef(false);
  const told = useRef(new Set<string>());
  // An answer asked for before a sign-out is the last runner's: it isn't kept.
  const turn = useRef(0);

  const refresh = useCallback(async () => {
    if (!fetcher || busy.current) return;
    busy.current = true;
    const mine = turn.current;
    try {
      const raw = await fetcher();
      if (raw != null && mine === turn.current) {
        // A card closed a moment ago stays closed, whatever an answer on its way still says.
        const next = parsePro(raw);
        setPro(next?.trial?.card && told.current.has(`${next.trial.card.kind}:closed`) ? { ...next, trial: { ...next.trial, card: null } } : next);
        await store?.save(raw);
      }
    } catch {
      // Offline or signed out: the last answer stands.
    } finally {
      busy.current = false;
    }
  }, [fetcher, store]);

  useEffect(() => {
    let live = true;
    let fresh = false;
    store?.load().then((raw) => { if (live && !fresh && raw != null) setPro(parsePro(raw)); }).catch(() => {});
    void refresh().then(() => { fresh = true; });
    const sub = AppState.addEventListener('change', (s) => { if (s === 'active') void refresh(); });
    const auth = onAuthChange((signedIn) => { if (signedIn) void refresh(); });
    return () => { live = false; sub.remove(); auth(); };
  }, [store, refresh]);

  const card = useCallback((kind: TrialCard['kind'], action: CardAction) => {
    if (action === 'closed') setPro((p) => (p?.trial ? { ...p, trial: { ...p.trial, card: null } } : p));
    if (told.current.has(`${kind}:${action}`)) return;
    told.current.add(`${kind}:${action}`);
    tell?.(kind, action).catch(() => {});
  }, [tell]);
  const reset = useCallback(() => { turn.current += 1; told.current.clear(); setPro(null); }, []);

  const value = useMemo(() => ({ pro, refresh, card, reset }), [pro, refresh, card, reset]);
  return <ProContext.Provider value={value}>{children}</ProContext.Provider>;
}

export const useProState = (): ProState => useContext(ProContext);
export const usePro = (): Pro | null => useContext(ProContext).pro;
