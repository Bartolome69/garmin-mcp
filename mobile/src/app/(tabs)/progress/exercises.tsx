import { useRouter } from 'expo-router';

import { ExercisesView } from '../../../features/strength/HistoryView';
import { useStrength } from '../../../features/strength/StrengthProvider';

export default function ExercisesScreen() {
  const router = useRouter();
  const { ready, saved, unit } = useStrength();
  if (!ready) return null;
  return <ExercisesView saved={saved} unit={unit} onOpen={(key) => router.push({ pathname: '/progress/exercise', params: { key } })} />;
}
