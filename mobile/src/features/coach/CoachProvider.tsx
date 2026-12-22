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
import { failureKind, failureProvider, type FailureKind } from '../../data/resource';
import { useFlags } from '../../flags/FlagsProvider';
import { CoachUnavailable, ConsentNeeded, type CoachApi, type Consent, type ReplyFeedback } from './api';
import { useMemory } from './MemoryProvider';
import { MEMORY_KINDS, type MemoryKind } from './memory';
import { mergeThread, retain, type CoachMessage, type ContextTag, type FeelLevel, type HandoffTarget } from './model';
import { CoachApiContext, defaultCoachApi } from './source';
import { applyEvent, ERROR_WORDS, type Turn } from './sse';

export const THREAD_KEY = 'coach:thread';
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
  /**
   * The runner's answer to the Coach sending their data to the AI provider (Dec 20), as the server last said; null when
   * it said nothing (an older server, a stand-in): then nothing is asked. While it is a no, a message waits and
   * consentAsked is true, for the Coach screen to open the question.
   */
  consent: Consent | null;
  consentAsked: boolean;
  /** Yes: kept on the server, then the waiting message is sent. Throws when it couldn't be kept. */
  agree: () => Promise<void>;
  /** Not now: the waiting message is dropped and nothing is kept. */
  notNow: () => void;
  /** Take the yes back (You › Privacy). Throws when it couldn't be kept. */
  withdraw: () => Promise<void>;
  /** Clears the thread once the server has; false (and the thread kept) if it couldn't. */
  clear: () => Promise<boolean>;
  /** A proposal card's staged proposal, so the card can follow it through the watch queue. */
  linkProposal: (messageId: string, proposalId: string) => void;
  searching: boolean;
  setSearching: (v: boolean) => void;
  query: string;
  setQuery: (q: string) => void;
  filter: ContextTag | null;
  setFilter: (t: ContextTag | null) => void;
  showEarlier: boolean;
  setShowEarlier: (v: boolean) => void;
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
  const [context, setContext] = useState<ContextTag | null>(null);
  const [query, setQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [filter, setFilter] = useState<ContextTag | null>(null);
  const [showEarlier, setShowEarlier] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [consent, setConsent] = useState<Consent | null>(null);
  const [consentAsked, setConsentAsked] = useState(false);
  const waiting = useRef<{ text: string; opts?: { starter?: boolean; followup?: string; context?: ContextTag | null } } | null>(null);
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
      if (answer.starters?.length) setStarters(answer.starters);
      setConsent(answer.consent ?? null);
      const merged = retain(mergeThread(ref.current, answer.messages ?? []), clock());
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
        const kept = retain(cached.messages ?? [], clock());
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

  // agreed: the runner said yes a moment ago, before `consent` here has caught up.
  const send = useCallback(async (text: string, opts?: { starter?: boolean; followup?: string; context?: ContextTag | null }, agreed = false) => {
    const words = text.trim();
    if (!words || streaming || failure === 'offline') return;
    if (!agreed && consent && !consent.given) {
      // Not agreed yet: nothing is sent; the question opens, and the message waits for the answer.
      waiting.current = { text: words, opts };
      setConsentAsked(true);
      return;
    }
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
    try {
      await Promise.race([api.send({ text: words, starter: !!opts?.starter, ...(opts?.followup ? { followup: opts.followup } : {}), context: tag }, (e) => {
        if (controller.signal.aborted) return;
        const r = applyEvent(ref.current, turn, e, clock());
        turn = r.turn;
        commit(r.thread, false);
        if (e.type === 'start') started = true;
        if (e.type === 'memory') memory.add(MEMORY_KINDS.includes(e.kind as MemoryKind) ? e.kind as MemoryKind : 'note', e.text).catch(() => {});
      }, controller.signal), stopped]);
      // A stream that ended without "done" or "error": what was written stays, marked cut off.
      commit(ref.current.map((m) => (m.id === turn.replyId && m.status === 'streaming'
        ? { ...m, status: m.text ? 'partial' : 'failed', working: null, error: m.text ? null : 'The reply didn’t arrive. Try again.' } : m)));
      setFailure(null);
    } catch (err) {
      const kind = failureKind(err);
      if (err instanceof ConsentNeeded) {
        // Not agreed (or taken back on another device): nothing reached the Coach, so the message goes back to waiting.
        commit(ref.current.filter((m) => m.id !== turn.replyId && m.id !== turn.userId), false);
        setContext(tag);
        setConsent(err.consent);
        waiting.current = { text: words, opts };
        setConsentAsked(true);
        return;
      }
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
    }
  }, [api, clock, commit, consent, context, failure, memory, streaming]);

  const answerConsent = useCallback(async (agree: boolean) => {
    if (!api.consent) return;
    const kept = await api.consent(agree);
    setConsent(kept); // counted on the server (coach_ai_consent)
  }, [api]);

  const value = useMemo<CoachContext>(() => ({
    messages, starters, loaded, failure, provider, error, streaming, context, setContext, refresh,
    send: (text, opts) => send(text, opts),
    consent,
    consentAsked,
    agree: async () => {
      await answerConsent(true);
      setConsentAsked(false);
      const next = waiting.current;
      waiting.current = null;
      // The waiting message goes now; agree resolves once the yes is kept, not when the reply is written.
      if (next) void send(next.text, next.opts, true);
    },
    notNow: () => { waiting.current = null; setConsentAsked(false); },
    withdraw: () => answerConsent(false),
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
    clear: async () => {
      // Clear conversation: the thread goes once the server's has (else the next load brings it back);
      // memory and the plan stay.
      try { await api.clear(); } catch (err) {
        if (failureKind(err) === 'offline') setFailure('offline');
        return false;
      }
      commit([]);
      setFilter(null);
      setQuery('');
      setSearching(false);
      return true;
    },
    linkProposal: (messageId, proposalId) => {
      commit(ref.current.map((m) => (m.id === messageId ? { ...m, proposalId } : m)));
    },
    searching, setSearching, query, setQuery, filter, setFilter, showEarlier, setShowEarlier,
  }), [messages, starters, loaded, failure, provider, error, streaming, context, refresh, send, commit, api, searching, query, filter, showEarlier, toast,
    consent, consentAsked, answerConsent]);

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
