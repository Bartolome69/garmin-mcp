// The rest between sets, docked over the foot of the workout: the list scrolls under it. The figure is worked out from
// when the rest ends, so it is right after the phone was locked. A screen reader is told at the start, at 30 and 10
// seconds and at the end, and can read the time left whenever it likes.
import { useEffect, useRef } from 'react';
import { AccessibilityInfo, Pressable, View } from 'react-native';

import { mmss } from '../../domain/format';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { REST_STEP } from './model';

export const secondsWords = (s: number): string => (s < 60 ? `${s} ${s === 1 ? 'second' : 'seconds'}` : `${Math.floor(s / 60)} min${s % 60 ? ` ${s % 60} s` : ''}`);

export function RestBar({ left, total, next, brand = true, onNudge, onSkip }: { left: number; total: number; next: string | null;
  /** false while a sheet is open over the workout: Skip loses its fill. */
  brand?: boolean; onNudge: (by: number) => void; onSkip: () => void }) {
  const { colors } = useTheme();
  const over = left <= 0;
  const said = useRef<number | null>(null);
  useEffect(() => {
    const mark = over ? 0 : left <= 10 ? 10 : left <= 30 ? 30 : 999;
    if (said.current === mark) return;
    const first = said.current == null;
    said.current = mark;
    if (first && over) return;
    AccessibilityInfo.announceForAccessibility?.(over ? `Rest done.${next ? ` Next: ${next}` : ''}` : `Rest, ${secondsWords(left)}`);
  }, [left, over, next]);
  const box = { borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.sunken, overflow: 'hidden' as const };
  if (over) {
    return (
      <View testID="rest-done" style={{ ...box, flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 8, paddingHorizontal: 12 }}>
        <View style={{ width: 28, height: 28, borderRadius: 14, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.good }}><Icon name="check" size={14} tone="bg" /></View>
        <View accessible style={{ flex: 1, minWidth: 0 }}>
          <Text variant="t15" weight="semibold">Rest done</Text>
          {next ? <Text variant="t12" own tone="text2">{`Next: ${next}`}</Text> : null}
        </View>
        <Pressable accessibilityRole="button" accessibilityLabel="Close rest" testID="rest-close" onPress={onSkip} style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', paddingHorizontal: 6 }}>
          <Text variant="t15" weight="semibold">Close</Text>
        </Pressable>
      </View>
    );
  }
  return (
    <View testID="rest-bar" style={box}>
      <View style={{ height: 3, width: `${Math.min(100, (left / Math.max(1, total)) * 100)}%`, backgroundColor: colors.text }} />
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 6, paddingVertical: 6, paddingHorizontal: 12 }}>
        <View testID="rest-left" accessible accessibilityRole="timer" accessibilityLabel={`Rest, ${secondsWords(left)} left`} style={{ flexGrow: 1 }}>
          <Text variant="label" maxFontSizeMultiplier={1.3}>Rest</Text>
          <Text variant="t28" mono numeric maxFontSizeMultiplier={1.3}>{mmss(left)}</Text>
        </View>
        <Button small label={`−${REST_STEP} s`} accessibilityLabel={`${REST_STEP} seconds less rest`} onPress={() => onNudge(-REST_STEP)} />
        <Button small label={`+${REST_STEP} s`} accessibilityLabel={`${REST_STEP} seconds more rest`} onPress={() => onNudge(REST_STEP)} />
        <Button small label="Skip" kind="inverse" brand={brand} accessibilityLabel="Skip rest" onPress={onSkip} />
      </View>
    </View>
  );
}
