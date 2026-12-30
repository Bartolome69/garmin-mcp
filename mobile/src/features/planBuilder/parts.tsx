// The pieces the plan builder's steps are made of: the step's frame, a choice, a day, a caution, a number to adjust.
import type { ReactNode } from 'react';
import { Pressable, ScrollView, View } from 'react-native';

import { unitText } from '../../domain/units';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { useScreenInsets } from '../../ui/safeArea';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { STEP_COUNT } from './model';

/** Seven thin bars, filled up to this step. */
function Steps({ n }: { n: number }) {
  const { colors } = useTheme();
  return (
    <View testID="build-steps" accessible accessibilityRole="progressbar" accessibilityLabel={`Step ${n} of ${STEP_COUNT}`}
      accessibilityValue={{ min: 1, max: STEP_COUNT, now: n }} style={{ flexDirection: 'row', gap: 4 }}>
      {Array.from({ length: STEP_COUNT }, (_, k) => (
        <View key={k} style={{ flex: 1, height: 4, borderRadius: 2, backgroundColor: k < n ? colors.text : colors.line }} />
      ))}
    </View>
  );
}

export function StepFrame({ n, title, sub, children, footer, testID }: {
  n?: number | null; title: string; sub?: string; children?: ReactNode; footer?: ReactNode; testID: string;
}) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  return (
    <View testID={testID} style={{ flex: 1, backgroundColor: colors.bg }}>
      <ScrollView contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" style={{ flex: 1 }}
        contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 8, paddingBottom: 20, gap: layout.cardGap }}>
        {n ? <Steps n={n} /> : null}
        <View style={{ gap: 4, marginTop: 8 }}>
          <Text variant="t28" accessibilityRole="header" maxFontSizeMultiplier={1.5}>{title}</Text>
          {sub ? <Text variant="t15" tone="muted">{sub}</Text> : null}
        </View>
        {children}
      </ScrollView>
      {footer ? (
        <View style={{ borderTopWidth: 1, borderTopColor: colors.line }}>
          <View style={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 12, paddingBottom: Math.max(28, insets.bottom + 12), gap: 8 }}>{footer}</View>
        </View>
      ) : null}
    </View>
  );
}

/** A sheet's body: its title, then what it holds, scrolling when it's longer than the sheet. */
export function SheetFrame({ title, sub, children, testID }: { title: string; sub?: string; children: ReactNode; testID: string }) {
  const insets = useScreenInsets();
  return (
    <ScrollView testID={testID} keyboardShouldPersistTaps="handled" contentContainerStyle={{ padding: 20, paddingBottom: 28 + insets.bottom, gap: 16 }}>
      <View style={{ gap: 4 }}>
        <Text variant="t20" accessibilityRole="header">{title}</Text>
        {sub ? <Text variant="t15" tone="muted">{sub}</Text> : null}
      </View>
      {children}
    </ScrollView>
  );
}

/** A name above a group, with a quieter word at its end. */
export function GroupHead({ title, note }: { title: string; note?: string }) {
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 12 }}>
      <Text variant="t15" weight="semibold" accessibilityRole="header">{title}</Text>
      {note ? <Text variant="t12" tone="muted" style={{ flexShrink: 1 }}>{note}</Text> : null}
    </View>
  );
}

/** One of several answers, only one of which can be on. */
export function Choice({ title, sub, tag, note, foot, on, disabled = false, onPress, testID, right }: {
  title: string; sub?: string;
  /** A word beside the title ("Suggested"). */
  tag?: string;
  /** Why it can't be picked, or why it was. */
  note?: string; foot?: string;
  on: boolean; disabled?: boolean; onPress: () => void; testID: string; right?: ReactNode;
}) {
  const { colors } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole="radio" accessibilityState={{ selected: on, disabled }} disabled={disabled}
      accessibilityLabel={unitText([tag ? `${title}, ${tag.toLowerCase()}` : title, sub, foot, note].filter(Boolean).join('. ').replace(/\.\./g, '.'))} onPress={onPress}
      style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 64, padding: layout.cardPadding, borderRadius: layout.cardRadius,
        borderWidth: layout.cardBorder, borderColor: on ? colors.text : colors.line, backgroundColor: colors.surface, opacity: pressed ? 0.75 : 1 })}>
      <View style={{ width: 22, height: 22, borderRadius: 11, borderWidth: 2, borderColor: on ? colors.text : disabled ? colors.line : colors.muted,
        backgroundColor: on ? colors.text : 'transparent', alignItems: 'center', justifyContent: 'center' }}>
        {on ? <Icon name="check" size={12} tone="bg" /> : null}
      </View>
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 8 }}>
          <Text variant="t15" weight="semibold" tone={disabled ? 'muted' : 'text'}>{title}</Text>
          {tag ? <Text variant="label" tone="good">{tag}</Text> : null}
        </View>
        {sub ? <Text variant="t12" tone="muted">{sub}</Text> : null}
        {foot ? <Text variant="t12" tone="muted">{foot}</Text> : null}
        {note ? <Text variant="t12" tone="text2">{note}</Text> : null}
      </View>
      {right}
    </Pressable>
  );
}

/** A small choice in a row of them: a goal time, a race's priority. */
export function Pill({ label, spoken, on, onPress, testID, role = 'radio' }: {
  label: string; spoken?: string; on: boolean; onPress: () => void; testID: string; role?: 'radio' | 'checkbox';
}) {
  const { colors } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole={role} accessibilityLabel={spoken ?? label} accessibilityState={role === 'radio' ? { selected: on } : { checked: on }} onPress={onPress}
      style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, justifyContent: 'center' }}>
      <View style={{ minHeight: 36, minWidth: 36, alignItems: 'center', justifyContent: 'center', paddingHorizontal: label.length > 1 ? 14 : 0, borderRadius: layout.pillRadius,
        borderWidth: 1, borderColor: on ? colors.text : colors.button, backgroundColor: on ? colors.text : 'transparent' }}>
        <Text variant="t15" weight="semibold" tone={on ? 'bg' : 'text'} style={{ textAlign: 'center' }}>{label}</Text>
      </View>
    </Pressable>
  );
}

/** The seven days, as a row of toggles that wraps at large text sizes. */
export function DayRow({ isOn, isOff, spoken, onPress, role, testID }: {
  isOn: (d: number) => boolean; isOff?: (d: number) => boolean; spoken: (day: string) => string; onPress: (d: number) => void; role: 'radio' | 'checkbox'; testID: string;
}) {
  const { colors } = useTheme();
  return (
    <View testID={testID} accessibilityRole={role === 'radio' ? 'radiogroup' : undefined} style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
      {['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'].map((l, d) => {
        const on = isOn(d), off = !!isOff?.(d);
        return (
          <Pressable key={l} testID={`${testID}-${d}`} accessibilityRole={role} accessibilityLabel={spoken(l)} disabled={off}
            accessibilityState={role === 'radio' ? { selected: on, disabled: off } : { checked: on, disabled: off }} onPress={() => onPress(d)}
            style={{ flexGrow: 1, flexBasis: 0, minWidth: MIN_TOUCH, minHeight: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', borderRadius: layout.nestedRadius,
              borderWidth: 1, borderColor: on ? colors.text : colors.line, backgroundColor: on ? colors.text : colors.surface, opacity: off ? 0.4 : 1 }}>
            <Text variant="t12" tone={on ? 'bg' : 'text'} maxFontSizeMultiplier={1.4}>{l}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

/** Something to know before going on: amber mark, plain words, and an action when there's one. */
export function Caution({ children, action, testID }: { children: string; action?: ReactNode; testID?: string }) {
  const { colors } = useTheme();
  return (
    <View testID={testID} style={{ gap: 10, padding: layout.cardPadding, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }}>
      <View accessible accessibilityLiveRegion="polite" accessibilityLabel={children} style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
        <Icon name="warning" tone="warn" />
        <Text variant="t15" tone="text2" own style={{ flex: 1 }}>{children}</Text>
      </View>
      {action}
    </View>
  );
}

/** A number with less and more either side of it. */
export function Stepper({ title, sub, value, onLess, onMore, testID }: { title: string; sub: string; value: string; onLess: () => void; onMore: () => void; testID: string }) {
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
      <View style={{ flexShrink: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold">{title}</Text>
        <Text variant="t12" tone="muted">{sub}</Text>
      </View>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <IconButton variant="round" icon="remove" label={`${title}, less`} onPress={onLess} testID={`${testID}-less`} />
        <Text testID={testID} variant="t20" numeric accessibilityLiveRegion="polite" style={{ minWidth: 76, textAlign: 'center' }}>{value}</Text>
        <IconButton variant="round" icon="add" label={`${title}, more`} onPress={onMore} testID={`${testID}-more`} />
      </View>
    </View>
  );
}
