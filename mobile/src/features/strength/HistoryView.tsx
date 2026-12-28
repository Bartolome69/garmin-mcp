// One exercise over time (design WF12): the best set, the heaviest set of each session as a line, and every session's
// sets. And the list of exercises done (WS10), which opens these.
import { Pressable, View } from 'react-native';
import { Polyline } from 'react-native-svg';

import { dayDate, mmss, shortDate } from '../../domain/format';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { AxisText, ChartFrame, Dot, Gridlines } from '../../ui/chart';
import { Screen } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { bestLine, exercisesDone, historyOf, type History } from './history';
import { previousText, setText, type Workout } from './model';
import { ExerciseName, OpenRow } from './parts';
import { fromKg, type WeightUnit } from './weight';

const HEIGHT = 170, LEFT = 40, RIGHT = 10, TOP = 12, BOTTOM = 26;

/** Three gridlines round the values: equal steps, whole or half figures. */
export function gridFor(values: number[]): number[] {
  const min = Math.min(...values), max = Math.max(...values);
  const step = [0.5, 1, 2.5, 5, 10, 20, 25, 50, 100].find((s) => Math.floor(min / s) * s + 2 * s >= max) ?? Math.ceil((max - min) / 2);
  const low = Math.max(0, Math.floor(min / step) * step);
  return [low, low + step, low + 2 * step];
}

function Line({ h, unit }: { h: History; unit: WeightUnit }) {
  const { colors } = useTheme();
  const values = h.points.map((p) => (h.counts === 'weight' ? fromKg(p.value, unit) : p.value));
  const grid = gridFor(values), low = grid[0], high = grid[2];
  const say = (v: number) => (h.counts === 'time' ? mmss(v) : String(v));
  const first = h.points[0], last = h.points[h.points.length - 1];
  const words = h.counts === 'weight' ? ` ${unit}` : h.counts === 'reps' ? ' reps' : '';
  return (
    <ChartFrame testID="history-chart" height={HEIGHT} label={`${h.points.length} sessions, from ${say(values[0])}${words} on ${shortDate(first.date)} to ${say(values[values.length - 1])}${words} on ${shortDate(last.date)}`}>
      {(width) => {
        const x = (i: number) => LEFT + (values.length === 1 ? 0.5 : i / (values.length - 1)) * (width - LEFT - RIGHT - 8);
        const y = (v: number) => TOP + (1 - (v - low) / (high - low || 1)) * (HEIGHT - TOP - BOTTOM);
        return (
          <>
            <Gridlines ys={grid.map(y)} x0={LEFT} x1={width} />
            {grid.map((v) => <AxisText key={v} x={LEFT - 8} y={y(v) + 4} anchor="end">{say(v)}</AxisText>)}
            <Polyline points={values.map((v, i) => `${x(i)},${y(v)}`).join(' ')} fill="none" stroke={colors.text} strokeWidth={2} strokeLinejoin="round" />
            {values.map((v, i) => <Dot key={h.points[i].date + i} x={x(i)} y={y(v)} r={i === values.length - 1 ? 5 : 3} kind={i === values.length - 1 ? 'now' : 'done'} />)}
            <AxisText x={LEFT} y={HEIGHT - 6} anchor="start">{shortDate(first.date)}</AxisText>
            <AxisText x={width - 2} y={HEIGHT - 6} anchor="end">{shortDate(last.date)}</AxisText>
          </>
        );
      }}
    </ChartFrame>
  );
}

export function HistoryView({ saved, of: key, unit, onOpen }: { saved: Workout[]; of: string; unit: WeightUnit; onOpen: (workoutId: string) => void }) {
  const { colors } = useTheme();
  const h = historyOf(saved, key);
  if (!h) return <Screen testID="exercise-history"><Text variant="t15" tone="muted">Nothing logged for this exercise on this phone.</Text></Screen>;
  const top = h.counts === 'weight' ? 'Heaviest set' : h.counts === 'time' ? 'Longest set' : 'Most reps in a set';
  const n = h.points.length;
  return (
    <Screen testID="exercise-history">
      <View style={{ gap: 4 }}>
        <Text variant="label">Exercise history</Text>
        <ExerciseName of={h.movement} variant="t34" header />
      </View>
      <Card testID="best-set">
        <Text variant="label">{h.counts === 'time' ? 'Longest hold' : 'Best set'}</Text>
        <Text variant="t28" own numeric>{setText(h.movement, h.best.set, unit)}</Text>
        <Text variant="t12" numeric tone="text2">{dayDate(h.best.date)}</Text>
      </Card>
      {n > 1 ? (
        <Card>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 12 }}>
            <Text variant="label">{h.counts === 'weight' ? `${top}, ${unit}${h.movement.load === 'each' ? ' each' : ''}` : top}</Text>
            <Text variant="t12" own numeric tone="muted">{`${n} sessions`}</Text>
          </View>
          <Line h={h} unit={unit} />
        </Card>
      ) : null}
      <Card style={{ paddingBottom: 2, gap: 0 }}>
        <Text variant="label" accessibilityRole="header">{`By date${h.counts === 'weight' ? `, ${unit}${h.movement.load === 'each' ? ' each' : ''} × reps` : ''}`}</Text>
        {h.sessions.map(({ workout, exercise }, i) => {
          const date = dayDate(workout.date), sets = exercise.sets.map((s) => previousText(exercise, s, unit));
          return (
            <Pressable key={`${workout.id}-${exercise.id}`} accessibilityRole="button" accessibilityLabel={`${date}, ${sets.join(', ')}`} accessibilityHint="Opens the workout" onPress={() => onOpen(workout.id)}
              style={({ pressed }) => ({ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', columnGap: 12, minHeight: 52, paddingVertical: 10,
                borderTopWidth: i ? 1 : 0, borderTopColor: colors.line, opacity: pressed ? 0.6 : 1 })}>
              <Text variant="t15" weight="semibold" numeric>{date}</Text>
              <Text variant="t15" numeric tone="text2" style={{ flexShrink: 1, textAlign: 'right' }}>{sets.join(' · ')}</Text>
            </Pressable>
          );
        })}
      </Card>
    </Screen>
  );
}

export function ExercisesView({ saved, unit, onOpen }: { saved: Workout[]; unit: WeightUnit; onOpen: (key: string) => void }) {
  const list = exercisesDone(saved);
  return (
    <Screen testID="exercises">
      <View style={{ gap: 4 }}>
        <Text variant="label">Strength</Text>
        <Text variant="t34" accessibilityRole="header">Exercises</Text>
      </View>
      {list.length ? (
        <Card style={{ paddingVertical: 2, gap: 0, marginBottom: layout.cardGap }}>
          {list.map((x, i) => {
            const h = historyOf(saved, x.key);
            return <OpenRow key={x.key} first={!i} testID={`exercise-row-${x.key}`} title={<ExerciseName of={x.movement} />} name={`${x.movement.name}${x.movement.equipment ? `, ${x.movement.equipment}` : ''}`}
              sub={h ? bestLine(h, unit) : undefined} onPress={() => onOpen(x.key)} />;
          })}
        </Card>
      ) : <Text variant="t15" tone="muted">Exercises show here once you save a strength workout.</Text>}
    </Screen>
  );
}
