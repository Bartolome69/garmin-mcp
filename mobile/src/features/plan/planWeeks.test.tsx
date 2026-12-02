// Weeks fetched on demand across the whole block: the provider asks for the week shown and both
// neighbours, in as few calls as it can, keeps at most two on their way, draws a copy from the phone at once,
// ignores a reply that is no longer wanted (a late week 8 never lands on week 9, a reply from before a refresh
// is dropped), says honestly when an older server has no such route, and merges what it holds into the plan the
// session detail, the move sheet and the watch queue all read.
import { afterEach, beforeEach, describe, expect, it } from '@jest/globals';
import { act, render, screen } from '@testing-library/react-native';
import type { ReactNode } from 'react';
import { Text as RNText } from 'react-native';

import { ApiError, Offline } from '../../api/errors';
import { setSampleDataForTests } from '../../data/sample';
import { DbContext } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { migratedNodeDb } from '../../db/testing/nodeDb';
import type { Db } from '../../db/types';
import { addDays } from '../../domain/format';
import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { mondayOfWeek, planAt, planVM } from '../../testing/plans';
import { memoryStore } from '../watch/store';
import { FakeGarmin } from '../watch/transport';
import { WatchProvider } from '../watch/WatchProvider';
import { findSession, type PlanSession, type PlanVM, type PlanWeek } from './model';
import { PlanProvider, usePlan, type PlanState } from './PlanProvider';
import { mergeWeeks, planKey, weekFailure, type WeekFetcher } from './useWeeks';
import type { WeekReply } from './weekStore';

beforeEach(() => { setSampleDataForTests(false); });
afterEach(() => { setSampleDataForTests(null); });

const plan = planAt(26, 13);
const vm: PlanVM = planVM(plan);
const MON = (n: number) => mondayOfWeek(plan, n);

const session = (date: string, id = `${date}-easy`): PlanSession => ({
  id, date, type: 'easy', typeLabel: 'Easy', title: 'Easy run', sub: 'Easy · 8 km', distanceKm: 8, done: false, watch: { state: 'not_sent', at: null }, detail: null,
});
/** A week as the server answers it, with one easy run on its Wednesday. */
const weekOf = (monday: string, status?: 'ok' | 'outside_plan' | 'not_read'): PlanWeek & { status?: string } => ({
  start: monday, number: 0, title: `Week at ${monday}`, summary: `${monday} summary`, status,
  days: status && status !== 'ok' ? [] : Array.from({ length: 7 }, (_, i) => {
    const date = addDays(monday, i);
    return { date, dow: 'DAY', day: 1, today: false, sessions: i === 2 ? [session(date)] : [] };
  }),
});
const replyFor = (start: string, count: number): WeekReply => {
  const requested = Array.from({ length: count }, (_, i) => addDays(start, 7 * i));
  return { today: vm.today, currentWeek: vm.currentWeek, requested, weeks: requested.map((m) => weekOf(m)) as WeekReply['weeks'] };
};

/** A fetcher whose calls the test settles by hand. */
function controlled() {
  const calls: { start: string; count: number; ok: (r?: WeekReply) => void; fail: (e: unknown) => void }[] = [];
  const fetcher: WeekFetcher = (start, count) => new Promise((ok, fail) => { calls.push({ start, count, ok: (r) => ok(r ?? replyFor(start, count)), fail }); });
  return { calls, fetcher };
}

let state: PlanState | null = null;
function Probe() { state = usePlan(); return <RNText>{state.data ? 'ready' : 'waiting'}</RNText>; }

function Harness({ children, db = null }: { children: ReactNode; db?: Db | null }) {
  return (
    <DbContext.Provider value={db}>
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: false }}>
        <WatchProvider transport={new FakeGarmin()} store={memoryStore()} auto={false}>{children}</WatchProvider>
      </FlagsProvider>
    </DbContext.Provider>
  );
}
const KEY = 'plan:plain:free';
const PLAN_KEY = planKey(vm.plan);

async function mount(weekFetcher: WeekFetcher, opts: { db?: Db | null; fetcher?: () => Promise<PlanVM> } = {}) {
  const utils = await render(<Harness db={opts.db}><PlanProvider fetcher={opts.fetcher ?? (async () => vm)} weekFetcher={weekFetcher}><Probe /></PlanProvider></Harness>);
  await screen.findByText('ready');
  return utils;
}
const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const want = async (monday: string, retry = false) => { await act(async () => { state!.weekSlots.want(monday, retry); }); await flush(); };
const view = (monday: string) => state!.weekSlots.view(monday);

describe('asking for a week outside the window', () => {
  it('asks for the week shown and both neighbours in one call, draws a skeleton until it lands, then the week', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    expect(calls.map((c) => [c.start, c.count])).toEqual([[MON(18), 3]]);
    expect(view(MON(19))).toEqual({ kind: 'loading' });
    await act(async () => { calls[0].ok(); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
    expect(view(MON(18))).toMatchObject({ kind: 'week' });
    expect(view(MON(20))).toMatchObject({ kind: 'week' });
  });

  it('merges what it holds into the plan, so a session on a far week is found, moved and sent like any other', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    const wed = addDays(MON(19), 2);
    expect(findSession(state!.shown!, `${wed}-easy`)).toBeNull();
    await want(MON(19));
    await act(async () => { calls[0].ok(); });
    expect(findSession(state!.shown!, `${wed}-easy`)).toMatchObject({ date: wed, title: 'Easy run' });
    // The window is untouched and the weeks are in order.
    const starts = state!.shown!.weeks.map((w) => w.start);
    expect([...starts].sort()).toEqual(starts);
    expect(starts).toContain(MON(19));
    // A move onto a day of the far week is checked against it, like any week's.
    let result: ReturnType<PlanState['move']> | null = null;
    await act(async () => { result = state!.move(`${wed}-easy`, addDays(MON(19), 4)); });
    expect(result!.kind).toBe('propose');
  });

  it('checks a move against the neighbour across a week boundary: intervals on Monday of week 19 after a tempo on the Sunday of week 18', async () => {
    const hard = (date: string, type: 'tempo' | 'intervals'): PlanSession => ({ ...session(date, `${date}-${type}`), type, typeLabel: type, title: type });
    const sunday = addDays(MON(19), -1), wednesday = addDays(MON(19), 2), monday = MON(19);
    const fetcher: WeekFetcher = async (start, count) => {
      const requested = Array.from({ length: count }, (_, i) => addDays(start, 7 * i));
      const weeks = requested.map((m) => {
        const w = weekOf(m);
        return { ...w, days: w.days.map((d) => ({ ...d, sessions: d.date === sunday ? [hard(sunday, 'tempo')] : d.date === wednesday ? [hard(wednesday, 'intervals')] : [] })) };
      });
      return { requested, weeks: weeks as WeekReply['weeks'] };
    };
    await mount(fetcher);
    await want(MON(19));
    await flush();
    expect(findSession(state!.shown!, `${sunday}-tempo`)).not.toBeNull();
    let result: ReturnType<PlanState['move']> | null = null;
    await act(async () => { result = state!.move(`${wednesday}-intervals`, monday); });
    expect(result!.kind).toBe('warn');
    // And a day that leaves an easy day between is proposed as it is.
    await act(async () => { state!.clearPending(); result = state!.move(`${wednesday}-intervals`, addDays(MON(19), 3)); });
    expect(result!.kind).toBe('propose');
  });

  it('does not merge a week outside the plan or one not read: they have no sessions, and none are made up', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await act(async () => {
      calls[0].ok({
        today: vm.today, currentWeek: vm.currentWeek, requested: [MON(18), MON(19), MON(20)],
        weeks: [weekOf(MON(18)), weekOf(MON(19), 'not_read'), weekOf(MON(20), 'outside_plan')] as WeekReply['weeks'],
      });
    });
    expect(view(MON(19))).toEqual({ kind: 'not_read' });
    expect(view(MON(20))).toEqual({ kind: 'outside' });
    const starts = state!.shown!.weeks.map((w) => w.start);
    expect(starts).toContain(MON(18));
    expect(starts).not.toContain(MON(19));
    expect(starts).not.toContain(MON(20));
  });

  it('asks for nothing it already holds, and nothing is asked twice while it is on its way', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await want(MON(19));
    expect(calls).toHaveLength(1);
    await act(async () => { calls[0].ok(); });
    await want(MON(19));
    expect(calls).toHaveLength(1);
    // The next week over needs only what is not held: one new week, the one past the neighbour.
    await want(MON(20));
    expect(calls.map((c) => [c.start, c.count])).toEqual([[MON(18), 3], [MON(21), 1]]);
  });

  it('keeps at most two calls on their way: the third waits for one to end', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(8));
    await want(MON(12));
    await want(MON(16));
    expect(calls.map((c) => c.start)).toEqual([MON(7), MON(11)]);
    await act(async () => { calls[0].ok(); });
    await flush();
    expect(calls.map((c) => c.start)).toEqual([MON(7), MON(11), MON(17)]);
  });

  it('never asks for a week in the window: those are the plan\'s own', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    // Week 13 is this week; the window holds weeks 12 to 16.
    expect(vm.weeks.map((w) => w.start)).toEqual([12, 13, 14, 15, 16].map(MON));
    await want(MON(13));
    await want(MON(15));
    expect(calls).toHaveLength(0);
    // Beside its edge only the week past it is asked for.
    await want(MON(16));
    expect(calls.map((c) => [c.start, c.count])).toEqual([[MON(17), 1]]);
  });
});

describe('out of order, and from before a refresh', () => {
  it('a late reply for week 8 does not overwrite week 9, and each lands in its own Monday', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(8));
    await want(MON(9));
    expect(calls.map((c) => [c.start, c.count])).toEqual([[MON(7), 3], [MON(10), 1]]);
    // Week 9's own call (the one past it) answers first; week 8's afterwards: each lands in its own Monday.
    await act(async () => { calls[1].ok(); });
    await act(async () => { calls[0].ok(); });
    for (const n of [7, 8, 9, 10]) expect((view(MON(n)) as { week: PlanWeek }).week.start).toBe(MON(n));
  });

  it('a reply that does not echo the Monday asked for is an error, never another week\'s sessions under this header', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].ok({ today: vm.today, currentWeek: vm.currentWeek, requested: [MON(30)], weeks: [weekOf(MON(30))] as WeekReply['weeks'] }); });
    expect(view(MON(19))).toEqual({ kind: 'error' });
    expect(findSession(state!.shown!, `${addDays(MON(30), 2)}-easy`)).toBeNull();
  });

  it('a reply from before the plan was fetched again is dropped, and the week is asked for again', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    const first = calls[0];
    await act(async () => { await state!.refresh(); });
    await flush();
    // The plan was fetched again while the call was on its way: its answer is for a plan that may have changed.
    await act(async () => { first.ok(); });
    await flush();
    // Asked again after the refresh (the old call is still counted until it ends, so the new one starts once it has).
    expect(calls.length).toBeGreaterThanOrEqual(2);
    const again = calls[calls.length - 1];
    expect(view(MON(19))).toEqual({ kind: 'loading' });
    await act(async () => { again.ok(); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
  });
});

describe('when a week cannot be had', () => {
  it('a server error says so, and Retry asks again', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].fail(new ApiError('Daash didn’t answer. Try again in a moment.', 500, true)); });
    expect(view(MON(19))).toEqual({ kind: 'error' });
    expect(calls).toHaveLength(1);
    await act(async () => { state!.weekSlots.retry(MON(19)); });
    await flush();
    expect(calls).toHaveLength(2);
    expect(view(MON(19))).toEqual({ kind: 'loading' });
    await act(async () => { calls[1].ok(); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
  });

  it('offline says so for a week not held, and swiping back to a failed week looks at it again', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].fail(new Offline()); });
    expect(view(MON(19))).toEqual({ kind: 'offline' });
    await want(MON(19), true);
    expect(calls).toHaveLength(2);
    await act(async () => { calls[1].ok(); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
  });

  it('an older server (404) says the week is not available yet, for every week not held, and nothing more is asked', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].fail(new ApiError('Not found', 404, false)); });
    expect(view(MON(19))).toEqual({ kind: 'unsupported' });
    expect(view(MON(23))).toEqual({ kind: 'unsupported' });
    expect(state!.weekSlots.unsupported).toBe(true);
    await want(MON(23), true);
    await want(MON(19), true);
    expect(calls).toHaveLength(1);
    // The window's own weeks are drawn as ever, and nothing is merged.
    expect(state!.shown!.weeks).toHaveLength(vm.weeks.length);
  });

  it('classifies a failure: never reached Daash, no such route, anything else', () => {
    expect(weekFailure(new Offline())).toBe('offline');
    expect(weekFailure(new ApiError('x', 404, false))).toBe('unsupported');
    expect(weekFailure(new ApiError('x', 500, true))).toBe('error');
    expect(weekFailure(new Error('x'))).toBe('error');
  });
});

describe('the copy on the phone', () => {
  it('is kept under the plan\'s own key and the plan\'s identity, and draws at once next time, before the server has answered', async () => {
    const db = await migratedNodeDb();
    const first = controlled();
    const utils = await mount(first.fetcher, { db });
    await want(MON(19));
    await act(async () => { first.calls[0].ok(); });
    await flush();
    const saved = await kv(db).get<{ data: { week: PlanWeek }; fetchedAt: number }>(`${KEY}:${PLAN_KEY}:week:${MON(19)}`);
    expect(saved!.data.week.start).toBe(MON(19));
    await utils.unmount();

    // A new launch, offline: the week is there, stale, and is asked for again.
    const second = controlled();
    await mount(second.fetcher, { db });
    await want(MON(19));
    expect(view(MON(19))).toMatchObject({ kind: 'week', stale: true });
    expect(second.calls.length).toBeGreaterThan(0);
    await act(async () => { second.calls[0].fail(new Offline()); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
    expect(findSession(state!.shown!, `${addDays(MON(19), 2)}-easy`)).not.toBeNull();
  });

  it('offline with no copy says so', async () => {
    const db = await migratedNodeDb();
    const { calls, fetcher } = controlled();
    await mount(fetcher, { db });
    await want(MON(22));
    await act(async () => { calls[0].fail(new Offline()); });
    expect(view(MON(22))).toEqual({ kind: 'offline' });
  });
});

describe('a plan that was replaced', () => {
  const other = (): PlanVM => ({ ...vm, plan: { ...vm.plan!, id: 'other-plan' } });
  const mountSwitchable = async (weekFetcher: WeekFetcher, opts: { db?: Db | null } = {}) => {
    let current: PlanVM = vm;
    const utils = await mount(weekFetcher, { ...opts, fetcher: async () => current });
    return { utils, replace: async (next: PlanVM) => { current = next; await act(async () => { await state!.refresh(); }); await flush(); } };
  };

  it('keeps none of the old plan\'s weeks: not drawn, not merged, even when the new ones cannot be fetched', async () => {
    const { calls, fetcher } = controlled();
    const { replace } = await mountSwitchable(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].ok(); });
    const wed = addDays(MON(19), 2);
    expect(findSession(state!.shown!, `${wed}-easy`)).not.toBeNull();
    await replace(other());
    expect(state!.data!.plan!.id).toBe('other-plan');
    // Asked for again, and the answer is that the phone is offline: the week says so, and plan A's session is nowhere.
    expect(calls.length).toBeGreaterThanOrEqual(2);
    await act(async () => { calls[calls.length - 1].fail(new Offline()); });
    expect(view(MON(19))).toEqual({ kind: 'offline' });
    expect(findSession(state!.shown!, `${wed}-easy`)).toBeNull();
  });

  it('the same plan read again keeps its weeks drawn (stale) until they are asked for again', async () => {
    const { calls, fetcher } = controlled();
    const { replace } = await mountSwitchable(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].ok(); });
    await replace({ ...vm });
    await act(async () => { calls[calls.length - 1].fail(new Offline()); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
  });

  it('a copy on the phone from another plan is never read back', async () => {
    const db = await migratedNodeDb();
    await kv(db).set(`${KEY}:${planKey(other().plan)}:week:${MON(19)}`, { data: { week: weekOf(MON(19)), apiStatus: 'ok' }, fetchedAt: 1 });
    const { calls, fetcher } = controlled();
    await mount(fetcher, { db });
    await want(MON(19));
    // The copy of the other plan is not under this plan's key: a skeleton, then the server's answer.
    expect(view(MON(19))).toEqual({ kind: 'loading' });
    await act(async () => { calls[0].ok(); });
    expect(view(MON(19))).toMatchObject({ kind: 'week', stale: false });
  });
});

describe('an older server, looked at again', () => {
  it('one 404 is not for good: the next refresh of the plan asks again, and a server that now has the route is used', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    await want(MON(19));
    await act(async () => { calls[0].fail(new ApiError('Not found', 404, false)); });
    expect(view(MON(19))).toEqual({ kind: 'unsupported' });
    await act(async () => { await state!.refresh(); });
    await flush();
    await want(MON(19), true);
    expect(calls.length).toBeGreaterThanOrEqual(2);
    expect(state!.weekSlots.unsupported).toBe(false);
    await act(async () => { calls[calls.length - 1].ok(); });
    expect(view(MON(19))).toMatchObject({ kind: 'week' });
  });
});

describe('a fast swipe', () => {
  it('asks first for the week it ended on, and not at all for the weeks it crossed', async () => {
    const { calls, fetcher } = controlled();
    await mount(fetcher);
    for (const n of [2, 5, 8, 11, 14]) await want(MON(n));
    // Two calls are on their way (the first two weeks asked for); the rest wait.
    expect(calls).toHaveLength(2);
    await want(MON(22));
    // The first of them ends: the next call is for week 22 (21 to 23), not for a week already passed.
    await act(async () => { calls[0].ok(); });
    await flush();
    expect(calls).toHaveLength(3);
    expect(calls[2].start).toBe(MON(21));
    await act(async () => { calls[1].ok(); });
    await flush();
    await act(async () => { calls[2].ok(); });
    await flush();
    // Nothing for the weeks crossed was asked for afterwards.
    expect(calls.map((c) => c.start)).toEqual([MON(1), MON(4), MON(21)]);
  });
});

describe('mergeWeeks', () => {
  it('puts the weeks asked for in order, lets the window win, and is the same object when there is nothing to add', () => {
    expect(mergeWeeks(vm, [])).toBe(vm);
    expect(mergeWeeks(vm, [vm.weeks[0]])).toBe(vm);
    const far = weekOf(MON(20)) as PlanWeek;
    const near = weekOf(MON(2)) as PlanWeek;
    const merged = mergeWeeks(vm, [far, near]);
    expect(merged.weeks.map((w) => w.start)).toEqual([MON(2), ...vm.weeks.map((w) => w.start), MON(20)]);
    expect(merged.today).toBe(vm.today);
  });
});
