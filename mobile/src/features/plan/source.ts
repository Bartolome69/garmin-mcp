import { getJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { samplePlanVM } from '../sample/planVM';
import type { PlanVM } from './model';

/**
 * Plan from the server: a window of weeks around this one, the block and the
 * trends, each session with its steps so the detail opens offline: GET /app/api/v1/plan
 * (?coach=1, ?plus=1), built from garmin_mcp/domain/ (docs/native-app/API_INVENTORY.md).
 * With sample data (data/sample.ts) it is the sample plan, dated from the device; with a token
 * it is the server's answer or the error.
 */
export function planSource(coach: boolean, plus: boolean): () => Promise<PlanVM> {
  return async () => {
    if (sampleData()) return samplePlanVM(localToday(), coach, plus);
    const q = [coach ? 'coach=1' : '', plus ? 'plus=1' : ''].filter(Boolean).join('&');
    return getJson<PlanVM>(`/app/api/v1/plan${q ? `?${q}` : ''}`);
  };
}
