// Today · Plan · (Coach) · You: four tabs (milestone 14; Crew is parked until the app
// can read crew data). Native tab bars: UITabBarController on iOS (only the selected
// tab bright, with its filled symbol), a Material 3 navigation bar on Android. Every
// tab shows its label, selected or not: Android's bar would otherwise hide the labels
// of unselected tabs once there are four ('auto'), so it's told 'labeled'. With
// coach_enabled off the Coach tab is hidden, which also makes it unreachable, and the
// bar reflows to 3. The bar hides while the software keyboard is up (milestone 12).
import { NativeTabs } from 'expo-router/native-tabs';

import { CoachProvider } from '../../features/coach/CoachProvider';
import { CoachSettle } from '../../features/coach/CoachSettle';
import { MemoryProvider } from '../../features/coach/MemoryProvider';
import { tabsFor, type TabName } from '../../flags/flags';
import { useFlags } from '../../flags/FlagsProvider';
import { ICONS } from '../../ui/Icon';
import { useRenderCount } from '../../ui/hooks';
import { useKeyboardVisible } from '../../ui/keyboard';
import { useTheme } from '../../theme/ThemeProvider';

export const TAB_LABELS: Record<TabName, string> = {
  today: 'Today', plan: 'Plan', coach: 'Coach', you: 'You',
};
const ALL_TABS: TabName[] = ['today', 'plan', 'coach', 'you'];

export default function TabsLayout() {
  const { colors } = useTheme();
  const { flags } = useFlags();
  const shown = new Set(tabsFor(flags));
  // The tab bar hides while the keyboard is up (the Coach's composer sits on the keyboard, not on the bar).
  // Only `visible`: every keyboard frame change (QuickType, emoji, switching keyboards) would redraw the whole tab tree.
  const keyboardUp = useKeyboardVisible();
  useRenderCount('TabsLayout');
  // The Coach's thread and memory sit over the tabs, so they outlive switching tabs; both do nothing with the Coach off.
  return (
    <MemoryProvider>
    <CoachProvider>
    <CoachSettle />
    <NativeTabs
      hidden={keyboardUp}
      disableHiddenAnimation={keyboardUp}
      labelVisibilityMode="labeled"
      backgroundColor={colors.bg}
      tintColor={colors.text}
      iconColor={{ default: colors.muted, selected: colors.text }}
      labelStyle={{ default: { color: colors.muted }, selected: { color: colors.text } }}
      indicatorColor={colors.sunken}
      rippleColor={colors.sunken}
    >
      {ALL_TABS.map((name) => {
        const icon = ICONS[name];
        return (
          <NativeTabs.Trigger key={name} name={name} hidden={!shown.has(name)}>
            <NativeTabs.Trigger.Icon sf={{ default: icon.ios, selected: icon.iosSelected }} md={icon.android} />
            <NativeTabs.Trigger.Label>{TAB_LABELS[name]}</NativeTabs.Trigger.Label>
          </NativeTabs.Trigger>
        );
      })}
    </NativeTabs>
    </CoachProvider>
    </MemoryProvider>
  );
}
