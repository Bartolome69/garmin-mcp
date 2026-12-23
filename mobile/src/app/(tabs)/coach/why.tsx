// After a thumbs-down (Dec 4): what was wrong with the reply, as one chip and an optional note. The thumb itself was sent when
// it was pressed; Send adds the reason and the note to the same reply (POST /app/api/chat/feedback {reason, note}), then a quiet toast thanks
// the runner. Ask the coach this instead sends the words as a message and no feedback. Skip sends nothing more.
import { useLocalSearchParams, useRouter } from 'expo-router';

import { useCoach } from '../../../features/coach/CoachProvider';
import { WhySheet } from '../../../features/coach/Sheets';
import { announce } from '../../../ui/motion';

export const THANKS = 'Thanks. That helps.';

export default function CoachWhy() {
  const coach = useCoach();
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id?: string }>();
  return (
    <WhySheet
      onSkip={() => router.back()}
      canAsk={!coach.streaming && coach.failure !== 'offline'}
      onAsk={(text) => { router.back(); coach.send(text, { context: null }); }}
      onSend={(reason, note) => {
        if (id) coach.feedback(id, 'down', { ...(reason ? { reason } : {}), ...(note ? { note } : {}) });
        router.back();
        coach.showToast(THANKS);
        announce(THANKS);
      }}
    />
  );
}
