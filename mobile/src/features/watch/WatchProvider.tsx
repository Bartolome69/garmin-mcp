// The watch queue, running (build prompt, sections 5.8 and 7). The only code that
// calls a transport: every write to the watch is confirmed here, sent in order,
// retried with backoff when it may pass, and followed until the watch has it.
// Stored on the device, so a send survives the app closing.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { track } from '../../analytics/analytics';
import { sendPlace, type SendPlace } from '../../analytics/screens';
import { announce } from '../../ui/motion';

import { useDb } from '../../db/DbContext';
import { useFlags } from '../../flags/FlagsProvider';
import type { Watch } from '../plan/model';
import { changesPlan, confirmProblem, type Proposal } from './model';
import { proposalSource, type ProposalRequest } from './proposals';
import { accepted, batchWords, confirmOps, failed, isDue, isSettled, latestFor, onWatch, resend as resendOp, waitsOnEarlier, watchFor, type WatchOp } from './queue';
import { memoryStore, sqlStore, type WatchStore } from './store';
import { FakeGarmin, SEND_TIMEOUT_MS, SendFailure, serverTransport, withTimeout, type Connection, type WatchTransport } from './transport';
import { sampleData } from '../../data/sample';

export type WatchContext = {
  ops: WatchOp[];
  connection: Connection;
  /** Confirmed plan changes, drawn until the server's plan has them. */
  applied: Proposal[];
  stage: (p: Proposal) => void;
  draft: (id: string) => Proposal | null;
  propose: (req: ProposalRequest) => Promise<Proposal>;
  /** The confirm sheet's "Confirm and send": the proposal's lines become operations. Returns the batch. */
  confirm: (id: string) => string | null;
  resend: (opId: string) => void;
  pump: () => Promise<void>;
  watchFor: (sessionId: string, base: Watch | null) => Watch | null;
  opFor: (sessionId: string) => WatchOp | null;
  /** "Changed your mind? · Remove from watch", after a batch that put something on the watch went through. */
  toast: { batch: string } | null;
  dismissToast: () => void;
  /** Sign out: forget every operation, draft and toast; a send already under way is dropped, not saved back. */
  reset: () => void;
};

const Ctx = createContext<WatchContext | null>(null);

const DEFAULT_CONNECTION: Connection = { provider: 'Garmin', device: null, syncedAt: null };
export const PUMP_EVERY_MS = 5000;
export const POLL_SYNC_EVERY_MS = 30000;

export function defaultTransport(): WatchTransport {
  // A development build sends to a stand-in Garmin; EXPO_PUBLIC_DAASH_WATCH=fail makes the first try fail.
  if (sampleData()) return new FakeGarmin(process.env.EXPO_PUBLIC_DAASH_WATCH === 'fail' ? ['timeout'] : [], 'ok', 2);
  return serverTransport(DEFAULT_CONNECTION);
}

export function WatchProvider({ children, transport: given, store: givenStore, clock = Date.now, auto = true, pollEveryMs = POLL_SYNC_EVERY_MS, source }: {
  children: ReactNode;
  transport?: WatchTransport;
  store?: WatchStore;
  clock?: () => number;
  /** Pump on a timer and when the app comes back (off in tests, which pump by hand). */
  auto?: boolean;
  pollEveryMs?: number;
  source?: (req: ProposalRequest) => Promise<Proposal>;
}) {
  const db = useDb();
  const { flags } = useFlags();
  const transport = useMemo(() => given ?? defaultTransport(), [given]);
  const store = useMemo(() => givenStore ?? (db ? sqlStore(db, clock) : memoryStore()), [givenStore, db]); // eslint-disable-line react-hooks/exhaustive-deps
  const fetchProposal = useMemo(() => source ?? proposalSource(flags.coach_enabled), [source, flags.coach_enabled]);

  const [ops, setOps] = useState<WatchOp[]>([]);
  const opsRef = useRef<WatchOp[]>([]);
  const [applied, setApplied] = useState<Proposal[]>([]);
  const drafts = useRef(new Map<string, Proposal>());
  const [, bump] = useState(0);
  const [toast, setToast] = useState<{ batch: string } | null>(null);
  const toasted = useRef(new Set<string>());
  const pumping = useRef(false);
  const again = useRef(false);
  const lastPoll = useRef(0);
  // What was last said about each batch: a send is announced here, once per change, however
  // many screens show its status (and on iOS, which has no live regions).
  const said = useRef(new Map<string, string>());
  // Bumped by reset: work begun before it (a pump waiting on Garmin) writes nothing after it.
  const generation = useRef(0);
  // The launch funnel (Dec 15): where each staged change was started, and each batch confirmed in this
  // process that hasn't said how its send went. native_watch_send goes once per batch, at its first
  // outcome: every operation through (ok) or one failed (failed). Nothing about the workout.
  const placeOf = useRef(new Map<string, SendPlace>());
  const reporting = useRef(new Map<string, SendPlace>());

  useEffect(() => { store.load().then((loaded) => { opsRef.current = loaded; setOps(loaded); }).catch(() => {}); }, [store]);

  /** `quiet`: an automatic retry starting, not said (only what it comes to, if that's new). */
  const update = useCallback(async (changed: WatchOp[], { quiet = false, gen = generation.current } = {}) => {
    if (!changed.length || gen !== generation.current) return;
    const byId = new Map(opsRef.current.map((o) => [o.id, o]));
    for (const o of changed) byId.set(o.id, o);
    opsRef.current = [...byId.values()];
    setOps(opsRef.current);
    for (const batch of new Set(changed.map((o) => o.batch))) {
      const all = opsRef.current.filter((o) => o.batch === batch);
      const where = reporting.current.get(batch);
      if (where && (all.some((o) => o.state === 'failed') || all.every(isSettled))) {
        reporting.current.delete(batch);
        track('native_watch_send', { result: all.some((o) => o.state === 'failed') ? 'failed' : 'ok', where });
      }
      // A batch that put something on the watch, all through: offer the way back once. Not new
      // targets (Easier / Harder): the server put a new version in the old one's place, so
      // removing "it" wouldn't take the old targets back. Send the targets you want instead.
      const offer = !toasted.current.has(batch) && !batch.startsWith('adjust:') && all.every(isSettled) && all.some((o) => o.kind !== 'remove');
      if (offer) {
        toasted.current.add(batch);
        setToast({ batch });
      }
      const words = quiet ? null : batchWords(all, transport.connection().device);
      if (words && words !== said.current.get(batch)) {
        said.current.set(batch, words);
        announce(offer ? `${words}. Changed your mind? Remove from watch.` : words);
      }
    }
    await store.save(changed).catch(() => {});
  }, [store, transport]);

  const pump = useCallback(async () => {
    if (pumping.current) { again.current = true; return; }
    pumping.current = true;
    const gen = generation.current;
    try {
      do {
        again.current = false;
        // One at a time, looked for afresh after each: an operation held behind an earlier one of its batch
        // (a move's add behind its remove) goes in the same pass once that one went through.
        const tried = new Set<string>();
        for (;;) {
          if (gen !== generation.current) return;
          const all = opsRef.current;
          // Behind an operation that failed and won't try again by itself: this one won't go either. Said
          // as not sent, so the batch reads as one failure (and a move that changed nothing snaps back).
          const stuck = all.filter((o) => o.state === 'sending' && waitsOnEarlier(o, all)
            && all.some((e) => e.batch === o.batch && e.state === 'failed' && e.nextAttemptAt == null));
          if (stuck.length) {
            const why = (o: WatchOp) => all.find((e) => e.batch === o.batch && e.state === 'failed')?.error ?? 'Not sent.';
            await update(stuck.map((o) => ({ ...o, state: 'failed' as const, error: why(o), nextAttemptAt: null, updatedAt: clock() })), { quiet: true, gen });
            continue;
          }
          const due = all.find((o) => !tried.has(o.id) && isDue(o, clock()) && !waitsOnEarlier(o, all));
          if (!due) break;
          tried.add(due.id);
          let op = due.state === 'failed' ? resendOp(due, clock()) : due;
          if (op !== due) await update([op], { quiet: true, gen });
          try {
            const r = await withTimeout(transport.send(op), SEND_TIMEOUT_MS);
            op = accepted(op, r.synced, clock());
          } catch (err) {
            op = err instanceof SendFailure ? failed(op, err.kind, clock(), err.detail) : failed(op, 'offline', clock());
          }
          await update([op], { gen });
        }
        const waiting = opsRef.current.filter((o) => o.state === 'changed_pending_sync');
        if (waiting.length && clock() - lastPoll.current >= pollEveryMs) {
          lastPoll.current = clock();
          const ids = new Set(await transport.synced(waiting).catch(() => [] as string[]));
          await update(waiting.filter((o) => ids.has(o.id)).map((o) => onWatch(o, clock())), { gen });
        }
      } while (again.current && gen === generation.current);
    } finally {
      pumping.current = false;
    }
  }, [transport, update, clock, pollEveryMs]);

  useEffect(() => {
    if (!auto) return;
    const busy = ops.some((o) => o.state === 'sending' || o.state === 'changed_pending_sync' || (o.state === 'failed' && o.nextAttemptAt != null));
    const sub = AppState.addEventListener('change', (s) => { if (s === 'active') pump(); });
    const timer = busy ? setInterval(pump, PUMP_EVERY_MS) : null;
    return () => { sub.remove(); if (timer) clearInterval(timer); };
  }, [auto, ops, pump]);

  const value = useMemo<WatchContext>(() => ({
    ops,
    connection: transport.connection(),
    applied,
    stage: (p) => { drafts.current.set(p.id, p); placeOf.current.set(p.id, sendPlace()); bump((n) => n + 1); },
    draft: (id) => drafts.current.get(id) ?? null,
    propose: async (req) => {
      const where = sendPlace();
      const p = await fetchProposal(req);
      drafts.current.set(p.id, p); placeOf.current.set(p.id, where); bump((n) => n + 1);
      return p;
    },
    confirm: (id) => {
      const p = drafts.current.get(id);
      if (!p || !p.ops.length) return null;
      // A workout with a problem is never sent, and no part of the proposal is: all or nothing.
      if (confirmProblem(p)) return null;
      const batch = `${id}@${clock()}`;
      // A removal isn't a send.
      if (p.ops.some((o) => o.kind !== 'remove')) reporting.current.set(batch, placeOf.current.get(id) ?? sendPlace());
      placeOf.current.delete(id);
      update(confirmOps(p.ops, batch, clock())).then(() => { if (auto) pump(); });
      if (changesPlan(p)) setApplied((a) => [...a, { ...p, batch }]);
      // A move is drawn on its new day at once, so its way back is offered at once too (Undo), not after Garmin answers.
      if (p.source === 'move') { toasted.current.add(batch); setToast({ batch }); }
      drafts.current.delete(id);
      return batch;
    },
    resend: (opId) => {
      const op = opsRef.current.find((o) => o.id === opId);
      // With the rest of its batch that didn't go: a move's add held behind its failed remove goes again with it.
      const again = op ? opsRef.current.filter((o) => o.batch === op.batch && (o.id === opId || o.state === 'failed')) : [];
      if (again.length) update(again.map((o) => resendOp(o, clock()))).then(() => { if (auto) pump(); });
    },
    pump,
    watchFor: (sessionId, base) => watchFor(ops, sessionId, base),
    opFor: (sessionId) => latestFor(ops, sessionId),
    toast,
    dismissToast: () => setToast(null),
    reset: () => {
      generation.current += 1;
      opsRef.current = [];
      setOps([]);
      setApplied([]);
      drafts.current.clear();
      placeOf.current.clear();
      reporting.current.clear();
      toasted.current.clear();
      said.current.clear();
      setToast(null);
    },
  }), [ops, transport, applied, fetchProposal, update, pump, auto, toast, clock]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

/** The watch queue when there is one: null outside its provider. */
export function useWatchOptional(): WatchContext | null {
  return useContext(Ctx);
}

export function useWatch(): WatchContext {
  const c = useContext(Ctx);
  if (!c) throw new Error('useWatch outside WatchProvider');
  return c;
}
