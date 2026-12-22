// A change the Coach proposed and the runner sent through the watch confirm (a workout from the editor, or a list of
// moves and removals, Dec 22): once Garmin has all of it, the
// Coach's card is settled and the server is told ("applied"), so the thread says it was sent
// from the app. Renders nothing; sits inside the Coach's provider, with the watch queue above it.
import { useEffect } from 'react';

import { isSettled } from '../watch/queue';
import { useWatchOptional } from '../watch/WatchProvider';
import { useCoach } from './CoachProvider';

export function CoachSettle() {
  const coach = useCoach();
  const watch = useWatchOptional();
  const ops = watch?.ops;
  useEffect(() => {
    if (!ops) return;
    for (const m of coach.messages) {
      if (m.role !== 'action' || !(m.workout || m.proposal) || m.status !== 'pending' || !m.proposalId) continue;
      const mine = ops.filter((o) => o.batch.startsWith(`${m.proposalId}@`));
      if (mine.length && mine.every(isSettled)) coach.applied(m.id);
    }
  }, [ops, coach.messages]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
