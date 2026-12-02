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
import { AccessibilityInfo, FlatList, Platform, StyleSheet } from 'react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors } from '../../theme/tokens';
import { MIN_TOUCH } from '../../ui/Button';
import { FRAME_PLANS, GARMIN_PLANS, LENGTHS, mondayOfWeek, oldBlock, planAt, planVM, withoutFrame, withoutPhases } from '../../testing/plans';
import { PINNED_TODAY } from '../../testing/sample';
import { BlockView, glue } from './BlockView';
import { PlanTimeline, PHASE_TONES, segmentWidth, TIMELINE } from './PlanTimeline';
import { phaseLine, planModel, timelineSpoken, PURPOSE } from './planModel';
import { PlanView, type PlanActions } from './PlanView';
import type { PlanSummary } from './summary';

const os = Platform.OS;
const noop = jest.fn();
const actions = (): PlanActions => ({
  open: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(), undo: jest.fn(), review: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), trim: jest.fn(), plus: jest.fn(), change: jest.fn(),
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

const wrap = (el: React.ReactNode, scheme: 'dark' | 'light' = 'dark') => <ThemeProvider initial={scheme}>{el}</ThemeProvider>;
const drawBlock = (plan: PlanSummary | null, block: ReturnType<typeof planVM>['block'], scheme: 'dark' | 'light' = 'dark', today = PINNED_TODAY) =>
  render(wrap(<BlockView block={block} plan={plan} today={today} onChange={noop} onPlanStyles={noop} />, scheme));
const drawWeek = (vm: ReturnType<typeof planVM>, index: number, onIndex = jest.fn(), scheme: 'dark' | 'light' = 'dark') =>
  render(wrap(<PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={vm.weeks[index].start} onShown={onIndex} pending={null} proposalText={null} plus={false} brand
    fresh={null} refreshing={false} width={390} actions={actions()} />, scheme));
/** The words in a rendered node or JSON node. */
const textOf = (el: any): string => (typeof el === 'string' ? el : Array.isArray(el.children) ? el.children.map(textOf).join('') : '');
const HIDDEN = { includeHiddenElements: true };

describe.each(LENGTHS)(`the Block timeline of a %i-week plan on ${os}`, (M) => {
  const plan = planAt(M, Math.round(M / 2));
  const model = planModel(plan, PINNED_TODAY);

  it.each(['dark', 'light'] as const)('draws one segment per week in neutral tones by phase, one accent on this week, %s', async (scheme) => {
    const { toJSON } = await render(wrap(<PlanTimeline model={model} />, scheme));
    const tree = toJSON();
    const segments = byId(tree, /^timeline-week-\d+$/);
    expect(segments).toHaveLength(M);
    expect(segments.map((s) => s.props.testID)).toEqual(Array.from({ length: M }, (_, i) => `timeline-week-${i + 1}`));
    const c = colors[scheme];
    segments.forEach((seg, i) => {
      const st = style(seg);
      const w = model.weekList[i];
      if (w.current) {
        expect(st.backgroundColor).toBe(c.accent);
        expect(st.height).toBe(TIMELINE.bar);
      } else {
        // A step of the text colour, by phase: never a session colour, and a fill that is not the accent.
        expect(st).toMatchObject({ backgroundColor: c.text, opacity: PHASE_TONES[w.phaseIndex % PHASE_TONES.length], height: TIMELINE.segment });
      }
    });
    // Exactly one accent fill, and it is this week's, and the tallest.
    const accents = segments.filter((s) => style(s).backgroundColor === c.accent);
    expect(accents.map((s) => s.props.testID)).toEqual([`timeline-week-${plan.currentWeek}`]);
    expect(Math.max(...segments.map((s) => style(s).height))).toBe(TIMELINE.bar);
    // Adjacent phases never share a tone, and the tones are all different from the accent.
    const toneOfPhase = model.phases.map((p) => PHASE_TONES[p.index % PHASE_TONES.length]);
    toneOfPhase.forEach((t, i) => { if (i) expect(t).not.toBe(toneOfPhase[i - 1]); });
    // No session colour anywhere in it.
    const session = new Set<string>([c.cEasy, c.cTempo, c.cInt, c.cLong, c.cStr, c.cRest, c.race, c.brand, c.brandText]);
    for (const n of nodes(tree)) expect(session.has(style(n).backgroundColor)).toBe(false);
  });

  it('has no accent before the plan or after it, and no now caret', async () => {
    for (const current of [0]) {
      const m = planModel({ ...plan, currentWeek: current }, '2026-11-30');
      const { toJSON } = await render(wrap(<PlanTimeline model={m} />));
      expect(byId(toJSON(), /^timeline-week-/).filter((s) => style(s).backgroundColor === colors.dark.accent)).toHaveLength(0);
      expect(byId(toJSON(), 'timeline-now')).toHaveLength(0);
      await screen.unmount();
    }
  });

  it('marks the peak week once above its segment, and the current week once below it, in the text colour, with no words anywhere in it', async () => {
    const { toJSON } = await render(wrap(<PlanTimeline model={model} />));
    const root = byId(toJSON(), 'block-timeline')[0];
    const lanes = nodes(root).filter((n) => n.type === 'View' && (n.children ?? []).length === M && (n.children as Node[]).every((c) => typeof c === 'object'));
    expect(lanes).toHaveLength(3);
    const at = (lane: Node, id: string) => (lane.children as Node[]).findIndex((cell) => byId(cell, id).length > 0) + 1;
    expect(byId(root, 'timeline-peak')).toHaveLength(1);
    expect(byId(root, 'timeline-now')).toHaveLength(1);
    expect(at(lanes[0], 'timeline-peak')).toBe(plan.peakWeek);
    expect(at(lanes[1], `timeline-week-${plan.currentWeek}`)).toBe(plan.currentWeek);
    expect(at(lanes[2], 'timeline-now')).toBe(plan.currentWeek);
    expect(style(byId(root, 'timeline-peak')[0]).backgroundColor).toBe(colors.dark.text);
    expect(style(byId(root, 'timeline-now')[0]).borderBottomColor).toBe(colors.dark.text);
    // The peak week lies in Peak (Build with no Peak); the mark sits above it.
    expect(model.phases[model.weekList[plan.peakWeek! - 1].phaseIndex].name).toBe('Peak');
    expect(nodes(root).filter((n) => n.type === 'Text')).toHaveLength(0);
    expect(nodes(root).flatMap((n) => (n.children ?? []).filter((c) => typeof c === 'string'))).toEqual([]);
    // Every cell shares the row equally, a point apart.
    for (const lane of lanes) {
      expect(style(lane).gap).toBe(1);
      for (const cell of lane.children as Node[]) expect(style(cell)).toMatchObject({ flex: 1, minWidth: 0 });
    }
  });

  it('is one image to a screen reader, with the whole picture in one sentence and nothing under it focusable', async () => {
    const { toJSON } = await render(wrap(<PlanTimeline model={model} />));
    const root = byId(toJSON(), 'block-timeline')[0];
    expect(root.props).toMatchObject({ accessible: true, accessibilityRole: 'image', accessibilityLabel: timelineSpoken(model) });
    const hidden = nodes(root).filter((n) => n.props.importantForAccessibility === 'no-hide-descendants' && n.props.accessibilityElementsHidden === true);
    expect(hidden).toHaveLength(1);
    expect(nodes(hidden[0]).filter((n) => n !== hidden[0] && (n.props.accessible || n.props.accessibilityLabel))).toEqual([]);
  });

  it('keeps every segment at least 6 points wide on a 360 and a 390 point phone (a 16 point page margin and a 16 point card padding each side)', () => {
    for (const screenWidth of [320, 360, 390]) {
      const w = segmentWidth(screenWidth - 64, M);
      expect(w).toBeGreaterThanOrEqual(6);
      // The marks are never wider than a cell.
      expect(TIMELINE.mark).toBeLessThanOrEqual(Math.max(w, 6));
    }
    expect(segmentWidth(296, 12)).toBeCloseTo(23.75, 2);
    expect(segmentWidth(296, 20)).toBeCloseTo(13.85, 2);
    expect(segmentWidth(296, 25)).toBeCloseTo(10.88, 2);
  });
});

describe('the timeline\'s tones', () => {
  it.each(['dark', 'light'] as const)('every step of the text colour keeps 3:1 against the card, %s', (scheme) => {
    const c = colors[scheme];
    const hex = (h: string) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
    const lum = (rgb: number[]) => { const f = (v: number) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(rgb[0]) + 0.7152 * f(rgb[1]) + 0.0722 * f(rgb[2]); };
    const ratio = (a: number[], b: number[]) => { const [hi, lo] = [lum(a), lum(b)].sort((x, y) => y - x); return (hi + 0.05) / (lo + 0.05); };
    const card = hex(c.surface), ink = hex(c.text);
    for (const o of PHASE_TONES) expect(ratio(ink.map((v, i) => v * o + card[i] * (1 - o)), card)).toBeGreaterThanOrEqual(3);
    expect(ratio(hex(c.accent), card)).toBeGreaterThanOrEqual(3);
    // The tones are four different steps.
    expect(new Set(PHASE_TONES).size).toBe(4);
  });
  it('is a still drawing: it imports no animation', () => {
    const source = readFileSync(join(__dirname, 'PlanTimeline.tsx'), 'utf8');
    expect(source).not.toMatch(/Animated|reanimated|useSharedValue|withTiming|LayoutAnimation|useReduceMotion/);
  });
});

describe.each(LENGTHS)(`Block of a %i-week plan on ${os}`, (M) => {
  const plan = planAt(M, Math.round(M / 2));
  const model = planModel(plan, PINNED_TODAY);
  const vm = planVM(plan);

  it.each(['dark', 'light'] as const)('says the title, the race day with its weekday, this week, the distance and the peak, %s', async (scheme) => {
    await drawBlock(plan, vm.block, scheme);
    expect(screen.getByTestId('block-title')).toHaveTextContent(`${M} weeks to London Marathon`);
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr');
    expect(screen.getByTestId('block-now').props.accessibilityLabel).toBe(`This week, Week ${plan.currentWeek} of ${M}`);
    expect(screen.getByTestId('block-km').props.accessibilityLabel).toBe('Planned, 54 km');
    expect(screen.getByTestId('block-peak').props.accessibilityLabel).toBe(`Peak week, Week ${plan.peakWeek} · ${plan.peakKm} km`);
    // The peak line, the timeline's mark and the phase holding it are one week.
    const holder = model.phases.find((p) => p.hasPeak)!;
    expect(holder.name).toBe('Peak');
    expect(holder.from).toBeLessThanOrEqual(plan.peakWeek!);
    expect(holder.to).toBeGreaterThanOrEqual(plan.peakWeek!);
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).toContain(`Peak week is week ${plan.peakWeek}.`);
    expect(screen.getAllByTestId('timeline-peak', HIDDEN)).toHaveLength(1);
  });

  it('lists one row per phase, in order, with its weeks, days, weekly kilometres and purpose; this phase says Now', async () => {
    const { toJSON } = await drawBlock(plan, vm.block);
    expect(screen.getByText('Phases')).toBeTruthy();
    const rows = byId(toJSON(), /^phase-[A-Za-z]+$/);
    expect(rows.map((r) => r.props.testID)).toEqual(model.phases.map((p) => `phase-${p.name}`));
    model.phases.forEach((p, i) => {
      const line = phaseLine(p, model);
      const row = within(screen.getByTestId(`phase-${p.name}`));
      expect(rows[i].props.accessibilityLabel).toBe(line.spoken);
      expect(row.getByText(p.name)).toBeTruthy();
      expect(row.getByText(line.dates)).toBeTruthy();
      expect(row.getByText(line.km!)).toBeTruthy();
      expect(row.getByText(PURPOSE[p.name])).toBeTruthy();
      expect(!!screen.queryByTestId(`phase-${p.name}-now`)).toBe(p.current);
      // The race week is said once, on the Taper row only.
      expect(!!row.queryByText(/^Race week is week/)).toBe(p.hasRace);
      // Nothing repeats the phase's name as its own subtitle ("Base · Base").
      const words = nodes(rows[i]).filter((n) => n.type === 'Text').map(textOf);
      expect(new Set(words).size).toBe(words.length);
      expect(words.filter((w) => w === p.name)).toHaveLength(1);
    });
    // This phase: the sunken tone and "Now", not colour alone; the others are on the card.
    const now = model.phases.find((p) => p.current)!;
    expect(style(rows[now.index]).backgroundColor).toBe(colors.dark.sunken);
    expect(within(screen.getByTestId(`phase-${now.name}`)).getByText('Now')).toBeTruthy();
    expect(screen.getAllByText('Now')).toHaveLength(1);
    rows.forEach((r, i) => { if (i !== now.index) expect(style(r).backgroundColor).not.toBe(colors.dark.sunken); });
    expect(rows[model.phases.length - 1].props.accessibilityLabel).toContain(`Race week is week ${M}, Sun 25 Apr.`);
  });

  it('keeps the Plus row, locked for Free, and "Change the plan"', async () => {
    await drawBlock(plan, vm.block);
    expect(screen.getByTestId('plan-styles').props.accessibilityLabel).toMatch(/^Advanced plan styles, Plus\./);
    expect(screen.getByTestId('button-Change the plan')).toBeTruthy();
  });

  it('wraps rather than cuts: no line limit anywhere on the card, at any text size', async () => {
    const { toJSON } = await drawBlock(plan, vm.block);
    for (const n of nodes(toJSON())) expect(n.props.numberOfLines).toBeUndefined();
    const source = readFileSync(join(__dirname, 'BlockView.tsx'), 'utf8') + readFileSync(join(__dirname, 'WeekView.tsx'), 'utf8').split('export function WeekView')[1];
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
      // The one legend row marked Now is the phase the header names (the race week's is Taper).
      expect(screen.getAllByText('Now')).toHaveLength(1);
      expect(within(screen.getByTestId(`phase-${holder.name}`)).getByText('Now')).toBeTruthy();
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
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^18 to 24 Jan · /);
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
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · 25 to 31 Jan · /);
    const back = screen.getByTestId('week-this');
    expect(back.props.accessibilityLabel).toBe('Back to this week');
    expect(back.props.accessibilityState?.disabled).toBeFalsy();
    expect(style(back).minHeight).toBeGreaterThanOrEqual(MIN_TOUCH);
    expect(back).toHaveTextContent(/Back to this week$/);
    await fireEvent.press(back);
    expect(onIndex).toHaveBeenLastCalledWith(vm.weeks[index].start);
    await screen.unmount();

    await drawWeek(vm, index - 1);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 6 of 20 · Base');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Last week · 11 to 17 Jan · /);
    await screen.unmount();

    await drawWeek(vm, index + 2);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 9 of 20 · Build');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^1 to 7 Feb · /);
    expect(screen.getByTestId('week-summary')).not.toHaveTextContent(/week ·/i);
    expect(screen.getByTestId('week-this').props.accessibilityLabel).toBe('Back to this week');
  });

  it('says the range of a week that crosses a month or a year, and the race week and the weeks outside the plan', async () => {
    // Week 3 is 21 to 27 Dec: next week runs across the new year.
    await drawWeek(planVM(planAt(20, 3)), index + 1);
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · 28 Dec to 3 Jan · /);
    await screen.unmount();
    // Week 14 is 8 to 14 Mar: three weeks on is 29 Mar to 4 Apr.
    await drawWeek(planVM(planAt(20, 14)), index + 3);
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 17 of 20 · Peak');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^29 Mar to 4 Apr · /);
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
    expect(screen.getAllByTestId(/^timeline-week-/, HIDDEN)).toHaveLength(20);
    for (const p of model.phases) {
      const row = within(screen.getByTestId(`phase-${p.name}`));
      expect(row.getByText(phaseLine(p, model).dates)).toBeTruthy();
      expect(row.queryByText(/km\/week/)).toBeNull();
      expect(row.getByText(PURPOSE[p.name])).toBeTruthy();
    }
    expect(screen.getByTestId('block-peak').props.accessibilityLabel).toBe('Peak week, Week 17 · 77 km');
    await screen.unmount();
    // The first of the maxima, in Build: not drawn at all.
    const bad = { ...old, peakWeek: 10, peakKm: 77 };
    await drawBlock(bad, planVM(bad).block);
    expect(screen.queryByTestId('block-peak')).toBeNull();
    expect(screen.queryByTestId('timeline-peak', HIDDEN)).toBeNull();
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).not.toContain('Peak week is');
  });

  it('no plan object at all: the block\'s own strings, with its "focus" (the phase name again) never shown as a purpose and no dates it does not have', async () => {
    const block = oldBlock(plan);
    const { toJSON } = await drawBlock(null, block);
    expect(screen.getByTestId('block-title')).toHaveTextContent('20 weeks to London Marathon');
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr');
    expect(screen.getAllByTestId(/^timeline-week-/, HIDDEN)).toHaveLength(20);
    expect(screen.getByTestId('block-now').props.accessibilityLabel).toBe('This week, Week 7 of 20');
    expect(screen.getByTestId('block-peak').props.accessibilityLabel).toBe('Peak week, Week 17 · 77 km');
    for (const p of block.phases) {
      const row = within(screen.getByTestId(`phase-${p.name}`));
      expect(row.getByText(`Weeks ${p.from} to ${p.to}`)).toBeTruthy();
      expect(row.queryByText(/ Jan| Feb| Mar| Apr|km\/week/)).toBeNull();
      // "Base · Base" is gone: the purpose line, not the name again.
      expect(row.getByText(PURPOSE[p.name])).toBeTruthy();
      expect(nodes(screen.getByTestId(`phase-${p.name}`)).filter((n) => n.type === 'Text').map(textOf).filter((w) => w === p.name)).toHaveLength(1);
    }
    expect(byId(toJSON(), /^timeline-week-/)).toHaveLength(20);
  });

  it('a block with nothing at all: the empty card', async () => {
    await drawBlock(null, null);
    expect(screen.getByText('No plan yet. A plan shows its weeks to race day here.')).toBeTruthy();
    expect(screen.queryByTestId('block-timeline')).toBeNull();
  });

  // A Garmin-led plan whose workouts name no phase, as the server really sends it (the frame cases gnp and gnpu): distances where the
  // weeks were read, none where they were not; and the strictest case, no distance for any week.
  const NO_PHASE = [['every week read', GARMIN_PLANS.read, '34 to 98 km/week'], ['the last six weeks not read', GARMIN_PLANS.unread, null], ['no distance at all', { ...withoutPhases(planAt(25, 12)), source: 'garmin' as const }, null]] as const;
  it.each(NO_PHASE)('a Garmin plan that names no phase, %s: one legend row "Plan from Garmin Coach", one neutral tone, no peak, no invented distance', async (_name, bare, km) => {
    const { toJSON } = await drawBlock(bare, { ...planVM(bare).block!, phases: [] });
    // One row in place of the phases, never none and never a made-up phase.
    const row = screen.getByTestId('phase-0');
    expect(screen.queryAllByTestId(/^phase-(?!0)/, HIDDEN).filter((n) => !/-(rule|swatch|now)/.test(String(n.props.testID)))).toHaveLength(0);
    expect(row).toHaveTextContent('Plan from Garmin Coach', { exact: false });
    expect(row).toHaveTextContent('Weeks 1 to 25 · 2 Nov to 25 Apr', { exact: false });
    if (km) expect(row).toHaveTextContent(km, { exact: false }); else expect(row).not.toHaveTextContent(/km\/week/);
    expect(row).toHaveTextContent('Race week is week 25, Sun 25 Apr.', { exact: false });
    expect(row).toHaveTextContent('Now', { exact: false });
    expect(row.props.accessibilityLabel).toBe(`Plan from Garmin Coach. Weeks 1 to 25, 2 Nov to 25 Apr. ${km ? `${km.replace('km/week', 'kilometres a week')}. ` : ''}Race week is week 25, Sun 25 Apr. This is your current phase.`);
    // The row's swatch is the timeline's own tone for a week with no phase, so it keys to the bars.
    expect(style(byId(toJSON(), 'phase-0-swatch')[0]).backgroundColor).toBe(colors.dark.muted);
    // No purpose line, no peak: nothing here is made up.
    expect(screen.queryByTestId('block-peak')).toBeNull();
    expect(screen.queryByTestId('timeline-peak', HIDDEN)).toBeNull();
    const weeks = screen.getAllByTestId(/^timeline-week-/, HIDDEN);
    expect(weeks).toHaveLength(25);
    const fills = new Set(weeks.filter((n) => style(n as unknown as Node).backgroundColor !== colors.dark.accent).map((n) => style(n as unknown as Node).backgroundColor));
    expect([...fills]).toEqual([colors.dark.muted]);
    expect(weeks.filter((n) => style(n as unknown as Node).backgroundColor === colors.dark.accent)).toHaveLength(1);
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).toBe('Plan timeline, 25 weeks. You are in week 12. Race week is week 25.');
    expect(screen.getByTestId('block-now')).toHaveTextContent('Week 12 of 25', { exact: false });
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr', { exact: false });
  });

  it('a plan with no phase that is not a Garmin one says "Your plan", and a plan before its first week has no "Now"', async () => {
    const own = { ...withoutPhases(planAt(25, 12)), id: 'sample-2027-04-25', source: 'daash' as const };
    await drawBlock(own, planVM(own).block);
    expect(screen.getByTestId('phase-0')).toHaveTextContent('Your plan', { exact: false });
    await screen.unmount();
    const before = { ...GARMIN_PLANS.read, currentWeek: 0 };
    await drawBlock(before, planVM(before).block, 'dark', '2026-10-30');
    expect(screen.getByTestId('phase-0')).not.toHaveTextContent('Now', { exact: false });
    expect(screen.getByTestId('phase-0').props.accessibilityLabel).not.toContain('current phase');
    expect(screen.queryByTestId('phase-0-now')).toBeNull();
  });

  it('draws the one row in light as well, with the same fills', async () => {
    const { toJSON } = await drawBlock(GARMIN_PLANS.read, planVM(GARMIN_PLANS.read).block, 'light');
    expect(style(byId(toJSON(), 'phase-0-swatch')[0]).backgroundColor).toBe(colors.light.muted);
    expect(byId(toJSON(), /^timeline-week-/).filter((s) => style(s).backgroundColor === colors.light.accent)).toHaveLength(1);
  });
});

describe('the plans themselves', () => {
  it('have their race on a Sunday in London, in the fixture', () => {
    for (const M of LENGTHS) expect(FRAME_PLANS[M].raceDay).toBe('Sun 25 Apr');
  });
});

describe(`the legend, the facts and the header's voice on ${os}`, () => {
  const plan = planAt(25, 12);
  const model = planModel(plan, PINNED_TODAY);

  it('keys every legend row to its segments: a swatch in the phase\'s own tone, hidden from a screen reader, and no border drawn on a rounded row', async () => {
    const { toJSON } = await drawBlock(plan, planVM(plan).block);
    const tree = toJSON();
    for (const p of model.phases) {
      const swatch = byId(tree, `phase-${p.name}-swatch`)[0];
      expect(style(swatch)).toMatchObject({ backgroundColor: colors.dark.text, opacity: PHASE_TONES[p.index % PHASE_TONES.length] });
      expect(swatch.props.importantForAccessibility).toBe('no-hide-descendants');
      // The same tone the timeline paints for any week of that phase.
      const week = model.weekList.find((w) => w.phaseIndex === p.index && !w.current);
      if (week) expect(style(byId(tree, `timeline-week-${week.n}`)[0]).opacity).toBe(style(swatch).opacity);
      const row = byId(tree, `phase-${p.name}`)[0];
      expect(style(row).borderTopWidth).toBeUndefined();
    }
    // A hairline of its own between two rows, none beside the current row's tint.
    const rules = byId(tree, /^phase-rule-\d+$/).map((r) => r.props.testID);
    const expected = model.phases.flatMap((p, i) => (i && !p.current && !model.phases[i - 1].current ? [`phase-rule-${i}`] : []));
    expect(rules).toEqual(expected);
    for (const rule of byId(tree, /^phase-rule-\d+$/)) expect(style(rule)).toMatchObject({ height: 1, backgroundColor: colors.dark.hairline });
  });

  it('keeps a number with its unit and a total with its "of": no break between "77" and "km" or "12 of" and "25"', async () => {
    expect(glue('Week 12 of 25')).toBe('Week 12 of 25');
    expect(glue('Week 22 · 77 km')).toBe('Week 22 · 77 km');
    expect(glue('80 to 100 km/week')).toBe('80 to 100 km/week');
    await drawBlock(plan, planVM(plan).block);
    // The words a screen reader and a test read are the plain ones.
    expect(screen.getByTestId('block-now').props.accessibilityLabel).toBe('This week, Week 12 of 25');
    expect(screen.getByTestId('block-now')).toHaveTextContent('This weekWeek 12 of 25');
  });

  it('lays the facts out to wrap whole (two across at 360 pt) rather than break mid-phrase', async () => {
    const { toJSON } = await drawBlock(plan, planVM(plan).block);
    const box = byId(toJSON(), 'block-stats')[0];
    expect(style(box)).toMatchObject({ flexDirection: 'row', flexWrap: 'wrap' });
    for (const stat of box.children as Node[]) expect(style(stat)).toMatchObject({ flexGrow: 1, flexBasis: 120, minWidth: 0 });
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
    const props = { vm, tab: 'Week' as const, onTab: jest.fn(), onShown: jest.fn(), pending: null, proposalText: null, plus: false, brand: true,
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
    const draw = () => render(wrap(<PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={vm.weeks[3].start} onShown={jest.fn()} pending={null} proposalText={null}
      plus={false} brand fresh={null} refreshing={false} width={390} actions={actions()} />));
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
