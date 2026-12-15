// The app's one toast frame (build prompt, section 5.8): a surface card near the bottom, over the screen, that wraps at
// large text sizes instead of running off it. The watch's "Changed your mind? · Remove from watch" (watch/Sheets.tsx
// SendToast) and the Coach's quiet "Thanks. That helps." are drawn in it. Whoever shows one says when it goes, and says it
// out loud (announce): no live region here, or TalkBack would say it twice.
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';

/** How far above the bottom of the screen it sits: clear of the tab bar. */
export const TOAST_BOTTOM = 100;

export function Toast({ testID, children, bottom = TOAST_BOTTOM, padded = false }: {
  testID: string; children: ReactNode; bottom?: number;
  /** Words only (no buttons at its edges): padded on all sides. */
  padded?: boolean;
}) {
  const { colors } = useTheme();
  return (
    <View testID={testID} style={{ position: 'absolute', left: 16, right: 16, bottom,
      flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 8, paddingLeft: 16, borderRadius: layout.cardRadius,
      borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, ...(padded ? { paddingRight: 16, paddingVertical: 14 } : {}) }}>
      {children}
    </View>
  );
}
