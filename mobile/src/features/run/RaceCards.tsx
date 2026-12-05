// A race's result (Dec 5), under the headline and the stat tiles of Run Detail: "Goal vs actual" (time and
// average pace, and how far apart; only with a goal), "How it unfolded" (one line: the halves, the fastest
// km, heart rate), the goal pace km by km (an accordion, closed: target, actual and a small ahead or behind),
// and "Recovery next few days". Every word and number is the server's (garmin_mcp/race_result.py); a part it
// did not send is not drawn, and with no goal there is no placeholder for one. Behind the goal pace is amber
// and says "behind" in words, never red; ahead says "ahead".
import { useState } from 'react';
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { AccordionRow } from '../../ui/AccordionRow';
import { Card } from '../../ui/Card';
import { SectionLabel } from '../../ui/SectionLabel';
import { Mark, Status } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { shown } from './format';
import type { RaceResult, RaceRow } from './model';

const COL = { pace: 64, delta: 84 } as const;

function GoalVsActual({ goal }: { goal: NonNullable<RaceResult['goal']> }) {
  const { colors } = useTheme();
  const cell = { flex: 1, minWidth: 0 } as const;
  const rows = [{ what: 'Time', goal: goal.goal_time, actual: goal.actual_time }, { what: 'Avg pace', goal: goal.goal_pace, actual: goal.actual_pace }];
  return (
    <Card testID="race-goal">
      <SectionLabel>Goal vs actual</SectionLabel>
      <View>
        <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 6 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
          <View style={{ ...cell, flex: 0.8 }} />
          <Text variant="t12" tone="muted" style={cell}>Goal</Text>
          <Text variant="t12" tone="muted" style={cell}>Actual</Text>
        </View>
        {rows.map((r) => (
          <View key={r.what} accessible accessibilityLabel={`${r.what}: goal ${r.goal}, actual ${r.actual}`}
            style={{ flexDirection: 'row', gap: 8, paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.line }}>
            <Text variant="t15" style={{ ...cell, flex: 0.8 }}>{r.what}</Text>
            <Text variant="t15" tone="text2" numeric style={cell}>{r.goal}</Text>
            <Text variant="t15" weight="semibold" numeric style={cell}>{r.actual}</Text>
          </View>
        ))}
      </View>
      <Status testID="race-delta" tone={goal.beat ? 'good' : 'warn'} mark={goal.beat ? 'check' : 'up'} size={15}
        word={`${goal.time_delta} · ${goal.pace_delta}`} />
    </Card>
  );
}

function RowLine({ r, first }: { r: RaceRow; first: boolean }) {
  const { colors } = useTheme();
  return (
    <View testID={`race-row-${r.label}`} accessible accessibilityLabel={`${r.label}, target ${r.target}, ${r.pace}, ${r.delta}`}
      style={[{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 6 }, !first && { borderTopWidth: 1, borderTopColor: colors.line }]}>
      <Text variant="t15" tone="muted" numeric style={{ flex: 1, flexShrink: 1 }}>{r.label}</Text>
      <Text variant="t15" tone="muted" numeric style={{ width: COL.pace, textAlign: 'right' }}>{shown(r.target)}</Text>
      <Text variant="t15" weight="semibold" numeric style={{ width: COL.pace, textAlign: 'right' }}>{shown(r.pace)}</Text>
      <Text variant="t12" tone={r.ahead === false ? 'warn' : 'text2'} numeric style={{ width: COL.delta, textAlign: 'right' }}>{r.delta}</Text>
    </View>
  );
}

function GoalPaceRows({ race }: { race: RaceResult }) {
  const [open, setOpen] = useState(false);
  const rows = race.rows ?? [];
  const unit = race.rows_unit ?? 'km';
  const count = `${rows.length} ${rows.length === 1 ? 'row' : 'rows'}`;
  return (
    <Card testID="race-rows" style={{ paddingVertical: 6 }}>
      <AccordionRow testID="race-rows-accordion" caps label={`${race.rows_label ?? 'Goal pace'} · by ${unit}`}
        value={open ? 'Hide rows' : `Show ${count}`} spoken={`${race.rows_label ?? 'Goal pace'} by ${unit}, ${count}`}
        expanded={open} onToggle={() => setOpen(!open)}>
        <View testID="race-rows-table" style={{ paddingBottom: 12 }}>
          <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 6 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <Text variant="t12" tone="muted" style={{ flex: 1 }}>{unit === 'mi' ? 'Mile' : 'Km'}</Text>
            <Text variant="t12" tone="muted" style={{ width: COL.pace, textAlign: 'right' }}>Target</Text>
            <Text variant="t12" tone="muted" style={{ width: COL.pace, textAlign: 'right' }}>Actual</Text>
            <Text variant="t12" tone="muted" style={{ width: COL.delta, textAlign: 'right' }}>Vs goal</Text>
          </View>
          {rows.map((r, i) => <RowLine key={`${i}:${r.label}`} r={r} first={i === 0} />)}
        </View>
      </AccordionRow>
    </Card>
  );
}

export function RaceCards({ race }: { race: RaceResult }) {
  const good = race.story?.kind === 'negative' || race.story?.kind === 'even';
  return (
    <>
      {race.goal ? <GoalVsActual goal={race.goal} /> : null}
      {race.story ? (
        <Card testID="race-story">
          <SectionLabel>How it unfolded</SectionLabel>
          <View accessible accessibilityLabel={race.story.text} style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
            <View style={{ width: 16, paddingTop: 3 }}>{good ? <Mark mark="check" tone="good" /> : null}</View>
            <Text variant="t15" tone="text2" numeric style={{ flex: 1 }}>{race.story.text}</Text>
          </View>
        </Card>
      ) : null}
      {race.goal && race.rows?.length ? <GoalPaceRows race={race} /> : null}
      <Card testID="race-recovery">
        <SectionLabel>{race.recovery.head}</SectionLabel>
        <Text variant="t15" tone="text2">{race.recovery.text}</Text>
      </Card>
    </>
  );
}
