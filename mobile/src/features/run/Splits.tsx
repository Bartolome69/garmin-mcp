// Splits (design brief): an accordion card, closed until the runner opens it ("SPLITS · 10.7 KM",
// "Show 11 rows"). Open, a km by km table with the pace and heart rate of each; a missing value is
// "—", and the heart-rate column goes when the run has none.
import { useState } from 'react';
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { AccordionRow } from '../../ui/AccordionRow';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { bpm, shown } from './format';
import type { RunDetail, Split } from './model';

const paceOf = (s: Split, unit: string) => (s.rest ? s.pace : s.partial ? `${s.time} (${s.pace} ${unit})` : s.pace);

export function Splits({ d, rows }: { d: RunDetail; rows: Split[] }) {
  const { colors } = useTheme();
  const [open, setOpen] = useState(false);
  const hasHr = d.has_hr !== false;
  const unit = d.pace_unit ?? '/km';
  const total = d.km != null ? `${d.km} km` : null;
  const word = 'Km';
  const count = `${rows.length} ${rows.length === 1 ? 'row' : 'rows'}`;
  return (
    <Card style={{ paddingVertical: 6 }}>
      <AccordionRow testID="splits" caps label={total ? `Splits · ${total}` : 'Splits'} value={open ? 'Hide rows' : `Show ${count}`}
        spoken={`Splits${total ? `, ${total}` : ''}, ${count}`} expanded={open} onToggle={() => setOpen(!open)}>
        <View testID="splits-table" style={{ paddingBottom: 12 }}>
          <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 8 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <Text variant="t12" tone="muted" style={{ flex: 1 }}>{word}</Text>
            <Text variant="t12" tone="muted" style={{ flex: 1.4, textAlign: 'right' }}>Pace</Text>
            {hasHr ? <Text variant="t12" tone="muted" style={{ flex: 0.8, textAlign: 'right' }}>HR</Text> : null}
          </View>
          {rows.map((s, i) => (
            <View key={`${i}:${s.km}`} accessible accessibilityLabel={[s.rest ? 'Jogs' : `${word} ${s.km}`, paceOf(s, unit), hasHr && s.hr ? `${s.hr} bpm` : null].filter(Boolean).join(', ')}
              style={{ flexDirection: 'row', gap: 8, paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.line }}>
              <Text variant="t15" tone="muted" numeric style={{ flex: 1 }}>{s.rest ? 'Jogs' : s.km}</Text>
              <Text variant="t15" weight="semibold" numeric style={{ flex: 1.4, textAlign: 'right' }}>{shown(paceOf(s, unit))}</Text>
              {hasHr ? <Text variant="t15" tone="text2" numeric style={{ flex: 0.8, textAlign: 'right' }}>{bpm(s.hr)}</Text> : null}
            </View>
          ))}
        </View>
      </AccordionRow>
    </Card>
  );
}
