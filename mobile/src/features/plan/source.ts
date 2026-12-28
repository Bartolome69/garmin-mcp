import { getJson } from '../../api/client';
import { ApiError, Offline, SERVER_TROUBLE } from '../../api/errors';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { sampleWeekReply, samplePlanVM } from '../sample/planVM';
import { noteSource } from '../source';
import { withSampleStrength } from '../strength/sample';
import type { PlanVM } from './model';
import { sampleIsRemoved } from './sampleRemoval';
import type { WeekFetcher } from './useWeeks';

/**
 * Plan from the server: a window of weeks around this one, the block and the
 * trends, each session with its steps so the detail opens offline: GET /app/api/v1/plan
 * (?coach=1 with the Coach on), built from garmin_mcp/domain/ (docs/native-app/API_INVENTORY.md).
 * With sample data (data/sample.ts) it is the sample plan, dated from the device; with a token
 * it is the server's answer or the error.
 */
export function planSource(coach: boolean): (opts?: { fresh?: boolean }) => Promise<PlanVM> {
  return async (opts) => {
    if (sampleData()) return sampleIsRemoved() ? noPlanVM(localToday()) : withSampleStrength(samplePlanVM(localToday(), coach));
    // Everything is free: the server sends everyone the same full plan, so there is nothing to ask for beyond the Coach.
    const vm = await getJson<PlanVM>(`/app/api/v1/plan${coach ? '?coach=1' : ''}`, { fresh: opts?.fresh });
    noteSource(vm);
    return vm;
  };
}

/** The sample runner after Remove this plan (fixture mode): no weeks, so Plan shows its no-plan state. */
function noPlanVM(today: string): PlanVM {
  return { today, currentWeek: today, weeks: [], block: null, basis: null, plan: null,
    trends: { load: { weeks: [], caption: '', warning: null }, prediction: null, trend: null } };
}

/** A week asked for gives up after this long, so a skeleton is never held for the client's default 15 seconds a try. */
export const WEEK_TIMEOUT_MS = 8000;

/**
 * Weeks outside the window, on demand: GET /app/api/v1/plan/week?start=YYYY-MM-DD&count=n (&coach=1): the Monday of `start`
 * and the `count` weeks from it, each a week of the plan as /plan draws it (docs/native-app/API_INVENTORY.md). An older
 * server has no such route and answers 404, which the Week tab says honestly. With sample data it is the sample plan's own
 * weeks; its fixture-mode switches (`?weekdelay=ms`, `?weekfail=1`, `?weekold=1`, `?weekoffline=1`) are for the browser
 * checks of the loading, error, unavailable and offline pages, and real data never reads them.
 */
export function weekSource(coach: boolean): WeekFetcher {
  return async (start, count) => {
    if (sampleData()) {
      const query = new URLSearchParams((globalThis as { location?: { search?: string } }).location?.search ?? '');
      const delay = Number(query.get('weekdelay') ?? 0);
      if (delay > 0) await new Promise((r) => setTimeout(r, delay));
      if (query.get('weekoffline')) throw new Offline();
      if (query.get('weekold')) throw new ApiError('Not found', 404, false);
      if (query.get('weekfail')) throw new ApiError(SERVER_TROUBLE, 500, true);
      const reply = sampleWeekReply(localToday(), coach, start, count);
      // After Remove this plan every week is outside the (now absent) plan, as the server's would be.
      if (sampleIsRemoved()) return { ...reply, weeks: reply.weeks.map((w) => ({ ...w, days: [], summary: '', status: 'outside_plan' as const })) };
      return reply;
    }
    const q = `start=${start}&count=${count}${coach ? '&coach=1' : ''}`;
    return getJson(`/app/api/v1/plan/week?${q}`, { timeoutMs: WEEK_TIMEOUT_MS, tries: 2 });
  };
}
