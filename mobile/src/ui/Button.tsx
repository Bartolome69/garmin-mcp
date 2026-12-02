// Buttons (build prompt, sections 2 and 3): accent is the one primary action of a screen
// or sheet, the orange fill with its dark (light mode: white) label; a screen has at most
// one fill, of either kind. danger is the brand red fill and the only red on a screen: it is
// for a destructive action that cannot be undone ("Clear conversation", "Clear memory") or
// removes something ("Remove from watch"), never a primary. tonal is a quiet neutral fill for
// a suggested action that isn't the screen's primary ("Make it easier", the small "Share");
// secondary is a 1px muted outline (at least 3:1). All are at least 44 pt / 48 dp tall. A screen
// behind an open sheet passes brand={false} (the prop means "has its fill").
import { Platform, Pressable, type PressableProps, type ViewStyle } from 'react-native';

import { useTheme } from '../theme/ThemeProvider';
import { Icon, type IconName } from './Icon';
import { Text } from './Text';

export const MIN_TOUCH = Platform.OS === 'android' ? 48 : 44;
/** The accent button's height and corner (the design reference: 48 high, radius 12). */
export const ACCENT_HEIGHT = 48;
export const ACCENT_RADIUS = 12;
export const PRESSED_SCALE = 0.97;

export function Button({ label, kind = 'secondary', shape, brand = true, full = false, small = false, icon, style, ...rest }: Omit<PressableProps, 'style'> & {
  label: string;
  kind?: 'accent' | 'danger' | 'secondary' | 'tonal';
  /** 'rect' is the reference's button (radius 12); the default is the pill. An accent button is always a rect. */
  shape?: 'pill' | 'rect';
  /** false while a sheet is open over this screen: the accent or danger button loses its fill. */
  brand?: boolean;
  full?: boolean;
  /** Shorter sideways padding and a smaller label, for a row of choices; still a full-height target. */
  small?: boolean;
  /** A symbol before the words, as decoration: the words say what it does. */
  icon?: IconName;
  style?: ViewStyle;
}) {
  const { colors } = useTheme();
  // A button that can't be pressed doesn't look like a primary: no fill, dimmed.
  const off = !!rest.disabled;
  // The danger fill: the brand red, kept for destructive actions only.
  const filled = kind === 'danger' && brand && !off;
  // The accent: the orange fill behind its dark (light mode: white) label, the same contrast pressed.
  const accent = kind === 'accent' && brand && !off;
  // Tonal: the button grey behind the text colour, with the same muted outline as a secondary
  // (the fill alone is under 3:1 on a card). Never brand.
  const tonal = kind === 'tonal' && !off;
  const rect = shape === 'rect' || kind === 'accent';
  return (
    <Pressable
      accessibilityRole="button"
      testID={`button-${label}`}
      style={({ pressed }) => [{
        minHeight: rect ? Math.max(ACCENT_HEIGHT, MIN_TOUCH) : MIN_TOUCH, paddingHorizontal: small ? 14 : 18, borderRadius: rect ? ACCENT_RADIUS : 999,
        alignItems: 'center', justifyContent: 'center',
        flexDirection: 'row', gap: 6,
        borderWidth: 1, borderColor: filled ? colors.brand : accent ? colors.accent : colors.muted,
        backgroundColor: filled ? colors.brand : accent ? colors.accent : tonal ? colors.button : 'transparent',
        opacity: off ? 0.4 : pressed && !accent ? 0.75 : 1, flexGrow: full ? 1 : 0, flexBasis: full ? 0 : 'auto',
        // The accent's pressed state is a small shrink, not a fade: a fade blends the label into the fill and drops light mode under 4.5:1.
        ...(accent && pressed ? { transform: [{ scale: PRESSED_SCALE }] } : null),
      }, style]}
      {...rest}
    >
      {icon ? <Icon name={icon} tone={filled ? 'onBrand' : accent ? 'onAccent' : 'text'} /> : null}
      <Text variant={small ? 'subhead' : 'headline'} tone={filled ? 'onBrand' : accent ? 'onAccent' : 'text'}
        style={{ textAlign: 'center', fontWeight: '600' }}>{label}</Text>
    </Pressable>
  );
}
