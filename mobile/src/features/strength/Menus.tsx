// The sheets behind the two "more" buttons: an exercise's (swap, equipment, reorder, rest, note, remove) and the workout's (rename,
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
import { isDone, removeExercise, removeSet, rename, restFor, restWords, setEquipment, setExerciseRest, setNote, type StrengthExercise, type Workout } from './model';
import { lastOf } from './history';
import { ExerciseName, OpenRow } from './parts';
import { KITS, kitWords, type Kit } from './staples';
import { RESTS } from './words';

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

/** One of a few, in a card: a tap picks it. */
function Choices<T>({ options, chosen, onPick, testID }: { options: { key: string; value: T; label: string }[]; chosen: T | undefined; onPick: (v: T) => void; testID: string }) {
  const { colors } = useTheme();
  return (
    <View testID={testID} accessibilityRole="radiogroup">
      <CardOf>
        {options.map((o, i) => (
          <Pressable key={o.key} testID={`${testID}-${o.key}`} accessibilityRole="radio" accessibilityState={{ selected: chosen === o.value }} accessibilityLabel={o.label} onPress={() => onPick(o.value)}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
            <Text variant="t15" numeric style={{ flex: 1 }}>{o.label}</Text>
            {chosen === o.value ? <Icon name="check" /> : null}
          </Pressable>
        ))}
      </CardOf>
    </View>
  );
}

/** How long a rest is: one of a few, and for one exercise also "as the workout". */
export function RestChoice({ value, onPick, inherit, testID }: { value: number | null; onPick: (s: number | null) => void; inherit?: number; testID: string }) {
  const options: { key: string; value: number | null; label: string }[] = [
    ...(inherit === undefined ? [] : [{ key: 'default', value: null, label: `Workout default, ${restWords(inherit)}` }]),
    ...[...new Set<number>([...RESTS, ...(value == null ? [] : [value])])].sort((a, b) => a - b).map((s) => ({ key: String(s), value: s, label: restWords(s) })),
  ];
  return <Choices options={options} chosen={value} onPick={onPick} testID={testID} />;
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

export type MenuStep = 'menu' | 'kit' | 'rest' | 'note';

export function ExerciseMenu({ w, e, saved, change, onSwap, onOrder, onClose, open = 'menu' }: {
  w: Workout; e: StrengthExercise; saved: Workout[]; change: Change; onSwap: () => void; onOrder: () => void; onClose: () => void;
  /** The step it opens on: a tap on a set's "BW" goes straight to the equipment. */
  open?: MenuStep;
}) {
  const [step, setStep] = useState<MenuStep>(open);
  const back = () => setStep('menu');
  if (step === 'kit') {
    const pick = (kit: Kit | undefined) => { if (kit) change((x) => setEquipment(x, e.id, kit, lastOf(saved, { ...e, equipment: kit.equipment }))); onClose(); };
    return (
      <Sheet testID="exercise-menu">
        <Head kicker="Equipment" title={<ExerciseName of={e} variant="t20" header />} onBack={back} />
        <Choices testID="exercise-kit" options={KITS.map((k) => ({ key: k.id, value: k, label: k.label }))} chosen={KITS.find((k) => k.equipment === e.equipment && k.load === e.load)} onPick={pick} />
      </Sheet>
    );
  }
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
        <OpenRow icon="dumbbell" title="Equipment" value={kitWords(e)} onPress={() => setStep('kit')} />
        {w.exercises.length > 1 ? <OpenRow icon="list" title="Reorder" onPress={onOrder} /> : null}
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
