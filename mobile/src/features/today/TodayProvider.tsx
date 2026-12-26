import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';

import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { markFirstScreenLoaded } from '../../data/launch';
import { localToday } from '../../data/today';
import { onPlanChanged } from '../../data/planChanged';
import { onNewRuns, sawRuns } from '../../data/runsSeen';
import { useResource, type Cached, type Resource, type ResourceStore } from '../../data/resource';
import { useFlags } from '../../flags/FlagsProvider';
import type { Readiness, TodayVM } from './model';
import { todaySource } from './source';

const TodayContext = createContext<Resource<TodayVM> | null>(null);

/** Today's data for the screen and its sheets: one fetch, cached on the device per Coach setting. */
export function TodayProvider({ children, fetcher }: { children: ReactNode; fetcher?: () => Promise<TodayVM> }) {
  const db = useDb();
  const { flags } = useFlags();
  const coach = flags.coach_enabled;
  const source = useMemo(() => fetcher ?? todaySource(coach), [fetcher, coach]);
  const store = useMemo<ResourceStore<TodayVM> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<TodayVM>>(`today:${coach ? 'coach' : 'plain'}`),
    save: (value) => kv(db).set(`today:${coach ? 'coach' : 'plain'}`, value),
  } : undefined, [db, coach]);
  const resource = useResource(source, store, undefined, { foreground: true });
  const { refresh, settled } = resource;
  useEffect(() => { if (settled) markFirstScreenLoaded(); }, [settled]);
  // A plan made elsewhere (onboarding): today's session comes from it.
  useEffect(() => onPlanChanged(() => { refresh(); }), [refresh]);
  // A run Plan has and Today doesn't (Plan was pulled after it synced): Today reads again, fresh.
  useEffect(() => onNewRuns('today', () => { refresh({ fresh: true }); }), [refresh]);
  const data = resource.data;
  useEffect(() => { if (data) sawRuns('today', data.week.days[0]?.date ?? data.date, todayRunIds(data)); }, [data]);
  return <TodayContext.Provider value={resource}>{children}</TodayContext.Provider>;
}

/** This week's recorded runs, as Today's week strip has them. */
export function todayRunIds(vm: TodayVM): string[] {
  return vm.week.days.filter((d) => d.status === 'done' && d.runId).map((d) => String(d.runId));
}

export function useToday(): Resource<TodayVM> {
  const r = useContext(TodayContext);
  if (!r) throw new Error('useToday outside TodayProvider');
  return r;
}

/**
 * This morning's readiness, for a planned session dated today, from Today's saved copy: the Plan tab sits outside
 * TodayProvider. Null for another day's session, or when the saved copy isn't today's.
 */
export function useTodayReadiness(day: string | undefined): Readiness | null {
  const db = useDb();
  const { flags } = useFlags();
  const key = `today:${flags.coach_enabled ? 'coach' : 'plain'}`;
  const [held, setHeld] = useState<TodayVM | null>(null);
  const wanted = !!day && day === localToday();
  useEffect(() => {
    if (!db || !wanted) return;
    let live = true;
    kv(db).get<Cached<TodayVM>>(key).then((c) => { if (live) setHeld(c?.data ?? null); }, () => {});
    return () => { live = false; };
  }, [db, key, wanted]);
  return wanted && held?.date === day ? held.readiness : null;
}
