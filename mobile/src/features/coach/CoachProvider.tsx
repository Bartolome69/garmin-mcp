// The Coach's state (build prompt, section 5.10): the one thread, cached on the phone
// so it opens offline; sending, with the reply streaming in; the
// context a question carries from Today, a run or a session; search and filter.
// Lives over the tabs, so the thread and a reply being written survive switching tabs.
// Does nothing while coach_enabled is off: no request, nothing drawn.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { track } from '../../analytics/analytics';
import { Offline, TimedOut } from '../../api/client';
import { useDb } from '../../db/DbContext';
import { guardKinds } from '../../domain/replyGuard';
import { kv } from '../../db/kv';
import { planChanged } from '../../data/planChanged';
import { failureKind, failureProvider, type FailureKind } from '../../data/resource';
import { localToday } from '../../data/today';
import { useFlags } from '../../flags/FlagsProvider';
import { isOut, spent, type Allowance } from './allowance';
import { CoachDayUsed, CoachUnavailable, type CoachApi, type ReplyFeedback } from './api';
import { useMemory } from './MemoryProvider';
import { MEMORY_KINDS, type MemoryKind } from './memory';
import { mergeThread, type CoachMessage, type ContextTag, type FeelLevel, type HandoffTarget } from './model';
import { CoachApiContext, defaultCoachApi } from './source';
import { applyEvent, ERROR_WORDS, type Turn } from './sse';

export const THREAD_KEY = 'coach:thread';
/** How long after a reply stopped early the app asks how a change it was making ended (the server finishes it). */
const SETTLE_MS = 4000;
/** What a reply the runner stopped says under what it had written. */
export const STOPPED = 'You stopped this reply.';
type Cached = { messages: CoachMessage[]; starters: string[] };

export type CoachContext = {
  messages: CoachMessage[];
  starters: string[];
  loaded: boolean;
  /** Why the last request failed: offline shows the banner and turns sending off. */
  failure: FailureKind | null;
  /** With failure 'reconnect': the provider the server named. */
  provider: string | null;
  error: string | null;
  streaming: boolean;
  /** Today's messages, when this account's are counted for it (allowance.ts). */
  allowance: Allowance | null;
  /** The Coach came into view: a count read on an earlier day is read again. */
  seen: () => void;
  /** Words the server didn't take because the day's messages are used, for the composer to have back. */
  returned: { text: string } | null;
  /** The tag the next message carries ("About · Wed 25 · 6 × 800 m"), until sent or removed. */
  context: ContextTag | null;
  setContext: (c: ContextTag | null) => void;
  refresh: () => Promise<void>;
  /** One try; a failure leaves the message marked "Not sent" with "Send again". */
  send: (text: string, opts?: { starter?: boolean; followup?: string; context?: ContextTag | null }) => Promise<void>;
  /** "How did that feel?" under a run review (Dec 18): kept per run on the server; the card shows what was saved. Throws on a refusal. */
  saveFeel: (replyId: string, level: FeelLevel, note: string) => Promise<void>;
  sendAgain: (id: string) => Promise<void>;
  /** Stop the reply that's streaming: what's written stays, marked stopped. */
  stop: () => void;
  decline: (id: string) => Promise<void>;
  /** Put back a quick reschedule the Coach made straight away (Dec 22). A refusal is said on the toast. */
  undo: (id: string) => Promise<void>;
  /** A workout the Coach proposed was sent from the app: settle its card, and tell the server so the thread says so. */
  applied: (id: string) => Promise<void>;
  /** Save a proposed line or race target (isNoteTool): Daash keeps it, nothing goes to the watch. */
  keep: (id: string) => Promise<void>;
  /** A handoff's button was tapped (Dec 8): counted on the server, nothing else. Never throws. */
  handoff: (id: string, target: HandoffTarget) => void;
  /** A thumb on a reply; a thumbs-down may carry a reason chip and the runner's words for what was wrong (sent a second time, same thumb). */
  feedback: (id: string, value: 'up' | 'down', detail?: ReplyFeedback) => Promise<void>;
  /** The quiet toast over the conversation ("Thanks. That helps." after a thumbs-down's reasons), until it goes. */
  toast: string | null;
  showToast: (words: string) => void;
  dismissToast: () => void;
  /** A proposal card's staged proposal, so the card can follow it through the watch queue. */
  linkProposal: (messageId: string, proposalId: string) => void;
  searching: boolean;
  setSearching: (v: boolean) => void;
  query: string;
  setQuery: (q: string) => void;
  filter: ContextTag | null;
  setFilter: (t: ContextTag | null) => void;
};

const Ctx = createContext<CoachContext | null>(null);

export function CoachProvider({ children, clock = Date.now }: { children: ReactNode; clock?: () => number }) {
  const given = useContext(CoachApiContext);
  const api: CoachApi = useMemo(() => given ?? defaultCoachApi(), [given]);
  const db = useDb();
  const memory = useMemory();
  const { flags } = useFlags();
  const on = flags.coach_enabled;

  const [messages, setMessages] = useState<CoachMessage[]>([]);
  const ref = useRef<CoachMessage[]>([]);
  const [starters, setStarters] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [failure, setFailure] = useState<FailureKind | null>(null);
  const [provider, setProvider] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [allowance, setAllowance] = useState<Allowance | null>(null);
  const day = useRef('');   // the runner's day the count was read on
  const [returned, setReturned] = useState<{ text: string } | null>(null);
  const [context, setContext] = useState<ContextTag | null>(null);
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [filter, setFilter] = useState<ContextTag | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const local = useRef(0);
  const abort = useRef<AbortController | null>(null);

  const commit = useCallback((next: CoachMessage[], persist = true) => {
    ref.current = next;
    setMessages(next);
    if (persist && db) kv(db).set(THREAD_KEY, { messages: next, starters } satisfies Cached).catch(() => {});
  }, [db, starters]);

  const refresh = useCallback(async () => {
    try {
      const answer = await api.thread();
      setFailure(null);
      setProvider(null);
      setError(null);
      setAllowance(answer.allowance ?? null);
      day.current = localToday();
      if (answer.starters?.length) setStarters(answer.starters);
      const merged = mergeThread(ref.current, answer.messages ?? []);
      ref.current = merged;
      setMessages(merged);
      if (db) await kv(db).set(THREAD_KEY, { messages: merged, starters: answer.starters ?? [] } satisfies Cached).catch(() => {});
    } catch (err) {
      setFailure(err instanceof CoachUnavailable ? 'server' : failureKind(err));
      setProvider(failureProvider(err));
      setError(err instanceof Error ? err.message : 'Couldn’t reach Daash');
    } finally {
      setLoaded(true);
    }
  }, [api, db, clock]);

  // The cached thread first, then the server's; only with the Coach on.
  useEffect(() => {
    if (!on) return;
    let live = true;
    (async () => {
      const cached = db ? await kv(db).get<Cached>(THREAD_KEY).catch(() => null) : null;
      if (live && cached && !ref.current.length) {
        const kept = cached.messages ?? [];
        ref.current = kept;
        setMessages(kept);
        setStarters(cached.starters ?? []);
        setLoaded(true);
      }
      if (live) await refresh();
    })();
    return () => { live = false; };
  }, [on, db, refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => () => abort.current?.abort(), []);

  const send = useCallback(async (text: string, opts?: { starter?: boolean; followup?: string; context?: ContextTag | null }) => {
    const words = text.trim();
    if (!words || streaming || failure === 'offline') return;
    // The launch funnel (Dec 15): a message went to the Coach. No properties, never the words.
    track('native_coach_message_sent');
    // A follow-up chip (Dec 18) is counted on the server (coach_followup_tapped, its kind only), not here.
    const tag = opts && 'context' in opts ? opts.context ?? null : context;
    const now = clock();
    const n = local.current++;
    let turn: Turn = { userId: `local:${n}`, replyId: `local:${n}:reply` };
    commit([...ref.current,
      { id: turn.userId, role: 'user', text: words, status: 'sending', at: now, context: tag },
      { id: turn.replyId, role: 'assistant', text: '', status: 'streaming', at: now, sources: [], working: 'Reading your data' }], false);
    setContext(null);
    setStreaming(true);
    const controller = new AbortController();
    abort.current = controller;
    // Stop: the request is aborted, and the stream is let go even if the client didn't hear it.
    const stopped = new Promise<never>((_, reject) => controller.signal.addEventListener('abort', () => reject(new Error('stopped'))));
    stopped.catch(() => {});
    let started = false;
    const wasOut = isOut(allowance);
    try {
      await Promise.race([api.send({ text: words, starter: !!opts?.starter, ...(opts?.followup ? { followup: opts.followup } : {}), context: tag }, (e) => {
        if (controller.signal.aborted) return;
        const r = applyEvent(ref.current, turn, e, clock());
        turn = r.turn;
        commit(r.thread, false);
        if (e.type === 'start') { started = true; setAllowance(spent); }
        // The Coach moved something: Plan and Today ask for the plan again.
        if (e.type === 'made' && e.status === 'done') planChanged();
        if (e.type === 'memory') memory.add(MEMORY_KINDS.includes(e.kind as MemoryKind) ? e.kind as MemoryKind : 'note', e.text).catch(() => {});
      }, controller.signal), stopped]);
      // A stream that ended without "done" or "error": what was written stays, marked cut off.
      commit(ref.current.map((m) => (m.id === turn.replyId && m.status === 'streaming'
        ? { ...m, status: m.text ? 'partial' : 'failed', working: null, error: m.text ? null : 'The reply didn’t arrive. Try again.' } : m)));
      setFailure(null);
    } catch (err) {
      const kind = failureKind(err);
      if (controller.signal.aborted) {
        // The runner stopped it: what was written stays; nothing is said to have failed.
        commit(ref.current.map((m) => (m.id === turn.replyId && m.status === 'streaming'
          ? { ...m, status: m.text ? 'partial' : 'failed', working: null, error: STOPPED, text: m.text.trim(), flags: guardKinds(m.text) }
          : m.id === turn.userId && m.status === 'sending' ? { ...m, status: 'sent' } : m)));
      } else if (started) {
        // The server has the question (its `start` arrived), so it was sent; the stream broke after.
        // What was written stays, marked cut off, with Try again, as the server's own `error` event does.
        const why = err instanceof TimedOut ? ERROR_WORDS.timeout
          : kind === 'offline' ? 'The connection dropped before the reply finished. Try again.'
            : 'The reply stopped before it finished. Try again.';
        commit(ref.current.map((m) => (m.id === turn.replyId && m.status === 'streaming'
          ? { ...m, status: m.text ? 'partial' : 'failed', working: null, error: why, text: m.text.trim(), flags: guardKinds(m.text) }
          : m)));
        if (err instanceof Offline) setFailure('offline');
      } else if (err instanceof CoachDayUsed) {
        // Not an error: the card says when they are back, and what was typed goes back in the composer.
        commit(ref.current.filter((m) => m.id !== turn.replyId && m.id !== turn.userId));
        if (err.allowance) setAllowance(err.allowance); else setAllowance((a) => a && { ...a, used: a.cap, left: 0 });
        setContext(tag);
        if (!opts?.starter) setReturned({ text: words });
      } else {
        // Nothing reached the Coach (or it said no): the question stays, marked, with Send again. No retry here.
        const why = kind === 'offline' ? 'No connection.' : err instanceof Error ? err.message : '';
        commit(ref.current.filter((m) => m.id !== turn.replyId)
          .map((m) => (m.id === turn.userId ? { ...m, status: 'not_sent', error: why } : m)));
        if (kind === 'offline' || kind === 'signedOut' || kind === 'reconnect') { setFailure(kind); setProvider(failureProvider(err)); }
      }
    } finally {
      setStreaming(false);
      abort.current = null;
      // Answered with none left: a new day, or a message the Coach always answers. The server says which.
      if (started && wasOut) refresh().catch(() => {});
      if (ref.current.some((m) => m.direct && m.status === 'running')) setTimeout(() => { refresh().then(planChanged).catch(() => {}); }, SETTLE_MS);
    }
  }, [allowance, api, clock, commit, context, failure, memory, streaming, refresh]);

  const value = useMemo<CoachContext>(() => ({
    messages, starters, loaded, failure, provider, error, streaming, allowance, returned, context, setContext, refresh,
    seen: () => { if (allowance && !streaming && day.current !== localToday()) refresh().catch(() => {}); },
    send: (text, opts) => send(text, opts),
    saveFeel: async (replyId, level, note) => {
      const m = ref.current.find((x) => x.id === replyId);
      const run = m?.feelFor?.activity_id;
      if (run == null || !api.saveFeel) return;
      const kept = await api.saveFeel(String(run), level, note, 'coach');
      commit(ref.current.map((x) => (x.id === replyId ? { ...x, feelFor: kept } : x)));
    },
    stop: () => { abort.current?.abort(); },
    handoff: (id, target) => { api.handoff?.(id, target).catch(() => {}); },
    sendAgain: async (id) => {
      const m = ref.current.find((x) => x.id === id && x.status === 'not_sent');
      if (!m || streaming) return;
      commit(ref.current.filter((x) => x.id !== id));
      await send(m.text, { context: m.context ?? null });
    },
    decline: async (id) => {
      const before = ref.current;
      commit(before.map((m) => (m.id === id ? { ...m, status: 'declined' } : m)));
      try { await api.decide(id, 'decline'); } catch { commit(before); }
    },
    undo: async (id) => {
      const m = ref.current.find((x) => x.id === id);
      if (!m?.undo || m.status !== 'done') return;
      commit(ref.current.map((x) => (x.id === id ? { ...x, status: 'running' } : x)), false);
      try {
        const r = await api.decide(id, 'undo');
        commit(ref.current.map((x) => (x.id === id ? { ...x, status: r.undone ? 'declined' : 'done', undone: !!r.undone, undo: !!r.undo, partial: !!r.partial } : x)));
        setToast(r.undone ? 'Undone.' : 'Only part of that was undone. Check your plan.');
        planChanged();
      } catch (err) {
        commit(ref.current.map((x) => (x.id === id ? { ...x, status: 'done' } : x)));
        setToast(err instanceof Error ? err.message : 'Couldn’t undo that. Try again.');
      }
      // The thread's own line about it, and whether Undo is still there, come with the next load.
      refresh().catch(() => {});
    },
    applied: async (id) => {
      commit(ref.current.map((m) => (m.id === id ? { ...m, status: 'done' } : m)));
      // An older server answers 404 for this: the card is settled on the phone either way.
      try { await api.decide(id, 'applied'); } catch { /* nothing to undo */ }
    },
    keep: async (id) => {
      const before = ref.current;
      if (!api.keep) return;
      commit(before.map((m) => (m.id === id ? { ...m, status: 'running' } : m)));
      try {
        const answer = await api.keep(id);
        commit(ref.current.map((m) => (m.id === id ? { ...m, status: answer.status === 'done' ? 'done' : 'failed' } : m)));
        // The thread's own line about it ("Done, and I checked it") comes with the next load.
        refresh().catch(() => {});
      } catch {
        commit(before);
      }
    },
    feedback: async (id, value, detail) => {
      // Kept on the phone with the thread, so the chosen thumb stays lit after a reload even when the server sends no rating back.
      commit(ref.current.map((m) => (m.id === id ? { ...m, feedback: value } : m)));
      await api.feedback(id, value, detail).catch(() => {});
    },
    toast,
    showToast: (words) => setToast(words),
    dismissToast: () => setToast(null),
    linkProposal: (messageId, proposalId) => {
      commit(ref.current.map((m) => (m.id === messageId ? { ...m, proposalId } : m)));
    },
    searching, setSearching, query, setQuery, filter, setFilter,
  }), [messages, starters, loaded, failure, provider, error, streaming, allowance, returned, context, refresh, send, commit, api, searching, query, filter, toast]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** The Coach's thread when there is one: null outside its provider (a screen that works with the Coach off or absent). */
export function useCoachOptional(): CoachContext | null {
  return useContext(Ctx);
}

export function useCoach(): CoachContext {
  const c = useContext(Ctx);
  if (!c) throw new Error('useCoach outside CoachProvider');
  return c;
}
