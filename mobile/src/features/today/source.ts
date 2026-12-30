import { getJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { sampleToday } from '../sample/today';
import { withSampleStrengthToday } from '../strength/sample';
import { noteSource } from '../source';
import type { TodayVM } from './model';

/**
 * Today from the live API: GET /app/api/v1/today (?coach=1), the TodayVM the server builds
 * from the engines in garmin_mcp/domain/ (docs/native-app/API_INVENTORY.md). With sample data
 * (data/sample.ts) it is the sample runner's day, dated from the device. With a token it is the
 * server's answer or the error: never the sample.
 */
export function todaySource(coach: boolean): (opts?: { fresh?: boolean }) => Promise<TodayVM> {
  return async (opts) => {
    if (sampleData()) return withSampleStrengthToday(sampleToday(localToday(), coach));
    const vm = await getJson<TodayVM>(`/app/api/v1/today${coach ? '?coach=1' : ''}`, { fresh: opts?.fresh });
    noteSource(vm);
    return vm;
  };
}
