// The run's closing cards (design brief), words from the server: what it counts for ("Counts as
// done" with a green check disc, the next session in its line; a run that is part of a session or
// off the plan is a plain note with no check), and an easy run run harder than planned (an amber
// mark and the server's words, never red).
import { View } from 'react-native';

import { Card } from '../../ui/Card';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import type { Effect } from './model';

/** Not a button: the card says what the run counts for and opens nothing. */
export function EffectCard({ effect, done }: { effect: Effect; done: boolean }) {
  return (
    <Card testID="effect" style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
      {done ? <View testID="effect-tick"><Mark mark="check" tone="good" size={28} /></View> : null}
      <View accessible accessibilityLabel={`${effect.head}. ${effect.sub}`} style={{ flex: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold">{effect.head}</Text>
        <Text variant="t12" tone="text2" numeric>{effect.sub}</Text>
      </View>
    </Card>
  );
}

export function EasyCheck({ card }: { card: { head: string; sub: string } }) {
  return (
    <Card testID="easy-check" style={{ flexDirection: 'row', gap: 12, alignItems: 'flex-start' }}>
      <View style={{ paddingTop: 3 }}><Mark mark="bang" tone="warn" /></View>
      <View accessible accessibilityLabel={`${card.head}. ${card.sub}`} style={{ flex: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold">{card.head}</Text>
        <Text variant="t12" tone="text2" numeric>{card.sub}</Text>
      </View>
    </Card>
  );
}
