// The one card (design system): surface, a 1 px line (hairline) border, radius 12, padding 14, no shadow, 12 between the
// things inside it; the screen puts 16 between cards. Three variants:
//   - plain: a box for what it holds;
//   - row: icon, words, chevron; the whole card is one button (at least 44 tall) that opens something;
//   - collapsible: a section label with a chevron toggle at its top right (the whole label row is the
//     button, accessibilityState.expanded); collapsed it shows what it holds (a headline and a small
//     chart), expanded it adds the detail.
import { useState, type ReactNode } from 'react';
import { Pressable, View, type ViewStyle } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { MIN_TOUCH } from './Button';
import { Icon } from './Icon';
import { Text } from './Text';

export const CARD_GAP = 12;

const box = (surface: string, line: string): ViewStyle => ({
  backgroundColor: surface, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: line,
  padding: layout.cardPadding, gap: CARD_GAP,
});

type Common = { children?: ReactNode; style?: ViewStyle; testID?: string };

export function Card(props: Common & {
  variant?: 'plain';
} | Common & {
  variant: 'row';
  /** What the card opens. */
  onPress: () => void;
  /** What a screen reader says (the words inside, with anything the marks mean). */
  label: string;
  /** A mark or icon before the words (decoration: the label says it). */
  icon?: ReactNode;
  hint?: string;
} | Common & {
  variant: 'collapsible';
  /** The section label at the top ("RACE ESTIMATE"), also the toggle's name. */
  label: string;
  /** Shown only while expanded, under what the card always holds. */
  detail?: ReactNode;
  /** Controlled; leave out to let the card keep its own state (from defaultExpanded). */
  expanded?: boolean;
  defaultExpanded?: boolean;
  onToggle?: (expanded: boolean) => void;
}) {
  const { colors, derived } = useTheme();
  const [own, setOwn] = useState(props.variant === 'collapsible' ? !!props.defaultExpanded : false);

  if (props.variant === 'row') {
    const { onPress, label, icon, hint, children, style, testID } = props;
    return (
      <Pressable testID={testID} onPress={onPress} accessibilityRole="button" accessibilityLabel={label} accessibilityHint={hint}
        style={[box(colors.surface, colors.line), { flexDirection: 'row', alignItems: 'center', minHeight: MIN_TOUCH }, style]}>
        {({ pressed }) => (
          <>
            {/* Pressed: the card takes text at 8% over its surface. */}
            {pressed ? <View pointerEvents="none" style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, borderRadius: layout.cardRadius, backgroundColor: derived.pressed }} /> : null}
            {icon}
            <View style={{ flex: 1, minWidth: 0, gap: 2 }}>{children}</View>
            <Icon name="chevronRight" size={16} tone="muted" />
          </>
        )}
      </Pressable>
    );
  }

  if (props.variant === 'collapsible') {
    const { label, detail, children, style, testID, onToggle } = props;
    const open = props.expanded ?? own;
    const toggle = () => { const next = !open; if (props.expanded === undefined) setOwn(next); onToggle?.(next); };
    return (
      <View testID={testID} style={[box(colors.surface, colors.line), style]}>
        <Pressable testID={testID ? `${testID}-toggle` : undefined} onPress={toggle}
          accessibilityRole="button" accessibilityLabel={label} accessibilityState={{ expanded: open }}
          accessibilityHint={open ? 'Shows less' : 'Shows more'}
          style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, minHeight: MIN_TOUCH, marginVertical: -(MIN_TOUCH - 16) / 2 }}>
          <Text variant="label" style={{ flexShrink: 1 }}>{label}</Text>
          <Icon name={open ? 'chevronUp' : 'chevronDown'} size={20} tone="muted" />
        </Pressable>
        {children}
        {open ? detail : null}
      </View>
    );
  }

  const { children, style, testID } = props;
  return <View testID={testID} style={[box(colors.surface, colors.line), style]}>{children}</View>;
}
