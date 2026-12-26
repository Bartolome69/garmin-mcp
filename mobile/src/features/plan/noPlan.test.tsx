// No plan yet (Dec 8): Today and Plan offer the two ways to one, building it here or asking the
// assistant last used, instead of a rest day on Today and five blank weeks on Plan.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';
import { Linking } from 'react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { PERSONA_TODAY } from '../../testing/persona/today';
import type { TodayVM } from '../today/model';
import { TodayView, type TodayActions } from '../today/TodayView';
import { EmptyPlan } from './EmptyPlan';
import { noPlanAhead, type PlanVM } from './model';

const ASK = { assistant: 'ChatGPT', url: 'https://chatgpt.com/?q=Use%20Daash' };
const actions = (): TodayActions => ({
  signal: jest.fn(), options: jest.fn(), how: jest.fn(), openSession: jest.fn(), refresh: jest.fn(), createPlan: jest.fn(),
});
const wrap = (el: React.ReactElement) => (
  <ThemeProvider><FlagsProvider initial={{ ...DEFAULT_FLAGS }}>{el}</FlagsProvider></ThemeProvider>
);
const noPlanToday: TodayVM = { ...PERSONA_TODAY, session: null, planStart: null, plan: null, askPlan: ASK };

describe('Today with no plan', () => {
  it('offers Create a plan and the assistant last used, not a rest day', async () => {
    const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined as never);
    const a = actions();
    await render(wrap(<TodayView vm={noPlanToday} brand fontScale={1} fresh={{ stale: false, label: '07:02' }}
      error={null} actions={a} />));
    expect(screen.getByTestId('today-no-plan')).toBeTruthy();
    expect(screen.queryByText('Rest day')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Create a plan'));
    expect(a.createPlan).toHaveBeenCalledTimes(1);
    await fireEvent.press(screen.getByTestId('button-Ask ChatGPT to build one'));
    expect(open).toHaveBeenCalledWith(ASK.url);
    open.mockRestore();
  });

  it('a rest day stays a rest day when there is a plan (no askPlan)', async () => {
    await render(wrap(<TodayView vm={{ ...noPlanToday, askPlan: null }} brand fontScale={1} fresh={{ stale: false, label: '07:02' }}
      error={null} actions={actions()} />));
    expect(screen.queryByTestId('today-no-plan')).toBeNull();
    expect(screen.getByText('Rest day')).toBeTruthy();
  });
});

describe('Plan with no plan', () => {
  it('shows the assistant beside Create a plan and week by week', async () => {
    await render(wrap(<EmptyPlan brand ask={{ ...ASK, assistant: 'Claude' }} onCreate={jest.fn()} onWeekByWeek={jest.fn()} />));
    expect(screen.getByTestId('button-Create a plan')).toBeTruthy();
    expect(screen.getByTestId('button-Ask Claude to build one')).toBeTruthy();
    expect(screen.getByTestId('button-Or plan week by week')).toBeTruthy();
  });

  it('lists what was done lately: a run opens, another sport doesn\'t, and a note says what can\'t be shown', async () => {
    const onOpenRun = jest.fn();
    const recent = { runs: [{ runId: '9', title: 'Lunch run', when: 'Mon 7 Dec · 12:30', line: '5.3 km · 5:20 /km · 28m 40s', type: 'easy' as const },
      { title: 'Pool swim', when: 'Sun 6 Dec · 08:00', type: 'other' as const }], note: 'Some came from Strava.' };
    await render(wrap(<EmptyPlan brand ask={ASK} recent={recent} onOpenRun={onOpenRun} onCreate={jest.fn()} onWeekByWeek={jest.fn()} />));
    expect(screen.getByText('Recent activities')).toBeTruthy();
    expect(screen.getByText('Some came from Strava.')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('recent-1'));
    expect(onOpenRun).not.toHaveBeenCalled();
    await fireEvent.press(screen.getByTestId('recent-9'));
    expect(onOpenRun).toHaveBeenCalledWith('9');
  });

  const week = (sessions: Partial<PlanVM['weeks'][number]['days'][number]['sessions'][number]>[]) =>
    ({ days: [{ sessions }] }) as unknown as PlanVM['weeks'][number];
  const vm = (over: Partial<PlanVM>): PlanVM => ({ today: '2026-12-08', currentWeek: '2026-12-07', weeks: [week([])],
    block: null, trends: null as unknown as PlanVM['trends'], basis: null, ...over });

  it('is the empty state with no plan and nothing ahead, even with runs already done', () => {
    expect(noPlanAhead(vm({ plan: null }))).toBe(true);
    expect(noPlanAhead(vm({ plan: null, weeks: [week([{ type: 'easy', done: true, date: '2026-12-07' }])] }))).toBe(true);
  });

  it('is not with a session still to come, or from an older server that leaves plan out', () => {
    expect(noPlanAhead(vm({ plan: null, weeks: [week([{ type: 'easy', done: false, date: '2026-12-10' }])] }))).toBe(false);
    expect(noPlanAhead(vm({}))).toBe(false);
    expect(noPlanAhead(vm({ weeks: [] }))).toBe(true);
  });
});
