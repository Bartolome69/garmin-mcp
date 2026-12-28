// Today's strength session with its exercises. Today's own payload has the session's name and time but not what is in it, so
// the plan is read: the phone's copy first (Plan keeps one), and the server's when that doesn't hold this session.
import { useEffect, useState } from 'react';

import type { Cached } from '../../data/resource';
import { useDb } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { useFlags } from '../../flags/FlagsProvider';
import { findSession, type PlanVM } from '../plan/model';
import { planSource } from '../plan/source';
import type { TodaySession } from '../today/model';
import { plannedFrom } from './planned';
import type { PlannedWorkout } from './model';

export function usePlannedToday(session: TodaySession | null): PlannedWorkout | null {
  const db = useDb();
  const { flags } = useFlags();
  const coach = flags.coach_enabled;
  const id = session?.type === 'strength' ? session.id : null;
  const [found, setFound] = useState<{ id: string; workout: PlannedWorkout } | null>(null);
  useEffect(() => {
    if (!id) return undefined;
    let live = true;
    const read = (vm: PlanVM | null | undefined): boolean => {
      const s = vm ? findSession(vm, id) : null;
      const workout = s ? plannedFrom(s) : null;
      if (!workout?.exercises.length) return false;
      if (live) setFound({ id, workout });
      return true;
    };
    void (async () => {
      const cached = db ? await kv(db).get<Cached<PlanVM>>(`plan:${coach ? 'coach' : 'plain'}`).catch(() => null) : null;
      // No list is a card without a list: Start still opens the workout.
      if (!read(cached?.data) && live) read(await planSource(coach)().catch(() => null));
    })();
    return () => { live = false; };
  }, [id, db, coach]);
  if (!session || !id) return null;
  return found?.id === id ? found.workout : { title: session.title, sessionId: id, exercises: [] };
}
