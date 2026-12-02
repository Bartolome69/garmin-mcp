import type { ReactNode } from 'react';
import { View, type ViewStyle } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';

/** The one card: surface, radius 16, padding 16, no border, no shadow; 16 between cards (the screen's gap). */
export function Card({ children, style, testID }: {
  children: ReactNode; style?: ViewStyle; testID?: string;
}) {
  const { colors } = useTheme();
  return (
    <View testID={testID} style={[{
      backgroundColor: colors.surface, borderRadius: layout.cardRadius, padding: layout.cardPadding, gap: 12,
    }, style]}>
      {children}
    </View>
  );
}
