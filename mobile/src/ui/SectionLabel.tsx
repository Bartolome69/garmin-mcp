// The section label (design brief): 12 px, uppercase, muted, letter-spaced, marked as a header.
// Something may sit at its right end (a "See all" link, a chevron, a figure), on the same line
// while it fits and wrapping under it when it doesn't: nothing is cut.
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { Text } from './Text';

export function SectionLabel({ children, right, testID }: { children: string; right?: ReactNode; testID?: string }) {
  const label = <Text testID={testID} variant="label" accessibilityRole="header" style={{ flexShrink: 1 }}>{children}</Text>;
  if (!right) return label;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', columnGap: 12, flexWrap: 'wrap' }}>
      {label}
      {right}
    </View>
  );
}
