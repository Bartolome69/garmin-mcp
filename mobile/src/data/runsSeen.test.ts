// Today and Plan keep each other current about runs (Dec 17): a run one screen has and the other
// doesn't makes the other fetch again, fresh; a pull asks the server for Garmin's latest.
import { beforeEach, describe, expect, it, jest } from '@jest/globals';
import { act, renderHook, waitFor } from '@testing-library/react-native';

jest.mock('expo-secure-store', () => ({ getItemAsync: async () => null, setItemAsync: async () => {}, deleteItemAsync: async () => {} }));

import { planRunIds } from '../features/plan/PlanProvider';
import type { PlanVM } from '../features/plan/model';
import { todayRunIds } from '../features/today/TodayProvider';
import type { TodayVM } from '../features/today/model';
import { useResource } from './resource';
import { onNewRuns, resetRunsSeen, sawRuns } from './runsSeen';

const MON = '2026-12-14';

describe('runs one screen has and the other does not', () => {
  beforeEach(() => resetRunsSeen());

  it('Today seeing a run Plan lacks makes Plan fetch, once', () => {
    const plan = jest.fn();
    const today = jest.fn();
    onNewRuns('plan', plan);
    onNewRuns('today', today);
    sawRuns('plan', MON, ['a']);
    sawRuns('today', MON, ['a']);
    expect(plan).not.toHaveBeenCalled();
    sawRuns('today', MON, ['a', 'b']);
    expect(plan).toHaveBeenCalledTimes(1);
    // Plan's next answer still without it (it counts runs another way): nobody is told again.
    sawRuns('plan', MON, ['a']);
    sawRuns('today', MON, ['a', 'b']);
    expect(plan).toHaveBeenCalledTimes(1);
    expect(today).not.toHaveBeenCalled();
  });

  it('works the other way, from a Plan pull', () => {
    const today = jest.fn();
    onNewRuns('today', today);
    sawRuns('today', MON, []);
    sawRuns('plan', MON, ['c']);
    expect(today).toHaveBeenCalledTimes(1);
  });

  it('says nothing before the other screen has answered, or for another week', () => {
    const plan = jest.fn();
    onNewRuns('plan', plan);
    sawRuns('today', MON, ['a']);
    sawRuns('plan', '2026-12-07', []);
    sawRuns('today', MON, ['a', 'b']);
    expect(plan).not.toHaveBeenCalled();
  });

  it('reads each screen\'s runs this week', () => {
    const today = { week: { days: [
      { date: MON, status: 'done', runId: '1' }, { date: '2026-12-15', status: 'planned', runId: null },
      { date: '2026-12-16', status: 'done', runId: '2' },
    ] } } as unknown as TodayVM;
    expect(todayRunIds(today)).toEqual(['1', '2']);
    const plan = { currentWeek: MON, weeks: [
      { start: '2026-12-07', days: [{ sessions: [{ done: true, runId: '0' }] }] },
      { start: MON, days: [
        { sessions: [{ done: true, runId: '1' }, { done: false, runId: null }], extras: [{ runId: '3' }] },
        { sessions: [{ done: true, runId: '2' }] },
      ] },
    ] } as unknown as PlanVM;
    expect(planRunIds(plan)).toEqual(['1', '3', '2']);
  });
});

describe('a fresh refresh', () => {
  it('reaches the fetcher, and one asked for mid-fetch runs after it', async () => {
    const asked: (boolean | undefined)[] = [];
    let release: () => void = () => {};
    const { result } = await renderHook(() => useResource(async (opts) => {
      asked.push(opts?.fresh);
      if (asked.length === 1) await new Promise<void>((r) => { release = r; });
      return asked.length;
    }));
    await waitFor(() => expect(asked).toEqual([undefined]));
    await act(async () => {
      const second = result.current.refresh({ fresh: true });
      release();
      await second;
    });
    await waitFor(() => expect(asked).toEqual([undefined, true]));
    await act(async () => { await result.current.refresh(); });
    expect(asked).toEqual([undefined, true, undefined]);
  });
});
