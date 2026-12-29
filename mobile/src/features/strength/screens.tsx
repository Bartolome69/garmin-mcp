// The strength screens that open inside a tab (a saved workout, an exercise's history), the same in Today, Plan and
// Progress: each tab's route file only says which one it is in, so Back returns to where the runner was.
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';

import { localToday } from '../../data/today';
import { Screen } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { ConfirmDialog, useDialog } from '../../ui/ConfirmDialog';
import { HistoryView } from './HistoryView';
import { EditSavedView, SavedView, WatchWorkoutView } from './SavedView';
import { useStrength } from './StrengthProvider';
import { tabNow, type StrengthTab } from './tabNow';
import { useRecordings } from './useRecordings';
import { addingTo, fromPlan, loggedDuring, recordingFor, type WatchActivity } from './watch';

/** A strength session from the watch: the workout logged here at the same time when there is one, else what the watch has. */
export function WatchWorkoutScreen({ of: a }: { of: WatchActivity }) {
  const router = useRouter();
  const { ready, saved, active, unit, settings, open } = useStrength();
  if (!ready) return null;
  const log = loggedDuring(a.strength, saved), today = localToday();
  if (log) return <SavedWorkout id={log.id} tab={tabNow()} />;
  return (
    <WatchWorkoutView of={a} today={today} unit={unit} ready={!!a.strength.plan && fromPlan(a, saved)} busy={!!active}
      onAdd={() => { open(addingTo(a, saved, { today, defaultRest: settings.defaultRest })); router.push('/strength'); }} />
  );
}

export function SavedWorkoutScreen({ tab }: { tab: StrengthTab }) {
  const { id } = useLocalSearchParams<{ id: string }>();
  return <SavedWorkout id={id ?? ''} tab={tab} />;
}

function SavedWorkout({ id, tab }: { id: string; tab: StrengthTab }) {
  const router = useRouter();
  const { ready, saved, active, unit, repeat, update, remove, waiting, cutOff } = useStrength();
  const [editing, setEditing] = useState(false);
  const { ask, dialog, close } = useDialog();
  const w = saved.find((x) => x.id === id);
  const day = useRecordings(w?.date ?? null);
  if (!ready) return null;
  if (!w) return <Screen testID="saved-missing"><Text variant="t15" tone="muted">This workout isn’t in your log any more.</Text></Screen>;
  if (editing) {
    return (
      <>
        <Stack.Screen options={{ title: '' }} />
        <EditSavedView w={w} unit={unit} onSave={(next) => { update(next); setEditing(false); }} onDelete={() => ask({
          title: 'Delete this workout?', message: 'It goes from your workouts and your exercise history, on every device. It can’t be undone.',
          buttons: [{ text: 'Keep it', style: 'cancel' }, { text: 'Delete workout', style: 'destructive', onPress: () => { remove(w.id); router.back(); } }],
        })} />
        {dialog ? <ConfirmDialog spec={dialog} onClose={close} /> : null}
      </>
    );
  }
  return (
    <SavedView w={w} unit={unit} waiting={cutOff && waiting(w.id)} watch={recordingFor(w, day)} onEdit={() => setEditing(true)} repeatLabel={active ? 'Resume workout' : 'Repeat'} onRepeat={() => { if (!active) repeat(w); router.push('/strength'); }}
      onOpenExercise={(key) => router.push({ pathname: `/${tab}/exercise`, params: { key } })} />
  );
}

export function ExerciseHistoryScreen({ tab }: { tab: StrengthTab }) {
  const router = useRouter();
  const { key } = useLocalSearchParams<{ key: string }>();
  const { ready, saved, unit } = useStrength();
  if (!ready) return null;
  return <HistoryView saved={saved} of={key ?? ''} unit={unit} onOpen={(id) => router.push({ pathname: `/${tab}/strength/[id]`, params: { id } })} />;
}
