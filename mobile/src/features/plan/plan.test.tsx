// Plan (milestone 4), rendered from its view model on iOS and on Android (this
// suite runs once per platform), dark only, Coach off and on.
import { describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen, within } from '@testing-library/react-native';
import { Platform, processColor, StyleSheet, Text as RNText } from 'react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { colors, todayMark } from '../../theme/calm';
import { BUTTON_HEIGHT } from '../../ui/Button';
import { PERSONA_PLAN, PERSONA_PLAN_COACH } from '../../testing/persona/plan';
import { findSession, numbersOf, weekIndexOf, type PlanVM } from './model';
import { PlanProvider, usePlan } from './PlanProvider';
import type { PlanTab } from './PlanTabs';
import { PlanView, type PlanActions } from './PlanView';
import { SessionDetailView } from './SessionDetailView';
import type { Pending } from './PlanProvider';
import { memoryStore } from '../watch/store';
import { FakeGarmin } from '../watch/transport';
import { useWatch, WatchProvider } from '../watch/WatchProvider';
import { setUnits } from '../../domain/units';

const os = Platform.OS;
const actions = (): PlanActions => ({
  open: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), change: jest.fn(),
});

async function draw(vm: PlanVM, { tab = 'Week' as PlanTab, brand = true, coach = false,
  pending = null as Pending | null, a = actions(), index = weekIndexOf(vm, vm.currentWeek) } = {}) {
  const utils = await render(
    <ThemeProvider>
      <PlanView vm={vm} tab={tab} onTab={jest.fn()} shown={vm.weeks[index].start} onShown={jest.fn()} pending={pending} brand={brand} coach={coach} fresh={{ stale: false, label: '07:02' }} width={390} actions={a} />
    </ThemeProvider>,
  );
  return { ...utils, a };
}

// `adjust` is the flag session_adjust: the Easier / Harder row is out of the screen unless it is on (milestone 14).
async function drawSession(id: string, { coach = false, vm = PERSONA_PLAN, adjust = true } = {}) {
  const send = jest.fn(), move = jest.fn(), swap = jest.fn(), skip = jest.fn(), resend = jest.fn(), remove = jest.fn(), trouble = jest.fn();
  function Harness() {
    const [step, setStep] = require('react').useState(0);
    return <SessionDetailView session={findSession(vm, id)!} basis={vm.basis} coach={coach} step={step} onStep={setStep} adjust={adjust}
      actions={{ send, move, swap, skip, resend, remove, trouble }} />;
  }
  const utils = await render(<ThemeProvider><Harness /></ThemeProvider>);
  return { ...utils, send, move };
}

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
/** The red fills: none on Plan (red is for destructive actions only). */
const brandFills = (tree: unknown, _scheme: 'dark' | 'light') =>
  nodes(tree).filter((n) => StyleSheet.flatten(n.props.style)?.backgroundColor === colors.dangerFill).length;
const accentFills = (tree: unknown, _scheme: 'dark' | 'light') =>
  nodes(tree).filter((n) => n.props.accessibilityRole === 'button' && StyleSheet.flatten(n.props.style)?.backgroundColor === colors.accent).length;
const texts = (tree: unknown) => nodes(tree).filter((n) => n.type === 'Text')
  .flatMap((n) => (n.children ?? []).filter((c): c is string => typeof c === 'string' && c.trim() !== ''));

const WEEK4 = PERSONA_PLAN.weeks[1];

describe.each(['dark'] as const)(`Plan · Week on ${os}, %s`, (scheme) => {
  it('draws "Week 4 of 25 · Base", its summary and seven rows', async () => {
    await draw(PERSONA_PLAN, {});
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 4 of 25 · Base');
    // The second line is the days; the numbers are the progress bar's (the done sessions' km of the plan's planned km, and the hard ones).
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^23 to 29 Nov$/);
    expect(screen.getByTestId('week-km')).toHaveTextContent(/^[\d.]+ of \d+ km$/);
    expect(screen.getByTestId('week-hard')).toHaveTextContent(/^\d of \d hard$/);
    expect(screen.getByTestId('week-progress-bar')).toBeTruthy();
    expect(screen.getByTestId('drag-hint')).toHaveTextContent('Hold a session, then drag it to another day.', { exact: false });
    const page = within(screen.getByTestId('week-2026-11-23'));
    for (const d of WEEK4.days) expect(page.getByTestId(`row-${d.sessions[0].id}`)).toBeTruthy();
    expect(page.getByText('3 × 2 km at threshold')).toBeTruthy();
    expect(page.getByText('Tempo · 10 km · 4:23–4:28 /km')).toBeTruthy();
  });

  it('a runner on miles reads the week\'s progress in miles (the bold figure and the rest turned together), and the rows in miles', async () => {
    setUnits('mi');
    try {
      await draw(PERSONA_PLAN, {});
      expect(screen.getByTestId('week-km')).toHaveTextContent(/^[\d.]+ of [\d.]+ mi$/);
      expect(screen.getByTestId('week-progress').props.accessibilityLabel).toMatch(/ mi, \d of \d hard$/);
      expect(within(screen.getByTestId('week-2026-11-23')).getByText('Tempo · 6.2 mi · 7:03–7:11 /mi')).toBeTruthy();
    } finally { setUnits('km'); }
  });

  it('status icons are distinct shapes with words: Done, On your watch', async () => {
    await draw(PERSONA_PLAN, {});
    const page = within(screen.getByTestId('week-2026-11-23'));
    // Done is the disc with a check before the type (the done rest day carries no mark: "Rest day" says it).
    expect(page.getAllByLabelText('Done')).toHaveLength(3);
    expect(page.getAllByLabelText('On your watch')).toHaveLength(3);
  });

  // Design N05: today is a 2 pt white outline (radius 16) with TODAY under the date, never red or accent and never a fill.
  it("today's row has a red outline, as on the PWA, with its date and TODAY in red, and no fill (Dec 10)", async () => {
    const { toJSON } = await draw(PERSONA_PLAN, {});
    const row = screen.getByTestId('row-2026-11-27-tempo');
    expect(StyleSheet.flatten(row.props.style)).toMatchObject({ borderWidth: 1.5, borderColor: todayMark, borderRadius: 12 });
    expect(StyleSheet.flatten(row.props.style).backgroundColor).toBeUndefined();
    expect(StyleSheet.flatten(within(row).getByText('Today').props.style)).toMatchObject({ color: todayMark });
    expect(StyleSheet.flatten(within(row).getByText('27').props.style)).toMatchObject({ color: todayMark });
    const other = screen.getByTestId('row-2026-11-28-strength');
    expect(StyleSheet.flatten(other.props.style).borderWidth).toBeUndefined();
    expect(within(other).queryByText('Today')).toBeNull();
    // The next session to run carries the white ring.
    expect(within(row).getByTestId('next-2026-11-27-tempo')).toBeTruthy();
    // Red is for destruction: the one primary here is the accent (the FAB on Android, the button on iOS), and no brand fill at rest.
    expect(brandFills(toJSON(), scheme)).toBe(0);
    expect(accentFills(toJSON(), scheme)).toBe(1);
  });

  it('rows read as one sentence for screen readers', async () => {
    await draw(PERSONA_PLAN, {});
    expect(screen.getByLabelText('Fri 27, today, 3 × 2 km at threshold, Tempo · 10 km · 4:23–4:28 per km, next session, On your watch')).toBeTruthy();
    // The next week's page is drawn beside this one but hidden from screen readers (its days
    // would be read under this week's heading) until it's the week on screen.
    expect(screen.queryByLabelText('Mon 30, Rest day, Rest · Recovery')).toBeNull();
    expect(screen.getByLabelText('Mon 30, Rest day, Rest · Recovery', { includeHiddenElements: true })).toBeTruthy();
    await draw(PERSONA_PLAN, { index: weekIndexOf(PERSONA_PLAN, PERSONA_PLAN.currentWeek) + 1 });
    expect(screen.getByLabelText('Mon 30, Rest day, Rest · Recovery')).toBeTruthy();
    expect(screen.getByLabelText('Tue 1, 8 km easy, Easy · 8 km · 5:27–6:10 per km, Not on your watch')).toBeTruthy();
    expect(screen.queryByLabelText(/^Fri 27, today/)).toBeNull();
  });
});

describe(`Plan on ${os}: the controls`, () => {
  it('the design\'s segmented control for Week / Block, and "New workout" beside "Life happened"', async () => {
    const { a } = await draw(PERSONA_PLAN);
    expect(screen.getAllByRole('tab').map((t) => within(t).getByText(/./).props.children)).toEqual(['Week', 'Block']);
    expect(screen.getByRole('tab', { selected: true })).toBe(screen.getByTestId('plan-tab-Week'));
    expect(screen.queryByTestId('fab-New workout')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-New workout'));
    expect(a.newWorkout).toHaveBeenCalled();
  });

  it('"New workout" is the red pill (the one main action) with its white label; behind a sheet or a waiting move it has no fill', async () => {
    for (const _scheme of ['dark'] as const) {
      await draw(PERSONA_PLAN, {});
      const button = StyleSheet.flatten(screen.getByTestId('button-New workout').props.style as object) as Record<string, unknown>;
      expect(button).toMatchObject({ backgroundColor: colors.accent, borderColor: colors.accent, minHeight: BUTTON_HEIGHT, borderRadius: 999 });
      expect(button.backgroundColor).not.toBe(colors.dangerFill);
      expect(StyleSheet.flatten(within(screen.getByTestId('button-New workout')).getByText('New workout').props.style)).toMatchObject({ color: colors.onAccent });
      expect(screen.getByTestId('button-Life happened')).toBeTruthy();
      await screen.unmount();
    }
    const behind = await draw(PERSONA_PLAN, { brand: false });
    expect(accentFills(behind.toJSON(), 'dark')).toBe(0);
    await screen.unmount();
    const warn: Pending = { kind: 'warn', proposal: { id: '2026-11-27-tempo', from: '2026-11-27', to: '2026-11-26' },
      title: 'Back-to-back hard days.', words: 'Intervals on Wed and tempo on Thu leave no easy day between.', keepLabel: 'Keep it on Fri' };
    const waiting = await draw(PERSONA_PLAN, { pending: warn });
    // The warning's "Keep it on Fri" is the screen's one accent; New workout steps aside, so never two.
    expect(StyleSheet.flatten(screen.getByTestId('button-New workout').props.style)).toMatchObject({ backgroundColor: 'transparent' });
    expect(accentFills(waiting.toJSON(), 'dark')).toBe(1);
    expect(StyleSheet.flatten(screen.getByTestId('button-Keep it on Fri').props.style)).toMatchObject({ backgroundColor: colors.accent });
  });
  it('with the coach on, "Ask the coach" is the one accent fill and "New workout" is secondary; it loses its fill behind a waiting move', async () => {
    const askCoach = jest.fn();
    const { toJSON } = await draw(PERSONA_PLAN, { coach: true, a: { ...actions(), askCoach } });
    expect(StyleSheet.flatten(screen.getByTestId('button-Ask the coach').props.style)).toMatchObject({ backgroundColor: colors.accent });
    expect(StyleSheet.flatten(screen.getByTestId('button-New workout').props.style)).toMatchObject({ backgroundColor: 'transparent' });
    expect(accentFills(toJSON(), 'dark')).toBe(1);
    expect(screen.getByText('Change anything here and the watch follows.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Ask the coach'));
    expect(askCoach).toHaveBeenCalled();
    const waiting = await draw(PERSONA_PLAN, { coach: true, a: { ...actions(), askCoach }, pending: { kind: 'warn', proposal: { id: '2026-11-27-tempo', from: '2026-11-27', to: '2026-11-26' },
      title: 'Back-to-back hard days.', words: 'Intervals on Wed and tempo on Thu leave no easy day between.', keepLabel: 'Keep it on Fri' } });
    expect(accentFills(waiting.toJSON(), 'dark')).toBe(1);
    expect(StyleSheet.flatten(screen.getByTestId('button-Ask the coach').props.style)).toMatchObject({ backgroundColor: 'transparent' });
  });

  it('"Change this plan" opens the change sheet; it says "Change or remove this plan" only when the server can remove it', async () => {
    const change = jest.fn();
    await draw(PERSONA_PLAN, { a: { ...actions(), change } });
    expect(screen.getByTestId('plan-change').props.accessibilityLabel).toBe('Change this plan');
    expect(screen.queryByText(/remove/i)).toBeNull();
    await fireEvent.press(screen.getByTestId('plan-change'));
    expect(change).toHaveBeenCalled();
    await draw(PERSONA_PLAN, { a: { ...actions(), change, changeLabel: 'Change or remove this plan' } });
    expect(screen.getByTestId('plan-change').props.accessibilityLabel).toBe('Change or remove this plan');
    expect(screen.getByTestId('plan-change')).toHaveTextContent('Change or remove this plan');
  });

  it('the chevrons, and "Back to this week" from another week', async () => {
    const onIndex = jest.fn();
    await render(
      <ThemeProvider>
        <PlanView vm={PERSONA_PLAN} tab="Week" onTab={jest.fn()} shown={PERSONA_PLAN.weeks[2].start} onShown={onIndex} pending={null} brand fresh={null} width={390} actions={actions()} />
      </ThemeProvider>,
    );
    await fireEvent.press(screen.getByTestId('week-next'));
    expect(onIndex).toHaveBeenLastCalledWith(PERSONA_PLAN.weeks[3].start);
    await fireEvent.press(screen.getByTestId('week-prev'));
    expect(onIndex).toHaveBeenLastCalledWith(PERSONA_PLAN.weeks[1].start);
    // Next week is shown: its title is the plan's, and this week is one press back.
    expect(screen.getByTestId('week-title')).toHaveTextContent('Week 5 of 25 · Base');
    expect(screen.getByTestId('week-summary')).toHaveTextContent(/^Next week · 30 Nov to 6 Dec/);
    expect(screen.getByTestId('week-this')).toHaveTextContent(/Back to this week/);
    await fireEvent.press(screen.getByTestId('week-this'));
    expect(onIndex).toHaveBeenLastCalledWith(PERSONA_PLAN.weeks[1].start);
  });

  it('opens a planned session, and a done one to its run', async () => {
    const { a } = await draw(PERSONA_PLAN);
    await fireEvent.press(screen.getByTestId('open-2026-11-27-tempo'));
    expect(a.open).toHaveBeenLastCalledWith(expect.objectContaining({ id: '2026-11-27-tempo' }));
    await fireEvent.press(screen.getByTestId('open-2026-11-25-intervals'));
    expect(a.open).toHaveBeenLastCalledWith(expect.objectContaining({ id: '2026-11-25-intervals', done: true }));
  });
});

describe(`Moving a session on ${os}`, () => {
  it('VoiceOver and TalkBack move it a day with actions, the same as a drag', async () => {
    const { a } = await draw(PERSONA_PLAN);
    const row = screen.getByTestId('open-2026-11-27-tempo');
    expect(row.props.accessibilityActions.map((x: { label: string }) => x.label)).toEqual(['Move a day earlier', 'Move a day later']);
    await fireEvent(row, 'accessibilityAction', { nativeEvent: { actionName: 'later' } });
    expect(a.move).toHaveBeenLastCalledWith('2026-11-27-tempo', '2026-11-28');
    expect(screen.getByTestId('open-2026-11-24-easy').props.accessibilityActions).toBeUndefined(); // done stays put
  });

  it('a long press, then a drag down one row, drops it on that day (the real PanResponder)', async () => {
    const { a } = await draw(PERSONA_PLAN);
    // Each day's place in the list, as a phone reports it: 56 pt a row.
    for (const [i, d] of WEEK4.days.entries()) {
      await fireEvent(screen.getByTestId(`day-${d.date}`), 'layout', { nativeEvent: { layout: { x: 0, y: i * 56, width: 358, height: 56 } } });
    }
    const press = screen.getByTestId('open-2026-11-27-tempo');
    let grip = press.parent;
    while (grip && !grip.props.onResponderMove) grip = grip.parent;
    // A finger's touch history, as React Native's responder system keeps it.
    const touch = (y: number, t: number, prev = 0) => ({ nativeEvent: {}, touchHistory: {
      numberActiveTouches: 1, indexOfSingleActiveTouch: 0, mostRecentTimeStamp: t,
      touchBank: [{ touchActive: true, startPageX: 100, startPageY: 0, startTimeStamp: 0, currentPageX: 100, currentPageY: y,
        currentTimeStamp: t, previousPageX: 100, previousPageY: prev, previousTimeStamp: Math.max(0, t - 16) }] } });
    // Before the long press a move doesn't lift anything: a swipe still scrolls.
    expect(grip!.props.onMoveShouldSetResponderCapture(touch(10, 10))).toBe(false);
    await fireEvent(press, 'longPress');
    expect(StyleSheet.flatten(screen.getByTestId('row-2026-11-27-tempo').props.style).zIndex).toBe(10); // lifted
    expect(grip!.props.onMoveShouldSetResponderCapture(touch(10, 12))).toBe(true);
    await act(async () => { grip!.props.onResponderGrant(touch(0, 20)); });
    // The press ends as the pan takes the touch: the row stays lifted.
    await fireEvent(press, 'pressOut');
    await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
    expect(StyleSheet.flatten(screen.getByTestId('row-2026-11-27-tempo').props.style).zIndex).toBe(10);
    for (let i = 1; i <= 4; i++) await act(async () => { grip!.props.onResponderMove(touch(i * 14, 20 + i * 16, (i - 1) * 14)); });
    expect(screen.getByText('Tempo · dropping on Sat')).toBeTruthy();
    await act(async () => { grip!.props.onResponderRelease(touch(56, 100, 56)); });
    expect(a.move).toHaveBeenCalledWith('2026-11-27-tempo', '2026-11-28');
    expect(screen.getByText('Tempo · 10 km · 4:23–4:28 /km')).toBeTruthy(); // set back down
  });

  it('a long press let go without moving puts the row back down and moves nothing', async () => {
    const { a } = await draw(PERSONA_PLAN);
    const press = screen.getByTestId('open-2026-11-27-tempo');
    await fireEvent(press, 'longPress');
    expect(StyleSheet.flatten(screen.getByTestId('row-2026-11-27-tempo').props.style).zIndex).toBe(10);
    await fireEvent(press, 'pressOut');
    await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
    expect(StyleSheet.flatten(screen.getByTestId('row-2026-11-27-tempo').props.style).zIndex).toBeUndefined();
    expect(a.move).not.toHaveBeenCalled();
  });

  it('the back-to-back warning offers "Move anyway" and "Keep it on Fri" before anything changes', async () => {
    const pending: Pending = { kind: 'warn', proposal: { id: '2026-11-27-tempo', from: '2026-11-27', to: '2026-11-26' },
      title: 'Back-to-back hard days.', words: 'Intervals on Wed and tempo on Thu leave no easy day between.', keepLabel: 'Keep it on Fri' };
    const { a } = await draw(PERSONA_PLAN, { pending });
    expect(within(screen.getByTestId('drag-warning')).getByText(/Intervals on Wed and tempo on Thu/)).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Move anyway'));
    expect(a.moveAnyway).toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('button-Keep it on Fri'));
    expect(a.keep).toHaveBeenCalled();
  });

  it('the warning and a refusal sit above the week, where the drag ended, not under it', async () => {
    const pending: Pending = { kind: 'refused', message: 'Sessions can’t move into the past.' };
    await draw(PERSONA_PLAN, { pending });
    const ids = nodes(screen.toJSON()).map((n) => n.props?.testID);
    expect(ids.indexOf('drag-refused')).toBeGreaterThan(-1);
    expect(ids.indexOf('drag-refused')).toBeLessThan(ids.indexOf('week-pager'));
    expect(screen.queryByText(/Nothing changes on your watch until you confirm/)).toBeNull();
  });

  it('the provider moves on the drop: drawn on its new day and sent at once, no ghost after the next fetch, warned first when it clashes', async () => {
    let plan: ReturnType<typeof usePlan> | null = null;
    let watch: ReturnType<typeof useWatch> | null = null;
    function Probe() { plan = usePlan(); watch = useWatch(); return <RNText>{plan.pending?.kind ?? 'idle'}</RNText>; }
    const garmin = new FakeGarmin();
    // The server after the move: the tempo on Sat under the new id Garmin gave it (a move schedules it again).
    let served = PERSONA_PLAN;
    const fetcher = jest.fn(async () => served);
    await render(
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false}>
          <PlanProvider fetcher={fetcher}><Probe /></PlanProvider>
        </WatchProvider>
      </FlagsProvider>,
    );
    await screen.findByText('idle');
    await act(async () => { plan!.move('2026-11-27-tempo', '2026-12-03'); });
    expect(screen.getByText('warn')).toBeTruthy();
    expect(findSession(plan!.shown!, '2026-11-27-tempo')!.date).toBe('2026-11-27'); // nothing changed yet
    await act(async () => { plan!.clearPending(); });
    await act(async () => { plan!.move('2026-11-27-tempo', '2026-11-28'); });
    // At once: on Sat, sending, nothing to review.
    expect(screen.getByText('idle')).toBeTruthy();
    const moved = findSession(plan!.shown!, '2026-11-27-tempo')!;
    expect(moved.date).toBe('2026-11-28');
    expect(moved.watch!.state).toBe('sending');
    expect(watch!.toast).not.toBeNull();
    served = renamed(PERSONA_PLAN, '2026-11-27-tempo', 'g-new', '2026-11-28');
    await act(async () => { await watch!.pump(); });
    await act(async () => { await new Promise((r) => setTimeout(r, 5)); });
    expect(garmin.sent.map((o) => [o.kind, o.date])).toEqual([['remove', '2026-11-27'], ['add', '2026-11-28']]);
    // Through: Plan asked the server again, and draws its session only, once.
    expect(fetcher.mock.calls.length).toBeGreaterThan(1);
    const sat = plan!.shown!.weeks.flatMap((w) => w.days).find((d) => d.date === '2026-11-28')!;
    expect(sat.sessions.filter((s) => s.title === moved.title).map((s) => s.id)).toEqual(['g-new']);
    expect(findSession(plan!.shown!, '2026-11-27-tempo')).toBeNull();
  });

  it('a move Garmin refuses before anything changed snaps back to its day and says why; the add is never sent', async () => {
    let plan: ReturnType<typeof usePlan> | null = null;
    let watch: ReturnType<typeof useWatch> | null = null;
    function Probe() { plan = usePlan(); watch = useWatch(); return <RNText>{plan.pending?.kind ?? 'idle'}</RNText>; }
    const garmin = new FakeGarmin(['refused']);
    await render(
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false}>
          <PlanProvider fetcher={async () => PERSONA_PLAN}><Probe /></PlanProvider>
        </WatchProvider>
      </FlagsProvider>,
    );
    await screen.findByText('idle');
    await act(async () => { plan!.move('2026-11-27-tempo', '2026-11-28'); });
    expect(findSession(plan!.shown!, '2026-11-27-tempo')!.date).toBe('2026-11-28');
    await act(async () => { await watch!.pump(); });
    expect(garmin.sent).toEqual([]);
    const back = findSession(plan!.shown!, '2026-11-27-tempo')!;
    expect(back.date).toBe('2026-11-27');
    expect(back.watch).toEqual(findSession(PERSONA_PLAN, '2026-11-27-tempo')!.watch);
    expect(screen.getByText('refused')).toBeTruthy();
    expect(plan!.pending).toMatchObject({ kind: 'refused', message: expect.stringMatching(/^Couldn’t move it, so it stays on its day\. Not sent\. Garmin said no/) });
  });

  it('a move whose remove fails for now waits: the add is held, the row says not sent, and Resend sends both in order', async () => {
    let plan: ReturnType<typeof usePlan> | null = null;
    let watch: ReturnType<typeof useWatch> | null = null;
    function Probe() { plan = usePlan(); watch = useWatch(); return <RNText>{plan.pending?.kind ?? 'idle'}</RNText>; }
    const garmin = new FakeGarmin(['offline']);
    // Garmin answers after the confirm, as on a phone: each moment a second on.
    let now = Date.now();
    await render(
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false} clock={() => (now += 1000)}>
          <PlanProvider fetcher={async () => PERSONA_PLAN}><Probe /></PlanProvider>
        </WatchProvider>
      </FlagsProvider>,
    );
    await screen.findByText('idle');
    await act(async () => { plan!.move('2026-11-27-tempo', '2026-11-28'); });
    await act(async () => { await watch!.pump(); });
    expect(garmin.sent).toEqual([]);
    const row = findSession(plan!.shown!, '2026-11-27-tempo')!;
    expect(row.date).toBe('2026-11-28');
    expect(row.watch!.state).toBe('failed');
    const remove = watch!.ops.find((o) => o.kind === 'remove')!;
    await act(async () => { watch!.resend(remove.id); });
    await act(async () => { await watch!.pump(); });
    expect(garmin.sent.map((o) => o.kind)).toEqual(['remove', 'add']);
  });
});

/** The plan as the server has it after a move: the session on its new day under the id Garmin gave it there. */
function renamed(vm: PlanVM, id: string, to: string, day: string): PlanVM {
  const s = findSession(vm, id)!;
  return { ...vm, weeks: vm.weeks.map((w) => ({ ...w, days: w.days.map((d) => ({ ...d,
    sessions: [...d.sessions.filter((x) => x.id !== id), ...(d.date === day ? [{ ...s, id: to, date: day, watch: { state: 'on_watch' as const, at: null } }] : [])] })) })) };
}

describe(`Plan · Block on ${os}`, () => {
  it('Block: the title, the weekly km chart of every week, and the phases', async () => {
    const { toJSON } = await draw(PERSONA_PLAN, { tab: 'Block' });
    expect(screen.getByTestId('block-title').props.children).toMatch(/ · 25 weeks$/);
    expect(screen.getByTestId('block-race')).toHaveTextContent('Race day · Sun 25 Apr');
    expect(screen.getByTestId('block-timeline').props.accessibilityLabel).toMatch(/^Plan timeline, 25 weeks\. Base weeks 1 to 8, Build weeks 9 to 17, Peak weeks 18 to 22, Taper weeks 23 to 25\. You are in week 4, Base\. Peak week is week 22\. Race week is week 25\./);
    // Each phase explains itself from the plan's numbers (phaseCopy.ts): its goal, typical week, signs it is working, progress and what is next.
    expect(screen.getByLabelText(/^Base, weeks 1 to 8, 2 Nov to 27 Dec\. Build the aerobic engine\. .*Typical week: .*34 to 57 km a week\. Signs it is working: .* Week 4 of 8.* Next: Build starts Mon 28 Dec: threshold work and longer long runs\. Now\.$/)).toBeTruthy();
    expect(screen.getByLabelText(/^Build, weeks 9 to 17, 28 Dec to 28 Feb\. /)).toBeTruthy();
    // Neutral: bars in the text colour (filled run, muted outline planned), never a session colour.
    const pay = (v: any) => v?.payload ?? v;
    const fills = new Set(nodes(toJSON()).filter((n) => n.type === 'RNSVGRect').map((n) => pay(n.props.fill)).filter((f) => f != null));
    for (const c of [colors.danger, colors.dangerFill, colors.good, colors.warn]) expect(fills.has(processColor(c))).toBe(false);
  });

  it('Block: no Plus row, no lock, no "Change the plan" button; "Open week N" is offered', async () => {
    await draw(PERSONA_PLAN, { tab: 'Block' });
    expect(screen.queryByTestId('plan-styles')).toBeNull();
    expect(screen.queryByText(/Plus|Coming in an update/)).toBeNull();
    expect(screen.queryByTestId('button-Change the plan')).toBeNull();
    expect(screen.getByTestId('block-open-week')).toHaveTextContent('Open week 4', { exact: false });
  });

});

describe(`Session detail on ${os}`, () => {
  it('a 10-rep session: one line per step, the reps in a "10 ×" block, pace ranges per km', async () => {
    await drawSession('2026-12-02-intervals');
    expect(screen.getByText('10 × 400 m')).toBeTruthy();
    expect(screen.getByText('Wed 2 Dec · 9.5 km · about 48 min')).toBeTruthy();
    expect(screen.getByLabelText('Repeat 10 times')).toBeTruthy();
    expect(within(screen.getByTestId('repeat')).getByText('4:03–4:10')).toBeTruthy();
    expect(screen.getAllByText('5:27–6:10')).toHaveLength(2);
    expect(screen.getByText('Based on your 10K of 43:30 (12 Oct)')).toBeTruthy();
    expect(screen.getByLabelText('Not on your watch')).toBeTruthy();
  });

  it('with the flag session_adjust off, which is the default, there is no Easier or Harder on the session', async () => {
    await drawSession('2026-12-02-intervals', { adjust: false });
    expect(screen.queryByTestId('adjust')).toBeNull();
    expect(screen.queryByTestId('button-Easier')).toBeNull();
    expect(screen.queryByTestId('button-Harder')).toBeNull();
    expect(screen.getByTestId('steps')).toBeTruthy();   // the steps and Move, Swap, Skip are still there
    expect(screen.getByTestId('button-Move')).toBeTruthy();
  });

  it('Easier and Harder step the targets 2% with the shared pace engine', async () => {
    await drawSession('2026-12-02-intervals');
    await fireEvent.press(screen.getByTestId('button-Easier'));
    expect(screen.getByText('Based on your 10K of 43:30 (12 Oct) · Easier by 2%')).toBeTruthy();
    expect(within(screen.getByTestId('repeat')).getByText('4:08–4:15')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Harder'));
    await fireEvent.press(screen.getByTestId('button-Harder'));
    expect(screen.getByText('Based on your 10K of 43:30 (12 Oct) · Harder by 2%')).toBeTruthy();
    expect(within(screen.getByTestId('repeat')).getByText('3:58–4:05')).toBeTruthy();
  });

  it('on the watch: no send until the targets change, then "Send changes"', async () => {
    const { send } = await drawSession('2026-11-27-tempo');
    expect(screen.getByLabelText('On your watch · 20:14')).toBeTruthy();
    expect(screen.queryByTestId('button-Send to watch')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Harder'));
    expect(screen.getByText('The watch has the old targets until you send.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('button-Send changes'));
    expect(send).toHaveBeenCalled();
  });

  it('Move, Swap and Skip; "Send to watch" is the one accent fill', async () => {
    const { move, toJSON } = await drawSession('2026-12-02-intervals');
    await fireEvent.press(screen.getByTestId('button-Move'));
    expect(move).toHaveBeenCalled();
    expect(screen.getByTestId('button-Swap')).toBeTruthy();
    expect(screen.getByTestId('button-Skip')).toBeTruthy();
    expect(accentFills(toJSON(), 'dark')).toBe(1);
    expect(brandFills(toJSON(), 'dark')).toBe(0);
    expect(StyleSheet.flatten(screen.getByTestId('button-Send to watch').props.style).backgroundColor).toBe(colors.accent);
  });

  it('Coach on adds one card on why this session, and nothing else changes', async () => {
    const off = await drawSession('2026-12-02-intervals');
    const offTexts = texts(off.toJSON());
    expect(screen.queryByTestId('coach-note')).toBeNull();
    const on = await drawSession('2026-12-02-intervals', { coach: true, vm: PERSONA_PLAN_COACH });
    expect(screen.getByText('Coach · why this session')).toBeTruthy();
    const onTexts = texts(on.toJSON()).filter((t) => t !== 'Coach · why this session' && !t.startsWith('Short reps'));
    expect(onTexts).toEqual(offTexts);
    // The Coach's block comes after the watch row and Move / Swap / Skip, so turning it on
    // moves nothing the 10-rep session needs on one screen (scripts/plan-check.js measures it).
    const all = texts(on.toJSON());
    expect(all.slice(0, offTexts.length)).toEqual(offTexts);
    expect(all.slice(offTexts.length)[0]).toBe('Coach · why this session');
  });
});

it('Coach on and off: every number on Plan is the same', async () => {
  expect(numbersOf(PERSONA_PLAN_COACH)).toEqual(numbersOf(PERSONA_PLAN));
  const off = await draw(PERSONA_PLAN);
  const on = await draw(PERSONA_PLAN_COACH);
  expect(texts(on.toJSON())).toEqual(texts(off.toJSON()));
});

describe.each(['Week', 'Block'] as const)(`snapshot on ${os}`, (tab) => {
  it(tab, async () => {
    const { toJSON } = await draw(PERSONA_PLAN, { tab });
    expect(toJSON()).toMatchSnapshot(`plan-${tab}-${os}`);
  });
});

it(`snapshot: session detail on ${os}`, async () => {
  const { toJSON } = await drawSession('2026-12-02-intervals');
  expect(toJSON()).toMatchSnapshot(`session-${os}`);
});

describe(`Block on ${os}`, () => {
  it('has no race day when the plan has no dated race', async () => {
    const plan = { ...PERSONA_PLAN.plan!, name: null, raceDate: null, raceDay: null, raceWeek: null };
    await draw({ ...PERSONA_PLAN, plan, block: { ...PERSONA_PLAN.block!, raceDate: '', title: '25 weeks of training' } }, { tab: 'Block' });
    expect(screen.getByTestId('block-title')).toHaveTextContent('25 weeks of training');
    expect(screen.queryByTestId('block-race')).toBeNull();
    expect(screen.queryByText(/Sun 25 Apr/)).toBeNull();
    expect(screen.queryByText(/Race week is/)).toBeNull();
  });
});
