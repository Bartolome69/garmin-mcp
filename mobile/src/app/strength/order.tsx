// The order of the workout's exercises. A screen and not a sheet: a sheet's own swipe down would take a row dragged down.
import { useLocalSearchParams, useRouter } from 'expo-router';

import { OrderView } from '../../features/strength/OrderView';
import { placeExercise } from '../../features/strength/model';
import { useStrength } from '../../features/strength/StrengthProvider';

export default function OrderScreen() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id?: string }>();
  const { active, change } = useStrength();
  if (!active) return null;
  return <OrderView items={active.exercises} strong={id ?? null} onPlace={(e, to) => change((w) => placeExercise(w, e, to))} onDone={() => router.back()} />;
}
