// One exercise of the workout in progress: its name, what it asks for, and a row for each set. A row is the set's number,
// last time's set, its weight, its count and the tick. At large text sizes a row takes two lines, so its numbers are
// never squeezed.
import { memo } from 'react';
import { Pressable, View, type LayoutChangeEvent } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { Text } from '../../ui/Text';
import { amountText, columnHeads, isDone, loadText, metaParts, previousText, setText, supersetWords, type StrengthExercise, type StrengthSet, type Workout } from './model';
import type { Field } from './entry';
import { ExerciseName } from './parts';
import { SwipeToDelete } from './SwipeToDelete';
import { setName } from './words';
import { weightText, type WeightUnit } from './weight';

/** Font scale above which a set's row is two lines. */
export const STACK_AT = 1.3;
const COL = { set: 30, weight: 72, amount: 64, tick: MIN_TOUCH } as const;
const GAP = 6;
const TICK = 36;

type SetProps = {
  e: StrengthExercise; s: StrengthSet; i: number; previous: string; unit: WeightUnit; current: boolean; stacked: boolean;
  /** The value the keypad is on. */
  editing: Field | null;
  onTick: () => void; onEdit: (f: Field) => void; onKit: () => void; onDelete?: () => void; onLayout?: (ev: LayoutChangeEvent) => void;
  /** Whether its Delete is showing. */
  open: boolean; onOpen: (on: boolean) => void;
};

function Value({ text, name, done, current, editing, width, onPress, testID, scale }: {
  text: string; name: string; done: boolean; current: boolean; editing: boolean; width: number; onPress: () => void; testID: string; scale: number;
}) {
  const { colors } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={name} accessibilityHint="Opens the keypad" onPress={onPress}
      style={{ minWidth: width, minHeight: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', borderRadius: layout.nestedRadius, paddingHorizontal: 2,
        borderWidth: 1, borderColor: editing ? colors.text : 'transparent', backgroundColor: done || current ? 'transparent' : colors.sunken }}>
      <Text variant="t20" numeric tone={done ? 'text' : 'muted'} maxFontSizeMultiplier={scale} style={{ fontWeight: done ? '600' : '500' }}>{text}</Text>
    </Pressable>
  );
}

function SetRow({ e, s, i, previous, unit, current, stacked, editing, onTick, onEdit, onKit, onDelete, onLayout, open, onOpen }: SetProps) {
  const { colors } = useTheme();
  const done = isDone(s), name = setName(e, i), scale = stacked ? 1.6 : STACK_AT;
  const count = amountText(e, s.amount);
  const number = <Text variant="t15" weight="semibold" numeric tone={current ? 'text' : 'muted'} maxFontSizeMultiplier={scale} style={{ minWidth: COL.set, textAlign: 'center' }}>{String(i + 1)}</Text>;
  const before = <Text variant="t15" numeric tone="muted" maxFontSizeMultiplier={scale} accessibilityLabel={previous === '—' ? 'No previous set' : `Previous, ${previous}`} style={{ flex: 1, minWidth: 0 }}>{previous}</Text>;
  const weight = e.load === 'body'
    // Bodyweight says so where a weight would be, and a tap there gives it one.
    ? <Pressable testID={`kit-${e.id}-${i}`} accessibilityRole="button" accessibilityLabel={`${name}, bodyweight`} accessibilityHint="Changes the equipment" onPress={onKit}
        style={({ pressed }) => ({ minWidth: COL.weight, minHeight: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.6 : 1 })}><Text variant="t15" tone="muted" maxFontSizeMultiplier={scale}>BW</Text></Pressable>
    : <Value testID={`weight-${e.id}-${i}`} text={s.kg == null ? '–' : weightText(s.kg, unit)} name={`${name}, weight, ${loadText(e, s.kg, unit) ?? 'not set'}`} done={done} current={current}
        editing={editing === 'weight'} width={COL.weight} scale={scale} onPress={() => onEdit('weight')} />;
  const amount = <Value testID={`amount-${e.id}-${i}`} text={count} name={`${name}, ${e.measure === 'time' ? 'time' : 'reps'}, ${count}`} done={done} current={current}
    editing={editing === 'amount'} width={COL.amount} scale={scale} onPress={() => onEdit('amount')} />;
  const tick = (
    <Pressable testID={`tick-${e.id}-${i}`} accessibilityRole="checkbox" accessibilityLabel={`${name}, ${setText(e, s, unit)}`} accessibilityState={{ checked: done }}
      accessibilityHint={done ? 'Unticks this set' : 'Logs this set and starts the rest'} onPress={onTick}
      accessibilityActions={onDelete ? [{ name: 'delete', label: 'Delete set' }] : undefined} onAccessibilityAction={(ev) => { if (ev.nativeEvent.actionName === 'delete') onDelete?.(); }}
      style={({ pressed }) => ({ width: COL.tick, minHeight: MIN_TOUCH, alignItems: 'center', justifyContent: 'center', opacity: pressed ? 0.6 : 1 })}>
      <View style={{ width: TICK, height: TICK, borderRadius: TICK / 2, alignItems: 'center', justifyContent: 'center', borderWidth: current ? 1.5 : 1,
        borderColor: done ? colors.good : current ? colors.text : colors.button, backgroundColor: done ? colors.good : 'transparent' }}>
        <Icon name="check" size={14} tone={done ? 'bg' : current ? 'text' : 'muted'} />
      </View>
    </Pressable>
  );
  return (
    <SwipeToDelete id={`${e.id}-${i}`} name={name} open={open} onOpen={onOpen} onDelete={onDelete} onLayout={onLayout}>
    <View testID={`set-${e.id}-${i}`} style={{ gap: GAP, paddingVertical: 4, borderRadius: layout.nestedRadius, borderWidth: 1,
      borderColor: current ? colors.button : 'transparent', backgroundColor: done ? colors.goodTint : current ? colors.sunken : 'transparent',
      ...(stacked ? null : { flexDirection: 'row' as const, alignItems: 'center' as const }) }}>
      {stacked ? (
        <>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: GAP }}>{number}{before}</View>
          <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'flex-end', gap: GAP }}>{weight}{amount}{tick}</View>
        </>
      ) : <>{number}{before}{weight}{amount}{tick}</>}
    </View>
    </SwipeToDelete>
  );
}

export const ExerciseCard = memo(function ExerciseCard({ w, e, last, unit, currentSetId, stacked, editing, onTick, onEdit, onDelete, open, onOpen, onAdd, onMenu, onKit, onLayout, onRows, onRow }: {
  w: Workout; e: StrengthExercise;
  /** The same exercise the last time it was done. */
  last: StrengthExercise | null;
  unit: WeightUnit; currentSetId: string | null; stacked: boolean;
  editing: { setId: string; field: Field } | null;
  onTick: (e: StrengthExercise, s: StrengthSet) => void; onEdit: (e: StrengthExercise, s: StrengthSet, f: Field) => void;
  onDelete: (e: StrengthExercise, s: StrengthSet) => void;
  /** The set whose Delete is showing, when it is one of these. */
  open: string | null; onOpen: (setId: string | null) => void;
  onAdd: (e: StrengthExercise) => void; onMenu: (e: StrengthExercise) => void; onKit: (e: StrengthExercise) => void;
  onLayout?: (ev: LayoutChangeEvent) => void; onRows?: (ev: LayoutChangeEvent) => void; onRow?: (setId: string, ev: LayoutChangeEvent) => void;
}) {
  const { colors } = useTheme();
  const heads = columnHeads(e, unit), pair = supersetWords(w, e);
  const head = (text: string, style: object) => <Text variant="label" maxFontSizeMultiplier={1.1} style={style}>{text}</Text>;
  // Just added and not started: outlined, so it is found at the end of the list.
  const fresh = !!e.added && !e.sets.some(isDone);
  return (
    <View testID={`exercise-${e.id}`} onLayout={onLayout} style={{ gap: 6, padding: layout.cardPadding, borderRadius: layout.cardRadius, borderWidth: fresh ? 1.5 : layout.cardBorder,
      borderColor: fresh ? colors.text : colors.line, backgroundColor: colors.surface }}>
      <View style={{ gap: 4 }}>
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 8 }}>
          <View style={{ flex: 1, minWidth: 0 }}><ExerciseName of={e} variant="t20" header /></View>
          <IconButton icon="more" label={`${e.name} options`} testID={`menu-${e.id}`} onPress={() => onMenu(e)} style={{ marginTop: -10, marginRight: -10, marginBottom: -8 }} />
        </View>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 10, rowGap: 2 }}>
          {metaParts(w, e, unit).map((p) => <Text key={p} variant="t12" mono own numeric tone="muted">{p}</Text>)}
        </View>
        {pair ? <Text testID={`superset-${e.id}`} variant="t15" own weight="semibold">{pair}</Text> : null}
        {e.note ? <Text variant="t15" own tone="text2">{e.note}</Text> : null}
      </View>
      <View onLayout={onRows} style={{ gap: 4, marginHorizontal: -5 }}>
        {stacked ? null : (
          <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ flexDirection: 'row', alignItems: 'center', gap: GAP, paddingHorizontal: 1, paddingBottom: 2 }}>
            {head('Set', { width: COL.set, textAlign: 'center' })}
            {head('Previous', { flex: 1 })}
            {head(heads.weight, { width: COL.weight, textAlign: 'center' })}
            {head(heads.amount, { width: COL.amount + (e.perSide ? 14 : 0), textAlign: 'center', marginHorizontal: e.perSide ? -7 : 0 })}
            <View style={{ width: COL.tick }} />
          </View>
        )}
        {e.sets.map((s, i) => (
          <SetRow key={s.id} e={e} s={s} i={i} unit={unit} previous={previousText(e, last?.sets[i], unit)} current={s.id === currentSetId} stacked={stacked}
            editing={editing?.setId === s.id ? editing.field : null} onTick={() => onTick(e, s)} onEdit={(f) => onEdit(e, s, f)} onKit={() => onKit(e)}
            onDelete={e.sets.length > 1 ? () => onDelete(e, s) : undefined} open={open === s.id} onOpen={(on) => onOpen(on ? s.id : null)} onLayout={onRow ? (ev) => onRow(s.id, ev) : undefined} />
        ))}
      </View>
      <Pressable testID={`add-set-${e.id}`} accessibilityRole="button" accessibilityLabel={`Add a set of ${e.name}`} onPress={() => onAdd(e)}
        style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: MIN_TOUCH, alignSelf: 'flex-start', paddingRight: 12, opacity: pressed ? 0.6 : 1, marginBottom: -6 })}>
        <Icon name="add" />
        <Text variant="t15" weight="semibold">Add set</Text>
      </Pressable>
    </View>
  );
});
