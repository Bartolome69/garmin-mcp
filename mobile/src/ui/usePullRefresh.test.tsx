// Only a pull draws the refresh spinner (ui/usePullRefresh.ts).
import { describe, expect, it } from '@jest/globals';
import { act, renderHook } from '@testing-library/react-native';

import { colors } from '../theme/calm';
import { PULL_COLOURS, usePullRefresh } from './usePullRefresh';

describe('usePullRefresh', () => {
  it('shows no spinner until the person pulls, then until the refresh ends', async () => {
    let finish: () => void = () => {};
    const refresh = () => new Promise<void>((resolve) => { finish = resolve; });
    const { result } = await renderHook(() => usePullRefresh(refresh));
    expect(result.current.refreshing).toBe(false);
    await act(async () => { result.current.onRefresh(); });
    expect(result.current.refreshing).toBe(true);
    await act(async () => { finish(); });
    expect(result.current.refreshing).toBe(false);
  });
});

describe('the spinner', () => {
  it('is a white ring on a brand red disc, never on Android\'s white one', () => {
    expect(PULL_COLOURS.progressBackgroundColor).toBe(colors.accent);
    expect(PULL_COLOURS.colors).toEqual([colors.onAccent]);
    expect(PULL_COLOURS.tintColor).toBe(colors.accent);
  });
});
