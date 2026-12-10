// The Pixel 10 design batch on Plan · Week (4 Dec 2026):
//   1. A held row's outline shows on all four sides: its top was the 1 pt divider (a side's own border wins over borderWidth),
//      and the held day is drawn over the days around it (zIndex on the day, its siblings), with nothing above it clipping.
//   2. The week pager is as tall as the week shown, not the tallest week: each page measures its own height (a horizontal
//      list's cell stretches its children, so the measuring view does not stretch), and the pager follows it on a swipe.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { colors, todayMark } from '../../theme/calm';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import { LIFTED_Z, outline } from './DayRow';
import { weekIndexOf, type PlanVM } from './model';
import { PlanView, type PlanActions } from './PlanView';

const actions = (): PlanActions => ({
  open: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(), undo: jest.fn(), review: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), change: jest.fn(),
});
const flat = (el: { props: { style?: unknown } }) => (StyleSheet.flatten(el.props.style as never) ?? {}) as Record<string, unknown>;
const WEEK = PERSONA_PLAN.weeks[weekIndexOf(PERSONA_PLAN, PERSONA_PLAN.currentWeek)];

function draw(vm: PlanVM = PERSONA_PLAN, onShown: (m: string) => void = jest.fn()) {
  return (shown: string) => (
    <ThemeProvider>
      <PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={shown} onShown={onShown} pending={null}
        proposalText={null} brand fresh={{ stale: false, label: '07:02' }} refreshing={false} width={390} actions={actions()} />
    </ThemeProvider>
  );
}

describe('1. the held row', () => {
  it('outline() names the top side too, so no divider is left along it', () => {
    expect(outline(2, colors.text)).toEqual({ borderWidth: 2, borderColor: colors.text, borderTopWidth: 2, borderTopColor: colors.text });
  });

  it('held, its outline is the same on all four sides, and its day is drawn over the others', async () => {
    await render(draw()(WEEK.start));
    const id = '2026-11-27-tempo';
    const before = flat(screen.getByTestId(`row-${id}`));
    // At rest: today's red outline along its top too (the row is today's; Dec 10).
    expect(before.borderTopColor).toBe(todayMark);
    await fireEvent(screen.getByTestId(`open-${id}`), 'longPress');
    const row = flat(screen.getByTestId(`row-${id}`));
    for (const side of ['Top', 'Bottom', 'Left', 'Right']) {
      const w = row[`border${side}Width`] ?? row.borderWidth;
      const c = row[`border${side}Color`] ?? row.borderColor;
      expect([side, w, c]).toEqual([side, 2, colors.text]);
    }
    expect(row.zIndex).toBe(LIFTED_Z);
    // zIndex counts among siblings: the day holding it (a sibling of the other days) carries it; the other days don't.
    const day = screen.getByTestId('day-2026-11-27');
    expect(flat(day).zIndex).toBe(LIFTED_Z);
    expect(flat(screen.getByTestId('day-2026-11-26')).zIndex).toBeUndefined();
    // Nothing between the row and the week's page clips it.
    let node: typeof day | null = screen.getByTestId(`row-${id}`);
    const page = screen.getByTestId(`week-${WEEK.start}`);
    while (node && node !== page) {
      expect([node.props.testID, flat(node).overflow]).not.toEqual([node.props.testID, 'hidden']);
      node = node.parent as typeof day | null;
    }
    expect(node).toBe(page);
    expect(flat(page).overflow).not.toBe('hidden');
  });

  it("today's red outline is on all four sides too, even on the week's first row", async () => {
    // Today on the Monday (the first row, which has no divider): its top was missing before.
    const monday = WEEK.days[0];
    const vm: PlanVM = { ...PERSONA_PLAN, weeks: PERSONA_PLAN.weeks.map((w) => (w.start !== WEEK.start ? w : {
      ...w, days: w.days.map((d) => ({ ...d, today: d.date === monday.date })),
    })) };
    await render(draw(vm)(WEEK.start));
    const s = monday.sessions[0];
    const row = flat(screen.getByTestId(s && s.type !== 'rest' ? `row-${s.id}` : s ? `row-${s.id}` : `row-empty-${monday.date}`));
    expect([row.borderTopWidth, row.borderTopColor]).toEqual([1.5, todayMark]);
    expect([row.borderWidth, row.borderColor]).toEqual([1.5, todayMark]);
  });
});

describe('2. the week pager follows the week shown', () => {
  const layout = (el: unknown, height: number) => fireEvent(el as never, 'layout', { nativeEvent: { layout: { x: 0, y: 0, width: 390, height } } });
  const pagerHeight = () => {
    const h = flat(screen.getByTestId('week-pager')).height;
    return typeof h === 'number' ? h : (h as { __getValue?: () => number } | undefined)?.__getValue?.();
  };

  it('each page is measured at its own height: the measuring view does not stretch to the tallest page', async () => {
    await render(draw()(WEEK.start));
    const pages = screen.getAllByTestId(/^week-page-/);
    expect(pages.length).toBeGreaterThan(1);
    for (const p of pages) expect(flat(p).alignSelf).toBe('flex-start');
  });

  it('is as tall as the page shown, and moves to the next page’s height when the week changes (no fixed height, no gap)', async () => {
    jest.useFakeTimers();
    try {
      const vm = PERSONA_PLAN;
      const i = weekIndexOf(vm, vm.currentWeek);
      const [a, b] = [vm.weeks[i].start, vm.weeks[i + 1]?.start ?? vm.weeks[i - 1].start];
      const view = draw(vm);
      const r = await render(view(a));
      await layout(screen.getByTestId(`week-page-${a}`), 735);
      await layout(screen.getByTestId(`week-page-${b}`), 874);
      expect(pagerHeight()).toBe(735);
      // Swiped to the taller week: the pager grows to it.
      await r.rerender(view(b));
      await act(async () => { jest.advanceTimersByTime(1000); });
      expect(pagerHeight()).toBe(874);
      // And back to the shorter week: it shrinks again, so nothing is left under it.
      await r.rerender(view(a));
      await act(async () => { jest.advanceTimersByTime(1000); });
      expect(pagerHeight()).toBe(735);
      // The list inside fills the pager, never its own fixed height.
      const list = screen.getByLabelText('Weeks');
      expect(flat(list).height).toBe('100%');
    } finally {
      jest.useRealTimers();
    }
  });
});
