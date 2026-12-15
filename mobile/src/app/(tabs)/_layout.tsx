// Today · Plan · Progress · Coach · You: five tabs. Native tab bars: UITabBarController on iOS,
// a Material 3 navigation bar on Android. 24 px outline icon + 12 px label; the selected tab is
// text, the others muted; Android's pill indicator is `line`. Every tab shows its label, selected
// or not (Android's bar would hide the labels of unselected tabs once there are four, so it's told
// 'labeled'). With coach_enabled off (signed out, or the runner switched the Coach off in You)
// the Coach tab is hidden, which also makes it unreachable, and the bar reflows to four. The bar hides while the software keyboard is up.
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
  today: 'Today', plan: 'Plan', progress: 'Progress', coach: 'Coach', you: 'You',
};
const ALL_TABS: TabName[] = ['today', 'plan', 'progress', 'coach', 'you'];

/** Tab label: 12 pt (the type scale's caption size), medium. */
const LABEL = { fontSize: 12, fontWeight: '500' as const };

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
      labelStyle={{ default: { color: colors.muted, ...LABEL }, selected: { color: colors.text, ...LABEL } }}
      indicatorColor={colors.button}
      rippleColor={colors.line}
    >
      {ALL_TABS.map((name) => {
        const icon = ICONS[name];
        return (
          <NativeTabs.Trigger key={name} name={name} hidden={!shown.has(name)}>
            <NativeTabs.Trigger.Icon sf={icon.ios} md={icon.android} />
            <NativeTabs.Trigger.Label>{TAB_LABELS[name]}</NativeTabs.Trigger.Label>
          </NativeTabs.Trigger>
        );
      })}
    </NativeTabs>
    </CoachProvider>
    </MemoryProvider>
  );
}
