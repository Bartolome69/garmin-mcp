import { useRouter } from 'expo-router';

import { WorkoutMenu } from '../../features/strength/Menus';
import { useStrength } from '../../features/strength/StrengthProvider';

export default function WorkoutOptionsSheet() {
  const router = useRouter();
  const { active, change } = useStrength();
  if (!active) return null;
  return <WorkoutMenu w={active} change={change} onClose={() => router.back()} onDiscard={() => { router.back(); router.push('/discard-workout'); }} />;
}
