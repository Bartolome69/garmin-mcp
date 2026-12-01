// Run Detail end to end (milestone 7, rebuilt on 1 Dec), over the real routes:
//
//   10. From a done row on Plan, the run
//   11. From a done day in Today's week strip, the run
//   12. Coach on: "Ask the coach" into the Coach, the run's question started
import { describe, expect, it, jest } from '@jest/globals';
import { router, Stack } from 'expo-router';
import { act, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import PlanBuilder from './app/(tabs)/plan/builder';
import PlanRun from './app/(tabs)/plan/run/[id]';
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
import TodayRun from './app/(tabs)/today/run/[id]';
import YouLayout from './app/(tabs)/you/_layout';
import YouIndex from './app/(tabs)/you/index';
import WatchConfirm from './app/watch/confirm';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS, type Flags } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { usePersonaWeek } from './testing/persona/mocks';
// The persona's frozen week (testing/persona/mocks.ts): the exact words these flows read.
jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
jest.mock('./features/sample/proposals', () => require('./testing/persona/mocks').proposalsModule());
usePersonaWeek();


function app(garmin: FakeGarmin, flags: Flags = DEFAULT_FLAGS) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider initial="dark">
      <FlagsProvider initial={flags}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false} pollEveryMs={0}>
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
    '(tabs)/today/run/[id]': TodayRun,
    '(tabs)/plan/_layout': PlanLayout,
    '(tabs)/plan/index': PlanIndex,
    '(tabs)/plan/builder': PlanBuilder,
    '(tabs)/plan/life': PlanLife,
    '(tabs)/plan/move': PlanMove,
    '(tabs)/plan/new-week': PlanNewWeek,
    '(tabs)/plan/next': PlanNext,
    '(tabs)/plan/run/[id]': PlanRun,
    '(tabs)/plan/session/[id]': PlanSession,
    '(tabs)/coach/index': CoachIndex,
    '(tabs)/you/_layout': YouLayout,
    '(tabs)/you/index': YouIndex,
    'watch/confirm': WatchConfirm,
  };
}


describe('10. From Plan', () => {
  it('a done row opens its run, read back by the server\'s analysis', async () => {
    await renderRouter(app(new FakeGarmin()), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await fireEvent.press(await screen.findByTestId('row-2026-11-25-intervals'));
    const run = within(await screen.findByTestId('run'));
    expect(run.getAllByRole('header')[0]).toHaveTextContent('Sharpener 4 × 1 km');
    expect(run.getByTestId('verdict')).toHaveTextContent('Hit all four reps on target. The last one drifted 7 bpm higher.');
    expect(run.getByLabelText('Rep 1, 1 km, target 3:45–3:55, pace 3:52 per km, 156 bpm')).toBeTruthy();
    expect(run.getByText('Counts as done')).toBeTruthy();
    // Share is in the body, once: not also in the header. Coach off: nothing of the Coach's.
    expect(screen.queryByTestId('share')).toBeNull();
    expect(run.getByTestId('button-Share this run')).toBeTruthy();
    expect(screen.queryByTestId('coach-ask')).toBeNull();
  });
});

describe('11. From Today', () => {
  it('a done day in the week strip opens its run; a planned day doesn\'t', async () => {
    await renderRouter(app(new FakeGarmin()), { initialUrl: '/today' });
    const today = within(await screen.findByTestId('today'));
    expect(today.getByTestId('day-2026-11-28').props.accessibilityRole).toBeUndefined();
    expect(today.getByTestId('day-2026-11-26').props.accessibilityRole).toBe('button');
    await fireEvent.press(today.getByTestId('day-2026-11-26'));
    const run = within(await screen.findByTestId('run'));
    // An easy run: its pace at heart rate against recent easy runs, no chart and no step table.
    expect(run.getAllByRole('header')[0]).toHaveTextContent('Easy run 8 km');
    expect(run.getByText('Against your recent easy runs')).toBeTruthy();
    expect(run.queryByTestId('planned-chart')).toBeNull();
    expect(run.queryByTestId('steps')).toBeNull();
  });
});

describe('12. Coach on', () => {
  it('Ask the coach opens the Coach with the run\'s question started in the composer', async () => {
    await renderRouter(app(new FakeGarmin(), { ...DEFAULT_FLAGS, coach_enabled: true }), { initialUrl: '/plan' });
    await screen.findByTestId('week-title');
    await act(async () => { router.push({ pathname: '/plan/run/[id]', params: { id: '2026-11-25-intervals' } }); });
    await fireEvent.press(within(await screen.findByTestId('coach-ask')).getByTestId('button-Ask the coach'));
    expect(await screen.findByTestId('coach')).toBeTruthy();
    expect(screen.getByTestId('composer').props.value).toBe('How did my run on Wed 25 Nov (Sharpener 4 × 1 km) go against the plan?');
    expect(screen.getByTestId('context-tag').props.accessibilityLabel).toBe('About · Wed 25 · Sharpener 4 × 1 km');
  });
});
