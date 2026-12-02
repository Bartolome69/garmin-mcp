// The reducer for weeks fetched on demand: one slot per Monday, so a late reply can only land in its own
// Monday; replies from before a refresh (an old epoch) or older than the slot's latest request (an old seq)
// are dropped; a week held stays on screen when a refresh fails; an older server (404) ends the asking.
import { describe, expect, it } from '@jest/globals';

import type { PlanWeek } from './model';
import {
  checkReply, FRESH_MS, heldWeeks, initialWeeks, MAX_RUN, nearby, RETRY_MS, runsOf, slotView, wantsFetch, weekReducer, type WeekAction, type WeekState,
} from './weekStore';

const W8 = '2027-02-22', W9 = '2027-03-01', W10 = '2027-03-08';
const week = (start: string, days = 7): PlanWeek => ({
  start, number: 0, title: `Week of ${start}`, summary: start,
  days: Array.from({ length: days }, (_, i) => ({ date: `${start}#${i}`, dow: 'MON', day: 1, today: false, sessions: [] })),
});
const run = (...actions: WeekAction[]): WeekState => actions.reduce(weekReducer, initialWeeks());
const ok = (start: string, seq: number, epoch = 0, at = 1000, title?: string): WeekAction => ({
  type: 'success', start, seq, epoch, week: title ? { ...week(start), title } : week(start), apiStatus: 'ok', fetchedAt: at,
});

describe('a week is asked for, held, and drawn', () => {
  it('goes idle, loading, then ready with its week and when it was fetched', () => {
    expect(slotView(initialWeeks(), W8)).toEqual({ kind: 'loading' });
    const asked = run({ type: 'request', start: W8, seq: 1, epoch: 0 });
    expect(asked.slots[W8]).toMatchObject({ status: 'loading', busy: true, seq: 1 });
    expect(slotView(asked, W8)).toEqual({ kind: 'loading' });
    const got = weekReducer(asked, ok(W8, 1));
    expect(got.slots[W8]).toMatchObject({ status: 'ready', busy: false, stale: false, fetchedAt: 1000, apiStatus: 'ok' });
    expect(got.support).toBe('yes');
    expect(slotView(got, W8)).toMatchObject({ kind: 'week', apiStatus: 'ok', stale: false });
    expect(heldWeeks(got).map((w) => w.start)).toEqual([W8]);
  });

  it('draws outside-the-plan and not-read weeks as their own states, with no sessions to merge', () => {
    const s = run(
      { type: 'request', start: W8, seq: 1, epoch: 0 }, { type: 'request', start: W9, seq: 2, epoch: 0 },
      { type: 'success', start: W8, seq: 1, epoch: 0, week: week(W8, 0), apiStatus: 'outside_plan', fetchedAt: 1 },
      { type: 'success', start: W9, seq: 2, epoch: 0, week: week(W9, 0), apiStatus: 'not_read', fetchedAt: 1 },
    );
    expect(slotView(s, W8)).toEqual({ kind: 'outside' });
    expect(slotView(s, W9)).toEqual({ kind: 'not_read' });
    expect(heldWeeks(s)).toEqual([]);
  });
});

describe('replies that are no longer wanted are dropped', () => {
  it('a late reply for week 8 cannot overwrite week 9, and lands only in its own Monday', () => {
    const s = run(
      { type: 'request', start: W8, seq: 1, epoch: 0 }, { type: 'request', start: W9, seq: 2, epoch: 0 },
      ok(W9, 2, 0, 2000),
      ok(W8, 1, 0, 3000),
    );
    expect(s.slots[W9].week!.start).toBe(W9);
    expect(s.slots[W8].week!.start).toBe(W8);
    expect(s.slots[W9].fetchedAt).toBe(2000);
    expect(s.slots[W8].fetchedAt).toBe(3000);
  });

  it('an older request for the same week cannot overwrite the newer one, in either order', () => {
    // Asked, failed, asked again: the first one's late reply is not the slot's latest.
    const s = run(
      { type: 'request', start: W8, seq: 1, epoch: 0 },
      { type: 'failure', start: W8, seq: 1, epoch: 0, kind: 'error', at: 5 },
      { type: 'retry', start: W8 },
      { type: 'request', start: W8, seq: 3, epoch: 0 },
    );
    const lateOld = weekReducer(s, ok(W8, 1, 0, 1000, 'old'));
    expect(lateOld).toBe(s);
    const newer = weekReducer(lateOld, ok(W8, 3, 0, 1000, 'new'));
    expect(newer.slots[W8].week!.title).toBe('new');
    // And once the newer one has landed, the older one cannot take its place.
    expect(weekReducer(newer, ok(W8, 1, 0, 1000, 'old'))).toBe(newer);
  });

  it('a reply for a request nobody made, or from before a reset (a refresh), is ignored and keeps what is held', () => {
    const s0 = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1, 0, 100), { type: 'request', start: W9, seq: 2, epoch: 0 });
    expect(weekReducer(s0, ok(W10, 9))).toBe(s0);
    const s1 = weekReducer(s0, { type: 'reset' });
    expect(s1.epoch).toBe(1);
    // W9 was on its way when the plan was fetched again: its reply is dropped, it is asked for again.
    expect(weekReducer(s1, ok(W9, 2, 0))).toBe(s1);
    expect(weekReducer(s1, { type: 'failure', start: W9, seq: 2, epoch: 0, kind: 'error', at: 1 })).toBe(s1);
    expect(s1.slots[W9]).toMatchObject({ status: 'idle', busy: false });
    // W8 stays on screen, stale, and wants a fresh copy.
    expect(s1.slots[W8]).toMatchObject({ status: 'ready', stale: true, busy: false });
    expect(slotView(s1, W8)).toMatchObject({ kind: 'week', stale: true });
    expect(wantsFetch(s1, W8, 200)).toBe(true);
    expect(wantsFetch(s1, W9, 200)).toBe(true);
    // A request made for the old epoch is not accepted either.
    expect(weekReducer(s1, { type: 'request', start: W10, seq: 5, epoch: 0 })).toBe(s1);
  });
});

describe('a reset', () => {
  const held = () => run({ type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1));
  it('with the same plan keeps the held weeks, stale, and forgets that the server lacked the route', () => {
    const old = run({ type: 'request', start: W9, seq: 1, epoch: 0 }, { type: 'failure', start: W9, seq: 1, epoch: 0, kind: 'unsupported', at: 1 });
    expect(old.support).toBe('no');
    const again = weekReducer(old, { type: 'reset' });
    expect(again.support).toBe('unknown');
    expect(wantsFetch(again, W9, 5)).toBe(true);
    expect(slotView(weekReducer(held(), { type: 'reset' }), W8)).toMatchObject({ kind: 'week', stale: true });
  });
  it('with another plan drops every held week, not marked stale but gone, and replies from before it', () => {
    const a = weekReducer(initialWeeks('plan-a'), { type: 'request', start: W8, seq: 1, epoch: 0 });
    const held = weekReducer(a, ok(W8, 1));
    expect(slotView(held, W8)).toMatchObject({ kind: 'week' });
    const b = weekReducer(held, { type: 'reset', planId: 'plan-b' });
    expect(b.planId).toBe('plan-b');
    expect(slotView(b, W8)).toEqual({ kind: 'loading' });
    expect(heldWeeks(b)).toEqual([]);
    // A reply that was on its way for plan A is dropped.
    const late = weekReducer(weekReducer(b, { type: 'request', start: W9, seq: 2, epoch: 1 }), ok(W9, 2, 0));
    expect(slotView(late, W9)).toEqual({ kind: 'loading' });
    // The same plan again keeps them.
    expect(slotView(weekReducer(held, { type: 'reset', planId: 'plan-a' }), W8)).toMatchObject({ kind: 'week', stale: true });
  });
});

describe('failures', () => {
  it('say what went wrong for a week not held, and say nothing over a week that is held', () => {
    const offline = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, { type: 'failure', start: W8, seq: 1, epoch: 0, kind: 'offline', at: 1 });
    expect(slotView(offline, W8)).toEqual({ kind: 'offline' });
    const server = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, { type: 'failure', start: W8, seq: 1, epoch: 0, kind: 'error', at: 1 });
    expect(slotView(server, W8)).toEqual({ kind: 'error' });
    expect(server.support).toBe('unknown');
    // Held, then a refresh fails: the held week is still drawn.
    const held = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1), { type: 'reset' }, { type: 'request', start: W8, seq: 2, epoch: 1 },
      { type: 'failure', start: W8, seq: 2, epoch: 1, kind: 'offline', at: 9 });
    expect(slotView(held, W8)).toMatchObject({ kind: 'week', stale: true });
  });

  it('a failed refresh of a held week is left alone for a while, not asked for again at once', () => {
    const held = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1, 0, 100), { type: 'reset' }, { type: 'request', start: W8, seq: 2, epoch: 1 },
      { type: 'failure', start: W8, seq: 2, epoch: 1, kind: 'error', at: 1000 });
    expect(wantsFetch(held, W8, 1000 + RETRY_MS - 1)).toBe(false);
    expect(wantsFetch(held, W8, 1000 + RETRY_MS)).toBe(true);
  });

  it('retry puts a failed week back to be asked for, and does nothing to one on its way', () => {
    const failed = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, { type: 'failure', start: W8, seq: 1, epoch: 0, kind: 'error', at: 1 });
    expect(wantsFetch(failed, W8, 2)).toBe(false);
    const again = weekReducer(failed, { type: 'retry', start: W8 });
    expect(again.slots[W8].status).toBe('idle');
    expect(wantsFetch(again, W8, 2)).toBe(true);
    const onItsWay = weekReducer(again, { type: 'request', start: W8, seq: 2, epoch: 0 });
    expect(weekReducer(onItsWay, { type: 'retry', start: W8 })).toBe(onItsWay);
    expect(wantsFetch(onItsWay, W8, 2)).toBe(false);
  });

  it('an older server (404) says so for every week not held, and stops all asking; a held week is still drawn', () => {
    const s = run(
      { type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1),
      { type: 'request', start: W9, seq: 2, epoch: 0 }, { type: 'failure', start: W9, seq: 2, epoch: 0, kind: 'unsupported', at: 1 },
    );
    expect(s.support).toBe('no');
    expect(slotView(s, W9)).toEqual({ kind: 'unsupported' });
    expect(slotView(s, W10)).toEqual({ kind: 'unsupported' });
    expect(slotView(s, W8)).toMatchObject({ kind: 'week' });
    for (const m of [W8, W9, W10]) expect(wantsFetch(s, m, 10 ** 9)).toBe(false);
  });
});

describe('the phone\'s own copy', () => {
  it('draws at once, stale, and never replaces a week that was fetched or is being fetched', () => {
    const h = weekReducer(initialWeeks(), { type: 'hydrate', start: W8, week: week(W8), apiStatus: 'ok', fetchedAt: 5 });
    expect(h.slots[W8]).toMatchObject({ status: 'ready', stale: true, fetchedAt: 5 });
    expect(slotView(h, W8)).toMatchObject({ kind: 'week', stale: true });
    expect(wantsFetch(h, W8, 6)).toBe(true);
    const fetched = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1, 0, 50));
    expect(weekReducer(fetched, { type: 'hydrate', start: W8, week: week(W8), apiStatus: 'ok', fetchedAt: 5 })).toBe(fetched);
    const busy = run({ type: 'request', start: W9, seq: 1, epoch: 0 });
    expect(weekReducer(busy, { type: 'hydrate', start: W9, week: week(W9), apiStatus: 'ok', fetchedAt: 5 })).toBe(busy);
  });

  it('a fresh copy is not asked for again, an old one is', () => {
    const s = run({ type: 'request', start: W8, seq: 1, epoch: 0 }, ok(W8, 1, 0, 1000));
    expect(wantsFetch(s, W8, 1000 + FRESH_MS)).toBe(false);
    expect(wantsFetch(s, W8, 1000 + FRESH_MS + 1)).toBe(true);
  });
});

describe('what to ask for', () => {
  it('is the week shown and both neighbours', () => {
    expect(nearby(W9)).toEqual([W8, W9, W10]);
  });

  it('groups missing Mondays into runs of at most four consecutive weeks, in order, without repeats', () => {
    expect(runsOf([W10, W8, W9, W9])).toEqual([{ start: W8, count: 3 }]);
    expect(runsOf([W8, W10])).toEqual([{ start: W8, count: 1 }, { start: W10, count: 1 }]);
    const six = Array.from({ length: 6 }, (_, i) => new Date(Date.UTC(2027, 1, 22 + 7 * i)).toISOString().slice(0, 10));
    expect(MAX_RUN).toBe(4);
    expect(runsOf(six).map((r) => r.count)).toEqual([4, 2]);
    expect(runsOf([])).toEqual([]);
  });

  it('never asks for a week on its way, and asks for one never seen', () => {
    expect(wantsFetch(initialWeeks(), W8, 0)).toBe(true);
    const s = run({ type: 'request', start: W8, seq: 1, epoch: 0 });
    expect(wantsFetch(s, W8, 0)).toBe(false);
  });
});

describe('the reply is checked before it is believed', () => {
  const reply = (requested: string[], weeks: PlanWeek[]) => ({ today: '2027-02-17', currentWeek: '2027-02-15', requested, weeks });
  it('takes each week under its own Monday, with its status', () => {
    const got = checkReply(reply([W8, W9], [week(W8), { ...week(W9, 0), status: 'not_read' } as PlanWeek]), [W8, W9])!;
    expect(got.get(W8)!.apiStatus).toBe('ok');
    expect(got.get(W9)!.apiStatus).toBe('not_read');
  });
  it('refuses a reply that does not echo the Monday asked for, or is not the right shape', () => {
    expect(checkReply(reply([W9], [week(W9)]), [W8])).toBeNull();
    expect(checkReply(reply([W8], [week(W9)]), [W8])).toBeNull();
    expect(checkReply(reply([W9], [week(W8)]), [W8])).toBeNull();
    expect(checkReply({ weeks: [week(W8)] }, [W8])).toBeNull();
    expect(checkReply(null, [W8])).toBeNull();
    expect(checkReply({ requested: [W8], weeks: [{ start: W8 }] }, [W8])).toBeNull();
  });
  it('an unknown status is read as ok only when the week is a plain one', () => {
    const got = checkReply(reply([W8], [{ ...week(W8), status: 'weird' } as unknown as PlanWeek]), [W8])!;
    expect(got.get(W8)!.apiStatus).toBe('ok');
  });
});
