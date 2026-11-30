import { ApiError, getJson } from '../../api/client';
import { sampleData } from '../../data/sample';
import { localToday } from '../../data/today';
import { sampleRun, sampleRuns } from '../sample/runs';
import type { SessionType } from '../today/model';
import type { RunVM } from './model';

/**
 * A recorded run, worked out by the server's post-run engine: GET /app/api/v1/runs/{Garmin
 * activity id} returns garmin_mcp/domain/postrun.py view(...) (coach: {debrief} later, with
 * the server's Coach). With sample data the runs are runs.fixture.json, which
 * scripts/domain_fixtures.py writes from that engine for the design's persona, moved into the
 * device's own week (features/sample/). With a token a failure is the screen's error, never a
 * sample run.
 */

// What the server's Coach would say about a run, from its own numbers. Never a cause. By the
// run's title in the sample week.
const DEBRIEFS: Record<string, string> = {
  '6 × 800 m': 'Reps averaged 4:01, the fastest and slowest 6 s apart, and your heart rate fell under 130 in every recovery. Rep 6 peaked at 172 bpm, 4 above rep 5.',
  '9 km run club': 'The second half was 6 s/km quicker than the first, and every kilometre was faster than your easy range.',
};

/** A sample run by id, as the day `today` has it, or null. */
export function fixtureRun(id: string, coach: boolean, today = localToday()): RunVM | null {
  const vm = sampleRun(today, id);
  if (!vm) return null;
  const debrief = DEBRIEFS[vm.title];
  return coach ? { ...vm, coach: debrief ? { debrief } : null } : vm;
}

export function runSource(id: string, coach: boolean): () => Promise<RunVM> {
  return async () => {
    if (!sampleData()) return getJson<RunVM>(`/app/api/v1/runs/${encodeURIComponent(id)}${coach ? '?coach=1' : ''}`);
    const vm = fixtureRun(id, coach);
    if (!vm) throw new ApiError('That run isn’t in the sample.', 404, false);
    return vm;
  };
}

/** A recorded run as Activities lists it. */
export type RunListItem = { id: string; when: string; typeLabel: string; type: SessionType; title: string; totalKm: number; duration: string };

/**
 * Activities: recent runs, newest first: GET /app/api/v1/runs (the last 12 weeks, each with
 * the activity id post-run opens by). With sample data the sample's runs; otherwise a failure
 * shows the list's error state.
 */
export function runListSource(): () => Promise<RunListItem[]> {
  return async () => {
    if (!sampleData()) return getJson<RunListItem[]>('/app/api/v1/runs');
    return Object.entries(sampleRuns(localToday())).reverse()
      .map(([id, r]) => ({ id, when: r.when, typeLabel: r.typeLabel, type: r.type, title: r.title, totalKm: r.totalKm, duration: r.duration }));
  };
}
