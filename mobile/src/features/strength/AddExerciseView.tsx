// Pick an exercise (design WF07): what was done lately first, then what runners do most. A search
// also looks through Garmin's exercise list (catalogue.ts), and a name in none of them can be added as typed.
import { useMemo, useState } from 'react';
import { Pressable, ScrollView, TextInput, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { BODY_FONT } from '../../theme/typography';
import { MIN_TOUCH } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { useScreenInsets } from '../../ui/safeArea';
import { READABLE } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { CATALOGUE_SHOWN, isAmong, plannedListed, searchCatalogue } from './catalogue';
import { exercisesDone, lastLine } from './history';
import { movementKey, repeatOf, type Movement, type PlannedExercise, type Workout } from './model';
import { ExerciseName } from './parts';
import { matches, movementFor, plannedStaple, SHOWN_STAPLES, STAPLES } from './staples';

const RECENT = 5;

function Row({ m, sub, verb, first, onPress }: { m: Movement; sub: string; verb: string; first: boolean; onPress: () => void }) {
  const { colors } = useTheme();
  const kit = m.equipment ? `, ${m.equipment}` : '';
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={`${verb} ${m.name}${kit}. ${sub}`} testID={`pick-${movementKey(m)}`} onPress={onPress}
      style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56, paddingVertical: 8, borderTopWidth: first ? 0 : 1, borderTopColor: colors.line, opacity: pressed ? 0.6 : 1 })}>
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <ExerciseName of={m} />
        <Text variant="t12" own numeric tone="text2">{sub}</Text>
      </View>
      <View style={{ width: 36, height: 36, borderRadius: 18, borderWidth: 1, borderColor: colors.button, alignItems: 'center', justifyContent: 'center' }}><Icon name="add" size={16} /></View>
    </Pressable>
  );
}

export function AddExerciseView({ saved, swapping, onPick }: { saved: Workout[]; swapping: Movement | null; onPick: (p: PlannedExercise) => void }) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  const [query, setQuery] = useState('');
  const typed = query.trim();
  const done = exercisesDone(saved).filter((x) => !typed || matches(typed, x.movement));
  const recent = typed ? done : done.slice(0, RECENT);
  const known = new Set(exercisesDone(saved).map((x) => x.key));
  const shown = new Set(recent.map((x) => x.key));
  const staples = STAPLES.filter((s) => !shown.has(movementKey(s)) && (typed ? matches(typed, s) : !known.has(movementKey(s)))).slice(0, typed ? undefined : SHOWN_STAPLES);
  // What was done, under any name on the list above, isn't offered twice.
  const more = useMemo(() => searchCatalogue(typed, new Set(exercisesDone(saved).map((x) => x.key))), [typed, saved]);
  const verb = swapping ? 'Swap to' : 'Add';
  const own = typed ? movementFor(typed) : null;
  const isListed = !!own && isAmong(typed, [...done.map((x) => x.movement), ...STAPLES, ...more.found]);
  const group = (children: React.ReactNode) => <View style={{ paddingHorizontal: layout.cardPadding, borderRadius: layout.cardRadius, borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface }}>{children}</View>;
  return (
    <ScrollView testID="add-exercise" keyboardShouldPersistTaps="handled" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, gap: 14, paddingHorizontal: layout.screenMargin, paddingTop: 8, paddingBottom: 28 + insets.bottom }}>
      <Text variant="t34" accessibilityRole="header" maxFontSizeMultiplier={1.5}>{swapping ? 'Swap exercise' : 'Add exercise'}</Text>
      {swapping ? <Text variant="t15" own tone="muted">{`In place of ${swapping.name}. Sets you’ve ticked stay.`}</Text> : null}
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: MIN_TOUCH, paddingHorizontal: 14, borderRadius: layout.controlRadius, borderWidth: 1, borderColor: colors.button, backgroundColor: colors.surface }}>
        <Icon name="search" tone="muted" />
        <TextInput testID="exercise-search" accessibilityLabel="Search exercises" value={query} onChangeText={setQuery} placeholder="Search exercises" placeholderTextColor={colors.muted} autoCorrect={false} returnKeyType="search" maxLength={60}
          style={{ fontFamily: BODY_FONT, fontSize: 15, flex: 1, minHeight: MIN_TOUCH, paddingVertical: 8, color: colors.text }} />
      </View>
      {recent.length ? (
        <>
          <Text variant="label" accessibilityRole="header">Recent</Text>
          {group(recent.map((x, i) => (
            <Row key={x.key} first={!i} m={x.movement} verb={verb} sub={lastLine(x.last)} onPress={() => onPick({ ...repeatOf(x.last.workout).exercises.find((e) => movementKey(e) === x.key)!, note: null, superset: undefined })} />
          )))}
        </>
      ) : null}
      {staples.length ? (
        <>
          <Text variant="label" accessibilityRole="header">Runner staples</Text>
          {group(staples.map((s, i) => <Row key={movementKey(s)} first={!i} m={s} verb={verb} sub={s.group} onPress={() => onPick(plannedStaple(s))} />))}
        </>
      ) : null}
      {more.found.length ? (
        <>
          <Text variant="label" accessibilityRole="header">More exercises</Text>
          {group(more.found.map((m, i) => <Row key={movementKey(m)} first={!i} m={m} verb={verb} sub={m.group} onPress={() => onPick(plannedListed(m))} />))}
          {more.total > more.found.length ? <Text testID="more-exercises" variant="t15" tone="muted">{`${CATALOGUE_SHOWN} of ${more.total}. Type another word to narrow it down.`}</Text> : null}
        </>
      ) : null}
      {own && !isListed ? (
        <>
          <Text variant="label" accessibilityRole="header">Your own</Text>
          {group(<Row first m={own} verb={verb} sub={own.measure === 'time' ? 'Timed, 3 sets' : own.load === 'body' ? 'Bodyweight, 3 sets' : own.load === 'each' ? 'A weight in each hand, 3 sets' : 'With a weight, 3 sets'}
            onPress={() => onPick({ ...own, sets: 3, amount: own.measure === 'time' ? 30 : 10, kg: null, rest: null, note: null })} />)}
        </>
      ) : null}
    </ScrollView>
  );
}
