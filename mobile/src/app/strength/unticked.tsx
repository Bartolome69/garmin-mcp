// Finish, with sets still open (design WF09): they are left out of what is saved, or the runner goes back and ticks them.
// Nothing ticked at all leaves nothing to save.
import { useRouter } from 'expo-router';

import { doneCount, openSetWords } from '../../features/strength/model';
import { Question } from '../../features/strength/parts';
import { useStrength } from '../../features/strength/StrengthProvider';
import { Button } from '../../ui/Button';

export default function UntickedQuestion() {
  const router = useRouter();
  const { active } = useStrength();
  const back = () => router.back();
  if (!active) return null;
  if (!doneCount(active)) {
    return (
      <Question testID="unticked" title="No sets ticked" message="Tick the sets you did, then finish. To drop the workout, discard it." onDismiss={back}>
        <Button label="Discard workout" onPress={() => { router.back(); router.push('/discard-workout'); }} />
        <Button label="Go back" kind="inverse" onPress={back} />
      </Question>
    );
  }
  const { count, words } = openSetWords(active);
  return (
    <Question testID="unticked" title={count === 1 ? '1 set isn’t ticked' : `${count} sets aren’t ticked`} onDismiss={back}
      message={`${words}. Discard ${count === 1 ? 'it' : 'them'}, or go back and tick the ones you did.`}>
      <Button label="Discard and finish" kind="primary" onPress={() => router.replace('/strength/finish')} />
      <Button label="Go back" onPress={back} />
    </Question>
  );
}
