import { useLocalSearchParams, useRouter } from 'expo-router';

import { ExerciseMenu } from '../../features/strength/Menus';
import { useStrength } from '../../features/strength/StrengthProvider';

export default function ExerciseMenuSheet() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id: string }>();
  const { active, change } = useStrength();
  const e = active?.exercises.find((x) => x.id === id);
  // Gone the moment it is removed, while the sheet slides away.
  if (!active || !e) return null;
  return <ExerciseMenu w={active} e={e} change={change} onClose={() => router.back()} onSwap={() => router.replace({ pathname: '/strength/add', params: { swap: e.id } })} />;
}
