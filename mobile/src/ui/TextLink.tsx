// The text link (design brief): 15 semibold words in the text colour and a 16 pt muted chevron, at least
// 44 tall ("See next week", "Month recap · November", "Open week 5"). Not a primary: never accent.
// size 12 is the small link at the end of a section label ("See all 5"), still a 44 pt target.
import { Pressable, type ViewStyle } from 'react-native';

import { MIN_TOUCH } from './Button';
import { Icon } from './Icon';
import { Text } from './Text';

export function TextLink({ label, onPress, chevron = true, size = 15, testID, hint, style, disabled = false }: {
  label: string;
  onPress: () => void;
  chevron?: boolean;
  size?: 15 | 12;
  testID?: string;
  hint?: string;
  style?: ViewStyle;
  disabled?: boolean;
}) {
  return (
    <Pressable testID={testID ?? `link-${label}`} onPress={onPress} disabled={disabled}
      accessibilityRole="button" accessibilityLabel={label} accessibilityHint={hint} accessibilityState={disabled ? { disabled } : undefined}
      style={({ pressed }) => [{ flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: MIN_TOUCH, alignSelf: 'flex-start',
        opacity: disabled ? 0.4 : pressed ? 0.6 : 1 }, style]}>
      <Text variant={size === 15 ? 't15' : 't12'} weight="semibold" numeric style={{ fontWeight: '600', flexShrink: 1 }}>{label}</Text>
      {chevron ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
    </Pressable>
  );
}
