// Week, Block and the timeline say one thing about a plan of 12, 20 and 25 weeks: Week N on the
// Week tab is "Week N of M" on Block for the same dates, the phases cover 1 to M, the peak mark,
// the peak line and the phase containing it agree, and an older server's payload still draws
// from the words it sends. Rendered on iOS and on Android (this suite runs once per platform),
// in dark and light. Layout here is structural (Jest does not lay text out): the measured
// 360 px check is scripts/block-check.js, run on the web export against a real browser.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, within } from '@testing-library/react-native';
import { readFileSync } from 'fs';
import { join } from 'path';
import { AccessibilityInfo, FlatList, Platform, processColor, StyleSheet } from 'react-native';

import { daysBetween, mondayOf } from '../../data/today';
import { setUnits, unitText } from '../../domain/units';
import { addDays } from '../../domain/format';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors, sessionType } from '../../theme/calm';
import { MIN_TOUCH } from '../../ui/Button';
import { FRAME_PLANS, GARMIN_PLANS, LENGTHS, mondayOfWeek, oldBlock, planAt, planVM, withoutFrame, withoutPhases } from '../../testing/plans';
import { PINNED_TODAY } from '../../testing/sample';
import { BlockView, glue } from './BlockView';
import { blockStats, blockWeeks, chartSpoken, CHART, coachNote, labelWidth, raceFlags, stripLabel, stripSpoken, weekPanel, xLabels } from './blockModel';
import { flagGlyph, flagLabels, kmChartLayout } from './WeeklyKmChart';
import { phaseCopy } from './phaseCopy';
import { planModel, timelineSpoken, weekRangeWords } from './planModel';
import { PlanView, type PlanActions } from './PlanView';
import type { PlanSummary } from './summary';

const os = Platform.OS;
const actions = (): PlanActions => ({
  open: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(), undo: jest.fn(), review: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), change: jest.fn(),
});

type Node = { type: string; props: Record<string, any>; children: (Node | string)[] | null };
const nodes = (tree: unknown): Node[] => {
  const out: Node[] = [];
  const walk = (n: unknown) => {
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(walk); return; }
    out.push(n as Node);
    ((n as Node).children ?? []).forEach(walk);
  };
  walk(tree);
  return out;
};
const style = (n: Node) => (StyleSheet.flatten(n.props.style) ?? {}) as Record<string, any>;
const byId = (tree: unknown, id: string | RegExp) => nodes(tree).filter((n) => (typeof n.props.testID === 'string' && (typeof id === 'string' ? n.props.testID === id : id.test(n.props.testID))));

const wrap = (el: React.ReactNode, _scheme: 'dark' | 'light' = 'dark') => <ThemeProvider>{el}</ThemeProvider>;
const drawBlock = (plan: PlanSummary | null, block: ReturnType<typeof planVM>['block'], scheme: 'dark' | 'light' = 'dark', today = PINNED_TODAY) =>
  render(wrap(<BlockView block={block} plan={plan} today={today} />, scheme));
const drawWeek = (vm: ReturnType<typeof planVM>, index: number, onIndex = jest.fn(), scheme: 'dark' | 'light' = 'dark') =>
  render(wrap(<PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={vm.weeks[index].start} onShown={onIndex} pending={null} proposalText={null} brand
    fresh={null} refreshing={false} width={390} actions={actions()} />, scheme));
/** The words in a rendered node or JSON node. */
const textOf = (el: any): string => (typeof el === 'string' ? el : Array.isArray(el.children) ? el.children.map(textOf).join('') : '');

describe.each(LENGTHS)(`the Block weekly km chart of a %i-week plan on ${os}`, (M) => {
  const plan = planAt(M, Math.round(M / 2));
  const model = planModel(plan, PINNED_TODAY);
  const weeks = blockWeeks(model, []);

  it('lays a bar for every week 1..M, none on another and all inside the card, at 320, 360 and 390 pt', () => {
    for (const screenWidth of [320, 360, 390]) {
      // A 20 pt page margin and a 16 pt card padding each side.
      const width = screenWidth - 72;
      const L = kmChartLayout(model, weeks, width);
      expect(L.bars.map((b) => b.n)).toEqual(Array.from({ length: M }, (_, i) => i + 1));
      L.bars.forEach((b, i) => {
        expect(b.w).toBeGreaterThanOrEqual(4);
        expect(b.x).toBeGreaterThanOrEqual(L.x0 - 0.01);
        expect(b.x + b.w).toBeLessThanOrEqual(width + 0.01);
        if (i) expect(b.x).toBeGreaterThan(L.bars[i - 1].x + L.bars[i - 1].w);
      });
      // The phase strip tiles the weeks: one segment per phase, in order, none on another. On it: the full name where it fits,
      // else the initial where that fits (the owner's answer, 3 Dec), else nothing; never a cut word. A screen reader always
      // hears the full name and its weeks.
      expect(L.strip.map((s) => s.key)).toEqual(model.phases.map((p) => p.name));
      L.strip.forEach((s, i) => {
        const p = model.phases[i];
        if (i) expect(s.x).toBeGreaterThanOrEqual(L.strip[i - 1].x + L.strip[i - 1].w);
        if (s.label) expect(labelWidth(s.label) + 8).toBeLessThanOrEqual(s.w);
        const full = labelWidth(s.key) + 8 <= s.w;
        expect(s.label).toBe(full ? s.key : labelWidth(s.key[0]) + 8 <= s.w ? s.key[0] : null);
        expect(s.spoken).toBe(`${p.name}, ${p.from === p.to ? `week ${p.from}` : `weeks ${p.from} to ${p.to}`}`);
      });
      // Week numbers 1, every 5th and the last, never two closer than 20 pt.
      expect(L.labels[0]).toBe(1);
      expect(L.labels[L.labels.length - 1]).toBe(M);
      L.labels.forEach((n, i) => { if (i) expect((n - L.labels[i - 1]) * L.slot).toBeGreaterThanOrEqual(20); });
      // Gridlines inside the bars' height, and the tallest bar inside the frame.
      for (const g of L.grid) expect(L.y(g)).toBeGreaterThanOrEqual(CHART.flags);
      expect(L.y(Math.max(...weeks.map((w) => w.km ?? 0)))).toBeGreaterThanOrEqual(CHART.flags);
    }
  });

  it('marks the peak inside Peak, the race week with a flag, and this week as the one shaded week', () => {
    expect(model.phases[model.weekList[plan.peakWeek! - 1].phaseIndex].name).toBe('Peak');
    expect(weeks.filter((w) => w.peak).map((w) => w.n)).toEqual([plan.peakWeek]);
    expect(weeks.filter((w) => w.current).map((w) => w.n)).toEqual([plan.currentWeek]);
    expect(raceFlags(model, plan)).toEqual([{ week: M, label: 'London Marathon', goal: true }]);
    expect(model.weekList[M - 1].phase).toBe('Taper');
    expect(model.covered).toBe(true);
  });

  it('is one adjustable element to a screen reader, named by its numbers, a week at a time', async () => {
    const vm = planVM(plan);
    await drawBlock(plan, vm.block);
    const chart = screen.getByTestId('block-timeline');
    expect(chart.props).toMatchObject({ accessible: true, accessibilityRole: 'adjustable', accessibilityLabel: chartSpoken(model, blockWeeks(model, [])) });
    expect(chart.props.accessibilityLabel.startsWith(timelineSpoken(model))).toBe(true);
    expect(chart.props.accessibilityValue.text).toMatch(new RegExp(`^Week ${plan.currentWeek}, `));
    await act(async () => { chart.props.onAccessibilityAction({ nativeEvent: { actionName: 'increment' } }); });
    expect(screen.getByTestId('block-timeline').props.accessibilityValue.text).toMatch(new RegExp(`^Week ${plan.currentWeek + 1}, `));
    expect(screen.getByTestId('block-week-title')).toHaveTextContent(`Week ${plan.currentWeek + 1} · `, { exact: false });
    await act(async () => { screen.getByTestId('block-timeline').props.onAccessibilityAction({ nativeEvent: { actionName: 'decrement' } }); });
    expect(screen.getByTestId('block-week-title')).toHaveTextContent(`Week ${plan.currentWeek} · `, { exact: false });
    // Nothing in the drawing is focusable on its own.
    const hidden = nodes(screen.toJSON()).filter((n) => n.props.accessibilityElementsHidden === true);
    for (const h of hidden) expect(nodes(h).filter((n) => n !== h && n.props.accessible)).toEqual([]);
  });

  it('draws the accent only for this week\'s "so far" bar, and no session colour anywhere', async () => {
    const vm = planVM(plan);
    const { toJSON } = await drawBlock(plan, vm.block);
    const pay = (v: any) => v?.payload ?? v;
    const fills = nodes(toJSON()).filter((n) => n.type === 'RNSVGRect').map((n) => pay(n.props.fill));
    const session = [sessionType.easy, sessionType.quality, sessionType.long, sessionType.strength, colors.danger, colors.dangerFill].map((c) => processColor(c));
    for (const f of fills) expect(session).not.toContain(f);
    // No weeks held here, so this week has run nothing known: no accent bar at all.
    expect(fills.filter((f) => f === processColor(colors.accent))).toHaveLength(0);
  });

  it('is a still drawing: it imports no animation', () => {
    const source = readFileSync(join(__dirname, 'WeeklyKmChart.tsx'), 'utf8');
    expect(source).not.toMatch(/Animated|reanimated|useSharedValue|withTiming|LayoutAnimation|useReduceMotion/);
  });

  it('gives every strip segment its own spoken name and weeks, touch passing through to the chart', async () => {
    await drawBlock(plan, planVM(plan).block);
    for (const p of model.phases) {
      const seg = screen.getByTestId(`strip-${p.name}`);
      expect(seg.props.accessible).toBe(true);
      expect(seg.props.pointerEvents).toBe('none');
      expect(seg.props.accessibilityLabel).toBe(`${p.name}, ${p.from === p.to ? `week ${p.from}` : `weeks ${p.from} to ${p.to}`}`);
    }
  });
});

describe('the phase strip label (the owner\'s answer, 3 Dec): full name, else the initial, else nothing', () => {
  it('steps down by the room the segment has', () => {
    expect(stripLabel('Taper', 200)).toBe('Taper');
    expect(stripLabel('Taper', labelWidth('Taper') + 8)).toBe('Taper');
    expect(stripLabel('Taper', labelWidth('Taper') + 7)).toBe('T');
    expect(stripLabel('Race week', 20)).toBe('R');
    expect(stripLabel('Endurance', labelWidth('E') + 8)).toBe('E');
    expect(stripLabel('Base', labelWidth('B') + 7)).toBeNull();
  });
  it('says the full name and its weeks, one week or several', () => {
    expect(stripSpoken({ spokenName: 'Race week', from: 25, to: 25 })).toBe('Race week, week 25');
    expect(stripSpoken({ spokenName: 'Base', from: 1, to: 8 })).toBe('Base, weeks 1 to 8');
  });
});

describe.each(LENGTHS)(`Block of a %i-week plan on ${os}`, (M) => {
  const plan = planAt(M, Math.round(M / 2));
  const model = planModel(plan, PINNED_TODAY);
  const vm = planVM(plan);

  it('says the title, this week with its phase, the race day with its weekday, and the coach line from the peak', async () => {
    await drawBlock(plan, vm.block);
    expect(screen.getByTestId('block-title')).toHaveTextContent(`London Marathon · ${M} weeks`);
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr');
    expect(screen.getByTestId('block-now').props.accessibilityLabel).toBe(`This week, Week ${plan.currentWeek} of ${M}`);
    expect(screen.getByTestId('block-now')).toHaveTextContent(`Week ${plan.currentWeek} of ${M} · ${model.phases.find((p) => p.current)!.name}`);
    const note = within(screen.getByTestId('block-note')).getByText(/^Volume/).props.children.replace(/ /g, ' ');
    expect(note).toBe(`Volume builds to ${plan.peakKm} km in week ${plan.peakWeek}, then tapers for London Marathon.`);
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).toContain(`Peak week is week ${plan.peakWeek}.`);
  });

  it('lists one accordion row per phase, in order, the current one open with its goal, days, typical week and progress; the rest closed', async () => {
    await drawBlock(plan, vm.block);
    expect(screen.getByText('Phases')).toBeTruthy();
    const toggles = screen.getAllByTestId(/^phase-[A-Za-z]+-toggle$/);
    expect(toggles.map((t) => t.props.testID)).toEqual(model.phases.map((p) => `phase-${p.name}-toggle`));
    const weeks = blockWeeks(model);
    for (const p of model.phases) {
      const line = phaseCopy(p, model, plan, weeks, PINNED_TODAY);
      const t = screen.getByTestId(`phase-${p.name}-toggle`);
      expect(t.props).toMatchObject({ accessibilityRole: 'button', accessibilityLabel: line.spoken, accessibilityState: { expanded: p.current } });
      // Closed, the row still says what the phase is for, in one line.
      if (!p.current && line.goalLine) expect(within(t).getByText(line.goalLine)).toBeTruthy();
      expect(within(t).getByText(p.current ? `${p.name} · now` : p.name)).toBeTruthy();
      expect(within(t).getByText(`Weeks ${p.from} to ${p.to}`)).toBeTruthy();
      expect(!!screen.queryByTestId(`phase-${p.name}-detail`)).toBe(p.current);
    }
    const now = model.phases.find((p) => p.current)!;
    const detail = within(screen.getByTestId(`phase-${now.name}-detail`));
    const copy = phaseCopy(now, model, plan, weeks, PINNED_TODAY);
    expect(detail.getByText(copy.dates!)).toBeTruthy();
    expect(detail.getByText(`Typical week: ${copy.typical}`)).toBeTruthy();
    expect(detail.getByText(copy.progress!)).toBeTruthy();
    expect(detail.getByText(copy.next!)).toBeTruthy();
    // Opening the Taper row says the race week once.
    await fireEvent.press(screen.getByTestId('phase-Taper-toggle'));
    expect(within(screen.getByTestId('phase-Taper-detail')).getByText(`Race week is week ${M}, Sun 25 Apr.`)).toBeTruthy();
    expect(screen.getByTestId('phase-Taper-toggle').props.accessibilityLabel).toContain(`Race week is week ${M}, Sun 25 Apr.`);
  });

  it('opens on this week in the panel: its days, its km run of planned, and "Open week N" to the Week tab', async () => {
    const onOpen = jest.fn();
    await render(wrap(<BlockView block={vm.block} plan={plan} today={PINNED_TODAY} weeks={vm.weeks} onOpenWeek={onOpen} />));
    const monday = mondayOfWeek(plan, plan.currentWeek);
    expect(screen.getByTestId('block-week-title')).toHaveTextContent(`Week ${plan.currentWeek} · ${weekRangeWords(monday)}`);
    const km = model.weekList[plan.currentWeek - 1].km;
    expect(screen.getByTestId('block-week-km')).toHaveTextContent(`0 of ${km} km`);
    await fireEvent.press(screen.getByTestId('block-open-week'));
    expect(onOpen).toHaveBeenCalledWith(monday);
  });

  it('a runner on miles reads the tapped week, the chart and the coach line in miles', async () => {
    setUnits('mi');
    try {
      await render(wrap(<BlockView block={vm.block} plan={plan} today={PINNED_TODAY} weeks={vm.weeks} />));
      const km = model.weekList[plan.currentWeek - 1].km as number;
      const panel = screen.getByTestId('block-week-km');
      expect(panel).toHaveTextContent(unitText(`0 of ${km} km`));
      expect(panel).not.toHaveTextContent(/\bkm\b/);
      const chart = screen.getByTestId('block-timeline');
      const laid = blockWeeks(model, vm.weeks);
      expect(chart.props.accessibilityLabel).toBe(unitText(chartSpoken(model, laid)));
      expect(chart.props.accessibilityLabel).not.toMatch(/\d+(?:\.\d+)? km\b/);
      expect(chart.props.accessibilityValue.text).toBe(unitText(weekPanel(laid[plan.currentWeek - 1]).spoken));
      expect(chart.props.accessibilityValue.text).not.toMatch(/\d+(?:\.\d+)? km\b/);
      const note = String(within(screen.getByTestId('block-note')).getByText(/^Volume/).props.children).replace(/\u00a0/g, ' ');
      expect(note).toBe(unitText(`Volume builds to ${plan.peakKm} km in week ${plan.peakWeek}, then tapers for London Marathon.`));
      expect(screen.getByText('Weekly miles')).toBeTruthy();
    } finally {
      setUnits('km');
    }
  });

  it('has no Plus row, no lock and no "Change the plan" button (the link moved to Week)', async () => {
    await drawBlock(plan, vm.block);
    expect(screen.queryByText(/Plus/)).toBeNull();
    expect(screen.queryByTestId('button-Change the plan')).toBeNull();
  });

  it('wraps rather than cuts: no line limit anywhere on the screen, at any text size', async () => {
    const { toJSON } = await drawBlock(plan, vm.block);
    for (const n of nodes(toJSON())) expect(n.props.numberOfLines).toBeUndefined();
    const source = readFileSync(join(__dirname, 'BlockView.tsx'), 'utf8') + readFileSync(join(__dirname, 'WeeklyKmChart.tsx'), 'utf8');
    expect(source).not.toMatch(/numberOfLines|ellipsizeMode|adjustsFontSizeToFit/);
  });
});

describe(`Week and Block say one week number for every week of the plan, on ${os}`, () => {
  it.each(LENGTHS)('a %i-week plan: the Week header\'s "Week N of M · Phase" is Block\'s for the same dates, for every week', async (M) => {
    for (let n = 1; n <= M; n++) {
      const plan = planAt(M, n);
      const model = planModel(plan, mondayOfWeek(plan, n));
      const vm = planVM(plan);
      await drawWeek(vm, 1);
      const title = textOf(screen.getByTestId('week-title'));
      await screen.unmount();
      await drawBlock(plan, vm.block, 'dark', mondayOfWeek(plan, n));
      const block = screen.getByTestId('block-now').props.accessibilityLabel as string;
      const holder = model.phases.find((p) => p.current)!;
      expect(block).toBe(`This week, Week ${n} of ${M}`);
      expect(title).toBe(`Week ${n} of ${M} · ${n === M ? 'Race week' : holder.name}`);
      expect(title.startsWith(block.replace('This week, ', ''))).toBe(true);
      // The one phase row marked now (and open) is the phase the header names (the race week's is Taper).
      expect(screen.getAllByText(/ · now$/)).toHaveLength(1);
      expect(within(screen.getByTestId(`phase-${holder.name}-toggle`)).getByText(`${holder.name} · now`)).toBeTruthy();
      await screen.unmount();
    }
  }, 120000);
});

describe(`the Week header on ${os}`, () => {
  const plan = planAt(20, 7);
  const vm = planVM(plan);
  const index = 1; // this week; the window is the week before, this, and three after

  it('this week: the plan\'s title, the range once, and "This week" as an inert status, never a button that does nothing', async () => {
    await drawWeek(vm, index);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 7 of 20 · Build');
    expect(screen.getByTestId('week-title').props.accessibilityLabel).toBe('Week 7 of 20, Build');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^18 to 24 Jan$/);
    const here = screen.getByTestId('week-this');
    expect(here).toHaveTextContent('This week');
    expect(here.props.accessibilityState).toEqual({ disabled: true });
    expect(here.props.onPress).toBeUndefined();
    expect(screen.queryByText('Back to this week')).toBeNull();
    // Every control is at least a full target tall, so the header does not jump as weeks swipe.
    expect(style(here).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
  });

  it('next week, last week and any other: what week it is, the range said once, and a Back to this week target that returns', async () => {
    const onIndex = jest.fn();
    await drawWeek(vm, index + 1, onIndex);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 8 of 20 · Build');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · 25 to 31 Jan$/);
    const back = screen.getByTestId('week-this');
    expect(back.props.accessibilityLabel).toBe('Back to this week');
    expect(back.props.accessibilityState?.disabled).toBeFalsy();
    expect(style(back).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    expect(back).toHaveTextContent(/Back to this week/);
    await fireEvent.press(back);
    expect(onIndex).toHaveBeenLastCalledWith(vm.weeks[index].start);
    await screen.unmount();

    await drawWeek(vm, index - 1);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 6 of 20 · Base');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Last week · 11 to 17 Jan$/);
    await screen.unmount();

    await drawWeek(vm, index + 2);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 9 of 20 · Build');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^1 to 7 Feb$/);
    expect(screen.getByTestId('week-summary')).not.toHaveTextContent(/week ·/i);
    expect(screen.getByTestId('week-this').props.accessibilityLabel).toBe('Back to this week');
  });

  it('says the range of a week that crosses a month or a year, and the race week and the weeks outside the plan', async () => {
    // Week 3 is 21 to 27 Dec: next week runs across the new year.
    await drawWeek(planVM(planAt(20, 3)), index + 1);
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · 28 Dec to 3 Jan$/);
    await screen.unmount();
    // Week 14 is 8 to 14 Mar: three weeks on is 29 Mar to 4 Apr.
    await drawWeek(planVM(planAt(20, 14)), index + 3);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 17 of 20 · Peak');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^29 Mar to 4 Apr$/);
    await screen.unmount();
    // The race week.
    await drawWeek(planVM(planAt(25, 24)), index + 1);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 25 of 25 · Race week');
    await screen.unmount();
    // Before week 1 the current week is "Before your plan", and the first week is next week.
    const before = planVM(planAt(20, 0));
    await drawWeek(before, 1);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Before your plan');
    await screen.unmount();
    await drawWeek(before, 2);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 1 of 20 · Base');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · /);
  });

  it('never cuts "Week 12 of 25 · Race week": the title wraps and shrinks nothing, at 100% and at 200%', async () => {
    const { toJSON } = await drawWeek(planVM(planAt(25, 24)), 2);
    const title = byId(toJSON(), 'week-title')[0];
    expect(title.props.numberOfLines).toBeUndefined();
    expect(style(title)).toMatchObject({ flexShrink: 1 });
    expect(title.props.maxFontSizeMultiplier).toBeLessThanOrEqual(2);
    expect(textOf(title)).toBe('Week 25 of 25 · Race week');
  });

  it('an older server (no plan object) draws the title and summary it sent, and the Back to this week target still works', async () => {
    const onIndex = jest.fn();
    const old = planVM(plan, { plan: false });
    await drawWeek(old, index + 2, onIndex);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 9 · Build');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^1 to 7 Feb · /);
    await fireEvent.press(screen.getByTestId('week-this'));
    expect(onIndex).toHaveBeenLastCalledWith(vm.weeks[index].start);
    await screen.unmount();
    await drawWeek(old, index);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 7 · Build');
    expect(screen.getByTestId('week-this').props.accessibilityState).toEqual({ disabled: true });
  });

  it('keeps the chevrons\' names, and disables them at the ends of the window', async () => {
    await drawWeek(vm, 0);
    expect(screen.getByLabelText('Previous week').props.accessibilityState).toMatchObject({ disabled: true });
    expect(screen.getByLabelText('Next week')).toBeTruthy();
    await screen.unmount();
    await drawWeek(vm, vm.weeks.length - 1);
    expect(screen.getByLabelText('Next week').props.accessibilityState).toMatchObject({ disabled: true });
  });
});

describe(`an older server on Block, on ${os}`, () => {
  const plan = planAt(20, 7);

  it('a plan object with no frame: weeks, phases and days from what it sends, no kilometres it was not given, and its peak only if it lies in Peak', async () => {
    const old = withoutFrame(plan);
    await drawBlock(old, planVM(old).block);
    const model = planModel(old, PINNED_TODAY);
    expect(kmChartLayout(model, blockWeeks(model), 288).bars).toHaveLength(20);
    // No planned km: no planned range in the chart's name.
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).not.toMatch(/Planned \d/);
    for (const p of model.phases) expect(screen.getByTestId(`phase-${p.name}-toggle`).props.accessibilityLabel).toBe(phaseCopy(p, model, old, blockWeeks(model), PINNED_TODAY).spoken);
    const now = model.phases.find((p) => p.current)!;
    expect(within(screen.getByTestId(`phase-${now.name}-detail`)).queryByText(/km\/week/)).toBeNull();
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).toContain('Peak week is week 17.');
    await screen.unmount();
    // The first of the maxima, in Build: not drawn at all, and no coach line about it.
    const bad = { ...old, peakWeek: 10, peakKm: 77 };
    await drawBlock(bad, planVM(bad).block);
    expect(screen.queryByTestId('block-note')).toBeNull();
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).not.toContain('Peak week is');
  });

  it('no plan object at all: the block\'s own strings, with its "focus" (the phase name again) never shown as a purpose and no dates it does not have', async () => {
    const block = oldBlock(plan);
    await drawBlock(null, block);
    expect(screen.getByTestId('block-title')).toHaveTextContent('20 weeks to London Marathon');
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr');
    expect(screen.getByTestId('block-now').props.accessibilityLabel).toBe('This week, Week 7 of 20');
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).toContain('Peak week is week 17.');
    for (const p of block.phases) expect(within(screen.getByTestId(`phase-${p.name}-toggle`)).getByText(`Weeks ${p.from} to ${p.to}`)).toBeTruthy();
    const now = block.phases.find((p) => 7 >= p.from && 7 <= p.to)!;
    const detail = within(screen.getByTestId(`phase-${now.name}-detail`));
    // With no numbers to fill the phase's template, its goal is the phase type's own words: no figures, never the focus again.
    const sub = screen.getByTestId(`phase-${now.name}-sub`);
    expect(sub).toHaveTextContent(/^Get faster at race effort\./);
    expect(sub).not.toHaveTextContent(/\d/);
    expect(detail.queryByText(/ Jan| Feb| Mar| Apr|km\/week/)).toBeNull();
    // No dates: the panel names the week with no days and offers no "Open week".
    expect(screen.getByTestId('block-week-title')).toHaveTextContent('Week 7');
    expect(screen.queryByTestId('block-open-week')).toBeNull();
    expect(screen.queryByTestId('stat-run')).toBeNull();
  });

  it('a block with nothing at all: the empty card', async () => {
    await drawBlock(null, null);
    expect(screen.getByText('No plan yet. A plan shows its weeks to race day here.')).toBeTruthy();
    expect(screen.queryByTestId('block-timeline')).toBeNull();
  });

  // A Garmin-led plan whose workouts name no phase, as the server really sends it (the frame cases gnp and gnpu): distances where the
  // weeks were read, none where they were not; and the strictest case, no distance for any week.
  const NO_PHASE = [['every week read', GARMIN_PLANS.read, '34 to 98 km/week'], ['the last six weeks not read', GARMIN_PLANS.unread, null], ['no distance at all', { ...withoutPhases(planAt(25, 12)), source: 'garmin' as const }, null]] as const;
  it.each(NO_PHASE)('a Garmin plan that names no phase, %s: one strip segment and one row "Plan from Garmin Coach", no peak, no invented distance', async (_name, bare, km) => {
    await drawBlock(bare, { ...planVM(bare).block!, phases: [] });
    const model = planModel(bare, PINNED_TODAY);
    const L = kmChartLayout(model, blockWeeks(model), 288);
    expect(L.bars).toHaveLength(25);
    expect(L.strip).toHaveLength(1);
    expect(L.strip[0]).toMatchObject({ key: 'plan' });
    expect(screen.queryAllByTestId(/^phase-(?!0)/)).toHaveLength(0);
    const t = screen.getByTestId('phase-0-toggle');
    expect(within(t).getByText('Plan from Garmin Coach · now')).toBeTruthy();
    expect(t.props.accessibilityState).toEqual({ expanded: true });
    expect(t.props.accessibilityLabel).toBe(`Plan from Garmin Coach. Weeks 1 to 25, 2 Nov to 25 Apr. ${km ? `${km.replace('km/week', 'kilometres a week')}. ` : ''}Race week is week 25, Sun 25 Apr. You are in week 12.`);
    const detail = screen.getByTestId('phase-0-detail');
    expect(detail).toHaveTextContent('Weeks 1 to 25 · 2 Nov to 25 Apr', { exact: false });
    if (km) expect(detail).toHaveTextContent(glue(km), { exact: false }); else expect(detail).not.toHaveTextContent(/km\/week/);
    expect(detail).toHaveTextContent('Race week is week 25, Sun 25 Apr.', { exact: false });
    // No peak and no coach line: nothing here is made up.
    expect(model.weekList.some((w) => w.peak)).toBe(false);
    expect(screen.queryByTestId('block-note')).toBeNull();
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel.startsWith('Plan timeline, 25 weeks. You are in week 12. Race week is week 25.')).toBe(true);
    expect(screen.getByTestId('block-now')).toHaveTextContent('Week 12 of 25');
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr', { exact: false });
  });

  it('a plan with no phase that is not a Garmin one says "Your plan", and a plan before its first week is not "now"', async () => {
    const own = { ...withoutPhases(planAt(25, 12)), id: 'sample-2027-04-25', source: 'daash' as const };
    await drawBlock(own, planVM(own).block);
    expect(screen.getByTestId('phase-0')).toHaveTextContent('Your plan', { exact: false });
    await screen.unmount();
    const before = { ...GARMIN_PLANS.read, currentWeek: 0 };
    await drawBlock(before, planVM(before).block, 'dark', '2026-10-30');
    expect(screen.getByTestId('phase-0-toggle')).not.toHaveTextContent('now', { exact: false });
    expect(screen.getByTestId('phase-0-toggle').props.accessibilityLabel).not.toContain('You are in week');
    expect(screen.getByTestId('phase-0-toggle').props.accessibilityState).toEqual({ expanded: false });
  });
});

describe('Block\'s numbers (blockModel)', () => {
  const plan = planAt(25, 12);
  const model = planModel(plan, PINNED_TODAY);

  it('fills a week with what was run: the held week\'s recorded sessions first, else the server\'s runKm, never a week to come', () => {
    const withRun = { ...plan, calendar: plan.calendar!.map((w) => ({ ...w, runKm: w.n < 12 ? 40 : 99 })) };
    const m = planModel(withRun, PINNED_TODAY);
    const vm = planVM(withRun);
    const held = vm.weeks.map((w, i) => (i === 1 ? { ...w, days: w.days.map((d, k) => (k === 0 ? { ...d, sessions: [{ id: 'r', date: d.date, type: 'easy' as const, typeLabel: 'Easy', title: 'Easy 8 km', sub: '', distanceKm: 8.4, done: true, watch: null, detail: null }] } : d)) } : w));
    const weeks = blockWeeks(m, held);
    // Week 11 is held (the window's week before this one) with nothing recorded: 0 run, not the server's number.
    expect(weeks[9].run).toBe(40);
    expect(weeks[10].run).toBe(0);
    expect(weeks[11].run).toBe(8.4);
    expect(weeks[12].run).toBeNull();
    expect(weeks.filter((w) => w.started)).toHaveLength(12);
    // Run so far: every started week known.
    expect(blockStats(m, withRun, weeks, PINNED_TODAY).find((s) => s.id === 'stat-run')!.value).toBe(`${Math.round(40 * 10 + 8.4)} km`);
    expect(chartSpoken(m, weeks)).toContain(`This week 8.4 of ${m.weekList[11].km} km so far.`);
  });

  it('leaves out a stat whose number is not known, and labels a Garmin prediction as Garmin\'s', () => {
    const weeks = blockWeeks(model, []);
    const ids = (p: PlanSummary) => blockStats(model, { ...p, predicted: p.predicted ?? '3:20', predictedSeconds: p.predictedSeconds ?? 12000 }, weeks, PINNED_TODAY);
    expect(ids(plan).map((s) => s.id)).toEqual(['stat-weeks', 'stat-prediction']);
    expect(ids(plan).find((s) => s.id === 'stat-prediction')!.label).toBe('Prediction');
    const g = ids({ ...plan, garminPrediction: '3:24:10', longestRunKm: 28.04 });
    expect(g.find((s) => s.id === 'stat-prediction')).toEqual({ id: 'stat-prediction', label: 'Prediction · Garmin', value: '3:24:10' });
    expect(g.find((s) => s.id === 'stat-longest')!.value).toBe('28 km');
    expect(blockStats(model, { ...plan, predicted: null, predictedSeconds: null }, weeks, PINNED_TODAY).map((s) => s.id)).toEqual(['stat-weeks']);
  });

  it('counts the weeks to race day from the race\'s own date, and says the race week in words', () => {
    const weeks = blockWeeks(model, []);
    const n = Math.round(daysBetween(mondayOf(PINNED_TODAY), mondayOf(plan.raceDate!)) / 7);
    expect(blockStats(model, plan, weeks, PINNED_TODAY).find((s) => s.id === 'stat-weeks')!.value).toBe(`${n}`);
    expect(blockStats(model, plan, weeks, plan.raceDate!).find((s) => s.id === 'stat-weeks')!.value).toBe('Race week');
  });

  it('says the coach line only when the peak is known, and in the past once it has gone', () => {
    expect(coachNote(model, plan)).toBe(`Volume builds to ${plan.peakKm} km in week ${plan.peakWeek}, then tapers for London Marathon.`);
    const late = planModel(planAt(25, 24), PINNED_TODAY);
    expect(coachNote(late, plan)).toBe(`Volume peaked at ${plan.peakKm} km in week ${plan.peakWeek} and now tapers for London Marathon.`);
    expect(coachNote(planModel(withoutPhases(plan), PINNED_TODAY), plan)).toBeNull();
  });

  it('flags another race the server names over its own week, and draws a flag name only where it fits clear of another', () => {
    const tune = { ...plan, races: [{ name: 'Half', date: addDays(mondayOfWeek(plan, 8), 5) }, { name: 'Bad', date: 'soon' }] };
    const flags = raceFlags(model, tune);
    expect(flags).toEqual([{ week: 25, label: 'London Marathon', goal: true }, { week: 8, label: 'Half', goal: false }]);
    const L = kmChartLayout(model, blockWeeks(model), 288);
    const labels = flagLabels(flags, L);
    expect(labels.map((l) => l.label)).toEqual(['London Marathon', 'Half']);
    const span = (l: (typeof labels)[number]) => (l.anchor === 'end' ? [l.x - labelWidth(l.label), l.x] : [l.x, l.x + labelWidth(l.label)]);
    const [a, b] = labels.map(span);
    expect(a[0] >= b[1] || b[0] >= a[1]).toBe(true);
    for (const [from, to] of [a, b]) { expect(from).toBeGreaterThanOrEqual(0); expect(to).toBeLessThanOrEqual(288); }
    // A race close to the goal race: the goal's name would run across the Half's flag, so it is left out (never
    // cut, never drawn over a glyph); its flag stays, and the Half's name sits clear on the other side of its pole.
    const near = raceFlags(model, { ...plan, races: [{ name: 'Half', date: addDays(mondayOfWeek(plan, 15), 5) }] });
    expect(flagLabels(near, L).map((l) => l.label)).toEqual(['Half']);
  });

  it.each([26, 25, 20, 12] as const)('never draws a flag name over another flag (pole or pennant) or another name, %i weeks, at 360 and 390 pt', (M) => {
    const p = planAt(M, Math.round(M / 2));
    const m = planModel(p, PINNED_TODAY);
    for (const width of [296, 326]) {
      const L = kmChartLayout(m, blockWeeks(m), width);
      for (let tune = 1; tune < m.weeks; tune += 1) {
        const flags = raceFlags(m, { ...p, races: [{ name: 'Half', date: addDays(mondayOfWeek(p, tune), 5) }] });
        const labels = flagLabels(flags, L);
        const spans = labels.map((l) => ({ week: l.week, s: l.anchor === 'end' ? [l.x - labelWidth(l.label), l.x] : [l.x, l.x + labelWidth(l.label)] }));
        for (const a of spans) {
          expect(a.s[0]).toBeGreaterThanOrEqual(0);
          expect(a.s[1]).toBeLessThanOrEqual(width);
          for (const f of flags) {
            if (f.week === a.week) continue;
            const b = L.bars[f.week - 1];
            const [g0, g1] = flagGlyph(b.x + b.w / 2);
            expect(a.s[0] >= g1 || a.s[1] <= g0).toBe(true);
          }
          for (const b of spans) if (b !== a) expect(a.s[0] >= b.s[1] || b.s[0] >= a.s[1]).toBe(true);
        }
      }
    }
  });

  it('writes the panel for a week to come as planned only, and spaces the week numbers', () => {
    const weeks = blockWeeks(model, []);
    expect(weekPanel(weeks[19])).toMatchObject({ title: `Week 20 · ${weekRangeWords(mondayOfWeek(plan, 20))}`, km: `${model.weekList[19].km} km planned`, sessions: null });
    expect(xLabels(26, 11)).toEqual([1, 5, 10, 15, 20, 26]);
    expect(xLabels(12, 24)).toEqual([1, 5, 10, 12]);
    expect(xLabels(25, 11.5)).toEqual([1, 5, 10, 15, 20, 25]);
  });
});

describe('the plans themselves', () => {
  it('have their race on a Sunday in London, in the fixture', () => {
    for (const M of LENGTHS) expect(FRAME_PLANS[M].raceDay).toBe('Sun 25 Apr');
  });
});

describe(`the stats and the header's voice on ${os}`, () => {
  const plan = planAt(25, 12);
  const model = planModel(plan, PINNED_TODAY);

  it('keeps a number with its unit and a total with its "of": no break between "77" and "km" or "12 of" and "25"', async () => {
    expect(glue('Week 12 of 25')).toBe('Week 12 of 25');
    expect(glue('Week 22 · 77 km')).toBe('Week 22 · 77 km');
    expect(glue('80 to 100 km/week')).toBe('80 to 100 km/week');
    await drawBlock(plan, planVM(plan).block);
    // The words a screen reader and a test read are the plain ones.
    expect(screen.getByTestId('block-now').props.accessibilityLabel).toBe('This week, Week 12 of 25');
    expect(screen.getByTestId('block-now')).toHaveTextContent('Week 12 of 25 · Build');
  });

  it('lays the stats out two across, stacking from 130% text, so none breaks mid-word', async () => {
    const { toJSON } = await drawBlock({ ...plan, garminPrediction: '3:24', longestRunKm: 21 }, planVM(plan).block);
    const box = byId(toJSON(), 'block-stats')[0];
    expect(style(box)).toMatchObject({ flexDirection: 'row', flexWrap: 'wrap' });
    for (const stat of byId(box, /^stat-/)) expect(style(stat)).toMatchObject({ flexGrow: 1, flexBasis: 140, minWidth: 0 });
  });

  it('says the phase that holds this week in the timeline\'s spoken summary, and the race week as Taper, race week', () => {
    expect(timelineSpoken(model)).toContain('You are in week 12, Build.');
    expect(timelineSpoken(planModel(planAt(25, 25), PINNED_TODAY))).toContain('You are in week 25, Taper, race week.');
    expect(timelineSpoken(planModel(withoutPhases(planAt(25, 12)), PINNED_TODAY))).toContain('You are in week 12.');
  });

  it('shows no peak for a plan with no phase to hold it, even when the server sends one', () => {
    const odd = planModel({ ...withoutPhases(planAt(25, 12)), peakWeek: 24, peakKm: 80 }, PINNED_TODAY);
    expect(odd.peakWeek).toBeNull();
    expect(odd.peakKm).toBeNull();
    expect(odd.weekList.some((w) => w.peak)).toBe(false);
  });

  it('says a swipe out loud: the week and how it stands to this week, once, and nothing on first draw', async () => {
    const say = jest.spyOn(AccessibilityInfo, 'announceForAccessibility').mockImplementation(() => {});
    const vm = planVM(planAt(20, 7));
    const props = { vm, tab: 'Week' as const, onTab: jest.fn(), onShown: jest.fn(), pending: null, proposalText: null, brand: true,
      fresh: null, refreshing: false, width: 390, actions: actions() };
    const { rerender } = await render(wrap(<PlanView {...props} shown={vm.weeks[1].start} />));
    expect(say).not.toHaveBeenCalled();
    await rerender(wrap(<PlanView {...props} shown={vm.weeks[2].start} />));
    expect(say).toHaveBeenCalledTimes(1);
    expect(say).toHaveBeenLastCalledWith('Week 8 of 20, Build. Next week');
    await rerender(wrap(<PlanView {...props} shown={vm.weeks[4].start} />));
    expect(say).toHaveBeenLastCalledWith('Week 10 of 20, Build');
    // The title carries no live region of its own: it would be said twice on Android.
    expect(screen.getByTestId('week-title').props.accessibilityLiveRegion).toBeUndefined();
    say.mockRestore();
  });

  it('Reduce Motion: Back to this week changes the week in place (no animated scroll), and slides when motion is allowed', async () => {
    const scroll = jest.spyOn(FlatList.prototype, 'scrollToIndex').mockImplementation(() => {});
    const vm = planVM(planAt(20, 7));
    const draw = () => render(wrap(<PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={vm.weeks[3].start} onShown={jest.fn()} pending={null} proposalText={null} brand fresh={null} refreshing={false} width={390} actions={actions()} />));
    const reduce = jest.spyOn(AccessibilityInfo, 'isReduceMotionEnabled').mockResolvedValue(true);
    await draw();
    await act(async () => {});
    scroll.mockClear();
    await fireEvent.press(screen.getByTestId('week-this'));
    expect(scroll).toHaveBeenLastCalledWith({ index: 1, animated: false });
    await screen.unmount();
    reduce.mockResolvedValue(false);
    await draw();
    await act(async () => {});
    scroll.mockClear();
    await fireEvent.press(screen.getByTestId('week-this'));
    expect(scroll).toHaveBeenLastCalledWith({ index: 1, animated: true });
    scroll.mockRestore();
    reduce.mockRestore();
  });
});
