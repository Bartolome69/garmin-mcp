// Plan's data for the screen, the session detail and the Move sheet: one fetch,
// cached on the device (offline first), the weeks outside its window fetched as the Week tab
// swipes to them (useWeeks.ts), and moving a session (a drop sends it at once; Undo is on the toast).
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { onPlanChanged, planChanged } from '../../data/planChanged';
import { onNewRuns, sawRuns } from '../../data/runsSeen';
import { useResource, type Cached, type Resource, type ResourceStore } from '../../data/resource';
import { useFlags } from '../../flags/FlagsProvider';
import { withLogged } from '../strength/logged';
import { useStrength } from '../strength/StrengthProvider';
import { applyToPlan } from '../watch/apply';
import { moveProposal } from '../watch/proposals';
import { rolledBack, settledAt } from '../watch/queue';
import { useWatch } from '../watch/WatchProvider';
import { findSession, type PlanVM } from './model';
import { drop, type DropResult, type Proposal } from './moves';
import { planSource, weekSource } from './source';
import { clearPlanCaches, removalFetchers, type RemovalFetchers, type RemovalResult, type RemoveSupport } from './removePlan';
import { mergeWeeks, planKey, useWeekSlots, type WeekFetcher, type WeekSlots, type WeekStore } from './useWeeks';

/** A drop that needs a decision: the back-to-back warning, or a refusal to say. */
export type Pending = Extract<DropResult, { kind: 'warn' } | { kind: 'refused' }>;

export type PlanState = Resource<PlanVM> & {
  /** The plan as drawn: the server's, with confirmed changes applied, watch states from the queue. */
  shown: PlanVM | null;
  pending: Pending | null;
  /**
   * Drop session `id` on `to`: moved at once (drawn on its new day and sent to the watch, Undo on the
   * toast), or asked first when it clashes. Bart, Dec 15: the old "Review and send" step sat below the
   * week, out of sight, so a dragged session looked stuck on its new day.
   */
  move: (id: string, to: string) => DropResult;
  /** "Move anyway" on the warning: moved, as a drop that passed. */
  confirmPending: () => void;
  /** "Keep it on Fri", or dismissing a refusal. */
  clearPending: () => void;
  /** The weeks outside the plan's window, fetched as the Week tab swipes to them (GET /plan/week). */
  weekSlots: WeekSlots;
  /** Remove this plan: whether this server can (GET /plan/remove, asked with the plan; a 404 is an older server) and doing it. */
  removal: {
    support: RemoveSupport;
    /** POST /plan/remove. Fully removed: the phone's copies of the plan go and Plan and Today fetch again (the no-plan state). */
    remove: () => Promise<RemovalResult>;
    /** The route went away (a 404 to the POST): Remove is no longer offered. */
    unsupported: () => void;
  };
};

const PlanContext = createContext<PlanState | null>(null);

export function PlanProvider({ children, fetcher, weekFetcher, removal = removalFetchers }: {
  children: ReactNode; fetcher?: () => Promise<PlanVM>; weekFetcher?: WeekFetcher; removal?: RemovalFetchers;
}) {
  const db = useDb();
  const { flags } = useFlags();
  const coach = flags.coach_enabled;
  const key = `plan:${coach ? 'coach' : 'plain'}`;
  const source = useMemo(() => fetcher ?? planSource(coach), [fetcher, coach]);
  const store = useMemo<ResourceStore<PlanVM> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<PlanVM>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key]);
  const resource = useResource(source, store, undefined, { key, foreground: true });
  const { refresh } = resource;
  // Weeks outside the window, asked for on demand: held on the phone under the plan's own key and the plan's identity (a
  // week of a plan that was replaced is never read back under the new one), and asked for again whenever the plan was.
  const planId = planKey(resource.data?.plan);
  const weekStore = useMemo<WeekStore | undefined>(() => db && planId ? {
    load: (monday) => kv(db).get(`${key}:${planId}:week:${monday}`),
    save: (monday, value) => kv(db).set(`${key}:${planId}:week:${monday}`, value),
  } : undefined, [db, key, planId]);
  const weekFetch = useMemo(() => weekFetcher ?? weekSource(coach), [weekFetcher, coach]);
  const windowStarts = useMemo(() => new Set((resource.data?.weeks ?? []).map((w) => w.start)), [resource.data]);
  const inWindow = useCallback((monday: string) => windowStarts.has(monday), [windowStarts]);
  const weekSlots = useWeekSlots({ enabled: !!resource.data, fetcher: weekFetch, store: weekStore, key, resetOn: resource.fetchedAt, inWindow, planId });
  // A plan made elsewhere (onboarding from "Create a plan"): fetch it rather than keep the empty one.
  useEffect(() => onPlanChanged(() => { refresh(); }), [refresh]);
  // A run Today has and Plan doesn't (Today refreshed after it synced): Plan reads again, fresh, so its session
  // shows done without a pull here too (Dec 17).
  useEffect(() => onNewRuns('plan', () => { refresh({ fresh: true }); }), [refresh]);
  const planData = resource.data;
  useEffect(() => { if (planData) sawRuns('plan', planData.currentWeek, planRunIds(planData)); }, [planData]);
  const watch = useWatch();
  // Easier / Harder went through: the server made a new version of the session (its new
  // targets, a new id, not stepped again), so Plan and Today ask for it rather than keep
  // drawing the old one. Only a send seen going through here: ops read back from the
  // device at launch are already in the plan the launch fetches.
  const adjustStates = useRef(new Map<string, string>());
  useEffect(() => {
    const through = (state: string | undefined) => state === 'changed_pending_sync' || state === 'on_watch';
    let fresh = false;
    for (const o of watch.ops) {
      if (!o.batch.startsWith('adjust:')) continue;
      const was = adjustStates.current.get(o.id);
      if (was !== undefined && !through(was) && through(o.state)) fresh = true;
      adjustStates.current.set(o.id, o.state);
    }
    if (fresh) planChanged();
  }, [watch.ops]);
  // Asked whenever the plan was fetched: what Remove would take off changes with the plan. A failure to ask (offline,
  // Garmin busy) keeps what was known, or offers no Remove: never an action that can't work.
  const [support, setSupport] = useState<RemoveSupport>({ state: 'unknown' });
  const removalRef = useRef(removal);
  removalRef.current = removal;
  const hasPlan = !!resource.data?.weeks.length;
  useEffect(() => {
    if (!hasPlan) return;
    let live = true;
    removalRef.current.preview().then(
      (preview) => { if (live) setSupport(preview ? { state: 'ready', preview } : { state: 'unsupported' }); },
      () => {},
    );
    return () => { live = false; };
  }, [hasPlan, resource.fetchedAt]);
  const remove = useCallback(async (): Promise<RemovalResult> => {
    const result = await removalRef.current.remove();
    // Removed in full, or nothing of Daash's was left: the plan the phone holds is gone. A partial removal keeps
    // it, so the plan still shows what Garmin didn't take off and Remove is still there to try again.
    if ((result.removed && !result.partial) || (!result.removed && result.reason === 'none')) {
      await clearPlanCaches(db).catch(() => {});
      setSupport({ state: 'unknown' });
      planChanged();
    }
    return result;
  }, [db]);
  const unsupported = useCallback(() => setSupport({ state: 'unsupported' }), []);
  const [pending, setPending] = useState<Pending | null>(null);
  // The plan with confirmed changes: what a new drop is checked against. A change goes from it once a
  // fetch after it went through has it (so a moved session isn't drawn twice: the server's and ours).
  // The weeks asked for are part of it, so a session on any of them opens, moves and sends like one in the window.
  const merged = useMemo(() => (resource.data ? mergeWeeks(resource.data, weekSlots.held) : null), [resource.data, weekSlots.held]);
  // A strength session logged on this phone is done, over all of that (features/strength/logged.ts).
  const { saved } = useStrength();
  const base = useMemo(() => (merged ? withLogged(applyToPlan(merged, watch.applied, watch.ops, resource.fetchedAt), saved) : null),
    [merged, watch.applied, watch.ops, resource.fetchedAt, saved]);

  // A move or swap that went through: Plan and Today ask the server again, which has the session under the id
  // Garmin gave it on its new day. One that changed nothing (refused before any of it went) snaps back, and says why.
  const planBatches = useRef(new Map<string, 'live' | 'settled' | 'back'>());
  useEffect(() => {
    let fresh = false;
    for (const p of watch.applied) {
      if (!p.batch || planBatches.current.get(p.batch) === 'settled' || planBatches.current.get(p.batch) === 'back') continue;
      if (rolledBack(watch.ops, p.batch)) {
        planBatches.current.set(p.batch, 'back');
        const why = watch.ops.find((o) => o.batch === p.batch && o.state === 'failed')?.error ?? 'Not sent.';
        if (p.source === 'move') setPending({ kind: 'refused', message: `Couldn’t move it, so it stays on its day. ${why}` });
      } else if (settledAt(watch.ops, p.batch) != null) {
        planBatches.current.set(p.batch, 'settled');
        fresh = true;
      } else planBatches.current.set(p.batch, 'live');
    }
    if (fresh) planChanged();
  }, [watch.applied, watch.ops]);

  // The drop goes straight out: drawn on the new day now (Sending, then On your watch), Undo on the toast.
  const send = useCallback((p: Proposal, warned: boolean) => {
    const s = base ? findSession(base, p.id) : null;
    if (!base || !s) return;
    const staged = moveProposal(base, s, p.to, warned);
    watch.stage(staged);
    watch.confirm(staged.id);
  }, [base, watch]);

  const move = useCallback((id: string, to: string): DropResult => {
    if (!base) return { kind: 'none' };
    const result = drop(base, id, to);
    if (result.kind === 'propose') { setPending(null); send(result.proposal, false); }
    else if (result.kind === 'warn' || result.kind === 'refused') setPending(result);
    return result;
  }, [base, send]);

  const value = useMemo<PlanState>(() => ({
    ...resource,
    shown: base,
    pending,
    move,
    confirmPending: () => { if (pending?.kind === 'warn') send(pending.proposal, true); setPending(null); },
    clearPending: () => setPending(null),
    weekSlots,
    removal: { support, remove, unsupported },
  }), [resource, base, pending, move, send, weekSlots, support, remove, unsupported]);

  return <PlanContext.Provider value={value}>{children}</PlanContext.Provider>;
}

export function usePlan(): PlanState {
  const p = useContext(PlanContext);
  if (!p) throw new Error('usePlan outside PlanProvider');
  return p;
}

/** This week's recorded runs, as Plan's week has them: done sessions and runs off the plan. */
export function planRunIds(vm: PlanVM): string[] {
  const week = vm.weeks.find((w) => w.start === vm.currentWeek);
  if (!week) return [];
  return week.days.flatMap((d) => [
    ...d.sessions.filter((x) => x.done && x.runId).map((x) => String(x.runId)),
    ...(d.extras ?? []).filter((x) => x.runId).map((x) => String(x.runId)),
  ]);
}
