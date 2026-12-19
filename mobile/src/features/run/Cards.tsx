// The run's status lines (Dec 19), words from the server, drawn as small lines under the verdict rather
// than cards of their own: what the run counts for ("Counts as done" with a green check, the next session
// in its line; a run that is part of a session or off the plan is a plain line with no check), and an easy
// run run harder than planned (an amber mark and the server's words, never red).
import { View } from 'react-native';

import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import type { Effect } from './model';

function Line({ testID, mark, head, sub }: { testID: string; mark: React.ReactNode; head: string; sub: string }) {
  return (
    <View testID={testID} style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-start' }}>
      <View style={{ width: 16, paddingTop: 1 }}>{mark}</View>
      <Text variant="t12" tone="text2" numeric style={{ flex: 1 }} accessibilityLabel={`${head}. ${sub}`}>
        <Text variant="t12" weight="semibold">{head}</Text>{sub ? ` · ${sub}` : ''}
      </Text>
    </View>
  );
}

/** Not a button: the line says what the run counts for and opens nothing. */
export function EffectLine({ effect, done }: { effect: Effect; done: boolean }) {
  return (
    <Line testID="effect" head={effect.head} sub={effect.sub}
      mark={done ? <View testID="effect-tick"><Mark mark="check" tone="good" /></View> : null} />
  );
}

export function EasyCheckLine({ card }: { card: { head: string; sub: string } }) {
  return <Line testID="easy-check" head={card.head} sub={card.sub} mark={<Mark mark="bang" tone="warn" />} />;
}
