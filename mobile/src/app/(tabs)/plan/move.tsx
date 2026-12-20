// The Move sheet: the days of the session's week. Choosing one runs the same check
// as dragging (the back-to-back warning, if any, shows on the week), then returns
// to the week, where it is already on its new day and on its way to the watch (Undo on
// the toast). With mode=swap, the session
// trades days with the one on the day chosen, through the new week and the confirm.
import { useLocalSearchParams, useRouter } from 'expo-router';
import { View } from 'react-native';

import { findSession } from '../../../features/plan/model';
import { canMove, moveTargets } from '../../../features/plan/moves';
import { usePlan } from '../../../features/plan/PlanProvider';
import { swapProposal } from '../../../features/watch/proposals';
import { useWatch } from '../../../features/watch/WatchProvider';
import { Button } from '../../../ui/Button';
import { Text } from '../../../ui/Text';
import { onWhat } from '../../../features/source';

export default function MoveSheet() {
  const { id, mode } = useLocalSearchParams<{ id: string; mode?: string }>();
  const plan = usePlan();
  const watch = useWatch();
  const router = useRouter();
  const swap = mode === 'swap';
  const vm = plan.shown;
  const s = vm ? findSession(vm, id) : null;
  if (!vm || !s) return null;
  return (
    <View testID="move-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">{`${swap ? 'Swap' : 'Move'} ${s.title}`}</Text>
      <Text variant="t12" tone="muted">{swap ? `Any change to ${onWhat().replace('your ', 'the ')} is confirmed first.` : `${onWhat().replace(/^y/, 'Y')} follows. You can undo it.`}</Text>
      <View style={{ gap: 8 }}>
        {moveTargets(vm, id).map((t) => {
          const there = vm.weeks.flatMap((w) => w.days).find((d) => d.date === t.date)?.sessions.find((x) => canMove(x, vm.today));
          const label = swap && there ? `${t.label} · ${there.title}` : t.label;
          return (
            <Button key={t.date} label={label} disabled={t.disabled || (swap && !there)}
              onPress={() => {
                if (swap && there) {
                  const p = swapProposal(vm, s, there);
                  watch.stage(p);
                  router.back();
                  router.push({ pathname: '/plan/new-week', params: { id: p.id } });
                } else {
                  plan.move(id, t.date);
                  router.dismissTo('/plan');
                }
              }} />
          );
        })}
      </View>
      <Button label="Cancel" onPress={() => router.back()} />
    </View>
  );
}
