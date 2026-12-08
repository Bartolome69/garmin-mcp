// "Your plan starts Mon 7 Dec", end to end over the real routes: Today says when the plan starts,
// nothing is planned before then, and "Fill this week" stages week 1's own days for this week
// through the same New week screen and watch confirm as every other write. Nothing is sent from
// Today or the diff; confirming sends one Add per session, each with its workout (daash.workout.v1).
import { describe, expect, it } from '@jest/globals';
import { act, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';

import { sampleFill, samplePlan } from './features/sample/plan';
import { sampleToday } from './features/sample/today';
import { FakeGarmin } from './features/watch/transport';
import { app, watchQueue } from './testing/screens';

// The sample on Mon 30 Nov 2026: the plan's first week is next week (Mon 7 Dec).
const DAY = '2026-11-30';
const press = async (testID: string) => { await fireEvent.press(await screen.findByTestId(testID)); };

describe('a plan that starts next week', () => {
  it('Today says when it starts and that nothing is planned before then', async () => {
    await renderRouter(app('dark', false, { day: DAY }), { initialUrl: '/today' });
    const card = within(await screen.findByTestId('plan-start'));
    expect(card.getByText('Your plan starts Mon 7 Dec')).toBeTruthy();
    expect(card.getByText('Nothing is planned before then.')).toBeTruthy();
    expect(card.getByTestId('button-Fill this week')).toBeTruthy();
    // The title the older server also says, and no rest-day card in its place.
    expect(screen.getByText('Week 1 starts Mon 7 Dec')).toBeTruthy();
    expect(screen.queryByTestId('session-card')).toBeNull();
  });

  it('the offer is the days from today to Sunday: Fill this week → New week → the confirm → one Add each, with its workout', async () => {
    const g = new FakeGarmin([], 'ok', 2);
    await renderRouter(app('dark', false, { garmin: g, day: DAY }), { initialUrl: '/today' });
    const offered = sampleFill(samplePlan(DAY));
    expect(offered.length).toBeGreaterThan(2);
    await press('button-Fill this week');

    // The diff lists exactly the offered days; nothing has been sent.
    expect(await screen.findByTestId('diff-kicker')).toHaveTextContent('Your plan starts Mon 7 Dec');
    expect(screen.getByTestId('diff-title')).toHaveTextContent(`${offered.length} sessions for this week`);
    for (const s of offered) expect(screen.getByTestId(`diff-${s.date}`)).toBeTruthy();
    expect(g.sent).toHaveLength(0);
    await press('button-Review watch changes');

    const sheet = within(await screen.findByTestId('confirm-sheet'));
    expect(sheet.getByText(`${offered.length} changes on your watch`)).toBeTruthy();
    for (const s of offered) expect(sheet.getByLabelText(new RegExp(`^Add, ${s.dow[0]}${s.dow.slice(1).toLowerCase()} ${s.day}, ${s.title.replace(/[+]/g, '\\+')}`))).toBeTruthy();
    expect(g.sent).toHaveLength(0); // not from the sheet either, until confirmed
    await fireEvent.press(sheet.getByTestId(`button-Confirm and send ${offered.length} changes`));
    await act(async () => { await watchQueue().pump(); });

    expect(g.sent.map((o) => [o.kind, o.sessionId])).toEqual(offered.map((s) => ['add', s.id]));
    expect(g.sent.map((o) => (o as { workout?: unknown }).workout)).toEqual(offered.map((s) => s.workout));
  });

  it('the sessions are the plan\'s own week 1 on the same weekdays: easy and long runs as they are, a harder day as an easy run', () => {
    const plan = samplePlan(DAY);
    const week1 = plan.weeks[0].rows;
    for (const f of sampleFill(plan)) {
      const row = week1.find((r) => r.dow === (new Date(`${f.date}T00:00:00Z`).getUTCDay() + 6) % 7)!;
      expect(f.id).toBe(`fill-${f.date}`);
      expect(f.type === 'easy' || f.type === 'long').toBe(true);
      if (row.type === 'easy' || row.type === 'long') expect(f.title).toBe(row.title);
    }
  });

  it('with the plan under way there is no offer; on the day it starts, none; on a Sunday evening before it, what is left', () => {
    expect(sampleToday('2027-01-22', false).planStart).toBeUndefined();
    expect(sampleToday('2026-12-07', false).planStart).toBeUndefined();
    const sunday = sampleToday('2026-12-06', false).planStart!;
    expect(sunday.label).toBe('Mon 7 Dec');
    expect(sunday.fill.map((f) => f.date)).toEqual(['2026-12-06']);
  });
});
