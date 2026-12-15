// The Pixel fixes on Plan (4 Dec 2026): Week and Block share one header, the drag hint goes once it is used or seen a
// few times, the race's own segment is red in the workout bar and the steps, and the screens keep to the safe area.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, render, screen, within } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';

import { setSampleDataForTests } from '../../data/sample';
import { DbContext } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { migratedNodeDb } from '../../db/testing/nodeDb';
import { colors, raceSegment, tones } from '../../theme/calm';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import { structureSegments, WorkoutBar } from '../../ui/session/WorkoutBar';
import { StatusBarScrim } from '../../ui/safeArea';
import { afterLaunch, DRAG_HINT_KEY, DRAG_HINT_LAUNCHES, hintShows, resetDragHintForTests } from './dragHint';
import { weekIndexOf, type PlanVM } from './model';
import { PLAN_META_HEIGHT } from './PlanHeader';
import type { PlanTab } from './PlanTabs';
import { PlanView, type PlanActions } from './PlanView';
import { StepsCard } from './StepsCard';

const PIXEL = { top: 48, bottom: 24, left: 0, right: 0 };
const actions = (): PlanActions => ({
  open: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(), undo: jest.fn(), review: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), change: jest.fn(),
});

function plan(vm: PlanVM, tab: PlanTab, os = 'android') {
  return (
    <ThemeProvider>
      <SafeAreaInsetsContext.Provider value={PIXEL}>
        <PlanView vm={vm} tab={tab} onTab={jest.fn()} shown={vm.weeks[weekIndexOf(vm, vm.currentWeek)].start} onShown={jest.fn()} pending={null}
          proposalText={null} brand fresh={{ stale: false, label: '07:02' }} width={390} os={os} actions={actions()} />
      </SafeAreaInsetsContext.Provider>
    </ThemeProvider>
  );
}

const style = (el: { props: { style?: unknown } }) => StyleSheet.flatten(el.props.style as never) as Record<string, unknown>;

describe('Plan · one header for Week and Block', () => {
  it('draws the same header on both tabs: title, subtitle and meta line in the same slots, the first block right under it', async () => {
    await render(plan(PERSONA_PLAN, 'Week'));
    const wHeader = screen.getByTestId('plan-header');
    const wStyles = [style(wHeader), style(wHeader.children[0] as never), style(screen.getByTestId('plan-header-meta'))];
    expect(within(wHeader).getByTestId('week-title')).toBeTruthy();
    expect(within(wHeader).getByTestId('week-summary')).toBeTruthy();
    expect(within(wHeader).getByTestId('week-prev')).toBeTruthy();
    expect(within(screen.getByTestId('plan-header-meta')).getByTestId('week-this')).toBeTruthy();
    const wTitle = style(screen.getByTestId('week-title'));

    await render(plan(PERSONA_PLAN, 'Block'));
    const bHeader = screen.getByTestId('plan-header');
    expect([style(bHeader), style(bHeader.children[0] as never), style(screen.getByTestId('plan-header-meta'))]).toEqual(wStyles);
    expect(within(bHeader).getByTestId('block-title')).toBeTruthy();
    expect(within(bHeader).getByTestId('block-now')).toBeTruthy();
    expect(within(screen.getByTestId('plan-header-meta')).getByTestId('block-race')).toBeTruthy();
    // Same type for the titles; the meta line keeps its height; the right-hand slot's height is kept by the row.
    const bTitle = style(screen.getByTestId('block-title'));
    expect({ fontSize: bTitle.fontSize, lineHeight: bTitle.lineHeight }).toEqual({ fontSize: wTitle.fontSize, lineHeight: wTitle.lineHeight });
    expect(style(screen.getByTestId('plan-header-meta')).minHeight).toBe(PLAN_META_HEIGHT);
    // Block's first block under the header is the Weekly km card; the coach line comes after it.
    const block = screen.getByTestId('block');
    expect(block.children[0]).toBe(bHeader);
    const body = block.children[1] as never as { children: { props: { testID?: string } }[] };
    expect(body.children[0].props.testID).toBe('block-card');
  });
});

describe('Plan · safe area', () => {
  it('starts under the status bar, clears the gesture bar and draws the refresh spinner below the status bar on Android', async () => {
    await render(plan(PERSONA_PLAN, 'Week', 'android'));
    const scroll = screen.getByTestId('plan-scroll', { includeHiddenElements: true });
    expect(StyleSheet.flatten(scroll.props.contentContainerStyle)).toMatchObject({ paddingTop: 48 + 16, paddingBottom: 24 + 24 });
    expect(scroll.props.refreshControl.props.progressViewOffset).toBe(48);
  });

  it('draws the status bar scrim at the inset height, and nothing with no inset', async () => {
    const { rerender } = await render(<ThemeProvider><SafeAreaInsetsContext.Provider value={PIXEL}><StatusBarScrim /></SafeAreaInsetsContext.Provider></ThemeProvider>);
    expect(style(screen.getByTestId('status-bar-scrim', { includeHiddenElements: true }))).toMatchObject({ height: 48, top: 0, backgroundColor: colors.bg });
    await rerender(<ThemeProvider><SafeAreaInsetsContext.Provider value={{ ...PIXEL, top: 0 }}><StatusBarScrim /></SafeAreaInsetsContext.Provider></ThemeProvider>);
    expect(screen.queryByTestId('status-bar-scrim', { includeHiddenElements: true })).toBeNull();
  });
});

describe('Plan · the drag hint', () => {
  // A runner's phone: no sample data, so the database is used.
  beforeEach(() => { resetDragHintForTests(); setSampleDataForTests(false, true); });
  afterEach(() => setSampleDataForTests(null));

  it('shows until a drag, or for the first few launches', () => {
    expect(hintShows(null)).toBe(true);
    expect(hintShows({ launches: DRAG_HINT_LAUNCHES - 1, dragged: false })).toBe(true);
    expect(hintShows({ launches: DRAG_HINT_LAUNCHES, dragged: false })).toBe(false);
    expect(hintShows({ launches: 1, dragged: true })).toBe(false);
    expect(afterLaunch(null)).toEqual({ launches: 1, dragged: false });
    expect(afterLaunch({ launches: 2, dragged: true })).toEqual({ launches: 3, dragged: true });
  });

  async function drawWith(seen: unknown) {
    const db = await migratedNodeDb();
    if (seen) await kv(db).set(DRAG_HINT_KEY, seen);
    await render(<DbContext.Provider value={db}>{plan(PERSONA_PLAN, 'Week')}</DbContext.Provider>);
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    return db;
  }

  it('is shown on a first launch, and the launch is counted on the phone', async () => {
    const db = await drawWith(null);
    expect(screen.getByTestId('drag-hint')).toBeTruthy();
    expect(await kv(db).get(DRAG_HINT_KEY)).toEqual({ launches: 1, dragged: false });
  });

  it('stays gone once a session was dragged, or after the few launches', async () => {
    await drawWith({ launches: 1, dragged: true });
    expect(screen.queryByTestId('drag-hint')).toBeNull();
    resetDragHintForTests();
    await drawWith({ launches: DRAG_HINT_LAUNCHES, dragged: false });
    expect(screen.queryByTestId('drag-hint')).toBeNull();
  });
});

describe('the race in red', () => {
  it("draws a race's own segment red and its warm-up and cool-down easy, in the bar and the steps", async () => {
    const segments = structureSegments([{ part: 'wu', weight: 2 }, { part: 'work', weight: 21 }, { part: 'cd', weight: 1 }], 'race');
    await render(<ThemeProvider><WorkoutBar segments={segments} label="Race" /></ThemeProvider>);
    expect(style(screen.getByTestId('workout-bar-0', { includeHiddenElements: true })).backgroundColor).toBe(tones.easy);
    expect(style(screen.getByTestId('workout-bar-1', { includeHiddenElements: true })).backgroundColor).toBe(raceSegment);
    expect(style(screen.getByTestId('workout-bar-2', { includeHiddenElements: true })).backgroundColor).toBe(tones.easy);
    // The design system: the race's segment and its tag are the same red (red-text).
    expect(raceSegment).toBe(tones.race);
  });

  it("draws a race that is one steady run (the server's single easy part) red, not green", () => {
    expect(structureSegments([{ part: 'easy', weight: 243 }], 'race')).toEqual([{ type: 'race', km: 243 }]);
    expect(structureSegments([{ part: 'easy', weight: 14 }], 'easy')).toEqual([{ type: 'easy', km: 14 }]);
  });

  it("marks a race's work step red in the steps card", async () => {
    const { toJSON } = await render(<ThemeProvider><StepsCard type="race" basis={null} step={0}
      steps={[{ kind: 'work', name: '42.2 km', detail: 'Race', target: { kind: 'easy' } } as never]} /></ThemeProvider>);
    type Node = { props: { style?: unknown }; children: (Node | string)[] | null };
    const all = (n: Node | string | null): Node[] => (!n || typeof n === 'string' ? [] : [n, ...(n.children ?? []).flatMap(all)]);
    const marks = all(toJSON() as never).filter((n) => style(n).width === 6);
    expect(marks.map((m) => style(m).backgroundColor)).toEqual([raceSegment]);
  });
});
