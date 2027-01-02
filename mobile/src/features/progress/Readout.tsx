import { useWindowDimensions, View } from 'react-native';

import { Text } from '../../ui/Text';
import { type } from '../../theme/calm';
import { MAX_FONT_SCALE } from '../../theme/typography';

/**
 * The line above a chart that can be tapped: what was picked, or how to pick. Its room is kept whether or not it is
 * filled, two lines where the words can run to two, so the bars under it never move; the words sit next to the chart.
 * Hidden from a screen reader: the chart's own label already says every figure.
 */
export function Readout({ testID, picked, hint, lines = 2 }: { testID: string; picked: string | null; hint: string; lines?: 1 | 2 }) {
  const fontScale = Math.min(useWindowDimensions().fontScale, MAX_FONT_SCALE);
  const room = fontScale > 1.15 ? 2 : lines;  // larger text wraps sooner
  return (
    <View testID={`${testID}-room`} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
      style={{ minHeight: Math.ceil(type.t15.lineHeight * room * fontScale), justifyContent: 'flex-end' }}>
      <Text testID={testID} variant={picked ? 't15' : 't12'} tone={picked ? 'text' : 'muted'} numeric>{picked ?? hint}</Text>
    </View>
  );
}
