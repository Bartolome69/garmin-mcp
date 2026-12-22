// "Updating to today": yesterday's copy on screen says so while today's is fetched, says when it's slow, and offers
// Try again when the refresh fails.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, render, screen } from '@testing-library/react-native';

import { DEFAULT_FLAGS } from '../../flags/flags';
import { FlagsProvider } from '../../flags/FlagsProvider';
import { PERSONA_TODAY } from '../../testing/persona/today';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { TodayView } from './TodayView';
import { UPDATING_SLOW_MS, updatingFor, type Updating } from './UpdatingBar';

afterEach(() => { jest.useRealTimers(); });

const refresh = jest.fn();
const draw = (updating: Updating | null, error: string | null = null) => render(
  <ThemeProvider>
    <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: false }}>
      <TodayView vm={PERSONA_TODAY} brand fontScale={1} fresh={{ stale: true, label: 'Updated yesterday' }} error={error} updating={updating}
        actions={{ signal: jest.fn(), options: jest.fn(), how: jest.fn(), openSession: jest.fn(), refresh }} />
    </FlagsProvider>
  </ThemeProvider>,
);

describe('updatingFor', () => {
  it('an earlier day being refreshed, or whose refresh failed; nothing for today', () => {
    expect(updatingFor('2026-12-21', '2026-12-22', true, null)).toEqual({ state: 'loading', from: 'yesterday', offline: false });
    expect(updatingFor('2026-12-18', '2026-12-22', false, 'server')).toEqual({ state: 'failed', from: 'Fri 18 Dec', offline: false });
    expect(updatingFor('2026-12-21', '2026-12-22', false, 'offline')?.offline).toBe(true);
    expect(updatingFor('2026-12-22', '2026-12-22', true, null)).toBeNull();
    expect(updatingFor('2026-12-21', '2026-12-22', false, null)).toBeNull();
  });
  it('a lapsed sign-in is left to its own banner', () => {
    expect(updatingFor('2026-12-21', '2026-12-22', false, 'reconnect')).toBeNull();
    expect(updatingFor('2026-12-21', '2026-12-22', false, 'signedOut')).toBeNull();
  });
});

describe('the bar', () => {
  it('says it is updating and whose day is below, then that it is slow', async () => {
    jest.useFakeTimers();
    await draw({ state: 'loading', from: 'yesterday', offline: false });
    expect(screen.getByText('Updating to today…')).toBeTruthy();
    expect(screen.getByText('Below is from yesterday. It changes by itself.')).toBeTruthy();
    await act(async () => { jest.advanceTimersByTime(UPDATING_SLOW_MS); });
    expect(screen.getByText('Taking longer than usual. No need to pull down.')).toBeTruthy();
  });
  it('a failed refresh: says so once, with Try again', async () => {
    await draw({ state: 'failed', from: 'yesterday', offline: false }, 'Daash didn’t answer');
    expect(screen.getByText('Couldn’t update to today')).toBeTruthy();
    expect(screen.queryByTestId('refresh-error')).toBeNull();
    await fireEvent.press(screen.getByTestId('button-Try again'));
    expect(refresh).toHaveBeenCalledTimes(1);
  });
  it('nothing over a day that is current', async () => {
    await draw(null);
    expect(screen.queryByTestId('updating')).toBeNull();
  });
});
