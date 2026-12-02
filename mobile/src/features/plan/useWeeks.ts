// The scheduler for weeks fetched on demand (weekStore.ts is the state): given the week shown it
// asks for that week and both its neighbours (the previous one too: the back-to-back check across a
// Sunday and a Monday needs it), reads a copy from the phone first, groups what is missing into
// calls of up to four consecutive weeks, keeps at most two calls on their way, ignores replies that
// are no longer wanted (a fetch cannot be cancelled, so a stale answer is dropped when it arrives),
// launches the calls nearest the week shown first and skips those for weeks the person has already swiped
// past, drops every held week when the plan itself was replaced, and stops asking once the server has said it
// has no such route (an older server), looking again after the plan is fetched again.
import { useCallback, useEffect, useMemo, useReducer, useRef } from 'react';

import { ApiError, Offline } from '../../api/errors';
import type { Cached } from '../../data/resource';
import type { PlanVM, PlanWeek, WeekStatus } from './model';
import {
  checkReply, heldWeeks, initialWeeks, MAX_IN_FLIGHT, nearby, runsOf, slotView, wantsFetch, weekReducer,
  type SlotView, type WeekAction, type WeekFailure, type WeekReply,
} from './weekStore';
import { daysBetween } from '../../data/today';
import { addDays } from '../../domain/format';

/** What the provider hands the Plan tab: what each week outside the window says, and a way to ask for more. */
export type WeekSlots = {
  /** What the page of this Monday draws when the week is not in the plan's own window. */
  view: (monday: string) => SlotView;
  /** The week shown changed (or the screen opened): ask for it and its neighbours. `retry`: look again at a week that failed. */
  want: (shown: string, retry?: boolean) => void;
  /** "Try again" on a week's page. */
  retry: (monday: string) => void;
  /** Whether the server is known to lack the route (an older one). */
  unsupported: boolean;
  /** The held weeks that have sessions. */
  held: PlanWeek[];
};

/** A copy of one week on the phone: its week and how it stood to the plan. */
export type StoredWeek = { week: PlanWeek; apiStatus: WeekStatus };
export type WeekStore = {
  load(monday: string): Promise<Cached<StoredWeek> | null>;
  save(monday: string, value: Cached<StoredWeek>): Promise<void>;
};

/** One call of the route: `count` consecutive weeks from the Monday `start`. */
export type WeekFetcher = (start: string, count: number) => Promise<WeekReply>;

/** The kind of failure a screen says: offline, an older server (404), or anything else. */
export function weekFailure(err: unknown): WeekFailure {
  if (err instanceof Offline) return 'offline';
  if (err instanceof ApiError && err.status === 404) return 'unsupported';
  return 'error';
}

/** The plan with the weeks that were asked for in place: the window's own weeks win, the rest are added, oldest first. The same object when there is nothing to add. */
export function mergeWeeks(vm: PlanVM, extra: PlanWeek[]): PlanVM {
  const have = new Set(vm.weeks.map((w) => w.start));
  const add = extra.filter((w) => !have.has(w.start));
  if (!add.length) return vm;
  return { ...vm, weeks: [...vm.weeks, ...add].sort((a, b) => (a.start < b.start ? -1 : a.start > b.start ? 1 : 0)) };
}

/** Which plan a held week belongs to: its id, and where it starts and how long it is, so a plan replaced under the same label is another. */
export function planKey(plan: { id?: string | null; start?: string | null; weeks?: number | null; raceDate?: string | null } | null | undefined): string | null {
  if (!plan) return null;
  return [plan.id ?? '', plan.start ?? '', plan.weeks ?? '', plan.raceDate ?? ''].join('|');
}

const weeksApart = (a: string, b: string): number => Math.abs(daysBetween(a, b)) / 7;

export function useWeekSlots(i: {
  enabled: boolean; fetcher: WeekFetcher; store?: WeekStore; key: string; resetOn: unknown; now?: () => number;
  /** The plan the weeks belong to (planKey): when it changes, nothing held is kept. */
  planId?: string | null;
  /** A week the plan already holds (its own window): never asked for here. */
  inWindow?: (monday: string) => boolean;
}): WeekSlots {
  const { key, resetOn } = i;
  const planId = i.planId ?? null;
  const [state, dispatch] = useReducer(weekReducer, planId, initialWeeks);
  // The reducer is pure, so a copy kept in step lets the scheduler see its own latest actions before React has drawn them.
  const mirror = useRef(state);
  const apply = useCallback((a: WeekAction) => { mirror.current = weekReducer(mirror.current, a); dispatch(a); }, []);
  const latest = useRef(i);
  latest.current = i;
  const seq = useRef(0);
  const calls = useRef(0);
  const queue = useRef<{ start: string; count: number }[]>([]);
  const busy = useRef(new Set<string>());
  const shown = useRef<string | null>(null);
  const clock = () => (latest.current.now ?? Date.now)();

  const pump = useCallback((): void => {
    while (calls.current < MAX_IN_FLIGHT && queue.current.length) {
      // The call nearest the week shown goes first, and a week the person has already swiped past is not asked for
      // (it is asked for again if they come back): a fast swipe does not leave the week it ends on waiting behind the ones it crossed.
      const at = shown.current;
      if (at) queue.current.sort((a, b) => weeksApart(a.start, at) - weeksApart(b.start, at));
      const run = queue.current.shift()!;
      const wanted = at ? new Set(nearby(at)) : null;
      const mondays = Array.from({ length: run.count }, (_, k) => addDays(run.start, 7 * k))
        .filter((m) => (!wanted || wanted.has(m)) && !busy.current.has(m) && wantsFetch(mirror.current, m, clock()));
      if (!mondays.length) continue;
      void launch(mondays);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const launch = useCallback(async (mondays: string[]): Promise<void> => {
    // The weeks of a run are consecutive (runsOf), and filtering can leave a gap: one call per contiguous piece.
    const pieces = runsOf(mondays);
    if (pieces.length > 1) { pieces.forEach((p) => queue.current.unshift(p)); pump(); return; }
    const { fetcher, store } = latest.current;
    const epoch = mirror.current.epoch;
    const mine = new Map(mondays.map((m) => [m, ++seq.current]));
    for (const [m, s] of mine) { busy.current.add(m); apply({ type: 'request', start: m, seq: s, epoch }); }
    calls.current += 1;
    try {
      const reply = await fetcher(mondays[0], mondays.length);
      const got = checkReply(reply, mondays);
      const at = clock();
      if (!got) {
        for (const [m, s] of mine) apply({ type: 'failure', start: m, seq: s, epoch, kind: 'error', at });
      } else {
        for (const [m, s] of mine) {
          const w = got.get(m)!;
          apply({ type: 'success', start: m, seq: s, epoch, week: w.week, apiStatus: w.apiStatus, fetchedAt: at });
          // A reply that is no longer wanted is still a true copy of its week for the variant it was asked for.
          void store?.save(m, { data: { week: w.week, apiStatus: w.apiStatus }, fetchedAt: at }).catch(() => {});
        }
      }
    } catch (err) {
      const kind = weekFailure(err);
      const at = clock();
      for (const [m, s] of mine) apply({ type: 'failure', start: m, seq: s, epoch, kind, at });
    } finally {
      calls.current -= 1;
      for (const m of mine.keys()) busy.current.delete(m);
      pump();
    }
  }, [apply, pump]);

  const ask = useCallback((mondays: string[]): void => {
    const need = mondays.filter((m) => !busy.current.has(m) && wantsFetch(mirror.current, m, clock()));
    if (!need.length) return;
    queue.current.push(...runsOf(need));
    pump();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pump]);

  const want = useCallback((monday: string, retry = false): void => {
    if (!latest.current.enabled) return;
    shown.current = monday;
    const near = nearby(monday).filter((m) => !latest.current.inWindow?.(m));
    if (retry) {
      const s = mirror.current.slots[monday];
      if (s && (s.status === 'error' || s.status === 'offline') && !s.busy) apply({ type: 'retry', start: monday });
    }
    const store = latest.current.store;
    const unknown = near.filter((m) => !mirror.current.slots[m]);
    if (!store || !unknown.length) { ask(near); return; }
    // A copy on the phone draws at once (stale), then the server is asked.
    const epoch = mirror.current.epoch;
    void Promise.all(unknown.map(async (m) => {
      const cached = await store.load(m).catch(() => null);
      if (cached && mirror.current.epoch === epoch) apply({ type: 'hydrate', start: m, week: cached.data.week, apiStatus: cached.data.apiStatus, fetchedAt: cached.fetchedAt });
    })).then(() => { if (mirror.current.epoch === epoch && shown.current === monday) ask(near); });
  }, [apply, ask]);

  const retryWeek = useCallback((monday: string): void => {
    apply({ type: 'retry', start: monday });
    ask([monday]);
  }, [apply, ask]);

  // Everything held is in doubt when the plan was fetched again, changed, or is another variant: replies on their way are dropped,
  // held weeks stay drawn and are asked for again when they are near the one shown.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    queue.current = [];
    busy.current.clear();
    apply({ type: 'reset', planId });
    if (shown.current) want(shown.current);
  }, [key, resetOn, planId, apply, want]);

  const view = useCallback((monday: string): SlotView => slotView(state, monday), [state]);
  const held = useMemo(() => heldWeeks(state), [state]);
  return useMemo(() => ({ view, want, retry: retryWeek, unsupported: state.support === 'no', held }), [view, want, retryWeek, state.support, held]);
}
