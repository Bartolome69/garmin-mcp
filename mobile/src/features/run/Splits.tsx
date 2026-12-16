// Splits (design brief): an accordion card, closed until the runner opens it ("SPLITS · 10.7 KM",
// "Show 11 rows"). Open, a grid: Km narrow and left-aligned, Pace and HR fixed-width and
// right-aligned, every figure in tabular numerals. A last part-kilometre keeps its pace in the
// Pace column and says its distance in the Km cell ("0.7 km") with its time under it. The recovery
// jogs and strides, which aren't kilometres, are muted lines under the table. For a session with
// reps the kilometres are grouped Warm-up, Reps, Cool-down (splitRows.ts), and a rep kilometre has a
// quiet tint with its mark: a check in its target, an arrow off it (never colour alone). A missing
// value is "—", and the heart-rate column goes when the run has none.
import { useState } from 'react';
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { AccordionRow } from '../../ui/AccordionRow';
import { Card } from '../../ui/Card';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { bpm, shown } from './format';
import type { RunDetail, Split } from './model';
import { splitTable, type SplitRow } from './splitRows';

/** The grid's fixed columns (pt): Pace and HR the same width, so the figures line up down the table. */
export const SPLIT_COL = { pace: 72, hr: 56, mark: 16 } as const;
/** Row padding: 6 top and bottom (was 8): a denser table; the rows aren't buttons. */
const ROW_PAD = 6;

function SplitLine({ r, hasHr, first }: { r: SplitRow; hasHr: boolean; first: boolean }) {
  const { colors, derived } = useTheme();
  const rep = r.phase === 'reps';
  const tone = r.onTarget === false ? 'warn' : 'good';
  return (
    <View testID={`split-${r.km}`} accessible accessibilityLabel={r.spoken}
      style={[{ flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: ROW_PAD, paddingHorizontal: 8, marginHorizontal: -8 },
        !first && { borderTopWidth: 1, borderTopColor: colors.line },
        rep && { backgroundColor: derived.tint(tone) }]}>
      <View style={{ flex: 1, flexDirection: 'row', alignItems: 'center', gap: 6, minWidth: 0 }}>
        <View style={{ flexShrink: 1 }}>
          <Text variant="t15" tone={rep ? 'text' : 'muted'} weight={rep ? 'semibold' : undefined} numeric>{r.km}</Text>
          {r.sub ? <Text variant="t12" tone="muted" numeric>{r.sub}</Text> : null}
        </View>
        {rep && r.onTarget != null ? <Mark mark={r.onTarget ? 'check' : 'bang'} tone={tone} label={r.onTarget ? 'in target' : 'short of target'} /> : null}
      </View>
      <Text variant="t15" weight="semibold" numeric style={{ width: SPLIT_COL.pace, textAlign: 'right' }}>{shown(r.pace)}</Text>
      {hasHr ? <Text variant="t15" tone="text2" numeric style={{ width: SPLIT_COL.hr, textAlign: 'right' }}>{bpm(r.hr ?? undefined)}</Text> : null}
    </View>
  );
}

export function Splits({ d, rows }: { d: RunDetail; rows: Split[] }) {
  const { colors } = useTheme();
  const [open, setOpen] = useState(false);
  const table = splitTable(d, rows);
  const total = d.km != null ? `${d.km} ${d.unit ?? 'km'}` : null;
  const kms = table.items.filter((x) => x.kind === 'split').length;
  const count = `${kms} ${kms === 1 ? 'row' : 'rows'}`;
  return (
    <Card style={{ paddingVertical: 6 }}>
      <AccordionRow testID="splits" caps label={total ? `Splits · ${total}` : 'Splits'} value={open ? 'Hide rows' : `Show ${count}`}
        spoken={`Splits${total ? `, ${total}` : ''}, ${count}`} expanded={open} onToggle={() => setOpen(!open)}>
        <View testID="splits-table" style={{ paddingBottom: 12 }}>
          <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 6 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <Text variant="t12" tone="muted" style={{ flex: 1 }}>{d.pace_unit === '/mi' ? 'Mile' : 'Km'}</Text>
            <Text variant="t12" tone="muted" style={{ width: SPLIT_COL.pace, textAlign: 'right' }}>Pace</Text>
            {table.hasHr ? <Text variant="t12" tone="muted" style={{ width: SPLIT_COL.hr, textAlign: 'right' }}>HR</Text> : null}
          </View>
          {table.items.map((x, i) => (x.kind === 'group' ? (
            <View key={x.key} testID={`split-group-${x.label}`} style={{ paddingTop: i ? 10 : 2, paddingBottom: 4, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
              <Text variant="label" accessibilityRole="header" numeric>{x.label}</Text>
            </View>
          ) : (
            <SplitLine key={x.key} r={x} hasHr={table.hasHr} first={i === 0 || table.items[i - 1].kind === 'group'} />
          )))}
          {table.extras.length ? (
            <View testID="splits-extras" style={{ gap: 4, paddingTop: 8, borderTopWidth: 1, borderTopColor: colors.line }}>
              {table.extras.map((e) => (
                <Text key={e.key} variant="t12" tone="muted" numeric accessibilityLabel={e.spoken}>{e.text}</Text>
              ))}
            </View>
          ) : null}
        </View>
      </AccordionRow>
    </Card>
  );
}
