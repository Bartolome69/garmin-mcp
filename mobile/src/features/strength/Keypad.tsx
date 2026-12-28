// The keypad for a set's weight and count: big keys, a step up and down, and Next from one to the other. The system's
// number pad has no steps and hides which set it is for. What is typed goes to the set on Next, Done or a tap outside.
import { useEffect, useRef, useState } from 'react';
import { AccessibilityInfo, BackHandler, Pressable, ScrollView, View } from 'react-native';

import { mmss } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { Segmented } from '../../ui/Segmented';
import { Text } from '../../ui/Text';
import type { Field } from './ExerciseCard';
import { previousText, type StrengthExercise, type StrengthSet } from './model';
import { useEdges } from './parts';
import { fromKg, toKg, weightText, type WeightUnit } from './weight';

const MAX = { weight: 999.5, reps: 999, time: 5999 } as const;
export const TIME_STEP = 5;

/** Typed digits as seconds, the way a kitchen timer reads them: 45 is 0:45, 130 is 1:30. */
export const digitsToSeconds = (d: string): number => { const n = Number(d || 0); return Math.floor(n / 100) * 60 + (n % 100); };

/** One key's effect on what is typed. Digits, one point (a weight's), at most two places after it. */
export function typeKey(text: string, key: string, weight: boolean): string {
  if (key === 'back') return text.slice(0, -1);
  if (key === '.') return !weight || text.includes('.') ? text : `${text || '0'}.`;
  const next = text === '0' ? key : text + key;
  const [whole, part] = next.split('.');
  return whole.length > (weight ? 3 : 4) || (part?.length ?? 0) > 2 ? text : next;
}

export function Keypad({ e, s, i, field, last, unit, step, log, onField, onChange, onClose }: {
  e: StrengthExercise; s: StrengthSet; i: number; field: Field; last: StrengthSet | null; unit: WeightUnit;
  /** What − and + add to a weight, in the unit. */
  step: number;
  /** Opened by a tick on a set with no weight yet: the last button logs it. */
  log: boolean;
  onField: (f: Field) => void;
  onChange: (change: { kg?: number | null; amount?: number }) => void;
  onClose: (logged: boolean) => void;
}) {
  const { colors, derived } = useTheme();
  const edges = useEdges();
  const weight = field === 'weight', time = !weight && e.measure === 'time';
  // Null until a key is pressed: the first one starts the number again instead of adding to it.
  const [typed, setTyped] = useState<string | null>(null);
  const shown = typed != null ? (time ? mmss(digitsToSeconds(typed)) : typed) : weight ? (s.kg == null ? '' : weightText(s.kg, unit)) : time ? mmss(s.amount) : String(s.amount);

  const commit = () => {
    if (typed == null) return;
    setTyped(null);
    if (weight) { onChange({ kg: typed === '' || typed === '.' ? null : toKg(Math.min(MAX.weight, Number(typed)), unit) }); return; }
    const n = time ? Math.min(MAX.time, digitsToSeconds(typed)) : Math.min(MAX.reps, Number(typed || 0));
    // Nothing typed, or none: a set of no reps isn't one, so the number stays.
    if (n > 0) onChange({ amount: n });
  };
  const close = (logged: boolean) => { commit(); onClose(logged); };
  const move = (f: Field) => { commit(); onField(f); };
  const nudge = (by: number) => {
    const value = typed != null ? (time ? digitsToSeconds(typed) : Number(typed || 0)) : weight ? (s.kg == null ? 0 : fromKg(s.kg, unit)) : s.amount;
    setTyped(null);
    const next = Math.max(weight ? 0 : 1, Math.round((value + by) * 100) / 100);
    onChange(weight ? { kg: toKg(Math.min(MAX.weight, next), unit) } : { amount: Math.min(time ? MAX.time : MAX.reps, next) });
  };
  // Android's back closes the keypad, not the workout.
  const back = useRef(close);
  back.current = close;
  useEffect(() => {
    const sub = BackHandler.addEventListener('hardwareBackPress', () => { back.current(false); return true; });
    return () => sub.remove();
  }, []);
  const title = `${e.name} · set ${i + 1}`;
  useEffect(() => { AccessibilityInfo.announceForAccessibility?.(`${title}, ${weight ? 'weight' : time ? 'time' : 'reps'}`); }, [title, weight, time]);

  const by = weight ? step : time ? TIME_STEP : 1;
  const suffix = weight ? `${unit}${e.load === 'each' ? ' each' : ''}` : time ? '' : `reps${e.perSide ? ' each side' : ''}`;
  const what = weight ? 'weight' : time ? 'time' : 'reps';
  const key = (k: string) => (
    <Pressable key={k} testID={`key-${k}`} accessibilityRole="button" accessibilityLabel={k === 'back' ? 'Delete' : k === '.' ? 'Point' : k} disabled={k === '.' && !weight}
      onPress={() => setTyped((t) => typeKey(t ?? (k === 'back' ? (time ? '' : shown) : ''), k, weight))}
      style={({ pressed }) => ({ flex: 1, minHeight: 52, alignItems: 'center', justifyContent: 'center', borderRadius: layout.nestedRadius, backgroundColor: pressed ? colors.button : colors.sunken, opacity: k === '.' && !weight ? 0.3 : 1 })}>
      {k === 'back' ? <Icon name="backspace" context="toolbar" /> : <Text variant="t20" numeric maxFontSizeMultiplier={1.5}>{k}</Text>}
    </Pressable>
  );
  const pill = (sign: 1 | -1) => (
    <Pressable testID={sign < 0 ? 'step-less' : 'step-more'} accessibilityRole="button" accessibilityLabel={`${sign < 0 ? 'Take' : 'Add'} ${by}${weight ? ` ${unit}` : time ? ' seconds' : by === 1 ? ' rep' : ' reps'}`} onPress={() => nudge(sign * by)}
      style={({ pressed }) => ({ minHeight: MIN_TOUCH, minWidth: 60, paddingHorizontal: 12, alignItems: 'center', justifyContent: 'center', borderRadius: layout.controlRadius, borderWidth: 1, borderColor: colors.button, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
      <Text variant="t15" weight="semibold" numeric maxFontSizeMultiplier={1.5}>{`${sign < 0 ? '−' : '+'}${by}${time ? ' s' : ''}`}</Text>
    </Pressable>
  );
  return (
    <View testID="keypad" accessibilityViewIsModal style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, justifyContent: 'flex-end' }}>
      <View testID="keypad-outside" onStartShouldSetResponder={() => true} onResponderRelease={() => close(false)} style={{ position: 'absolute', top: 0, left: 0, right: 0, bottom: 0, backgroundColor: derived.scrim }} />
      <View style={{ maxHeight: '92%', borderTopLeftRadius: 20, borderTopRightRadius: 20, borderWidth: 1, borderBottomWidth: 0, borderColor: colors.line, backgroundColor: colors.surface }}>
        <ScrollView bounces={false} keyboardShouldPersistTaps="handled" contentContainerStyle={{ ...READABLE, gap: 12, paddingHorizontal: layout.screenMargin, paddingTop: 12, paddingBottom: Math.max(16, edges.bottom + 8) }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <Text variant="t15" own weight="semibold" accessibilityRole="header" style={{ flex: 1 }}>{title}</Text>
            <Pressable testID="keypad-done" accessibilityRole="button" onPress={() => close(false)} style={{ minHeight: MIN_TOUCH, minWidth: MIN_TOUCH, alignItems: 'center', justifyContent: 'center' }}>
              <Text variant="t15" weight="semibold">Done</Text>
            </Pressable>
          </View>
          {e.load === 'body' ? null : (
            <View style={{ alignSelf: 'flex-start', width: 200 }}>
              <Segmented options={[{ key: 'weight', label: 'Weight' }, { key: 'amount', label: e.measure === 'time' ? 'Time' : 'Reps' }]} value={field} onChange={move} />
            </View>
          )}
          <View accessible accessibilityLabel={`${shown || 'No'} ${suffix || what}`} accessibilityLiveRegion="polite" style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', gap: 6, minHeight: 40 }}>
            <Text testID="keypad-value" variant="t34" numeric maxFontSizeMultiplier={1.5}>{shown || '0'}</Text>
            <View style={{ width: 2, height: 32, alignSelf: 'center', backgroundColor: colors.text }} />
            {suffix ? <Text variant="t15" tone="muted">{suffix}</Text> : null}
          </View>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
            {pill(-1)}{pill(1)}
            {last ? <Text variant="t12" numeric tone="muted" style={{ marginLeft: 'auto' }}>{`Last time ${previousText(e, last, unit)}`}</Text> : null}
          </View>
          <View style={{ gap: 8 }}>
            {[['1', '2', '3'], ['4', '5', '6'], ['7', '8', '9'], ['.', '0', 'back']].map((row) => <View key={row[0]} style={{ flexDirection: 'row', gap: 8 }}>{row.map(key)}</View>)}
          </View>
          {weight ? <Button label={e.measure === 'time' ? 'Next: time' : 'Next: reps'} kind="inverse" onPress={() => move('amount')} />
            : <Button label={log ? 'Log set' : 'Save set'} kind="inverse" onPress={() => close(log)} />}
        </ScrollView>
      </View>
    </View>
  );
}
