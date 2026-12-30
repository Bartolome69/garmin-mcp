// "New workout": strength (logged on this phone) or a run (built and sent to the watch).
import { useRouter } from 'expo-router';

import { NewWorkoutSheet } from '../../../features/strength/NewWorkoutSheet';
import { useStrength } from '../../../features/strength/StrengthProvider';

export default function NewWorkout() {
  const router = useRouter();
  const { active, saved, startEmpty, repeat, resume } = useStrength();
  // The sheet goes first: the workout is a full screen over the tabs, not over a sheet.
  const open = () => { router.back(); router.push('/strength'); };
  return (
    <NewWorkoutSheet recent={saved} active={active} onClose={() => router.back()} onRun={() => router.replace('/plan/builder')}
      onStart={() => { if (active) resume(); else startEmpty(); open(); }} onRepeat={(w) => { repeat(w); open(); }} />
  );
}
