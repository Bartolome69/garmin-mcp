// Splits: a disclosure, closed until the runner opens it. Open, a km (or mile) by km table with the
// pace and heart rate of each; a missing value is "—", and the heart-rate column goes when the run has none.
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { bpm, shown } from './format';
import type { RunDetail, Split } from './model';

const paceOf = (s: Split, unit: string) => (s.rest ? s.pace : s.partial ? `${s.time} (${s.pace} ${unit})` : s.pace);

export function Splits({ d, rows }: { d: RunDetail; rows: Split[] }) {
  const { colors } = useTheme();
  const [open, setOpen] = useState(false);
  const hasHr = d.has_hr !== false;
  const unit = d.pace_unit ?? '/km';
  const total = d.km != null ? `${d.km} ${d.unit ?? 'km'}` : null;
  const word = d.unit === 'mi' ? 'Mile' : 'Km';
  return (
    <Card testID="splits" style={{ paddingVertical: 0, paddingHorizontal: 14, gap: 0 }}>
      <Pressable testID="splits-toggle" accessibilityRole="button" accessibilityLabel={`Splits${total ? `, ${total}` : ''}`}
        accessibilityState={{ expanded: open }} onPress={() => setOpen(!open)}
        style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', minHeight: MIN_TOUCH, gap: 8 }}>
        <Text variant="headline">{total ? `Splits · ${total}` : 'Splits'}</Text>
        <Icon name={open ? 'chevronUp' : 'chevronDown'} tone="muted" />
      </Pressable>
      {open ? (
        <View testID="splits-table" style={{ paddingBottom: 8 }}>
          <View style={{ flexDirection: 'row', gap: 8, paddingVertical: 4 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <Text variant="kicker" tone="muted" style={{ flex: 1 }}>{word}</Text>
            <Text variant="kicker" tone="muted" style={{ flex: 1.4, textAlign: 'right' }}>Pace</Text>
            {hasHr ? <Text variant="kicker" tone="muted" style={{ flex: 0.8, textAlign: 'right' }}>HR</Text> : null}
          </View>
          {rows.map((s, i) => (
            <View key={`${i}:${s.km}`} accessible accessibilityLabel={[s.rest ? 'Jogs' : `${word} ${s.km}`, paceOf(s, unit), hasHr && s.hr ? `${s.hr} bpm` : null].filter(Boolean).join(', ')}
              style={{ flexDirection: 'row', gap: 8, paddingVertical: 7, borderTopWidth: 1, borderTopColor: colors.hairline }}>
              <Text variant="subhead" tone="muted" numeric style={{ flex: 1 }}>{s.rest ? 'Jogs' : s.km}</Text>
              <Text variant="subhead" numeric style={{ flex: 1.4, textAlign: 'right', fontWeight: '600' }}>{shown(paceOf(s, unit))}</Text>
              {hasHr ? <Text variant="subhead" tone="text2" numeric style={{ flex: 0.8, textAlign: 'right' }}>{bpm(s.hr)}</Text> : null}
            </View>
          ))}
        </View>
      ) : null}
    </Card>
  );
}
