// Icon buttons: no visible words, so a screen reader name is required. Never accent, never red.
//   - ghost (default): no fill, no border at rest, the whole MIN_TOUCH square is the target; pressed, a quiet tile.
//   - round: 44 pt circle with a 1 px line border, an 18 pt glyph (Week's previous / next week).
//   - small: the share icon (design brief: share is always a small icon button): 36 pt drawn, 18 pt glyph,
//     hit slop to MIN_TOUCH so the target is still 44 pt (48 dp on Android).
//   - share (Dec 7): the share icon on a card or a row. A 20 pt glyph in the whole MIN_TOUCH square, the muted colour
//     at rest and the accent while a finger is on it: the one icon button that shows the accent, and only while pressed.
import { Pressable, type ViewStyle } from 'react-native';

import { useTheme } from '../theme/ThemeProvider';
import { MIN_TOUCH } from './Button';
import { Icon, type IconName } from './Icon';

export const SMALL_ICON_BUTTON = 36;
export const ROUND_ICON_BUTTON = 44;
export const SHARE_GLYPH = 20;

export function IconButton({ icon, label, onPress, testID, style, variant = 'ghost', disabled = false, hint }: {
  icon: IconName;
  /** What a screen reader says: there is no visible label. */
  label: string;
  onPress: () => void;
  testID?: string;
  style?: ViewStyle;
  variant?: 'ghost' | 'round' | 'small' | 'share';
  disabled?: boolean;
  hint?: string;
}) {
  const { colors, derived } = useTheme();
  const side = variant === 'small' ? SMALL_ICON_BUTTON : variant === 'round' ? Math.max(ROUND_ICON_BUTTON, MIN_TOUCH) : MIN_TOUCH;
  const slop = variant === 'small' ? (MIN_TOUCH - SMALL_ICON_BUTTON) / 2 : undefined;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} accessibilityHint={hint} accessibilityState={disabled ? { disabled } : undefined}
      testID={testID} onPress={onPress} disabled={disabled || undefined} hitSlop={slop}
      style={({ pressed }) => [{
        minWidth: side, minHeight: side, borderRadius: side / 2, alignItems: 'center', justifyContent: 'center',
        backgroundColor: pressed ? derived.pressed : 'transparent',
      }, variant !== 'ghost' && { width: side, height: side }, variant === 'round' && { borderWidth: 1, borderColor: colors.line },
      disabled && { opacity: 0.4 }, style]}>
      {({ pressed }) => (variant === 'share'
        ? <Icon name={icon} context="toolbar" size={SHARE_GLYPH} tone={pressed ? 'accent' : 'muted'} />
        : <Icon name={icon} context="toolbar" size={variant === 'ghost' ? undefined : 18} tone={variant === 'ghost' ? 'text2' : 'text'} />)}
    </Pressable>
  );
}
