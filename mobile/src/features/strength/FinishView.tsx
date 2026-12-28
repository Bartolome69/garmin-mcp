// After the last set (design WF10): what the workout came to, how it felt if they want to say, and Save. Saving keeps it with
// the account; with a planned session, the plan shows it done.
import { useState } from 'react';
import { Pressable, ScrollView, View } from 'react-native';

import { dayDate } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { elapsed, FEEL_WORDS, type Feel, type Workout } from './model';
import { Figures, useEdges } from './parts';
import { workoutFigures } from './words';
import { useSecond } from './StrengthProvider';

const FEELS: Feel[] = ['easy', 'right', 'hard'];

export function FeelPicker({ value, onPick }: { value: Feel | null; onPick: (f: Feel | null) => void }) {
  const { colors } = useTheme();
  return (
    <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
      {FEELS.map((f) => {
        const on = f === value;
        return (
          <Pressable key={f} testID={`feel-${f}`} accessibilityRole="radio" accessibilityState={{ selected: on }} accessibilityLabel={FEEL_WORDS[f]} onPress={() => onPick(on ? null : f)}
            style={{ flexGrow: 1, minHeight: MIN_TOUCH, minWidth: 84, paddingHorizontal: 10, alignItems: 'center', justifyContent: 'center', borderRadius: layout.controlRadius, borderWidth: 1, borderColor: on ? colors.text : colors.button, backgroundColor: on ? colors.text : 'transparent' }}>
            <Text variant="t15" weight="semibold" tone={on ? 'bg' : 'text'}>{FEEL_WORDS[f]}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

export function FinishView({ w, onSave, onBack }: { w: Workout; onSave: (feel: Feel | null) => void; onBack: () => void }) {
  const { colors } = useTheme();
  const edges = useEdges();
  const [feel, setFeel] = useState<Feel | null>(w.feel);
  const now = useSecond(w.runningSince != null);
  return (
    <View testID="finish" style={{ flex: 1, backgroundColor: colors.bg }}>
      <ScrollView contentInsetAdjustmentBehavior="automatic" style={{ flex: 1 }} contentContainerStyle={{ ...READABLE, gap: layout.cardGap, paddingHorizontal: layout.screenMargin, paddingTop: 8, paddingBottom: 20 }}>
        <View style={{ gap: 4 }}>
          <Text variant="label" own>{`Strength · ${dayDate(w.date)}`}</Text>
          <Text variant="t34" own accessibilityRole="header" maxFontSizeMultiplier={1.5}>{w.title}</Text>
        </View>
        <Card><Figures testID="finish-figures" items={workoutFigures(w, elapsed(w, Math.max(now, w.runningSince ?? 0)))} /></Card>
        <Card>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 12 }}>
            <Text variant="t15" weight="semibold" accessibilityRole="header">How did it feel?</Text>
            <Text variant="t12" tone="muted">Optional</Text>
          </View>
          <FeelPicker value={feel} onPick={setFeel} />
        </Card>
        <Text testID="finish-note" variant="t15" tone="text2" style={{ paddingHorizontal: 4 }}>{w.sessionId ? 'Saving marks this strength session as done in your plan.' : 'Saving adds it to your workouts and exercise history.'}</Text>
      </ScrollView>
      <View style={{ ...READABLE, gap: 4, paddingHorizontal: layout.screenMargin, paddingTop: 8, paddingBottom: Math.max(16, edges.bottom + 4) }}>
        <Button label="Save workout" kind="primary" onPress={() => onSave(feel)} />
        <Pressable accessibilityRole="button" testID="finish-back" onPress={onBack} style={{ minHeight: MIN_TOUCH, alignItems: 'center', justifyContent: 'center' }}>
          <Text variant="t15" weight="semibold">Back to workout</Text>
        </Pressable>
      </View>
    </View>
  );
}
