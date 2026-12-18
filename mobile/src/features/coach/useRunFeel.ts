// "How did that feel?" on Run detail (Dec 18): what the runner said about this run, read from the Coach's server
// (GET /app/api/chat/feel) when the Coach is on, and saved there. Nothing is kept on the phone between visits.
import { useCallback, useContext, useEffect, useMemo, useState } from 'react';

import type { CoachApi } from './api';
import type { FeelLevel, RunFeel } from './model';
import { CoachApiContext, defaultCoachApi } from './source';

export function useRunFeel(activityId: string | null, on: boolean): { feel: RunFeel | null; save: ((level: FeelLevel, note: string) => Promise<void>) | null } {
  const given = useContext(CoachApiContext);
  const api: CoachApi = useMemo(() => given ?? defaultCoachApi(), [given]);
  const [feel, setFeel] = useState<RunFeel | null>(null);
  const can = on && !!activityId && /^\d+$/.test(activityId) && !!api.getFeel && !!api.saveFeel;
  useEffect(() => {
    if (!can || !activityId) { setFeel(null); return; }
    let live = true;
    // A run the server can't read a feel for still gets the input, empty.
    api.getFeel!(activityId).then((f) => { if (live) setFeel(f); }, () => { if (live) setFeel({ activity_id: activityId, level: null, note: null }); });
    return () => { live = false; };
  }, [api, activityId, can]);
  const save = useCallback(async (level: FeelLevel, note: string) => {
    if (!activityId || !api.saveFeel) return;
    setFeel(await api.saveFeel(activityId, level, note, 'run'));
  }, [api, activityId]);
  return { feel: can ? feel : null, save: can ? save : null };
}
