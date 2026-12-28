// The small pieces the strength screens share: an exercise's name with its equipment, a row that opens something, the
// three figures of a workout, a banner, and the card a question is asked on.
import { useContext, type ReactNode } from 'react';
import { Pressable, View } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';

import { mmss } from '../../domain/format';
import { layout, type ToneName } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon, type IconName } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { doneCount, type Movement, type Workout } from './model';

/** The real insets, for the full-screen workout, which has no system header or tab bar to keep it clear of the edges. */
export function useEdges(): { top: number; bottom: number } {
  const i = useContext(SafeAreaInsetsContext);
  return { top: i?.top ?? 0, bottom: i?.bottom ?? 0 };
}

/** "Goblet squat (dumbbell)", the equipment quieter. One text, so it wraps as one. */
export function ExerciseName({ of: m, variant = 't15', header = false }: { of: Pick<Movement, 'name' | 'equipment'>; variant?: 't15' | 't20' | 't34'; header?: boolean }) {
  return (
    <Text variant={variant} weight={variant === 't15' ? 'semibold' : undefined} own accessibilityRole={header ? 'header' : undefined} style={{ flexShrink: 1 }}>
      {m.name}
      {m.equipment ? <Text variant={variant === 't34' ? 't20' : 't15'} own tone="muted" style={{ fontWeight: '400' }}>{` (${m.equipment})`}</Text> : null}
    </Text>
  );
}

/** A row in a card of them: words, a quieter line under them, a value, a chevron. */
export function OpenRow({ icon, title, sub, value, tone = 'text', name, onPress, first = false, testID, chevron = true }: {
  icon?: IconName; title: string | ReactNode; sub?: string; value?: string; tone?: ToneName;
  /** What a screen reader says, when the title isn't plain words. */
  name?: string;
  onPress: () => void; first?: boolean; testID?: string; chevron?: boolean;
}) {
  const { colors } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={[name ?? (typeof title === 'string' ? title : ''), value, sub].filter(Boolean).join(', ')} onPress={onPress}
      style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH + 8, paddingVertical: 10,
        borderTopWidth: first ? 0 : 1, borderTopColor: colors.line, opacity: pressed ? 0.6 : 1 })}>
      {icon ? <Icon name={icon} tone={tone === 'text' ? 'text2' : tone} /> : null}
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        {typeof title === 'string' ? <Text variant="t15" own weight={sub ? 'semibold' : undefined} tone={tone}>{title}</Text> : title}
        {sub ? <Text variant="t12" own tone="text2" numeric>{sub}</Text> : null}
      </View>
      {value ? <Text variant="t15" tone="text2" numeric>{value}</Text> : null}
      {chevron ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
    </Pressable>
  );
}

/** Label over figure, side by side; under each other once the text is too large for that. */
export function Figures({ items, testID }: { items: { label: string; value: string }[]; testID?: string }) {
  return (
    <View testID={testID} style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 12, rowGap: 8 }}>
      {items.map((x) => (
        <View key={x.label} accessible accessibilityLabel={`${x.label}, ${x.value}`} style={{ flexGrow: 1, flexBasis: 84, gap: 2 }}>
          <Text variant="t12" tone="muted">{x.label}</Text>
          <Text variant="t20" numeric>{x.value}</Text>
        </View>
      ))}
    </View>
  );
}
export const workoutFigures = (w: Workout, seconds: number) => [
  { label: 'Time', value: mmss(seconds) }, { label: 'Sets', value: String(doneCount(w)) },
  { label: 'Exercises', value: String(w.exercises.filter((e) => e.sets.some((s) => s.doneAt != null)).length) },
];

export function Banner({ icon, children, testID }: { icon?: IconName; children: string; testID: string }) {
  const { colors } = useTheme();
  return (
    <View testID={testID} accessible accessibilityLabel={children} style={{ flexDirection: 'row', gap: 10, paddingVertical: 12, paddingHorizontal: layout.cardPadding,
      borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.sunken }}>
      {icon ? <Icon name={icon} tone="muted" /> : null}
      <Text variant="t15" tone="text2" style={{ flex: 1 }}>{children}</Text>
    </View>
  );
}

/** A question over a dimmed screen: a tap outside it is the safe answer. */
export function Question({ title, message, children, onDismiss, testID }: { title: string; message: string; children: ReactNode; onDismiss: () => void; testID: string }) {
  const { colors, derived } = useTheme();
  return (
    <View testID={testID} accessibilityViewIsModal style={{ flex: 1, justifyContent: 'center', padding: 20, backgroundColor: derived.scrim }}>
      {/* The dimmed screen: not a control of its own (the safe answer is a button too), so a screen reader never meets it. */}
      <View testID="question-outside" onStartShouldSetResponder={() => true} onResponderRelease={onDismiss} style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0 }} />
      <View style={{ ...READABLE, maxWidth: 420, gap: 12, padding: 20, borderRadius: 16, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }}>
        <Text variant="t20" accessibilityRole="header">{title}</Text>
        <Text variant="t15" own tone="text2">{message}</Text>
        <View style={{ gap: 8, marginTop: 4 }}>{children}</View>
      </View>
    </View>
  );
}

/** A plain pill whose words are red: a removal that isn't the main action of the screen it is on. */
export function RemoveButton({ label, onPress }: { label: string; onPress: () => void }) {
  const { colors } = useTheme();
  return (
    <Pressable accessibilityRole="button" testID={`button-${label}`} onPress={onPress}
      style={({ pressed }) => ({ minHeight: MIN_TOUCH, paddingHorizontal: 18, borderRadius: layout.controlRadius, borderWidth: 1, borderColor: colors.button, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.75 : 1 })}>
      <Text variant="t15" weight="semibold" tone="redText" style={{ textAlign: 'center' }}>{label}</Text>
    </Pressable>
  );
}
