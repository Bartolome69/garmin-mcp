// A recorded run, offline first: the copy on the device draws at once, then the server's answer
// replaces it (data/resource.ts). A run doesn't change once it's recorded, so a cached one is never
// shown as stale. The key is run2: an answer from a server that didn't know ?detail=1 (the older
// shape) is cached under the old key, and never taken for the analysis.
import { useMemo } from 'react';

import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import { useResource, type Cached, type Resource, type ResourceStore } from '../../data/resource';
import type { RunResponse } from './model';
import { runSource } from './source';

// `coach`: the Coach switch is on, so the server's answer carries the run's question. It is part of
// the key: an answer cached with the Coach off has no question to start it with.
export function useRun(id: string, fetcher?: () => Promise<RunResponse>, coach = false): Resource<RunResponse> {
  const db = useDb();
  const key = `run2:${id}${coach ? ':coach' : ''}`;
  const source = useMemo(() => fetcher ?? runSource(id, coach), [fetcher, id, coach]);
  const store = useMemo<ResourceStore<RunResponse> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<RunResponse>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key]);
  return useResource(source, store);
}
