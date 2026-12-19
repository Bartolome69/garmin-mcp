// The run read back against the last session of the same type (design brief, Dec 19): a small table of
// the earlier day and today, rep pace and rep heart rate, every number the server's. What it means, and
// what the reps showed, is said once, in the take under the verdict (today/coachNote.ts), not here.
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import type { Compare } from './model';

/** The earlier day against today, rep pace and rep heart rate, from the server's two sides. */
function CompareTable({ compare, unit }: { compare: Compare; unit: string }) {
  const { colors } = useTheme();
  const { this: now, before } = compare;
  if (!now?.pace || !before?.pace) return null;
  const reps = compare.basis === 'reps';
  const rows = [
    { what: reps ? 'Rep pace' : 'Pace', then: `${before.pace} ${unit}`, today: `${now.pace} ${unit}` },
    ...(now.hr != null && before.hr != null ? [{ what: reps ? 'Rep HR' : 'HR', then: `${before.hr} bpm`, today: `${now.hr} bpm` }] : []),
  ];
  const cell = { flex: 1, minWidth: 0 } as const;
  return (
    <View testID="compare-table">
      <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 8 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        <View style={{ ...cell, flex: 1.35 }} />
        <Text variant="t12" tone="muted" numeric style={cell}>{compare.day_text}</Text>
        <Text variant="t12" tone="muted" style={cell}>Today</Text>
      </View>
      {rows.map((r) => (
        <View key={r.what} accessible accessibilityLabel={`${r.what}: ${compare.day_text} ${r.then}, today ${r.today}`}
          style={{ flexDirection: 'row', gap: 8, paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.line }}>
          <Text variant="t15" style={{ ...cell, flex: 1.35 }}>{r.what}</Text>
          <Text variant="t15" tone="text2" numeric style={cell}>{r.then}</Text>
          <Text variant="t15" weight="semibold" numeric style={cell}>{r.today}</Text>
        </View>
      ))}
    </View>
  );
}

/** "Last time": the earlier session of the same kind against today, as numbers only (the run's one take,
 * at the top of the page, says what it means). The server's caveat stays when the two are not like for like. */
export function CompareCard({ compare, unit = '/km' }: { compare?: Compare; unit?: string }) {
  if (!compare?.this?.pace || !compare.before?.pace) return null;
  return (
    <Card testID="compare">
      <SectionLabel>Last time</SectionLabel>
      <CompareTable compare={compare} unit={unit} />
      {compare.note ? <Text testID="compare-note" variant="t12" tone="muted">{compare.note}</Text> : null}
    </Card>
  );
}
