// The workout editor before sign-up (build prompt, section 5.13; milestone 14): pick a type and
// tweak its template with the paces of a 10K of 45:00; sending needs an account, so the one
// primary here is "Create free account". Nothing is saved or sent from this screen.
import { useIsFocused, useRouter } from 'expo-router';

import { localToday } from '../../data/today';
import { EditorView } from '../../features/builder/EditorView';
import { useEditor } from '../../features/builder/useEditor';
import { TryCard } from '../../features/onboarding/views';

export default function TryScreen() {
  const router = useRouter();
  const focused = useIsFocused();
  // Opens on Intervals, so the first screen already shows steps and totals.
  const ed = useEditor({ vm: null, today: localToday(), start: 'intervals', trying: true });
  return (
    <EditorView ed={ed} coach={false} onSave={() => {}} brand={focused}
      trying={<TryCard brand={focused} onCreate={() => router.push('/onboarding/goal')} />} />
  );
}
