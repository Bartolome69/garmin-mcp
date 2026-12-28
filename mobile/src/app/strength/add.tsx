// Add an exercise to the workout, or (?swap=id) put another in one's place.
import { useLocalSearchParams, useRouter } from 'expo-router';

import { AddExerciseView } from '../../features/strength/AddExerciseView';
import { lastOf } from '../../features/strength/history';
import { addExercise, exerciseFrom, swapExercise } from '../../features/strength/model';
import { useStrength } from '../../features/strength/StrengthProvider';

export default function AddExerciseScreen() {
  const router = useRouter();
  const { swap } = useLocalSearchParams<{ swap?: string }>();
  const { active, saved, change } = useStrength();
  const swapping = swap ? active?.exercises.find((e) => e.id === swap) ?? null : null;
  return (
    <AddExerciseView saved={saved} swapping={swapping} onPick={(p) => {
      const e = exerciseFrom(p, lastOf(saved, p), !swapping);
      change((w) => (swapping ? swapExercise(w, swapping.id, e) : addExercise(w, e)));
      router.back();
    }} />
  );
}
