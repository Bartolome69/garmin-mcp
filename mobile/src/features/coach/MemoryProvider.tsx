// What the coach knows, for You and the Coach: one list, the server's (memory.ts). Over the tabs, so it
// outlives switching tabs. On mount it first moves the phone's older items up (moveToServer), then reads
// the list; You's screen reads it again each time it opens. Items that didn't fit stay on the phone and
// are listed as "Not saved yet", each with Forget.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { sampleData } from '../../data/sample';
import { useDb } from '../../db/DbContext';
import type { KnownAnswer, KnownLine, PlanKnown } from './api';
import { memoryItemsStore, moveToServer, oneLine, sqlMemoryStore, type LeftItem, type MemoryKind, type MemoryStore } from './memory';
import { phoneLeftovers, simulatedMemoryFull } from './simMemory';
import { CoachApiContext, defaultCoachApi } from './source';

/** What an Add or an Edit came to: kept, or the server's words for why not. */
export type AddOutcome = { ok: true } | { ok: false; message: string; code?: string };

export type MemoryContext = {
  /** The server's lines; null until the first answer (or after a failed first read). */
  lines: KnownLine[] | null;
  /** The last read or change didn't reach the server. */
  failed: boolean;
  /** The phone's older items that didn't fit, and why. */
  left: LeftItem[];
  /** What the coach takes from the plan (Dec 22); null until read. */
  plan: PlanKnown | null;
  /** Read the list again (You's screen, on open). */
  refresh: () => Promise<void>;
  /** Read the plan's facts: You's screen, never at launch (it reads the plan). */
  refreshPlan: () => Promise<void>;
  add: (kind: MemoryKind | null, text: string, moved?: boolean) => Promise<AddOutcome>;
  /** A line's new words, typed by the runner (Dec 22); its kind too when one is given. */
  change: (id: string, kind: MemoryKind | null, text: string) => Promise<AddOutcome>;
  forget: (id: string) => Promise<void>;
  forgetLeft: (id: string) => Promise<void>;
  /** Clear memory: true when the server cleared it. */
  clear: () => Promise<boolean>;
};

const Ctx = createContext<MemoryContext | null>(null);
const TROUBLE = 'That didn’t go through. Try again in a moment.';

export function MemoryProvider({ children, store: given, clock = Date.now }: {
  children: ReactNode;
  /** The phone's older items (memory_items); tests pass their own. */
  store?: MemoryStore;
  clock?: () => number;
}) {
  const db = useDb();
  const coach = useContext(CoachApiContext);
  const api = useMemo(() => coach ?? defaultCoachApi(), [coach]);
  const store = useMemo(() => given ?? (db ? sqlMemoryStore(db) : memoryItemsStore(simulatedMemoryFull(sampleData()) ? phoneLeftovers(clock()) : [])),
    [given, db]); // eslint-disable-line react-hooks/exhaustive-deps
  const [lines, setLines] = useState<KnownLine[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [plan, setPlan] = useState<PlanKnown | null>(null);
  const [left, setLeft] = useState<LeftItem[]>([]);
  const live = useRef(true);
  useEffect(() => () => { live.current = false; }, []);
  const took = useCallback((a: KnownAnswer) => { if (live.current) { setLines(a.lines); setFailed(false); } }, []);

  const refresh = useCallback(async () => {
    if (!api.knows) return;
    try { took(await api.knows()); } catch { if (live.current) setFailed(true); }
  }, [api, took]);

  const refreshPlan = useCallback(async () => {
    const read = api.planKnows ? await api.planKnows().catch(() => null) : null;
    // What was read before stands when this read fails.
    if (live.current) setPlan((was) => (read && !read.failed ? read : was && !was.failed ? was : { rows: [], failed: true }));
  }, [api]);

  // Launch: the phone's older items up first (once each; offline, next launch), then the list.
  useEffect(() => {
    (async () => {
      if (api.addLine) {
        const moved = await moveToServer(store, (text, kind, m) => api.addLine!(text, kind, m)).catch(() => null);
        if (moved && live.current) setLeft(moved.left);
      }
      await refresh();
    })();
  }, [api, store]); // eslint-disable-line react-hooks/exhaustive-deps

  const value = useMemo<MemoryContext>(() => ({
    lines, failed, left, plan, refresh, refreshPlan,
    add: async (kind, text, moved) => {
      const words = oneLine(text);
      if (!words || !api.addLine) return { ok: false, message: 'Say what to remember, in one short line.', code: 'empty' };
      try {
        took(await api.addLine(words, kind, moved));
        return { ok: true };
      } catch (err) {
        const e = err as { code?: string; message?: string };
        return e.code ? { ok: false, message: e.message ?? TROUBLE, code: e.code } : { ok: false, message: TROUBLE };
      }
    },
    change: async (id, kind, text) => {
      const words = oneLine(text);
      if (!words || !api.changeLine) return { ok: false, message: 'Say what to remember, in one short line.', code: 'empty' };
      try {
        took(await api.changeLine(id, words, kind));
        return { ok: true };
      } catch (err) {
        const e = err as { code?: string; message?: string };
        return e.code ? { ok: false, message: e.message ?? TROUBLE, code: e.code } : { ok: false, message: TROUBLE };
      }
    },
    forget: async (id) => {
      if (!api.forgetLine) return;
      const before = lines;
      setLines((l) => (l ?? []).filter((x) => x.id !== id));
      try { took(await api.forgetLine(id)); } catch { if (live.current) { setLines(before); setFailed(true); } }
    },
    forgetLeft: async (id) => {
      setLeft((l) => l.filter((x) => x.item.id !== id));
      await store.remove(id).catch(() => {});
    },
    clear: async () => {
      if (!api.clearLines) return false;
      try { took(await api.clearLines()); } catch { if (live.current) setFailed(true); return false; }
      // The older items still on the phone go too: everything the coach would have kept in mind.
      setLeft([]);
      await store.clear().catch(() => {});
      return true;
    },
  }), [lines, failed, left, plan, refresh, refreshPlan, api, store, took]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useMemory(): MemoryContext {
  const c = useContext(Ctx);
  if (!c) throw new Error('useMemory outside MemoryProvider');
  return c;
}
