import type { ReactNode } from 'react';
import { ScrollView } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { useBottomBar, useScreenInsets } from './safeArea';

/**
 * Content keeps a readable width on a wide window (a tablet, a foldable, Android in landscape):
 * one centred column up to 680 pt, the phone layout unchanged below that (milestone 12).
 */
export const MAX_CONTENT_WIDTH = 680;
export const READABLE = { width: '100%', maxWidth: MAX_CONTENT_WIDTH, alignSelf: 'center' } as const;

/** A tab's scrolling body, its own title first: under the status bar and clear of the gesture bar (ui/safeArea). */
export function Screen({ children, testID }: { children?: ReactNode; testID?: string }) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  const bar = useBottomBar();
  return (
    <ScrollView
      testID={testID}
      contentInsetAdjustmentBehavior="automatic"
      style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 16 + insets.top, paddingBottom: 16 + insets.bottom + bar, gap: layout.cardGap }}
    >
      {children}
    </ScrollView>
  );
}
