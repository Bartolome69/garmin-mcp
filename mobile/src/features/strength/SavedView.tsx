// A saved workout (design WF11): what was done, set by set. Read-only until Edit, which changes numbers, how it felt, the
// name, and takes out a set or the whole workout. An exercise opens its history.
import { useState } from 'react';
import { Pressable, ScrollView, TextInput, View } from 'react-native';

import { dayDate } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { BODY_FONT } from '../../theme/typography';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { useBottomBar, useScreenInsets } from '../../ui/safeArea';
import { READABLE } from '../../ui/Screen';
import { Status } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { FeelPicker } from './FinishView';
import { amountText, doneLines, FEEL_WORDS, inGroups, movementKey, rename, type StrengthExercise, type StrengthSet, type Workout } from './model';
import { ExerciseName, Figures, RemoveButton } from './parts';
import { readNumber, readTime } from './entry';
import { startClock, workoutFigures } from './words';
import { fromKg, toKg, type WeightUnit } from './weight';

function Sets({ e, unit, onOpen }: { e: StrengthExercise; unit: WeightUnit; onOpen: () => void }) {
  const lines = doneLines(e, unit);
  return (
    <Pressable testID={`saved-${e.id}`} accessibilityRole="button" onPress={onOpen} accessibilityHint="Opens its history"
      accessibilityLabel={`${e.name}${e.equipment ? `, ${e.equipment}` : ''}. ${lines.length > 1 ? lines.map((t, i) => `Set ${i + 1}, ${t}`).join('. ') : lines[0]}`}
      style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH, paddingVertical: 10, opacity: pressed ? 0.6 : 1 })}>
      <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
        <ExerciseName of={e} />
        <View style={{ gap: 2 }}>
          {lines.map((t, i) => (
            <View key={i} style={{ flexDirection: 'row', gap: 10 }}>
              {lines.length > 1 ? <Text variant="t15" mono numeric tone="muted" style={{ minWidth: 16 }}>{String(i + 1)}</Text> : null}
              <Text variant="t15" own numeric tone="text2" style={{ flex: 1 }}>{t}</Text>
            </View>
          ))}
        </View>
        {e.note ? <Text variant="t12" own tone="muted">{e.note}</Text> : null}
      </View>
      <Icon name="chevronRight" size={16} tone="muted" />
    </Pressable>
  );
}

export function SavedView({ w, unit, onOpenExercise, onRepeat, repeatLabel = 'Repeat', onEdit, waiting = false }: {
  /** Not with the account yet, and no connection to send it over. */
  waiting?: boolean;
  w: Workout; unit: WeightUnit; onOpenExercise: (key: string) => void; onRepeat: () => void; repeatLabel?: string; onEdit: () => void;
}) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  const bar = useBottomBar();
  return (
    <ScrollView testID="saved-workout" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, gap: layout.cardGap, paddingHorizontal: layout.screenMargin, paddingTop: 4, paddingBottom: 24 + insets.bottom + bar }}>
      <View style={{ gap: 4 }}>
        <Text variant="label" own>{`Strength · ${dayDate(w.date)} · ${startClock(w.startedAt)}`}</Text>
        <Text variant="t34" own accessibilityRole="header" maxFontSizeMultiplier={1.5}>{w.title}</Text>
        {waiting ? (
          <View testID="saved-waiting" style={{ flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 4 }}>
            <Icon name="cloudOff" size={16} tone="muted" />
            <Text variant="t12" tone="text2" style={{ flex: 1 }}>Saved on this phone. It syncs when you’re back online.</Text>
          </View>
        ) : <View style={{ marginTop: 4 }}><Status tone="good" mark="check" size={15} word={w.sessionId ? 'Done · counts in your plan' : 'Done · saved'} /></View>}
      </View>
      <Card><Figures testID="saved-figures" items={workoutFigures(w, w.clock)} /></Card>
      {w.feel ? <Text testID="saved-feel" variant="t15" tone="text2" style={{ paddingHorizontal: 4 }}>{`Felt ${FEEL_WORDS[w.feel].toLowerCase()}.`}</Text> : null}
      {w.exercises.length ? (
        <Card style={{ paddingVertical: 2, gap: 0 }}>
          {inGroups(w.exercises).map((group, g) => (
            <View key={group[0].id} style={{ borderTopWidth: g ? 1 : 0, borderTopColor: colors.line }}>
              {group.length > 1 ? <Text variant="label" style={{ paddingTop: 12 }}>Superset</Text> : null}
              {group.map((e) => <Sets key={e.id} e={e} unit={unit} onOpen={() => onOpenExercise(movementKey(e))} />)}
            </View>
          ))}
        </Card>
      ) : null}
      <View style={{ flexDirection: 'row', gap: 8 }}>
        <Button label="Edit" full onPress={onEdit} />
        <Button label={repeatLabel} full kind="inverse" onPress={onRepeat} />
      </View>
    </ScrollView>
  );
}

/** A number box that keeps what is typed as text until it is left, so "22." isn't turned to "22" mid-word. */
function NumberBox({ label, text, onDone, testID, time = false }: { label: string; text: string; onDone: (t: string) => void; testID: string; time?: boolean }) {
  const { colors } = useTheme();
  const [typed, setTyped] = useState(text);
  return (
    <TextInput testID={testID} accessibilityLabel={label} value={typed} onChangeText={(t) => { setTyped(t); onDone(t); }} keyboardType={time ? 'numbers-and-punctuation' : 'decimal-pad'} selectTextOnFocus maxLength={6} maxFontSizeMultiplier={1.5}
      style={{ fontFamily: BODY_FONT, fontSize: 15, minWidth: 72, minHeight: MIN_TOUCH, paddingHorizontal: 8, textAlign: 'center', borderRadius: layout.nestedRadius, borderWidth: 1, borderColor: colors.button, backgroundColor: colors.bg, color: colors.text }} />
  );
}

export function EditSavedView({ w, unit, onSave, onDelete }: { w: Workout; unit: WeightUnit; onSave: (w: Workout) => void; onDelete: () => void }) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  const [draft, setDraft] = useState(w);
  const [title, setTitle] = useState(w.title);
  const [minutes, setMinutes] = useState(String(Math.max(1, Math.round(w.clock / 60))));
  const put = (e: StrengthExercise, s: StrengthSet, change: Partial<StrengthSet>) => setDraft((d) => ({ ...d, exercises: d.exercises.map((x) => (x.id === e.id ? { ...x, sets: x.sets.map((y) => (y.id === s.id ? { ...y, ...change } : y)) } : x)) }));
  const take = (e: StrengthExercise, s: StrengthSet) => setDraft((d) => ({ ...d, exercises: d.exercises.map((x) => (x.id === e.id ? { ...x, sets: x.sets.filter((y) => y.id !== s.id) } : x)).filter((x) => x.sets.length) }));
  const save = () => {
    const mins = readNumber(minutes);
    // The minutes only where they were changed: the seconds of the real clock stay otherwise.
    const clockNow = mins && mins !== Math.max(1, Math.round(w.clock / 60)) ? Math.round(mins * 60) : w.clock;
    onSave({ ...rename(draft, title), clock: clockNow });
  };
  return (
    <ScrollView testID="edit-workout" contentInsetAdjustmentBehavior="automatic" keyboardShouldPersistTaps="handled" automaticallyAdjustKeyboardInsets style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, gap: layout.cardGap, paddingHorizontal: layout.screenMargin, paddingTop: 8, paddingBottom: 32 + insets.bottom }}>
      <Text variant="t28" accessibilityRole="header">Edit workout</Text>
      <TextInput testID="edit-title" accessibilityLabel="Workout name" value={title} onChangeText={setTitle} maxLength={60}
        style={{ fontFamily: BODY_FONT, fontSize: 15, minHeight: 48, paddingHorizontal: 14, borderRadius: layout.nestedRadius, borderWidth: 1, borderColor: colors.button, backgroundColor: colors.surface, color: colors.text }} />
      <Card>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
          <Text variant="t15" style={{ flex: 1 }}>Minutes</Text>
          <NumberBox testID="edit-minutes" label="Minutes" text={minutes} onDone={setMinutes} />
        </View>
        <FeelPicker value={draft.feel} onPick={(feel) => setDraft((d) => ({ ...d, feel }))} />
      </Card>
      {draft.exercises.map((e) => (
        <Card key={e.id}>
          <ExerciseName of={e} header />
          {e.sets.map((s, i) => (
            <View key={s.id} style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
              <Text variant="t15" numeric tone="muted" style={{ minWidth: 20 }}>{String(i + 1)}</Text>
              {e.load === 'body' ? null : (
                <>
                  <NumberBox testID={`edit-kg-${s.id}`} label={`${e.name}, set ${i + 1}, weight in ${unit}`} text={s.kg == null ? '' : String(fromKg(s.kg, unit))}
                    onDone={(t) => { const n = readNumber(t); put(e, s, { kg: n == null ? null : toKg(n, unit) }); }} />
                  <Text variant="t12" tone="muted">{e.load === 'each' ? `${unit} each` : unit}</Text>
                </>
              )}
              <NumberBox testID={`edit-amount-${s.id}`} time={e.measure === 'time'} label={`${e.name}, set ${i + 1}, ${e.measure === 'time' ? 'time' : 'reps'}`} text={amountText(e, s.amount)}
                onDone={(t) => { const n = e.measure === 'time' ? readTime(t) : readNumber(t); if (n && n >= 1) put(e, s, { amount: Math.round(n) }); }} />
              <Text variant="t12" tone="muted" style={{ flex: 1 }}>{e.measure === 'time' ? 'min:s' : 'reps'}</Text>
              <IconButton icon="close" label={`Remove ${e.name}, set ${i + 1}`} onPress={() => take(e, s)} />
            </View>
          ))}
        </Card>
      ))}
      <Button label="Save changes" kind="inverse" onPress={save} />
      <RemoveButton label="Delete workout" onPress={onDelete} />
    </ScrollView>
  );
}
