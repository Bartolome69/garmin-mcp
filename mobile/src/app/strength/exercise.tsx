import { useLocalSearchParams, useRouter } from 'expo-router';

import { ExerciseMenu, type MenuStep } from '../../features/strength/Menus';
import { useStrength } from '../../features/strength/StrengthProvider';

export default function ExerciseMenuSheet() {
  const router = useRouter();
  const { id, step } = useLocalSearchParams<{ id: string; step?: MenuStep }>();
  const { active, saved, change } = useStrength();
  const e = active?.exercises.find((x) => x.id === id);
  // Gone the moment it is removed, while the sheet slides away.
  if (!active || !e) return null;
  return <ExerciseMenu w={active} e={e} saved={saved} open={step === 'kit' ? step : 'menu'} change={change} onClose={() => router.back()} onOrder={() => router.replace({ pathname: '/strength/order', params: { id: e.id } })} onSwap={() => router.replace({ pathname: '/strength/add', params: { swap: e.id } })} />;
}
