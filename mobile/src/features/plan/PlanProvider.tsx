// Plan's data for the screen, the session detail and the Move sheet: one fetch,
// cached on the device (offline first), the weeks outside its window fetched as the Week tab
// swipes to them (useWeeks.ts), and the one move waiting for a confirm.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from 'react';

import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { onPlanChanged, planChanged } from '../../data/planChanged';
import { useResource, type Cached, type Resource, type ResourceStore } from '../../data/resource';
import { useFlags } from '../../flags/FlagsProvider';
import { useEntitlement } from '../plus/EntitlementsProvider';
import { applyToPlan } from '../watch/apply';
import { useWatch } from '../watch/WatchProvider';
import type { PlanVM } from './model';
import { drop, withProposal, type DropResult, type Proposal } from './moves';
import { planSource, weekSource } from './source';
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
};

const PlanContext = createContext<PlanState | null>(null);

export function PlanProvider({ children, fetcher, weekFetcher }: { children: ReactNode; fetcher?: () => Promise<PlanVM>; weekFetcher?: WeekFetcher }) {
  const db = useDb();
  const { flags } = useFlags();
  const coach = flags.coach_enabled;
  // Plus or a running free week: the server adds the prediction trend.
  const { plus, ready } = useEntitlement();
  const key = `plan:${coach ? 'coach' : 'plain'}:${plus ? 'plus' : 'free'}`;
  const source = useMemo(() => fetcher ?? planSource(coach, plus), [fetcher, coach, plus]);
  const store = useMemo<ResourceStore<PlanVM> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<PlanVM>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key]);
  // Nothing is read or fetched until Plus is known, so a Plus runner never gets the
  // Free plan first. Plus starting (or ending) changes the key: that plan's copy
  // draws and the server is asked again at once (data/resource.ts).
  const resource = useResource(source, store, undefined, { enabled: ready, key, foreground: true });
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
  const weekSlots = useWeekSlots({ enabled: ready && !!resource.data, fetcher: weekFetch, store: weekStore, key, resetOn: resource.fetchedAt, inWindow, planId });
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
  }), [resource, base, proposal, warned, pending, move, weekSlots]);

  return <PlanContext.Provider value={value}>{children}</PlanContext.Provider>;
}

export function usePlan(): PlanState {
  const p = useContext(PlanContext);
  if (!p) throw new Error('usePlan outside PlanProvider');
  return p;
}
