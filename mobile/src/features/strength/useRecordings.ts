// The strength recordings the watch has for a day, for the workouts logged on it: the copy on the phone first, then Garmin's,
// asked for each time the workout is opened, as a watch can sync after it. Without them the workout reads as it is.
import { useMemo } from 'react';

import { getJson } from '../../api/client';
import { useResource, type Cached, type ResourceStore } from '../../data/resource';
import { useSampleData } from '../../data/sample';
import { kv } from '../../db/kv';
import { useDb } from '../../db/DbContext';
import type { WatchRecording } from './watch';

const NONE: WatchRecording[] = [];

export function useRecordings(date: string | null): WatchRecording[] {
  const db = useDb(), sample = useSampleData();
  const key = `strength-watch:${date}`;
  const fetcher = useMemo(() => async () => (await getJson<{ activities: WatchRecording[] }>(`/app/api/strength/watch?date=${date}`)).activities, [date]);
  const store = useMemo<ResourceStore<WatchRecording[]> | undefined>(() => (db ? {
    load: () => kv(db).get<Cached<WatchRecording[]>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined), [db, key]);
  return useResource(fetcher, store, undefined, { key, enabled: !!date && !sample }).data ?? NONE;
}
