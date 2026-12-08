import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import type { SessionType, StructurePart } from '../../features/today/model';
import { Text } from '../Text';
import { inSessionColour, segmentColour } from './WorkoutBar';
import { tones } from '../../theme/calm';

/** Warm-up, reps, recoveries and cool-down as a bar, with words under it; a screen reader hears them once, as the bar's label. */
export function StructureBar({ parts, type, legend, label }: {
  parts: StructurePart[]; type: SessionType; legend: string[];
  /** What a screen reader says when there are no words under the bar. */
  label?: string;
}) {
  const { colors } = useTheme();
  return (
    <View style={{ gap: 6 }}>
      <View accessible accessibilityRole="image" accessibilityLabel={label ?? (legend.length ? `Session structure: ${legend.join(', ')}` : 'Session structure')}
        style={{ flexDirection: 'row', gap: 3, height: 10, borderRadius: 5, overflow: 'hidden' }}>
        {parts.map((p, i) => (
          <View key={i} style={{ flex: p.weight, borderRadius: 2, opacity: p.part === 'rec' ? 0.8 : 1,
            backgroundColor: inSessionColour(p.part, type) ? segmentColour(type) : p.part === 'easy' ? tones.easy : colors.line }} />
        ))}
      </View>
      {/* The bar's label already says the legend: drawn, not read a second time. */}
      <View importantForAccessibility={label ? 'auto' : 'no-hide-descendants'} accessibilityElementsHidden={!label}
        style={{ flexDirection: 'row', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
        {legend.map((l) => <Text key={l} variant="t12" tone="muted" numeric>{l}</Text>)}
      </View>
    </View>
  );
}
