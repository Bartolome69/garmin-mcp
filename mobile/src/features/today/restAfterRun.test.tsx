// Dec 20: a Sunday long run, the week's last session, was run. Today showed its Done today card and, under it,
// "Rest day: Nothing planned today", because nothing was left to run that week. A day with a run is not a rest
// day: no rest card once today has a run, whether the Done today card has read it back yet or only the server's
// week strip says today is done. A day with no run and nothing planned keeps its rest card.
import { describe, expect, it, jest } from '@jest/globals';
import { render, screen } from '@testing-library/react-native';
import { Text } from 'react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { PERSONA_TODAY_FULL } from '../../testing/persona/today';
import { ThemeProvider } from '../../theme/ThemeProvider';
import type { TodayVM } from './model';
import { TodayView, type TodayActions, type TodayStrength } from './TodayView';

const actions = (): TodayActions => ({
  signal: jest.fn(), options: jest.fn(), how: jest.fn(), openSession: jest.fn(), refresh: jest.fn(),
  share: jest.fn(), openRun: jest.fn(), openPlanned: jest.fn(),
});

async function draw(vm: TodayVM, strength: TodayStrength | null = null) {
  await render(
    <ThemeProvider>
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: false }}>
        <TodayView vm={vm} coach={false} brand fontScale={1} fresh={{ stale: false, label: '14:47' }} error={null} actions={actions()} strength={strength} />
      </FlagsProvider>
    </ThemeProvider>,
  );
}

const REST = 'Nothing planned today. Rest counts toward your active week.';
// Sat 28 Nov: the easy run is done and nothing else is left to show (no next session).
const RAN_NOTHING_NEXT: TodayVM = { ...PERSONA_TODAY_FULL, session: null, planStart: undefined, askPlan: undefined };

describe('Today after a run with nothing else next', () => {
  it('shows the Done today card and no rest day card', async () => {
    await draw(RAN_NOTHING_NEXT);
    expect(screen.getByText(/^Done today ·/)).toBeTruthy();
    expect(screen.queryByText('Rest day')).toBeNull();
    expect(screen.queryByText(REST)).toBeNull();
  });

  it('no rest day card either while the run is only on the week strip (Done today not read back yet)', async () => {
    await draw({ ...RAN_NOTHING_NEXT, done: null });
    expect(screen.queryByText('Rest day')).toBeNull();
  });

  it('a day with no run and nothing planned is still a rest day', async () => {
    await draw({ ...RAN_NOTHING_NEXT, done: null,
      week: { ...RAN_NOTHING_NEXT.week, days: RAN_NOTHING_NEXT.week.days.map((d) => (d.today ? { ...d, type: 'rest' as const, status: 'rest' as const, runId: undefined } : d)) } });
    expect(screen.getByText('Rest day')).toBeTruthy();
    expect(screen.getByText(REST)).toBeTruthy();
  });
});

describe('a strength workout logged here and recorded on the watch', () => {
  const strength: TodayStrength = { inProgress: null, done: <Text>Logged sets</Text>, replacesSession: false, planned: null };
  const on = (type: 'strength' | 'easy'): TodayVM => ({ ...RAN_NOTHING_NEXT,
    week: { ...RAN_NOTHING_NEXT.week, days: RAN_NOTHING_NEXT.week.days.map((d) => (d.today ? { ...d, type, status: 'done' as const, runId: RAN_NOTHING_NEXT.done!.runId } : d)) } });

  it('is one card, the one with the sets', async () => {
    await draw(on('strength'), strength);
    expect(screen.getByText('Logged sets')).toBeTruthy();
    expect(screen.queryByText(/^Done today ·/)).toBeNull();
  });

  it('a run the same day keeps its own card', async () => {
    await draw(on('easy'), strength);
    expect(screen.getByText('Logged sets')).toBeTruthy();
    expect(screen.getByText(/^Done today ·/)).toBeTruthy();
  });
});
