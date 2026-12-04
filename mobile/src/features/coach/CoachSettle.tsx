// A workout the Coach proposed and the runner sent from the editor: once Garmin has it, the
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
      if (m.role !== 'action' || !m.workout || m.status !== 'pending' || !m.proposalId) continue;
      const mine = ops.filter((o) => o.batch.startsWith(`${m.proposalId}@`));
      if (mine.length && mine.every(isSettled)) coach.applied(m.id);
    }
  }, [ops, coach.messages]); // eslint-disable-line react-hooks/exhaustive-deps
  return null;
}
