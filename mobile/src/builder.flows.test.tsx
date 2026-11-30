// The workout editor end to end (build prompt, sections 5.7 and 15; milestones 6 and 14), over
// the real routes, screens and watch queue, against a scripted Garmin.
//
//   5. New workout → Intervals → reps 6 → a day → Save and send → the confirm sheet lists exactly
//      the steps → the one watch operation carries exactly those steps
//   6. A workout with a step missing something is never sent, and says what to fix
//   7. A proposal whose workout is invalid never reaches the queue, whole or in part
//   8. Warm-up and cool-down come off, and so do their steps on the sheet
//   9. Edit a planned session: its workout opens in the editor, and saving replaces it
//  10. Ask the Coach (Coach on) and the connector line (Coach off); Easier / Harder are out of the builder
import { describe, expect, it, jest } from '@jest/globals';
import { router, Stack } from 'expo-router';
import { act, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import PlanBuilder from './app/(tabs)/plan/builder';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import PlanLife from './app/(tabs)/plan/life';
import PlanMove from './app/(tabs)/plan/move';
import PlanNewWeek from './app/(tabs)/plan/new-week';
import PlanNext from './app/(tabs)/plan/next';
import PlanSession from './app/(tabs)/plan/session/[id]';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import TodayNewWeek from './app/(tabs)/today/new-week';
import TodayOptions from './app/(tabs)/today/options';
import TodayReadiness from './app/(tabs)/today/readiness';
import YouLayout from './app/(tabs)/you/_layout';
import YouIndex from './app/(tabs)/you/index';
import WatchConfirm from './app/watch/confirm';
import { efforts } from './domain/paces';
import { received, stepLines } from './domain/workout';
import { setReps, template, toWorkout } from './features/builder/editor';
import { buildProposal, builtFrom } from './features/builder/model';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider, useWatch, type WatchContext } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS, type Flags } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { usePersonaWeek } from './testing/persona/mocks';
// The persona's frozen week (testing/persona/mocks.ts): the exact words these flows read.
jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
jest.mock('./features/sample/proposals', () => require('./testing/persona/mocks').proposalsModule());
usePersonaWeek();

let queue: WatchContext | null = null;
function Probe() { queue = useWatch(); return null; }

function app(garmin: FakeGarmin, flags: Flags = DEFAULT_FLAGS) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider initial="dark">
      <FlagsProvider initial={flags}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false} pollEveryMs={0}>
          <Probe />
          {children ?? <Stack screenOptions={{ headerShown: false }} />}
        </WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout,
    '(tabs)/today/index': TodayIndex,
    '(tabs)/today/readiness': TodayReadiness,
    '(tabs)/today/options': TodayOptions,
    '(tabs)/today/new-week': TodayNewWeek,
    '(tabs)/plan/_layout': PlanLayout,
    '(tabs)/plan/index': PlanIndex,
    '(tabs)/plan/builder': PlanBuilder,
    '(tabs)/plan/life': PlanLife,
    '(tabs)/plan/move': PlanMove,
    '(tabs)/plan/new-week': PlanNewWeek,
    '(tabs)/plan/next': PlanNext,
    '(tabs)/plan/session/[id]': PlanSession,
    '(tabs)/coach/index': CoachIndex,
    '(tabs)/you/_layout': YouLayout,
    '(tabs)/you/index': YouIndex,
    'watch/confirm': WatchConfirm,
  };
}

const pump = async () => { await act(async () => { await queue!.pump(); }); };
const press = async (testID: string) => { await fireEvent.press(await screen.findByTestId(testID)); };
const builder = () => within(screen.getByTestId('builder'));
const listed = () => within(screen.getByTestId('confirm-steps')).getAllByText(/./).map((n) => n.props.children as string);

async function openBuilder(g: FakeGarmin, flags?: Flags) {
  await renderRouter(app(g, flags), { initialUrl: '/plan' });
  await screen.findByTestId('week-title');
  await act(async () => { router.push('/plan/builder'); });
  await screen.findByTestId('builder');
}

// The persona's paces: a 10K of 43:30.
const mine = efforts(10, 2610);

describe('5. New workout → Save and send', () => {
  it('picks Intervals, changes the reps, and sends exactly the steps the sheet lists', async () => {
    const g = new FakeGarmin([], 'ok', 1);
    await openBuilder(g);
    // Nothing is typed and nothing is parsed: six types, each with its template.
    expect(builder().queryByTestId('button-Save and send')).toBeNull();
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    await press('type-intervals');

    expect(builder().getByTestId('estimate')).toHaveTextContent(/^10\.1 km · about 52 min$/);
    expect(builder().getByTestId('chip-rep.target')).toHaveTextContent(/Threshold/);
    expect(builder().getByTestId('chip-rep.target')).toHaveTextContent(/4:23–4:28 \/km/);
    expect(builder().getByTestId('paces')).toHaveTextContent(/Paces from your 10K of 43:30/);
    await press('chip-reps');
    await press('reps-more');
    expect(builder().getByTestId('chip-reps')).toHaveTextContent(/6 ×/);
    expect(builder().getByTestId('estimate')).toHaveTextContent(/^11\.\d km · about (59|1 h \d+) min$/);

    await press('day-pick');
    await press('day-2026-12-04');
    expect(builder().getByTestId('day-2026-12-04')).toHaveTextContent(/Fri 4 Dec/);
    expect(g.sent).toHaveLength(0);
    await press('button-Save and send');

    const sheet = within(await screen.findByTestId('confirm-sheet'));
    expect(sheet.getByText('Send to Forerunner 965?')).toBeTruthy();
    expect(sheet.getByLabelText(/^Fri 4 Dec, 6 × 1 km at threshold, 11\.\d km$/)).toBeTruthy();
    expect(sheet.getByLabelText('Replaces, nothing')).toBeTruthy();
    // The steps Garmin gets: threshold 4:23–4:28 reads 4:21–4:31 on the watch (a range under 10 s goes on as its middle, 5 s either side).
    expect(listed()).toEqual([
      'Warm-up · 10 min · 5:27–6:10 /km', '6 ×', 'Run · 1 km · 4:21–4:31 /km', 'Recover · 2 min · jog', 'Cool-down · 10 min · 5:27–6:10 /km',
    ]);
    expect(g.sent).toHaveLength(0); // nothing sent until confirmed
    await press('button-Confirm and send');

    // The editor closes onto Plan, and the queue sends the one operation.
    expect(await screen.findByTestId('week-title')).toBeTruthy();
    expect(screen.queryByTestId('builder')).toBeNull();
    await pump();
    expect(g.sent).toHaveLength(1);
    const op = g.sent[0];
    expect(op).toMatchObject({ kind: 'add', date: '2026-12-04', what: '6 × 1 km at threshold' });
    expect(op.workout).toEqual(received(toWorkout(setReps(template('intervals'), 6), mine)));
    // What was listed is what was sent.
    expect(stepLines(op.workout!).map((l) => l.text)).toEqual([
      'Warm-up · 10 min · 5:27–6:10 /km', '6 ×', 'Run · 1 km · 4:21–4:31 /km', 'Recover · 2 min · jog', 'Cool-down · 10 min · 5:27–6:10 /km',
    ]);
  });

  it('with the Coach on: the same numbers, and no note of its own', async () => {
    await openBuilder(new FakeGarmin([], 'ok', 1), { ...DEFAULT_FLAGS, coach_enabled: true });
    await press('type-intervals');
    expect(builder().getByTestId('estimate')).toHaveTextContent(/^10\.1 km · about 52 min$/);
    expect(builder().queryByTestId('coach-note')).toBeNull();
  });
});

describe('6. A workout with something missing is never sent', () => {
  it('a heart rate chosen and not set: the fix, the chip it opens, and no confirm until it is set', async () => {
    const g = new FakeGarmin([], 'ok', 1);
    await openBuilder(g);
    await press('type-intervals');
    await press('chip-rep.target');
    await press('rep-target-hr');
    expect(builder().getByTestId('fix')).toHaveTextContent(/Set a heart rate for the reps\./);
    await press('button-Save and send');
    expect(screen.queryByTestId('confirm-sheet')).toBeNull();            // not even staged
    expect(g.sent).toHaveLength(0);
    await press('rep-target-hr-high-more');
    expect(builder().queryByTestId('fix')).toBeNull();
    await press('button-Save and send');
    expect(await screen.findByTestId('confirm-sheet')).toBeTruthy();
    expect(listed()).toContain('Run · 1 km · up to 150 bpm');
  });
});

describe('6b. A heart rate range is never as wide as nothing', () => {
  it('the steppers keep the top above the bottom, so 150 to 150 cannot be set', async () => {
    const g = new FakeGarmin([], 'ok', 1);
    await openBuilder(g);
    await press('type-intervals');
    await press('chip-rep.target');
    await press('rep-target-hr');
    await press('rep-target-hr-high-more');                      // 150
    await press('button-Add a lower limit');                     // 140 to 150
    for (let i = 0; i < 15; i++) await press('rep-target-hr-low-more');     // up to the top: stops one short
    for (let i = 0; i < 15; i++) await press('rep-target-hr-high-less');    // down to the bottom: stops one above
    expect(builder().queryByTestId('fix')).toBeNull();
    await press('button-Save and send');
    expect(await screen.findByTestId('confirm-sheet')).toBeTruthy();
    expect(listed()).toContain('Run · 1 km · 149–150 bpm');
  });
});

describe('7. A proposal whose workout is invalid never reaches the queue', () => {
  it('says what to fix on the sheet, with Confirm off, and nothing is sent, whole or in part', async () => {
    const g = new FakeGarmin([], 'ok', 1);
    await renderRouter(app(g), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    const ok = received(toWorkout(template('easy'), mine));
    // The pyramid with rep 3's pace missing: the server's own example.
    const bad = { schema: 'daash.workout.v1' as const, name: 'Pyramid', sport: 'running' as const, steps: [
      { type: 'warmup' as const, duration_seconds: 600, pace: ['5:27', '6:10'] as [string, string] },
      { type: 'interval' as const, distance_meters: 400, pace: ['4:10', '4:20'] as [string, string] },
      { type: 'recovery' as const, duration_seconds: 90 },
      { type: 'interval' as const, distance_meters: 800, pace: ['4:10', '4:20'] as [string, string] },
      { type: 'recovery' as const, duration_seconds: 90 },
      { type: 'interval' as const, distance_meters: 1200 },
    ] };
    const p = buildProposal(builtFrom(ok, { found: mine, date: '2026-12-04', type: 'easy' }), { id: 'built-x', date: '2026-12-04' });
    p.ops[0] = { ...p.ops[0], workout: bad };
    await act(async () => { queue!.stage(p); router.push({ pathname: '/watch/confirm', params: { id: p.id } }); });
    const sheet = within(await screen.findByTestId('confirm-sheet'));
    expect(sheet.getByTestId('confirm-problem')).toHaveTextContent(/Not sent\. Set a pace for rep 3\./);
    expect(sheet.getByTestId('button-Confirm and send')).toBeDisabled();
    await fireEvent.press(sheet.getByTestId('button-Confirm and send'));
    expect(queue!.confirm(p.id)).toBeNull();                              // and the queue refuses it too
    await pump();
    expect(queue!.ops).toHaveLength(0);
    expect(g.sent).toHaveLength(0);
  });
});

describe('8. Warm-up and cool-down', () => {
  it('come off, and their steps are not on the sheet', async () => {
    const g = new FakeGarmin([], 'ok', 1);
    await openBuilder(g);
    await press('type-intervals');
    await press('remove-warmup');
    await press('remove-cooldown');
    await press('button-Save and send');
    await screen.findByTestId('confirm-sheet');
    expect(listed()).toEqual(['5 ×', 'Run · 1 km · 4:21–4:31 /km', 'Recover · 2 min · jog']);
    await press('button-Confirm and send');
    await pump();
    expect(g.sent[0].workout!.steps.map((s) => s.type)).toEqual(['repeat']);
  });
});

describe('9. Edit a planned session', () => {
  it('opens its workout in the editor, and saving replaces it in the plan and on the watch', async () => {
    const g = new FakeGarmin([], 'ok', 1);
    await renderRouter(app(g), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/session/[id]', params: { id: '2026-11-27-tempo' } }); });
    await screen.findByTestId('session');
    // Easier / Harder are out of the session screen (the flag session_adjust is off); Edit is how targets change.
    expect(screen.queryByTestId('adjust')).toBeNull();
    await fireEvent.press(await screen.findByText('Edit'));

    expect(await screen.findByTestId('chip-reps')).toHaveTextContent(/3 ×/);
    expect(builder().getByTestId('chip-rep.length')).toHaveTextContent(/2 km/);
    expect(builder().getByTestId('chip-warmup.length')).toHaveTextContent(/15 min/);
    expect(builder().getByTestId('day-2026-11-27')).toHaveTextContent(/Fri 27 Nov/);
    expect(builder().queryByTestId('day-planned')).toBeNull(); // it's this session
    await press('chip-reps');
    await press('reps-more');
    await press('button-Save and send');

    const sheet = within(await screen.findByTestId('confirm-sheet'));
    expect(sheet.getByLabelText('Replaces, 3 × 2 km at threshold')).toBeTruthy();
    expect(listed()).toEqual(['Warm-up · 15 min · 5:27–6:10 /km', '4 ×', 'Run · 2 km · 4:21–4:31 /km', 'Recover · 2 min · jog', 'Cool-down · 10 min · 5:27–6:10 /km']);
    await press('button-Confirm and send');

    // Back on the session: the new steps, in place of the old.
    const session = within(await screen.findByTestId('session'));
    expect(await session.findByText('4 × 2 km at threshold')).toBeTruthy();
    expect(session.getByLabelText('Repeat 4 times')).toBeTruthy();
    await pump();
    expect(g.sent.map((o) => [o.kind, o.sessionId])).toEqual([['replace', '2026-11-27-tempo']]);
  });

  it('no Edit on a session the editor can’t give back exactly, or one with no steps from the server', async () => {
    await renderRouter(app(new FakeGarmin()), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/session/[id]', params: { id: '2026-11-28-strength' } }); });
    await screen.findByTestId('session');
    expect(screen.queryByText('Edit')).toBeNull();
    await act(async () => { router.push({ pathname: '/plan/session/[id]', params: { id: '2026-11-29-long' } }); });
    await screen.findByTestId('session');
    expect(screen.queryByText('Edit')).toBeNull();   // an older server sends no workout: Move, Swap and Skip still work
  });
});

describe('10. Ask the Coach, and what is not here any more', () => {
  it('Coach on: a row that opens the Coach with a workout request started, not sent', async () => {
    await openBuilder(new FakeGarmin(), { ...DEFAULT_FLAGS, coach_enabled: true });
    await press('button-Ask the Coach');
    expect((await screen.findByTestId('composer')).props.value).toBe('Make me a workout: ');
  });

  it('Coach off: a line about the connector, and no button', async () => {
    await openBuilder(new FakeGarmin());
    expect(builder().getByTestId('connector-note')).toHaveTextContent(/You can also make workouts in Claude or ChatGPT with the Daash connector\./);
    expect(builder().queryByTestId('button-Ask the Coach')).toBeNull();
  });

  it('no Easier or Harder, and no text field, anywhere in the editor', async () => {
    await openBuilder(new FakeGarmin());
    await press('type-intervals');
    expect(screen.queryByTestId('button-Easier')).toBeNull();
    expect(screen.queryByTestId('button-Harder')).toBeNull();
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
  });
});
