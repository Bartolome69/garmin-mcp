// Grouped rows, as in You and Connections: the one card (surface, radius 12, 1 px line border) with
// line dividers between rows, a section label above it marked as a header. A row that opens another screen has a chevron
// (build prompt, section 3: chevrons only on rows that open another screen).
import type { ReactNode } from 'react';
import { Pressable, View } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { Icon } from './Icon';
import { NativeSwitch } from './NativeSwitch';
import { Text } from './Text';

export function SectionTitle({ children, testID }: { children: string; testID?: string }) {
  return <Text testID={testID} variant="label" tone="muted" accessibilityRole="header" style={{ marginTop: 4, paddingHorizontal: 4 }}>{children}</Text>;
}

export function ListGroup({ children, testID }: { children: ReactNode; testID?: string }) {
  const { colors } = useTheme();
  const items = (Array.isArray(children) ? children.flat() : [children]).filter(Boolean);
  return (
    <View testID={testID} style={{ borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, overflow: 'hidden' }}>
      {items.map((c, i) => <View key={i} style={{ borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>{c}</View>)}
    </View>
  );
}

/**
 * A row with a switch. The whole row is the control (role switch, its name and on/off
 * state, at least 56 tall): the native switch alone is 31 pt tall on iOS. The platform's
 * own switch is drawn at its end (ui/NativeSwitch.tsx) and only shows the state: it takes
 * no touches, so a tap anywhere on the row, the switch included, toggles once, and it is
 * hidden from screen readers (the row says it).
 */
export function SwitchRow({ title, sub, label, value, onChange, testID, disabled = false, minHeight = 56 }: {
  title: string; sub?: string;
  /** What a screen reader says, when not the title and the line under it. */
  label?: string;
  value: boolean; onChange: (on: boolean) => void; testID: string; disabled?: boolean; minHeight?: number;
}) {
  return (
    <Pressable testID={`${testID}-row`} onPress={() => onChange(!value)} disabled={disabled}
      accessibilityRole="switch" accessibilityLabel={label ?? (sub ? `${title}. ${sub}` : title)}
      accessibilityState={{ checked: value, disabled }}
      style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight, paddingVertical: 10, paddingHorizontal: 16 }}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text variant="t15">{title}</Text>
        {sub ? <Text variant="t12" tone="muted">{sub}</Text> : null}
      </View>
      <View pointerEvents="none" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        <NativeSwitch testID={testID} value={value} disabled={disabled} />
      </View>
    </Pressable>
  );
}

/** One row: a title, an optional line under it, something on the right; pressable when it does something. */
export function ListRow({ title, sub, value, right, onPress, chevron = false, testID }: {
  title: string; sub?: string; value?: string; right?: ReactNode; onPress?: () => void; chevron?: boolean; testID?: string;
}) {
  const { derived } = useTheme();
  const body = (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56, paddingVertical: 10, paddingHorizontal: 16 }}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text variant="t15">{title}</Text>
        {sub ? <Text variant="t12" tone="muted">{sub}</Text> : null}
      </View>
      {value ? <Text variant="t15" tone="text2" numeric style={{ flexShrink: 1, textAlign: 'right' }}>{value}</Text> : null}
      {right}
      {chevron ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
    </View>
  );
  const label = [title, value, sub].filter(Boolean).join(', ');
  return onPress
    ? <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={label} onPress={onPress}
        style={({ pressed }) => ({ backgroundColor: pressed ? derived.pressed : 'transparent' })}>{body}</Pressable>
    : <View testID={testID} accessible={!right} accessibilityLabel={right ? undefined : label}>{body}</View>;
}
