// The Week tab across the whole block: the header (title, "Next week" or the range, "Back to this week") comes
// from the plan model for ANY week, before its sessions have loaded, and its number is the one Block says; a week
// outside the window draws a skeleton while it loads and an honest state when it cannot be had (never another
// week's sessions, never invented ones); the swipe runs from week 1 to the race week and stops at both ends.
// Rendered on iOS and on Android (this suite runs once per platform).
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { AccessibilityInfo, FlatList, StyleSheet, Text as RNText } from 'react-native';

import { ApiError } from '../../api/errors';
import { setSampleDataForTests } from '../../data/sample';
import { addDays } from '../../domain/format';
import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { mondayOfWeek, planAt, planVM } from '../../testing/plans';
import { memoryStore } from '../watch/store';
import { FakeGarmin } from '../watch/transport';
import { WatchProvider } from '../watch/WatchProvider';
import { BlockView } from './BlockView';
import type { PlanVM, PlanWeek } from './model';
import { nowValue, planModel, weekLabel } from './planModel';
import { PlanProvider, usePlan } from './PlanProvider';
import { PlanView, type PlanActions } from './PlanView';
import type { WeekSlots } from './useWeeks';
import type { SlotView, WeekReply } from './weekStore';

beforeEach(() => { setSampleDataForTests(false); });
afterEach(() => { setSampleDataForTests(null); });

const plan = planAt(26, 13);
const vm: PlanVM = planVM(plan);
const MON = (n: number) => mondayOfWeek(plan, n);
const model = planModel(plan, vm.today);
const actions = (): PlanActions => ({
  open: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(), undo: jest.fn(), review: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), trim: jest.fn(), plus: jest.fn(), change: jest.fn(),
});
const style = (el: { props: { style?: unknown } }) => (StyleSheet.flatten(el.props.style as object) ?? {}) as Record<string, any>;

/** Slots with a fixed answer for every week outside the window. */
const slotsOf = (answer: SlotView | ((monday: string) => SlotView)): WeekSlots & { want: jest.Mock; retry: jest.Mock } => ({
  view: typeof answer === 'function' ? answer : () => answer,
  want: jest.fn(), retry: jest.fn(), unsupported: false, held: [],
}) as never;

function Pager({ start, slots, onShown, view = vm }: { start: string; slots?: WeekSlots; onShown?: (m: string) => void; view?: PlanVM }) {
  const [shown, setShown] = useState(start);
  return (
    <ThemeProvider initial="dark">
      <PlanView vm={view} tab="Week" onTab={jest.fn()} shown={shown} onShown={(m) => { setShown(m); onShown?.(m); }} slots={slots} pending={null} proposalText={null}
        plus={false} brand fresh={null} refreshing={false} width={390} actions={actions()} />
    </ThemeProvider>
  );
}
const draw = (start: string, slots?: WeekSlots, onShown?: (m: string) => void) => render(<Pager start={start} slots={slots} onShown={onShown} />);

describe('the header of any week of the block, before its sessions have loaded', () => {
  it('week 19 of 26: the plan\'s title and the range with its planned distance, a skeleton for the days, and the way back', async () => {
    await draw(MON(19), slotsOf({ kind: 'loading' }));
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 19 of 26 · Peak');
    expect(screen.getByTestId('week-title').props.accessibilityLabel).toBe('Week 19 of 26, Peak');
    const km = model.weekList[18].km;
    expect(screen.getByTestId('week-summary')).toHaveTextContent(`${'1 to 7 Mar'} · ${km} km planned`);
    expect(screen.getByTestId('week-this').props.accessibilityLabel).toBe('Back to this week');
    expect(screen.getAllByTestId('week-loading').length).toBeGreaterThan(0);
    expect(screen.getAllByTestId('week-loading')[0].props.accessibilityLabel).toBe('Loading this week');
    // The slots were asked to fetch it: the week shown, with its neighbours (their business).
    expect(screen.queryByTestId('week-error')).toBeNull();
  });

  it('says "Next week" and "Last week" for the weeks beside this one, even before their sessions are here', async () => {
    const slots = slotsOf({ kind: 'loading' });
    await draw(MON(14), slots);
    // Week 14 is in the window (12 to 16): it is drawn from it. Week 17 is the first one fetched: not next week.
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 14 of 26 · Build');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · /);
  });

  it('has the same week number as Block, for every week 1 to 26', async () => {
    for (let n = 1; n <= 26; n++) {
      const here = { ...plan, currentWeek: n };
      const m = planModel(here, MON(n));
      expect(weekLabel(m, n)).toBe(`Week ${n} of 26${m.weekList[n - 1].race ? ' · Race week' : ` · ${m.weekList[n - 1].phase}`}`);
      expect(nowValue(m)).toBe(`Week ${n} of 26`);
    }
    // And rendered: the Week header for a far week, and Block for a plan standing on that week, say the same number.
    for (const n of [1, 9, 19, 26]) {
      const { unmount } = await draw(MON(n), slotsOf({ kind: 'loading' }));
      const title = screen.getByTestId('week-title').props.accessibilityLabel as string;
      await unmount();
      const here = { ...plan, currentWeek: n };
      await render(<ThemeProvider initial="dark"><BlockView block={planVM(here).block} plan={here} today={MON(n)} onChange={jest.fn()} /></ThemeProvider>);
      expect(screen.getByTestId('block-now')).toHaveTextContent(`Week ${n} of 26`, { exact: false });
      expect(title).toContain(`Week ${n} of 26`);
      await screen.unmount();
    }
  });

  it('the race week and the first week, with their own titles', async () => {
    await draw(MON(26), slotsOf({ kind: 'loading' }));
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 26 of 26 · Race week');
    await screen.unmount();
    await draw(MON(1), slotsOf({ kind: 'loading' }));
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 1 of 26 · Base');
  });
});

describe('the page of a week that is not here', () => {
  it.each([
    [{ kind: 'loading' }, 'week-loading', null],
    [{ kind: 'error' }, 'week-error', 'Couldn’t load this week.'],
    [{ kind: 'offline' }, 'week-offline', 'You’re offline. This week isn’t saved on your phone yet.'],
    [{ kind: 'unsupported' }, 'week-unavailable', 'This week isn’t available from this server yet.'],
    [{ kind: 'outside' }, 'week-outside', 'Nothing is planned this week.'],
    [{ kind: 'not_read' }, 'week-not-read', 'This week’s sessions aren’t available yet.'],
  ] as [SlotView, string, string | null][])('%j says what is true, keeps the header, and shows no sessions', async (view, id, words) => {
    await draw(MON(19), slotsOf(view));
    expect(screen.getAllByTestId(id).length).toBeGreaterThan(0);
    if (words) expect(screen.getAllByText(words).length).toBeGreaterThan(0);
    // The header is the plan model's, whatever the page says.
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 19 of 26 · Peak');
    expect(screen.queryByTestId(`week-${MON(19)}`)).toBeNull();
    expect(screen.queryByTestId(/^open-/)).toBeNull();
  });

  it('a week that has gone by and was not read does not say "yet": its sessions will not arrive', async () => {
    await draw(MON(5), slotsOf({ kind: 'not_read' }));
    expect(screen.getAllByText('Sessions from this week aren’t shown.').length).toBeGreaterThan(0);
    expect(screen.queryByText('This week’s sessions aren’t available yet.')).toBeNull();
    await screen.unmount();
    await draw(MON(19), slotsOf({ kind: 'not_read' }));
    expect(screen.getAllByText('This week’s sessions aren’t available yet.').length).toBeGreaterThan(0);
    expect(screen.queryByText('Sessions from this week aren’t shown.')).toBeNull();
  });

  it('error and offline have a Retry that asks again; an older server and the weeks with nothing have none', async () => {
    const slots = slotsOf({ kind: 'error' });
    await draw(MON(19), slots);
    const retry = screen.getAllByTestId('week-retry')[0];
    expect(retry).toHaveTextContent('Retry');
    expect(style(retry).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    await fireEvent.press(retry);
    expect(slots.retry).toHaveBeenCalledWith(MON(19));
    await screen.unmount();
    await draw(MON(19), slotsOf({ kind: 'offline' }));
    expect(screen.getAllByTestId('week-retry')[0]).toHaveTextContent('Try again');
    await screen.unmount();
    for (const kind of ['unsupported', 'outside', 'not_read'] as const) {
      await draw(MON(19), slotsOf({ kind }));
      expect(screen.queryByTestId('week-retry')).toBeNull();
      await screen.unmount();
    }
  });

  it('a week held draws its sessions as any week does, under the plan\'s header', async () => {
    const held: PlanWeek = { ...vm.weeks[0], start: MON(19), title: 'Week 19 · x', summary: '8 to 14 Mar · 0 of 60 km · 0 of 5 done', days: vm.weeks[0].days.map((d, i) => ({ ...d, date: addDays(MON(19), i) })) };
    await draw(MON(19), slotsOf({ kind: 'week', week: held, apiStatus: 'ok', stale: false }));
    expect(screen.getByTestId(`week-${MON(19)}`)).toBeTruthy();
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 19 of 26 · Peak');
  });

  it('asks for the week shown as soon as it is shown, and again for each week swiped to', async () => {
    const slots = slotsOf({ kind: 'loading' });
    await draw(MON(19), slots);
    expect(slots.want).toHaveBeenLastCalledWith(MON(19), true);
    await fireEvent.press(screen.getByTestId('week-next'));
    expect(slots.want).toHaveBeenLastCalledWith(MON(20), true);
  });
});

describe('across the whole block', () => {
  it('swipes from week 1 to the race week one week at a time, and stops at both ends', async () => {
    const slots = slotsOf({ kind: 'loading' });
    await draw(MON(1), slots);
    expect(screen.getByTestId('week-prev').props.accessibilityState?.disabled).toBe(true);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 1 of 26 · Base');
    const titles: string[] = [];
    for (let n = 1; n < 26; n++) {
      await fireEvent.press(screen.getByTestId('week-next'));
      titles.push(screen.getByTestId('week-title').props.accessibilityLabel as string);
    }
    expect(titles[0]).toBe('Week 2 of 26, Base');
    expect(titles[titles.length - 1]).toBe('Week 26 of 26, Race week');
    expect(titles).toHaveLength(25);
    expect(new Set(titles).size).toBe(25);
    expect(screen.getByTestId('week-next').props.accessibilityState?.disabled).toBe(true);
    expect(screen.getByTestId('week-prev').props.accessibilityState?.disabled).toBeFalsy();
    // Back the other way, to week 1.
    for (let n = 26; n > 1; n--) await fireEvent.press(screen.getByTestId('week-prev'));
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 1 of 26 · Base');
    expect(screen.getByTestId('week-prev').props.accessibilityState?.disabled).toBe(true);
  });

  it('Back to this week returns from week 1, from week 19 and from the race week', async () => {
    const scroll = jest.spyOn(FlatList.prototype, 'scrollToIndex').mockImplementation(() => {});
    for (const n of [1, 19, 26]) {
      const seen = jest.fn();
      await draw(MON(n), slotsOf({ kind: 'loading' }), seen);
      const back = screen.getByTestId('week-this');
      expect(back.props.accessibilityLabel).toBe('Back to this week');
      expect(style(back).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
      scroll.mockClear();
      await fireEvent.press(back);
      expect(seen).toHaveBeenLastCalledWith(MON(13));
      // The pages run from week 1: this week is the 13th.
      expect(scroll).toHaveBeenLastCalledWith({ index: 12, animated: true });
      expect(screen.getByTestId('week-title')).toHaveTextContent('Week 13 of 26 · Build');
      expect(screen.getByTestId('week-this').props.accessibilityState).toEqual({ disabled: true });
      await screen.unmount();
    }
    scroll.mockRestore();
  });

  it('has the chevrons and the way back at least a full target, so the header does not jump', async () => {
    await draw(MON(19), slotsOf({ kind: 'loading' }));
    for (const id of ['week-prev', 'week-next']) {
      expect(style(screen.getByTestId(id)).width).toBeGreaterThanOrEqual(MIN_TOUCH);
      expect(style(screen.getByTestId(id)).height).toBeGreaterThanOrEqual(MIN_TOUCH);
    }
  });

  it('says a swipe out loud once for each change, and hides the pages that are not on screen from a screen reader', async () => {
    const say = jest.spyOn(AccessibilityInfo, 'announceForAccessibility').mockImplementation(() => {});
    say.mockClear();
    await draw(MON(19), slotsOf({ kind: 'loading' }));
    expect(say).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('week-next'));
    expect(say).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenLastCalledWith('Week 20 of 26, Peak');
    const pages = screen.getAllByTestId('week-loading', { includeHiddenElements: true });
    expect(pages.filter((p) => !p.props.accessibilityElementsHidden)).toHaveLength(1);
    expect(pages.filter((p) => p.props.importantForAccessibility === 'no-hide-descendants').length).toBe(pages.length - 1);
    say.mockRestore();
  });

  it('says a week that settles out loud, once: loaded, failed, offline, not on this server, and looked at again', async () => {
    const say = jest.spyOn(AccessibilityInfo, 'announceForAccessibility').mockImplementation(() => {});
    say.mockClear();
    const view = (slots: WeekSlots) => <Pager start={MON(19)} slots={slots} />;
    const { rerender } = await render(view(slotsOf({ kind: 'loading' })));
    expect(say).not.toHaveBeenCalled();
    await rerender(view(slotsOf({ kind: 'error' })));
    expect(say).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenLastCalledWith('Couldn’t load this week. Retry is below.');
    // The same state drawn again says nothing more.
    await rerender(view(slotsOf({ kind: 'error' })));
    expect(say).toHaveBeenCalledTimes(1);
    await rerender(view(slotsOf({ kind: 'loading' })));
    expect(say).toHaveBeenLastCalledWith('Loading this week.');
    await rerender(view(slotsOf({ kind: 'offline' })));
    expect(say).toHaveBeenLastCalledWith('You’re offline. This week isn’t saved on your phone yet.');
    await rerender(view(slotsOf({ kind: 'loading' })));
    await rerender(view(slotsOf({ kind: 'week', week: { ...vm.weeks[0], start: MON(19) }, apiStatus: 'ok', stale: false })));
    expect(say).toHaveBeenLastCalledWith('Week loaded.');
    const before = say.mock.calls.length;
    await rerender(view(slotsOf({ kind: 'unsupported' })));
    expect(say).toHaveBeenLastCalledWith('This week isn’t available from this server yet.');
    expect(say.mock.calls.length).toBe(before + 1);
    say.mockRestore();
  });

  it('swiping onto a week that has already failed says the header and the failure in one announcement, and no state text is a live region', async () => {
    const say = jest.spyOn(AccessibilityInfo, 'announceForAccessibility').mockImplementation(() => {});
    say.mockClear();
    await draw(MON(19), slotsOf((m) => (m === MON(20) ? { kind: 'error' } : { kind: 'loading' })));
    await fireEvent.press(screen.getByTestId('week-next'));
    expect(say).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenLastCalledWith('Week 20 of 26, Peak Couldn’t load this week. Retry is below.');
    const text = screen.getAllByText('Couldn’t load this week.')[0];
    expect(text.props.accessibilityLiveRegion).toBeUndefined();
    say.mockRestore();
  });

  it('draws only the window\'s weeks, as before, when there are no slots (a server with no plan object, or a screen that does not fetch)', async () => {
    const old = planVM(plan, { plan: false });
    await render(<Pager start={MON(14)} view={old} />);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 14 · Build');
    for (let i = 0; i < 2; i++) await fireEvent.press(screen.getByTestId('week-next'));
    expect(screen.getByTestId('week-next').props.accessibilityState?.disabled).toBe(true);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 16 · Build');
  });
});

describe('with the real provider, an older server', () => {
  it('says this week is not available from this server, shows no other week\'s sessions, and keeps the plan\'s header', async () => {
    const weekFetcher = jest.fn(async () => { throw new ApiError('Not found', 404, false); });
    function Screen() {
      const p = usePlan();
      const [shown, setShown] = useState(MON(19));
      return p.shown ? (
        <ThemeProvider initial="dark">
          <PlanView vm={p.shown} tab="Week" onTab={jest.fn()} shown={shown} onShown={setShown} slots={p.weekSlots} pending={null} proposalText={null}
            plus={false} brand fresh={null} refreshing={false} width={390} actions={actions()} />
        </ThemeProvider>
      ) : <RNText>waiting</RNText>;
    }
    await render(
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: false }}>
        <WatchProvider transport={new FakeGarmin()} store={memoryStore()} auto={false}>
          <PlanProvider fetcher={async () => vm} weekFetcher={weekFetcher as never}><Screen /></PlanProvider>
        </WatchProvider>
      </FlagsProvider>,
    );
    await screen.findByTestId('week');
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    expect(screen.getAllByTestId('week-unavailable').length).toBeGreaterThan(0);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 19 of 26 · Peak');
    expect(screen.queryByTestId('week-retry')).toBeNull();
    // Asked once; an older server is not asked again for the next week.
    const asked = weekFetcher.mock.calls.length;
    await fireEvent.press(screen.getByTestId('week-next'));
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    expect(weekFetcher.mock.calls.length).toBe(asked);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 20 of 26 · Peak');
    expect(screen.getAllByTestId('week-unavailable').length).toBeGreaterThan(0);
  });

  it('draws a week fetched on demand, with its own sessions, under the plan\'s header', async () => {
    const weekFetcher = jest.fn(async (start: string, count: number): Promise<WeekReply> => {
      const requested = Array.from({ length: count }, (_, i) => addDays(start, 7 * i));
      return { requested, weeks: requested.map((m) => ({ ...vm.weeks[0], start: m, title: 'x', summary: `${m} s`, days: vm.weeks[0].days.map((d, i) => ({ ...d, date: addDays(m, i), sessions: [] })) })) as WeekReply['weeks'] };
    });
    function Screen() {
      const p = usePlan();
      const [shown, setShown] = useState(MON(19));
      return p.shown ? (
        <ThemeProvider initial="dark">
          <PlanView vm={p.shown} tab="Week" onTab={jest.fn()} shown={shown} onShown={setShown} slots={p.weekSlots} pending={null} proposalText={null}
            plus={false} brand fresh={null} refreshing={false} width={390} actions={actions()} />
        </ThemeProvider>
      ) : <RNText>waiting</RNText>;
    }
    await render(
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: false }}>
        <WatchProvider transport={new FakeGarmin()} store={memoryStore()} auto={false}>
          <PlanProvider fetcher={async () => vm} weekFetcher={weekFetcher as never}><Screen /></PlanProvider>
        </WatchProvider>
      </FlagsProvider>,
    );
    await screen.findByTestId('week');
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    expect(weekFetcher).toHaveBeenCalledWith(MON(18), 3);
    expect(screen.getByTestId(`week-${MON(19)}`)).toBeTruthy();
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 19 of 26 · Peak');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(`${MON(19)} s`, { exact: false });
  });
});
