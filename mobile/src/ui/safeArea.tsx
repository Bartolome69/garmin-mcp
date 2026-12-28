// The safe area for screens that draw their own header (Today, Plan, Progress, You): Android is edge to edge, so
// the status bar sits over the top of the app and the gesture bar under its foot. Read from
// react-native-safe-area-context, never a fixed number. iOS insets a scroll view itself
// (contentInsetAdjustmentBehavior), so its padding stays 0 there; the status bar's scrim is drawn on both.
import { createContext, useContext } from 'react';
import { Platform, View } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';

import { useTheme } from '../theme/ThemeProvider';

export type ScreenInsets = {
  /** Padding above a screen's own header, so it starts under the status bar. */
  top: number;
  /** Padding under a screen's last row, so it clears the gesture bar. */
  bottom: number;
  /** Android's pull-to-refresh spinner (progressViewOffset): drawn under the status bar, not behind it. */
  refresh: number;
};

/** The height of a bar laid over the foot of every tab (the minimised workout), 0 without one: a tab's scroll view ends that much lower down. */
export const BottomBarContext = createContext(0);
export const useBottomBar = (): number => useContext(BottomBarContext);

/** The screen's insets. No provider (a unit test): none. */
export function useScreenInsets(os: string = Platform.OS): ScreenInsets {
  const insets = useContext(SafeAreaInsetsContext);
  const top = insets?.top ?? 0;
  const bottom = insets?.bottom ?? 0;
  if (os === 'ios') return { top: 0, bottom: 0, refresh: 0 };
  return { top, bottom, refresh: top };
}

/**
 * The background behind the status bar, over everything under it: content scrolled up goes under the bar's colour,
 * not under its clock and icons. Zero high with no top inset (the "Sample data" strip already covers it).
 */
export function StatusBarScrim() {
  const { colors } = useTheme();
  const top = useContext(SafeAreaInsetsContext)?.top ?? 0;
  if (!top) return null;
  return (
    <View testID="status-bar-scrim" pointerEvents="none" accessible={false} importantForAccessibility="no-hide-descendants"
      style={{ position: 'absolute', top: 0, left: 0, right: 0, height: top, backgroundColor: colors.bg }} />
  );
}
