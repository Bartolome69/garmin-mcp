// Strength on the screens that aren't its own: Today's card for the one in progress and the one done today, the planned
// session's exercises (Today and the session screen), Progress's card, and the way in on a rest day.
import { Pressable, View } from 'react-native';

import { dayDate, mmss } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { SectionLabel } from '../../ui/SectionLabel';
import { TypeTag } from '../../ui/session/TypeTag';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { lastOf, type StrengthCard as CardVM } from './history';
import { loggedLine } from './logged';
import { allSets, doneCount, elapsed, inGroups, loadText, planScheme, savedLine, type PlannedExercise, type PlannedWorkout, type Workout } from './model';
import { ExerciseName, Figures, OpenRow } from './parts';
import type { WeightUnit } from './weight';

/** The planned exercises in Today's card: a name and "3 × 8 each", a superset's joined by a line down their side. */
export function PlannedLines({ exercises }: { exercises: PlannedExercise[] }) {
  const { colors } = useTheme();
  if (!exercises.length) return null;
  return (
    <View testID="planned-lines" style={{ gap: 12, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12 }}>
      {inGroups(exercises).map((group, g) => (
        <View key={g} style={{ gap: 6, ...(group.length > 1 ? { borderLeftWidth: 2, borderLeftColor: colors.button, paddingLeft: 10 } : null) }}>
          {group.map((e, i) => (
            <View key={i} accessible accessibilityLabel={`${group.length > 1 ? 'Superset, ' : ''}${e.name}, ${planScheme(e)}`} style={{ flexDirection: 'row', gap: 12 }}>
              <Text variant="t15" own style={{ flex: 1 }}>{e.name}</Text>
              <Text variant="t15" own numeric tone="text2" style={{ minWidth: 76 }}>{planScheme(e, true)}</Text>
            </View>
          ))}
        </View>
      ))}
    </View>
  );
}

/** The session screen's list (design WF01). A superset's exercises sit under its name, with no line between them. */
export function PlannedCard({ p, saved, unit }: { p: PlannedWorkout; saved: Workout[]; unit: WeightUnit }) {
  const { colors } = useTheme();
  let n = 0;
  return (
    <Card testID="planned-exercises" style={{ paddingVertical: 2, gap: 0 }}>
      {inGroups(p.exercises).map((group, g) => (
        <View key={g} style={{ borderTopWidth: g ? 1 : 0, borderTopColor: colors.line }}>
          {group.length > 1 ? <Text variant="label" style={{ paddingTop: 12 }}>Superset</Text> : null}
          {group.map((e) => {
            const kg = lastOf(saved, e)?.sets[0]?.kg ?? e.kg;
            const right = e.load === 'body' ? null : loadText(e, kg, unit);
            n += 1;
            return (
              <View key={n} accessible accessibilityLabel={[`${n}, ${e.name}`, e.equipment, planScheme(e), right, e.note].filter(Boolean).join(', ')}
                style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10 }}>
                <View style={{ minWidth: 24, minHeight: 24, borderRadius: 12, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.sunken }}><Text variant="t12" mono numeric tone="muted" maxFontSizeMultiplier={1.3}>{String(n)}</Text></View>
                <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
                  <ExerciseName of={e} />
                  <Text variant="t12" own numeric tone="text2">{planScheme(e)}</Text>
                  {e.note ? <Text variant="t12" own tone="muted">{e.note}</Text> : null}
                </View>
                {right ? <Text variant="t15" own numeric tone="text2" style={{ flexShrink: 0, maxWidth: '45%', textAlign: 'right' }}>{right}</Text> : null}
              </View>
            );
          })}
        </View>
      ))}
    </Card>
  );
}

/** Today, with a workout open: where it is, and the way back to it (design WS05). */
export function InProgressCard({ w, now, brand, onResume, onDiscard }: { w: Workout; now: number; brand: boolean; onResume: () => void; onDiscard: () => void }) {
  const paused = w.runningSince == null, done = doneCount(w), sets = allSets(w).length;
  return (
    <Card testID="strength-in-progress">
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', columnGap: 12 }}>
        <Text variant="label">{w.past ? 'Adding your sets' : 'Workout in progress'}</Text>
        <Text variant="t12" numeric tone="muted">{w.past ? dayDate(w.date) : paused ? `Paused at ${mmss(elapsed(w, now))}` : mmss(elapsed(w, now))}</Text>
      </View>
      <View style={{ gap: 6 }}>
        <TypeTag type="strength" />
        <Text variant="t28" own accessibilityRole="header">{w.title}</Text>
      </View>
      <Text variant="t15" tone="text2">{done ? `${done} of ${sets} sets ticked. Everything you ticked is saved on this phone.` : 'No sets ticked yet.'}</Text>
      <View>
        <Button label="Resume workout" kind="primary" brand={brand} onPress={onResume} />
        <TextLink label="Discard workout" chevron={false} onPress={onDiscard} style={{ marginTop: 4 }} />
      </View>
    </Card>
  );
}

/** Today, once today's is saved: it opens the saved workout. */
export function DoneStrengthCard({ w, onOpen }: { w: Workout; onOpen: () => void }) {
  const line = `Done · ${loggedLine(w)}`;
  return (
    <Card variant="row" testID="strength-done" label={`Strength, ${w.title}, ${line}`} onPress={onOpen} icon={<Mark mark="check" tone="good" size={22} />}>
      <TypeTag type="strength" size={12} />
      <Text variant="t15" own weight="semibold">{w.title}</Text>
      <Text variant="t12" own numeric tone="text2">{line}</Text>
    </Card>
  );
}

/** The quiet way to log a workout nobody planned (design WS07). */
export function LogLink({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable testID="log-strength" accessibilityRole="button" accessibilityLabel={label} onPress={onPress}
      style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', alignSelf: 'flex-start', gap: 8, minHeight: MIN_TOUCH, opacity: pressed ? 0.6 : 1 })}>
      <Icon name="dumbbell" tone="muted" />
      <Text variant="t15" weight="semibold" style={{ flexShrink: 1 }}>{label}</Text>
      <Icon name="chevronRight" size={16} tone="muted" />
    </Pressable>
  );
}

/** Progress's Strength card (design WS09). */
export function StrengthProgressCard({ vm, onOpen, onExercises }: { vm: CardVM; onOpen: (id: string) => void; onExercises: () => void }) {
  const { colors } = useTheme();
  return (
    <Card testID="strength-card">
      <SectionLabel right={<Text variant="t12" tone="muted">Last 4 weeks</Text>}>Strength</SectionLabel>
      <Text variant="t20" own numeric accessibilityRole="header">{vm.headline}</Text>
      <Figures testID="strength-figures" items={[{ label: 'This week', value: vm.week }, { label: 'Avg time', value: vm.avgMinutes ? `${vm.avgMinutes} min` : '–' }, { label: 'Sets', value: String(vm.sets) }]} />
      <View style={{ height: 1, backgroundColor: colors.line, marginHorizontal: -layout.cardPadding }} />
      <View>
        <Text variant="label" accessibilityRole="header" style={{ marginBottom: 4 }}>Recent workouts</Text>
        {vm.recent.map((w, i) => <OpenRow key={w.id} testID={`recent-${w.id}`} first={!i} title={w.title} sub={savedLine(w)} onPress={() => onOpen(w.id)} />)}
        <TextLink label="All exercises" onPress={onExercises} style={{ marginTop: 6 }} />
      </View>
    </Card>
  );
}

