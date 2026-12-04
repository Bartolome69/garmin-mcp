// Plan's data for the screen, the session detail and the Move sheet: one fetch,
// cached on the device (offline first), the weeks outside its window fetched as the Week tab
// swipes to them (useWeeks.ts), and the one move waiting for a confirm.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { onPlanChanged, planChanged } from '../../data/planChanged';
import { useResource, type Cached, type Resource, type ResourceStore } from '../../data/resource';
import { useFlags } from '../../flags/FlagsProvider';
import { applyToPlan } from '../watch/apply';
import { useWatch } from '../watch/WatchProvider';
import type { PlanVM } from './model';
import { drop, withProposal, type DropResult, type Proposal } from './moves';
import { planSource, weekSource } from './source';
import { clearPlanCaches, removalFetchers, type RemovalFetchers, type RemovalResult, type RemoveSupport } from './removePlan';
import { mergeWeeks, planKey, useWeekSlots, type WeekFetcher, type WeekSlots, type WeekStore } from './useWeeks';

/** A drop that needs a decision: the back-to-back warning, or a refusal to say. */
export type Pending = Extract<DropResult, { kind: 'warn' } | { kind: 'refused' }>;

export type PlanState = Resource<PlanVM> & {
  /** The plan as drawn: the server's, with confirmed changes and the proposed move applied, watch states from the queue. */
  shown: PlanVM | null;
  proposal: Proposal | null;
  /** The proposed move came through the back-to-back warning ("Move anyway"). */
  warned: boolean;
  pending: Pending | null;
  /** Drop session `id` on `to`: proposes it, or asks first when it clashes. */
  move: (id: string, to: string) => DropResult;
  /** "Move anyway" on the warning. */
  confirmPending: () => void;
  /** "Keep it on Fri", or dismissing a refusal. */
  clearPending: () => void;
  /** Undo the proposed move. */
  clearProposal: () => void;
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
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [warned, setWarned] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  // The plan with confirmed changes: what a new drop is checked against.
  // The weeks asked for are part of it, so a session on any of them opens, moves and sends like one in the window.
  const merged = useMemo(() => (resource.data ? mergeWeeks(resource.data, weekSlots.held) : null), [resource.data, weekSlots.held]);
  const base = useMemo(() => (merged ? applyToPlan(merged, watch.applied, watch.ops) : null),
    [merged, watch.applied, watch.ops]);

  // Once the move is confirmed, the queue draws it; the local proposal goes.
  useEffect(() => {
    if (proposal && watch.applied.some((p) => p.id === `move:${proposal.id}:${proposal.to}`)) { setProposal(null); setWarned(false); }
  }, [proposal, watch.applied]);

  const move = useCallback((id: string, to: string): DropResult => {
    if (!base) return { kind: 'none' };
    // One move at a time: a new drop replaces the one waiting.
    const result = drop(base, id, to);
    if (result.kind === 'propose') { setPending(null); setProposal(result.proposal); setWarned(false); }
    else if (result.kind === 'warn' || result.kind === 'refused') setPending(result);
    return result;
  }, [base]);

  const value = useMemo<PlanState>(() => ({
    ...resource,
    shown: base ? withProposal(base, proposal) : null,
    proposal,
    warned,
    pending,
    move,
    confirmPending: () => { if (pending?.kind === 'warn') { setProposal(pending.proposal); setWarned(true); } setPending(null); },
    clearPending: () => setPending(null),
    clearProposal: () => { setProposal(null); setWarned(false); },
    weekSlots,
    removal: { support, remove, unsupported },
  }), [resource, base, proposal, warned, pending, move, weekSlots, support, remove, unsupported]);

  return <PlanContext.Provider value={value}>{children}</PlanContext.Provider>;
}

export function usePlan(): PlanState {
  const p = useContext(PlanContext);
  if (!p) throw new Error('usePlan outside PlanProvider');
  return p;
}
