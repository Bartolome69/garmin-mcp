// The one way to throw a workout away (design WF14): asked over whatever screen it was chosen on.
import { useRouter } from 'expo-router';

import { doneCount, setsWords } from '../features/strength/model';
import { Question, RemoveButton } from '../features/strength/parts';
import { useStrength } from '../features/strength/StrengthProvider';
import { Button } from '../ui/Button';

export default function DiscardWorkout() {
  const router = useRouter();
  const { active, discard } = useStrength();
  const back = () => (router.canGoBack() ? router.back() : router.replace('/today'));
  if (!active) return null;
  const n = doneCount(active);
  const message = [n ? `The ${n === 1 ? 'set' : setsWords(n)} you ticked will be deleted.` : 'Nothing is ticked yet.',
    active.sessionId ? 'Your plan keeps the session, so you can start it again.' : null].filter(Boolean).join(' ');
  return (
    <Question testID="discard-workout" title="Discard this workout?" message={message} onDismiss={back}>
      <RemoveButton label="Discard workout" onPress={() => { discard(); if (router.canDismiss()) router.dismissAll(); else router.replace('/today'); }} />
      <Button label="Keep going" kind="inverse" onPress={back} />
    </Question>
  );
}
