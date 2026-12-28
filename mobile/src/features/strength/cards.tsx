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
import { aboutMinutes } from './planned';
import { allSets, doneCount, elapsed, exercisesWords, loadText, restWords, savedLine, schemeText, type PlannedExercise, type PlannedWorkout, type Workout } from './model';
import { ExerciseName, Figures, OpenRow } from './parts';
import type { WeightUnit } from './weight';

/** The last saved workout of the same plan session's name: "last done Mon 21 Dec", and how long it took. */
export const lastRun = (saved: Workout[], title: string): Workout | null => saved.find((w) => w.title === title && w.exercises.length) ?? null;

/** "About 35 min · 5 exercises". */
export function aboutLine(p: PlannedWorkout, saved: Workout[], defaultRest: number): string {
  if (!p.exercises.length) return 'Strength';
  return `About ${aboutMinutes(p, defaultRest, lastRun(saved, p.title))} min · ${exercisesWords(p.exercises.length)}`;
}

/** The planned exercises in Today's card: a name and "3 × 8 each". */
export function PlannedLines({ exercises }: { exercises: PlannedExercise[] }) {
  const { colors } = useTheme();
  if (!exercises.length) return null;
  return (
    <View testID="planned-lines" style={{ gap: 8, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12 }}>
      {exercises.map((e, i) => (
        <View key={i} accessible accessibilityLabel={`${e.name}, ${schemeText(e, e.sets, e.amount)}`} style={{ flexDirection: 'row', gap: 12 }}>
          <Text variant="t15" own style={{ flex: 1 }}>{e.name}</Text>
          <Text variant="t15" own numeric tone="text2" style={{ minWidth: 76 }}>{schemeText(e, e.sets, e.amount, true)}</Text>
        </View>
      ))}
    </View>
  );
}

/** "Weights come from last time. Rest 90 s between sets, 60 s for the plank." */
export function plannedNote(p: PlannedWorkout, saved: Workout[], defaultRest: number): string {
  const loaded = p.exercises.filter((e) => e.load !== 'body');
  const known = loaded.filter((e) => e.kg != null || lastOf(saved, e));
  const weights = !loaded.length ? null : known.length === loaded.length ? 'Weights come from last time.' : known.length ? 'Weights come from last time, where you’ve logged one.' : 'Add your weights as you go. They’re here next time.';
  const rests = new Map<number, PlannedExercise[]>();
  for (const e of p.exercises) { const s = e.rest ?? defaultRest; rests.set(s, [...(rests.get(s) ?? []), e]); }
  const [main, ...others] = [...rests].sort((a, b) => b[1].length - a[1].length);
  const lower = (t: string) => `${t.charAt(0).toLowerCase()}${t.slice(1)}`;
  const odd = others.length === 1 && others[0][1].length === 1 ? `, ${restWords(others[0][0])} for the ${lower(others[0][1][0].name)}` : others.length ? ', unless an exercise says otherwise' : '';
  return [weights, main ? `Rest ${restWords(main[0])} between sets${odd}.` : null].filter(Boolean).join(' ');
}

/** The session screen's list (design WF01). */
export function PlannedCard({ p, saved, unit }: { p: PlannedWorkout; saved: Workout[]; unit: WeightUnit }) {
  const { colors } = useTheme();
  return (
    <Card testID="planned-exercises" style={{ paddingVertical: 2, gap: 0 }}>
      {p.exercises.map((e, i) => {
        const kg = lastOf(saved, e)?.sets[0]?.kg ?? e.kg;
        const right = e.measure === 'time' ? 'Hold' : e.load === 'body' ? 'Bodyweight' : loadText(e, kg, unit);
        return (
          <View key={i} accessible accessibilityLabel={[`${i + 1}, ${e.name}`, e.equipment, schemeText(e, e.sets, e.amount), right, e.note].filter(Boolean).join(', ')}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12, paddingVertical: 10, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
            <View style={{ minWidth: 24, minHeight: 24, borderRadius: 12, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.sunken }}><Text variant="t12" mono numeric tone="muted" maxFontSizeMultiplier={1.3}>{String(i + 1)}</Text></View>
            <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
              <ExerciseName of={e} />
              <Text variant="t12" own numeric tone="text2">{schemeText(e, e.sets, e.amount)}</Text>
              {e.note ? <Text variant="t12" own tone="muted">{e.note}</Text> : null}
            </View>
            {right ? <Text variant="t15" own numeric tone="text2" style={{ flexShrink: 0, maxWidth: '45%', textAlign: 'right' }}>{right}</Text> : null}
          </View>
        );
      })}
    </Card>
  );
}

/** Today, with a workout open: where it is, and the way back to it (design WS05). */
export function InProgressCard({ w, now, brand, onResume, onDiscard }: { w: Workout; now: number; brand: boolean; onResume: () => void; onDiscard: () => void }) {
  const paused = w.runningSince == null, done = doneCount(w), sets = allSets(w).length;
  return (
    <Card testID="strength-in-progress">
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', columnGap: 12 }}>
        <Text variant="label">Workout in progress</Text>
        <Text variant="t12" numeric tone="muted">{paused ? `Paused at ${mmss(elapsed(w, now))}` : mmss(elapsed(w, now))}</Text>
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
export const sessionLastDone = (saved: Workout[], title: string): string | null => { const w = lastRun(saved, title); return w ? `last done ${dayDate(w.date)}` : null; };
