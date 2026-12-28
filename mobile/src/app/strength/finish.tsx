import { useRouter } from 'expo-router';

import { FinishView } from '../../features/strength/FinishView';
import { useStrength } from '../../features/strength/StrengthProvider';
import { tabNow } from '../../features/strength/tabNow';

export default function FinishScreen() {
  const router = useRouter();
  const { active, save } = useStrength();
  if (!active) return null;
  return (
    <FinishView w={active} onBack={() => router.back()} onSave={(feel) => {
      const id = save(feel);
      if (!id) return;
      // Off the full-screen workout first, to the tab it was opened over (dismissAll would stop at the workout, which is
      // over and sends the runner to Today), then the saved one in that tab.
      const tab = tabNow();
      router.dismissTo(`/${tab}`);
      router.push({ pathname: `/${tab}/strength/[id]`, params: { id } });
    }} />
  );
}
