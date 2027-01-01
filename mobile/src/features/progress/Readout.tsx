import { Text } from '../../ui/Text';

/**
 * The line above a chart that can be tapped: what was picked, or how to pick. Always there, so the chart never jumps.
 * Hidden from a screen reader: the chart's own label already says every figure.
 */
export function Readout({ testID, picked, hint }: { testID: string; picked: string | null; hint: string }) {
  return (
    <Text testID={testID} variant={picked ? 't15' : 't12'} tone={picked ? 'text' : 'muted'} numeric
      importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ minHeight: 22 }}>
      {picked ?? hint}
    </Text>
  );
}
