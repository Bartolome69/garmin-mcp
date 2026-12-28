// Plan's "New workout" (design WS06): log a strength workout, do a recent one again, or build a run for the watch.
import { View } from 'react-native';

import { Button } from '../../ui/Button';
import { Text } from '../../ui/Text';
import { CardOf, Sheet } from './Menus';
import { savedLine, type Workout } from './model';
import { OpenRow } from './parts';

export function NewWorkoutSheet({ recent, active, onStart, onRepeat, onRun, onClose }: {
  recent: Workout[];
  /** One is open already: the sheet goes back to it rather than offering a second. */
  active: Workout | null;
  onStart: () => void; onRepeat: (w: Workout) => void; onRun: () => void; onClose: () => void;
}) {
  // The latest of each name: the same workout three weeks running is one to repeat.
  const seen = new Set<string>();
  const once = recent.filter((w) => w.exercises.length && !seen.has(w.title) && seen.add(w.title)).slice(0, 3);
  return (
    <Sheet testID="new-workout">
      <Text variant="t20" accessibilityRole="header">New workout</Text>
      <Text variant="label" accessibilityRole="header">Strength</Text>
      <CardOf>
        {active ? <OpenRow first title="Resume workout" sub={active.title} onPress={onStart} testID="new-strength" />
          : <OpenRow first title="Log a strength workout" sub="Start empty and add exercises as you go" onPress={onStart} testID="new-strength" />}
      </CardOf>
      {once.length && !active ? (
        <CardOf>
          <View style={{ paddingTop: 12 }}><Text variant="t12" tone="muted">Repeat a recent one</Text></View>
          {once.map((w, i) => <OpenRow key={w.id} first={!i} testID={`repeat-${w.id}`} title={w.title} sub={savedLine(w)} onPress={() => onRepeat(w)} />)}
        </CardOf>
      ) : null}
      <Text variant="label" accessibilityRole="header">Run</Text>
      <CardOf><OpenRow first title="Build a run" sub="Describe it and send it to your watch" onPress={onRun} testID="new-run" /></CardOf>
      <Button label="Cancel" onPress={onClose} />
    </Sheet>
  );
}
