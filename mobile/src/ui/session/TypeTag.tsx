// The session-type tag (design brief): the type's word in its colour, 15 semibold (12 in a run's caps
// line), never the colour alone. Easy green, Quality orange (tempo and intervals), Long run blue,
// Strength purple, Race white with the 16 pt flag (the goal flag's colour), rest and other muted.
import { View } from 'react-native';

import type { SessionType } from '../../features/today/model';
import { Icon } from '../Icon';
import { Text } from '../Text';
import { TYPE_TOKEN, TYPE_WORDS } from './types';

export function TypeTag({ type, label, size = 15, caps = false, testID }: {
  type: SessionType;
  /** The word, when the server names the session more exactly ("Threshold", "Intervals"); else the type's own word. */
  label?: string;
  size?: 15 | 12;
  /** Drawn in capitals, letter-spaced, to sit at the end of a caps label line ("TUE 1 DEC · 07:10 · QUALITY"); still read as the word. */
  caps?: boolean;
  testID?: string;
}) {
  const word = label ?? TYPE_WORDS[type];
  return (
    <View testID={testID ?? `type-${type}`} accessible accessibilityRole="text" accessibilityLabel={word}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start', maxWidth: '100%' }}>
      {type === 'race' ? <Icon name="race" size={16} tone="race" /> : null}
      <Text variant={size === 15 ? 't15' : 't12'} weight="semibold" tone={TYPE_TOKEN[type]} style={[{ fontWeight: '600', flexShrink: 1 }, caps && { textTransform: 'uppercase', letterSpacing: 1 }]}>
        {word}
      </Text>
    </View>
  );
}
