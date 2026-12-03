// Buttons (design brief): primary is the one accent fill of a screen or sheet (48 high, radius 12,
// dark label); secondary is a 1 px muted outline (radius 12); danger is the red fill, for a
// destructive action that cannot be undone ("Clear conversation", "Clear memory") or removes
// something ("Remove from watch"), never a primary. A screen has at most one fill, of either kind.
// All are at least 44 pt / 48 dp tall. A screen behind an open sheet passes brand={false}
// (the prop means "has its fill").
import { Platform, Pressable, type PressableProps, type ViewStyle } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { Icon, type IconName } from './Icon';
import { Text } from './Text';

export const MIN_TOUCH = Platform.OS === 'android' ? 48 : layout.minTouch;
/** The button's height and corner (the design brief: 48 high, radius 12). */
export const BUTTON_HEIGHT = layout.buttonHeight;
export const BUTTON_RADIUS = layout.controlRadius;
export const PRESSED_SCALE = 0.97;

export function Button({ label, kind = 'secondary', brand = true, full = false, small = false, icon, style, ...rest }: Omit<PressableProps, 'style'> & {
  label: string;
  kind?: 'primary' | 'danger' | 'secondary';
  /** false while a sheet is open over this screen: the primary or danger button loses its fill. */
  brand?: boolean;
  full?: boolean;
  /** Shorter sideways padding, for a row of choices; still a full-height target. */
  small?: boolean;
  /** A symbol before the words, as decoration: the words say what it does. */
  icon?: IconName;
  style?: ViewStyle;
}) {
  const { colors } = useTheme();
  // A button that can't be pressed doesn't look like a primary: no fill, dimmed.
  const off = !!rest.disabled;
  // The danger fill: the red, kept for destructive actions only.
  const filled = kind === 'danger' && brand && !off;
  // The primary: the accent fill behind its dark label.
  const primary = kind === 'primary' && brand && !off;
  return (
    <Pressable
      accessibilityRole="button"
      testID={`button-${label}`}
      style={({ pressed }) => [{
        minHeight: BUTTON_HEIGHT, paddingHorizontal: small ? 14 : 18, borderRadius: BUTTON_RADIUS,
        alignItems: 'center', justifyContent: 'center',
        flexDirection: 'row', gap: 6,
        borderWidth: 1, borderColor: filled ? colors.dangerFill : primary ? colors.accent : colors.muted,
        backgroundColor: filled ? colors.dangerFill : primary ? colors.accent : 'transparent',
        opacity: off ? 0.4 : pressed && !primary ? 0.75 : 1, flexGrow: full ? 1 : 0, flexBasis: full ? 0 : 'auto',
        // The primary's pressed state is a small shrink, not a fade: a fade blends the label into the fill.
        ...(primary && pressed ? { transform: [{ scale: PRESSED_SCALE }] } : null),
      }, style]}
      {...rest}
    >
      {icon ? <Icon name={icon} tone={filled ? 'onDanger' : primary ? 'onAccent' : 'text'} /> : null}
      <Text variant="t15" weight="semibold" tone={filled ? 'onDanger' : primary ? 'onAccent' : 'text'}
        style={{ textAlign: 'center' }}>{label}</Text>
    </Pressable>
  );
}
