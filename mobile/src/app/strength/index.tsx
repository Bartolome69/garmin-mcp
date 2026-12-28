// The workout in progress, full screen. With none (a stale link, or it was discarded) it closes.
import { Redirect, useIsFocused, useRouter } from 'expo-router';
import { useMemo } from 'react';

import { ActiveView, type ActiveActions } from '../../features/strength/ActiveView';
import { useKeepAwake } from '../../features/strength/keepAwake';
import { allSets, isDone } from '../../features/strength/model';
import { useOffline } from '../../features/strength/offline';
import { useStrength } from '../../features/strength/StrengthProvider';

export default function WorkoutScreen() {
  const router = useRouter();
  const { ready, active, saved, settings, unit, unsaved, change } = useStrength();
  const offline = useOffline();
  const focused = useIsFocused();
  useKeepAwake(!!active && settings.keepAwake);
  const actions = useMemo<ActiveActions>(() => ({
    change,
    minimise: () => (router.canDismiss() ? router.dismissAll() : router.replace('/today')),
    options: () => router.push('/strength/options'),
    exercise: (id) => router.push({ pathname: '/strength/exercise', params: { id } }),
    equipment: (id) => router.push({ pathname: '/strength/exercise', params: { id, step: 'kit' } }),
    add: () => router.push('/strength/add'),
    finish: () => router.push('/strength/finish'),
  }), [router, change]);
  if (!ready) return null;
  if (!active) return <Redirect href="/today" />;
  const sets = allSets(active);
  const finish = () => (sets.length && sets.every(isDone) ? actions.finish() : router.push('/strength/unticked'));
  return <ActiveView w={active} saved={saved} unit={unit} step={settings.step[unit]} offline={offline} unsaved={unsaved} brand={focused} actions={{ ...actions, finish }} />;
}
