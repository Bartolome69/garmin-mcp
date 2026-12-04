// Today's recorded run, read back by the run screen's analysis once the server's match names it
// (todayRun.ts). Offline first, under the run screen's own cache key, so opening the run afterwards
// draws at once. Nothing is read while there is no run today.
import { useMemo } from 'react';

import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { useResource, type Cached, type ResourceStore } from '../../data/resource';
import type { RunDetail, RunResponse } from '../run/model';
import { runSource } from '../run/source';

export function useTodayRun(runId: string | null, coach = false, fetcher?: () => Promise<RunResponse>): RunDetail | null {
  const db = useDb();
  const key = `run2:${runId ?? ''}${coach ? ':coach' : ''}`;
  const source = useMemo(() => fetcher ?? (runId ? runSource(runId, coach) : async () => ({ id: '' }) as RunResponse), [fetcher, runId, coach]);
  const store = useMemo<ResourceStore<RunResponse> | undefined>(() => db && runId ? {
    load: () => kv(db).get<Cached<RunResponse>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key, runId]);
  const res = useResource(source, store, Date.now, { enabled: !!runId, key });
  // Only the run asked for: an answer for another day's run (the day turned over) is not today's.
  return runId && res.data && res.data.id === runId ? res.data.detail ?? null : null;
}
