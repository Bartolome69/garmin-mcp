// The run's closing cards: what it counts for ("Counts as done", and the next session), and the
// amber card for an easy run that was run harder than planned. Words from the server.
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import type { ColorName } from '../../theme/tokens';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import type { Effect } from './model';

/** A tick in the session's colour when the run counts as done; a plain note when it is part of a session or off the plan. */
export function EffectCard({ effect, done, token }: { effect: Effect; done: boolean; token: ColorName }) {
  const { colors } = useTheme();
  return (
    <Card testID="effect" style={{ flexDirection: 'row', gap: 12, alignItems: 'flex-start' }}>
      {done ? (
        <View testID="effect-tick" style={{ width: 28, height: 28, borderRadius: 14, alignItems: 'center', justifyContent: 'center', backgroundColor: colors[token as Exclude<ColorName, 'band'>] }}>
          <Icon name="check" tone="bg" />
        </View>
      ) : <View style={{ width: 28, alignItems: 'center', paddingTop: 2 }}><Icon name="info" tone="muted" /></View>}
      <View accessible accessibilityLabel={`${effect.head}. ${effect.sub}`} style={{ flex: 1, gap: 2 }}>
        <Text variant="headline">{effect.head}</Text>
        <Text variant="subhead" tone="text2">{effect.sub}</Text>
      </View>
    </Card>
  );
}

export function EasyCheck({ card }: { card: { head: string; sub: string } }) {
  return (
    <Card testID="easy-check" tone="warning" style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
      <View style={{ paddingTop: 2 }}><Icon name="warning" tone="warning" /></View>
      <View accessible accessibilityLabel={`${card.head}. ${card.sub}`} style={{ flex: 1, gap: 2 }}>
        <Text variant="headline">{card.head}</Text>
        <Text variant="subhead" tone="text2">{card.sub}</Text>
      </View>
    </Card>
  );
}
