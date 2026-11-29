import { getJson } from '../../api/client';
import { PERSONA_TODAY, PERSONA_TODAY_COACH } from './fixture';
import type { TodayVM } from './model';
import { fixturesOn } from '../../data/sample';

/**
 * Today from the live API: GET /app/api/v1/today (?coach=1), the TodayVM the server builds
 * from the engines in garmin_mcp/domain/ (docs/native-app/API_INVENTORY.md). Development
 * builds and sample data (data/sample.ts) fall back to the persona; a preview or store build
 * says why it can't answer instead.
 */

export function todaySource(coach: boolean): () => Promise<TodayVM> {
  return async () => {
    try {
      return await getJson<TodayVM>(`/app/api/v1/today${coach ? '?coach=1' : ''}`);
    } catch (err) {
      if (fixturesOn()) return coach ? PERSONA_TODAY_COACH : PERSONA_TODAY;
      throw err;
    }
  };
}
