// Today's strength session with its exercises. Today's own payload has the session's name and time but not what is in it, so
// the plan is read: the phone's copy first (Plan keeps one), and the server's when that doesn't hold this session.
import { useEffect, useMemo, useState } from 'react';

import type { Cached } from '../../data/resource';
import { useDb } from '../../db/DbContext';
import { kv } from '../../db/kv';
import { useFlags } from '../../flags/FlagsProvider';
import { findSession, type PlanSession, type PlanVM } from '../plan/model';
import { planSource } from '../plan/source';
import type { TodaySession } from '../today/model';
import { plannedFrom } from './planned';
import type { PlannedWorkout, Workout } from './model';

export function usePlannedToday(session: TodaySession | null, saved: Workout[]): PlannedWorkout | null {
  const db = useDb();
  const { flags } = useFlags();
  const coach = flags.coach_enabled;
  const id = session?.type === 'strength' ? session.id : null;
  const [found, setFound] = useState<{ id: string; session: PlanSession } | null>(null);
  useEffect(() => {
    if (!id) return undefined;
    let live = true;
    const read = (vm: PlanVM | null | undefined): boolean => {
      const s = vm ? findSession(vm, id) : null;
      if (!s || !plannedFrom(s)?.exercises.length) return false;
      if (live) setFound({ id, session: s });
      return true;
    };
    void (async () => {
      const cached = db ? await kv(db).get<Cached<PlanVM>>(`plan:${coach ? 'coach' : 'plain'}`).catch(() => null) : null;
      // No list is a card without a list: Start still opens the workout.
      if (!read(cached?.data) && live) read(await planSource(coach)().catch(() => null));
    })();
    return () => { live = false; };
  }, [id, db, coach]);
  const workout = useMemo(() => (found && found.id === id ? plannedFrom(found.session, saved) : null), [found, id, saved]);
  if (!session || !id) return null;
  return workout ?? { title: session.title, sessionId: id, exercises: [] };
}
