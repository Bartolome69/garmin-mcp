// The sheets behind the two "more" buttons: an exercise's (swap, reorder, rest, note, remove) and the workout's (rename,
// default rest, discard). A choice that needs more than a tap turns the sheet into that step, with a way back.
import { useState, type ReactNode } from 'react';
import { Platform, Pressable, ScrollView, TextInput, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { BODY_FONT } from '../../theme/typography';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { useScreenInsets } from '../../ui/safeArea';
import { Text } from '../../ui/Text';
import { isDone, moveExercise, removeExercise, removeSet, rename, restFor, restWords, setExerciseRest, setNote, type StrengthExercise, type Workout } from './model';
import { ExerciseName, OpenRow } from './parts';

export const RESTS = [0, 30, 60, 90, 120, 180] as const;
type Change = (f: (w: Workout) => Workout) => void;

export function Sheet({ children, testID }: { children: ReactNode; testID: string }) {
  const insets = useScreenInsets();
  return <ScrollView testID={testID} keyboardShouldPersistTaps="handled" contentContainerStyle={{ gap: 14, padding: layout.screenMargin, paddingTop: 24, paddingBottom: 28 + insets.bottom }}>{children}</ScrollView>;
}

export function CardOf({ children }: { children: ReactNode }) {
  const { colors } = useTheme();
  return <View style={{ borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, paddingHorizontal: layout.cardPadding }}>{children}</View>;
}

function Head({ kicker, title, onBack }: { kicker?: string; title: ReactNode; onBack?: () => void }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4 }}>
      {onBack ? <IconButton icon="chevronLeft" label="Back to options" onPress={onBack} style={{ marginLeft: -12 }} /> : null}
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        {kicker ? <Text variant="label">{kicker}</Text> : null}
        {typeof title === 'string' ? <Text variant="t20" own accessibilityRole="header">{title}</Text> : title}
      </View>
    </View>
  );
}

/** How long a rest is: one of a few, and for one exercise also "as the workout". */
export function RestChoice({ value, onPick, inherit, testID }: { value: number | null; onPick: (s: number | null) => void; inherit?: number; testID: string }) {
  const { colors } = useTheme();
  const options: { key: string; s: number | null; label: string }[] = [
    ...(inherit === undefined ? [] : [{ key: 'default', s: null, label: `Workout default, ${restWords(inherit)}` }]),
    ...[...new Set<number>([...RESTS, ...(value == null ? [] : [value])])].sort((a, b) => a - b).map((s) => ({ key: String(s), s, label: restWords(s) })),
  ];
  return (
    <View testID={testID} accessibilityRole="radiogroup">
      <CardOf>
        {options.map((o, i) => (
          <Pressable key={o.key} testID={`${testID}-${o.key}`} accessibilityRole="radio" accessibilityState={{ selected: value === o.s }} accessibilityLabel={o.label} onPress={() => onPick(o.s)}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
            <Text variant="t15" numeric style={{ flex: 1 }}>{o.label}</Text>
            {value === o.s ? <Icon name="check" /> : null}
          </Pressable>
        ))}
      </CardOf>
    </View>
  );
}

function Words({ label, value, placeholder, multiline = false, action, onSave }: { label: string; value: string; placeholder: string; multiline?: boolean; action: string; onSave: (t: string) => void }) {
  const { colors } = useTheme();
  const [text, setText] = useState(value);
  return (
    <>
      <TextInput testID="strength-words" value={text} onChangeText={setText} multiline={multiline} autoFocus={Platform.OS !== 'web'} accessibilityLabel={label} placeholder={placeholder} placeholderTextColor={colors.muted}
        maxLength={multiline ? 300 : 60} returnKeyType={multiline ? undefined : 'done'} onSubmitEditing={multiline ? undefined : () => onSave(text)}
        style={{ fontFamily: BODY_FONT, fontSize: 15, minHeight: multiline ? 96 : 48, paddingHorizontal: 14, paddingVertical: 12, textAlignVertical: multiline ? 'top' : 'center', borderRadius: layout.nestedRadius, borderWidth: 1, borderColor: colors.button, backgroundColor: colors.bg, color: colors.text }} />
      <Button label={action} kind="inverse" onPress={() => onSave(text)} />
    </>
  );
}

function Order({ w, id, change }: { w: Workout; id: string; change: Change }) {
  const { colors } = useTheme();
  return (
    <View testID="exercise-order">
      <CardOf>
        {w.exercises.map((e, i) => (
          <View key={e.id} style={{ flexDirection: 'row', alignItems: 'center', gap: 4, minHeight: MIN_TOUCH + 8, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
            <Text variant="t15" own weight={e.id === id ? 'semibold' : undefined} tone={e.id === id ? 'text' : 'text2'} style={{ flex: 1 }}>{e.name}</Text>
            <IconButton icon="arrowUp" label={`Move ${e.name} up`} disabled={!i} onPress={() => change((x) => moveExercise(x, e.id, -1))} />
            <IconButton icon="arrowDown" label={`Move ${e.name} down`} disabled={i === w.exercises.length - 1} onPress={() => change((x) => moveExercise(x, e.id, 1))} />
          </View>
        ))}
      </CardOf>
    </View>
  );
}

export function ExerciseMenu({ w, e, change, onSwap, onClose }: { w: Workout; e: StrengthExercise; change: Change; onSwap: () => void; onClose: () => void }) {
  const [step, setStep] = useState<'menu' | 'order' | 'rest' | 'note'>('menu');
  const back = () => setStep('menu');
  if (step === 'order') return <Sheet testID="exercise-menu"><Head title="Reorder" onBack={back} /><Order w={w} id={e.id} change={change} /><Button label="Done" kind="inverse" onPress={onClose} /></Sheet>;
  if (step === 'rest') {
    return (
      <Sheet testID="exercise-menu">
        <Head kicker="Rest time" title={<ExerciseName of={e} variant="t20" header />} onBack={back} />
        <RestChoice testID="exercise-rest" value={e.rest} inherit={w.defaultRest} onPick={(s) => { change((x) => setExerciseRest(x, e.id, s)); onClose(); }} />
      </Sheet>
    );
  }
  if (step === 'note') {
    return (
      <Sheet testID="exercise-menu">
        <Head kicker="Note" title={<ExerciseName of={e} variant="t20" header />} onBack={back} />
        <Words label={`Note for ${e.name}`} value={e.note ?? ''} placeholder="Slow on the way down" multiline action="Save note" onSave={(t) => { change((x) => setNote(x, e.id, t)); onClose(); }} />
      </Sheet>
    );
  }
  const last = e.sets[e.sets.length - 1];
  return (
    <Sheet testID="exercise-menu">
      <Head kicker="Exercise options" title={<ExerciseName of={e} variant="t20" header />} />
      <CardOf>
        <OpenRow first icon="swap" title="Swap exercise" onPress={onSwap} />
        {w.exercises.length > 1 ? <OpenRow icon="list" title="Reorder" onPress={() => setStep('order')} /> : null}
        <OpenRow icon="timer" title="Rest time" value={restWords(restFor(w, e))} onPress={() => setStep('rest')} />
        <OpenRow icon="note" title={e.note ? 'Edit note' : 'Add note'} onPress={() => setStep('note')} />
        {e.sets.length > 1 && !isDone(last) ? <OpenRow icon="remove" title="Remove last set" chevron={false} onPress={() => { change((x) => removeSet(x, e.id, last.id)); onClose(); }} /> : null}
        <OpenRow icon="trash" title="Remove exercise" tone="redText" chevron={false} onPress={() => { change((x) => removeExercise(x, e.id)); onClose(); }} />
      </CardOf>
      <Button label="Close" onPress={onClose} />
    </Sheet>
  );
}

export function WorkoutMenu({ w, change, onDiscard, onClose }: { w: Workout; change: Change; onDiscard: () => void; onClose: () => void }) {
  const [step, setStep] = useState<'menu' | 'name' | 'rest'>('menu');
  const back = () => setStep('menu');
  if (step === 'name') return <Sheet testID="workout-menu"><Head title="Rename workout" onBack={back} /><Words label="Workout name" value={w.title} placeholder="Runner strength" action="Save name" onSave={(t) => { change((x) => rename(x, t)); onClose(); }} /></Sheet>;
  if (step === 'rest') {
    return (
      <Sheet testID="workout-menu">
        <Head title="Default rest" onBack={back} />
        <Text variant="t15" tone="muted">For this workout, where an exercise has no rest of its own. The one for every workout is in You, under Training.</Text>
        <RestChoice testID="workout-rest" value={w.defaultRest} onPick={(s) => { change((x) => ({ ...x, defaultRest: s ?? x.defaultRest })); onClose(); }} />
      </Sheet>
    );
  }
  return (
    <Sheet testID="workout-menu">
      <Head title={w.title} />
      <CardOf>
        <OpenRow first icon="note" title="Rename workout" onPress={() => setStep('name')} />
        <OpenRow icon="timer" title="Default rest" value={restWords(w.defaultRest)} onPress={() => setStep('rest')} />
        <OpenRow icon="trash" title="Discard workout" tone="redText" onPress={onDiscard} />
      </CardOf>
      <Button label="Close" onPress={onClose} />
    </Sheet>
  );
}
