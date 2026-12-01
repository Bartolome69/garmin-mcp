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

export function useRun(id: string, fetcher?: () => Promise<RunResponse>): Resource<RunResponse> {
  const db = useDb();
  const key = `run2:${id}`;
  const source = useMemo(() => fetcher ?? runSource(id), [fetcher, id]);
  const store = useMemo<ResourceStore<RunResponse> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<RunResponse>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key]);
  return useResource(source, store);
}
