// A ghost icon button: no label, no fill, no border at rest, in the quiet text colour. For an action that
// must not compete with a screen's primary (Today's share). The whole MIN_TOUCH square is the target;
// pressed, it takes the sunken tile behind the glyph. Never brand, never accent.
import { Pressable, type ViewStyle } from 'react-native';

import { useTheme } from '../theme/ThemeProvider';
import { MIN_TOUCH } from './Button';
import { Icon, type IconName } from './Icon';

export function IconButton({ icon, label, onPress, testID, style }: {
  icon: IconName;
  /** What a screen reader says: there is no visible label. */
  label: string;
  onPress: () => void;
  testID?: string;
  style?: ViewStyle;
}) {
  const { derived } = useTheme();
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} testID={testID} onPress={onPress}
      style={({ pressed }) => [{
        minWidth: MIN_TOUCH, minHeight: MIN_TOUCH, borderRadius: MIN_TOUCH / 2, alignItems: 'center', justifyContent: 'center',
        backgroundColor: pressed ? derived.pressed : 'transparent',
      }, style]}>
      <Icon name={icon} context="toolbar" tone="text2" />
    </Pressable>
  );
}
