// A session's steps (build prompt, section 5.6): one line per step, repeats grouped
// in a "10 ×" block, the target range per km (or heart rate / power). Drawn the same
// on session detail and in the builder (section 5.7).
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { segmentColour } from '../../ui/session/WorkoutBar';
import { Text } from '../../ui/Text';
import type { SessionType } from '../today/model';
import { mmss } from '../../domain/format';
import { paces } from '../../domain/paces';
import { paceSeconds, paceUnit, unitName, unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import type { Basis, StepItem, StepRow, Target } from './model';

/** The words for a target, re-stepped Easier (−) or Harder (+) when it's a pace from the basis race. */
export function targetWords(t: Target, basis: Basis | null, step: number): string {
  switch (t.kind) {
    case 'pace': {
      const range = step && t.zone && basis
        ? paces(basis.raceKm, basis.raceSeconds, { raceDate: basis.raceDate, step }).zones[t.zone]
        : t.range;
      return `${mmss(paceSeconds(range[0]))}–${mmss(paceSeconds(range[1]))}`;  // per km underneath, per mile for a runner on miles
    }
    case 'hr': return `${t.range[0]}–${t.range[1]} bpm`;
    case 'power': return `${t.range[0]}–${t.range[1]} W`;
    case 'easy': return 'easy';
    default: return '';
  }
}

function Step({ row, type, basis, step, first }: { row: StepRow; type: SessionType; basis: Basis | null; step: number; first: boolean }) {
  const { colors } = useTheme();
  useUnits();
  const target = targetWords(row.target, basis, step);
  return (
    <View accessible accessibilityLabel={`${unitText(`${row.name}, ${row.detail}`)}${target ? `, ${target.replace('–', ' to ')}${row.target.kind === 'pace' ? ` per ${unitName() === 'mi' ? 'mile' : 'km'}` : ''}` : ''}`}  /* the target is already in the runner's unit */
      style={{ flexDirection: 'row', alignItems: 'center', gap: 10, minHeight: 40, paddingVertical: 6, borderTopWidth: first ? 0 : 1, borderTopColor: colors.line }}>
      <View style={{ width: 6, height: 26, borderRadius: 3,
        backgroundColor: row.kind === 'work' ? segmentColour(type) : colors.line }} />
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text variant="t15" style={{ fontWeight: '600' }} numeric>{row.name}</Text>
        <Text variant="t12" tone="muted">{row.detail}</Text>
      </View>
      {target ? <Text variant="t15" numeric>{target}</Text> : null}
    </View>
  );
}

/** header replaces the "Steps" kicker (the builder puts the type chip and estimate there). */
export function StepsCard({ steps, type, basis, step, header, testID = 'steps' }: {
  steps: StepItem[]; type: SessionType; basis: Basis | null; step: number; header?: ReactNode; testID?: string;
}) {
  const { colors } = useTheme();
  useUnits();
  const unit = steps.some((s) => (s.kind === 'repeat' ? s.steps : [s]).some((r) => r.target.kind === 'pace')) ? paceUnit() : '';
  return (
    <Card testID={testID} style={{ paddingVertical: 10, gap: 2 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', paddingBottom: 6 }}>
        {header ?? <Text variant="label" accessibilityRole="header" tone="muted">Steps</Text>}
        {unit && !header ? <Text variant="label" tone="muted" style={{ textTransform: 'none' }}>{unit}</Text> : null}
      </View>
      {steps.map((s, i) => (s.kind === 'repeat' ? (
        <View key={i} testID="repeat" accessible={false}
          style={{ borderWidth: 1, borderColor: colors.line, borderRadius: 12, paddingHorizontal: 12, paddingTop: 8, marginVertical: 6 }}>
          {/* In the flow, not over the border: at large text a label laid over the box would sit on the first step. */}
          <Text variant="label" accessibilityLabel={`Repeat ${s.times} times`} numeric style={{ fontWeight: '700' }}>{`${s.times} ×`}</Text>
          {s.steps.map((r, j) => <Step key={j} row={r} type={type} basis={basis} step={step} first={j === 0} />)}
        </View>
      ) : <Step key={i} row={s} type={type} basis={basis} step={step} first={i === 0} />))}
    </Card>
  );
}
