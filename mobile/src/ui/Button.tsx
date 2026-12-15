// Buttons (design system): one shape, the 44 pill. primary is the red pill, the one main action of a screen or sheet
// ("Ask the coach"), white words; inverse is the ink pill with ground words, for the other main actions ("See the
// session", "Send"); secondary is a 1 px outline in the button grey; danger is the destructive fill, for an action that
// cannot be undone ("Clear conversation", "Clear memory") or removes something ("Remove from watch"), never a primary.
// A screen has at most one red pill.
// All are at least 44 pt / 48 dp tall. A screen behind an open sheet passes brand={false}
// (the prop means "has its fill").
import { Platform, Pressable, type PressableProps, type ViewStyle } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { Icon, type IconName } from './Icon';
import { Text } from './Text';

export const MIN_TOUCH = Platform.OS === 'android' ? 48 : layout.minTouch;
/** The button's height and corner (the design system: the 44 pill; its 48 tall variant on Android, where a target is 48 dp). */
export const BUTTON_HEIGHT = Platform.OS === 'android' ? layout.buttonHeightTall : layout.buttonHeight;
export const BUTTON_RADIUS = layout.controlRadius;
export const PRESSED_SCALE = 0.97;

export function Button({ label, kind = 'secondary', brand = true, full = false, small = false, icon, style, ...rest }: Omit<PressableProps, 'style'> & {
  label: string;
  kind?: 'primary' | 'inverse' | 'danger' | 'secondary';
  /** false while a sheet is open over this screen: the primary, inverse or danger button loses its fill. */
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
  // The primary: the red fill behind its white label.
  const primary = kind === 'primary' && brand && !off;
  // The inverse: the ink fill behind ground words.
  const inverse = kind === 'inverse' && brand && !off;
  const fill = filled ? colors.dangerFill : primary ? colors.accent : inverse ? colors.text : 'transparent';
  const words = filled ? 'onDanger' : primary ? 'onAccent' : inverse ? 'bg' : 'text';
  return (
    <Pressable
      accessibilityRole="button"
      testID={`button-${label}`}
      style={({ pressed }) => [{
        minHeight: BUTTON_HEIGHT, paddingHorizontal: small ? 14 : 18, borderRadius: BUTTON_RADIUS,
        alignItems: 'center', justifyContent: 'center',
        flexDirection: 'row', gap: 6,
        borderWidth: 1, borderColor: fill === 'transparent' ? colors.button : fill,
        backgroundColor: fill,
        opacity: off ? 0.4 : pressed && fill === 'transparent' ? 0.75 : 1, flexGrow: full ? 1 : 0, flexBasis: full ? 0 : 'auto',
        // A filled pill's pressed state is a small shrink, not a fade: a fade blends the label into the fill.
        ...(fill !== 'transparent' && pressed ? { transform: [{ scale: PRESSED_SCALE }] } : null),
      }, style]}
      {...rest}
    >
      {icon ? <Icon name={icon} tone={words} /> : null}
      <Text variant="t15" weight="semibold" tone={words}
        style={{ textAlign: 'center' }}>{label}</Text>
    </Pressable>
  );
}
