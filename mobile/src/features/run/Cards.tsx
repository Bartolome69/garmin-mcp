// The run's closing cards: what it counts for ("Counts as done", and the next session), and the
// amber card for an easy run that was run harder than planned. Words from the server.
import { View } from 'react-native';

import { tones, type ToneName } from '../../theme/calm';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import type { Effect } from './model';

/** A tick in the session's colour when the run counts as done; a plain note when it is part of a session or off the plan. */
export function EffectCard({ effect, done, token }: { effect: Effect; done: boolean; token: ToneName }) {
  return (
    <Card testID="effect" style={{ flexDirection: 'row', gap: 12, alignItems: 'flex-start' }}>
      {done ? (
        <View testID="effect-tick" style={{ width: 28, height: 28, borderRadius: 14, alignItems: 'center', justifyContent: 'center', backgroundColor: tones[token] }}>
          <Icon name="check" tone="bg" />
        </View>
      ) : <View style={{ width: 28, alignItems: 'center', paddingTop: 2 }}><Icon name="info" tone="muted" /></View>}
      <View accessible accessibilityLabel={`${effect.head}. ${effect.sub}`} style={{ flex: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold">{effect.head}</Text>
        <Text variant="t15" tone="text2">{effect.sub}</Text>
      </View>
    </Card>
  );
}

export function EasyCheck({ card }: { card: { head: string; sub: string } }) {
  return (
    <Card testID="easy-check" style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
      <View style={{ paddingTop: 2 }}><Icon name="warning" tone="warn" /></View>
      <View accessible accessibilityLabel={`${card.head}. ${card.sub}`} style={{ flex: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold">{card.head}</Text>
        <Text variant="t15" tone="text2">{card.sub}</Text>
      </View>
    </Card>
  );
}
