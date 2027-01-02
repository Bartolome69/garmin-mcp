import { ApiError, getJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { sampleRunDetail, sampleRuns } from '../sample/runs';
import type { SessionType } from '../today/model';
import type { RunResponse } from './model';

/**
 * A recorded run, read back by the server's one run analysis (garmin_mcp/run_detail.py, the same
 * the web app draws): GET /app/api/v1/runs/{Garmin activity id}?detail=1 returns {id, detail}, with
 * &strength=1 and &ride=1 (this app can draw a strength session and a ride) and
 * &coach=1 when the Coach switch is on (the run's question for Ask the coach comes only then). A
 * server that doesn't know ?detail=1 yet ignores it and sends the older shape, which the screen
 * says plainly. With sample data the run is one of the five fixtures the server's analysis wrote
 * (features/sample/runs.ts), moved into the device's own week. With a token a failure is the
 * screen's error, never a sample run.
 */

/** A sample run by id, as the day `today` has it, or null. */
export function fixtureRun(id: string, today = localToday()): RunResponse | null {
  const detail = sampleRunDetail(today, id);
  return detail ? { id, detail } : null;
}

export function runSource(id: string, coach = false): () => Promise<RunResponse> {
  return async () => {
    if (!sampleData()) return getJson<RunResponse>(`/app/api/v1/runs/${encodeURIComponent(id)}?detail=1&strength=1&ride=1${coach ? '&coach=1' : ''}`);
    const res = fixtureRun(id);
    if (!res) throw new ApiError('That run isn’t in the sample.', 404, false);
    return res;
  };
}

/** A recorded run, as Activities and Progress list it. */
export type RunListItem = { id: string; when: string; typeLabel: string; type: SessionType; title: string; totalKm: number; duration: string };

/** Anything recorded, as Activities lists it: a run, or another sport, which has its figures and no screen to open (opens false). */
export type ActivityListItem = Omit<RunListItem, 'totalKm' | 'duration'> & {
  totalKm: number | null; duration: string | null;
  /** A swim's own distance, in its pool's unit: "1,500 m". */
  distance?: string;
  /** "ride", "swim", "walk" and the rest; absent on a run. */
  sport?: string;
  /** false: no run screen for it. Absent on a run. A strength session and a ride have one, whatever this says (apps before it had none). */
  opens?: boolean;
};

/**
 * Activities: every sport, newest first: GET /app/api/v1/runs?sport=all (the last 12 weeks, each run with
 * the activity id Run Detail opens by; an older server ignores the ask and sends the runs). With sample data the sample's runs; otherwise a failure
 * shows the list's error state.
 */
export function activityListSource(): () => Promise<ActivityListItem[]> {
  return async () => {
    if (!sampleData()) return getJson<ActivityListItem[]>('/app/api/v1/runs?sport=all');
    return Object.entries(sampleRuns(localToday())).reverse()
      .map(([id, r]) => ({ id, when: r.when, typeLabel: r.typeLabel, type: r.type, title: r.title, totalKm: r.totalKm, duration: r.duration }));
  };
}
