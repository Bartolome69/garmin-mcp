// Progress's plan strip: the plan's phases end to end, as Block draws them (the full name where it fits, else
// its initial, else nothing; never a cut word: stripLabel), with this week marked by a tick above the strip and
// named in words above it. One image for a screen reader, said as the week, the phases and what comes next.
import { useState } from 'react';
import { View, type LayoutChangeEvent } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { CHART_FALLBACK_WIDTH } from '../../ui/chart';
import { Text } from '../../ui/Text';
import { stripLabel } from '../plan/blockModel';
import type { PlanStripVM } from './model';

const STRIP = 20;
const TICK = 8;

export function PlanStrip({ p }: { p: PlanStripVM }) {
  const { colors, derived } = useTheme();
  const [width, setWidth] = useState<number | null>(null);
  const w = width ?? CHART_FALLBACK_WIDTH;
  const slot = w / p.weeks;
  const onLayout = (e: LayoutChangeEvent) => {
    const next = Math.round(e.nativeEvent.layout.width);
    if (next > 0 && next !== width) setWidth(next);
  };
  return (
    <View testID="plan-strip" accessible accessibilityRole="image" accessibilityLabel={p.spoken} style={{ gap: 8 }}>
      <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ gap: 4 }}>
        <Text testID="plan-strip-title" variant="t15" weight="semibold" numeric>{p.title}</Text>
        {p.next ? <Text testID="plan-strip-next" variant="t12" tone="text2" numeric>{p.next}</Text> : null}
      </View>
      {/* Segments sit in a row with a minimum height (text may grow with the font size, never clipped); the tick sits above them and just into the strip's top edge, clear of the phase name. */}
      <View onLayout={onLayout} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
        style={{ width: '100%', paddingTop: TICK + 2, flexDirection: 'row' }}>
        {p.segments.map((s) => {
          const sw = (s.to - s.from + 1) * slot;
          const label = stripLabel(s.label, sw);
          return (
            <View key={s.key} testID={`plan-strip-${s.key}`}
              style={{ width: sw, paddingRight: 1 }}>
              <View style={{ flex: 1, minHeight: STRIP, alignItems: 'center', justifyContent: 'center', backgroundColor: s.index % 2 ? derived.band : colors.line }}>
                {label ? <Text variant="t12" tone="text2">{label}</Text> : null}
              </View>
            </View>
          );
        })}
        {p.current > 0 ? (
          <View testID="plan-strip-now" style={{ position: 'absolute', top: 0, height: TICK + 6, left: Math.max(0, Math.min(w - 2, (p.current - 0.5) * slot - 1)), width: 2, backgroundColor: colors.text }} />
        ) : null}
      </View>
    </View>
  );
}
