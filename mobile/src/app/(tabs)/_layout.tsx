// Today · Plan · Progress · Coach · You: five tabs. Native tab bars: UITabBarController on iOS,
// a Material 3 navigation bar on Android. 24 px outline icon + 12 px label; the selected tab is
// text, the others muted; Android's pill indicator is `line`. Every tab shows its label, selected
// or not (Android's bar would hide the labels of unselected tabs once there are four, so it's told
// 'labeled'). With coach_enabled off (signed out, or the runner switched the Coach off in You)
// the Coach tab is hidden, which also makes it unreachable, and the bar reflows to four. The bar hides while the software keyboard is up.
import { useRouter, useSegments } from 'expo-router';
import { NativeTabs } from 'expo-router/native-tabs';
import { useEffect, useRef } from 'react';

import { CoachProvider } from '../../features/coach/CoachProvider';
import { CoachSettle } from '../../features/coach/CoachSettle';
import { MemoryProvider } from '../../features/coach/MemoryProvider';
import { ReturnBar, RETURN_BAR_HEIGHT } from '../../features/strength/ReturnBar';
import { useStrength } from '../../features/strength/StrengthProvider';
import { noteTab } from '../../features/strength/tabNow';
import { tabsFor, type TabName } from '../../flags/flags';
import { useFlags } from '../../flags/FlagsProvider';
import { ICONS } from '../../ui/Icon';
import { useRenderCount } from '../../ui/hooks';
import { useKeyboardVisible } from '../../ui/keyboard';
import { BottomBarContext } from '../../ui/safeArea';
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
  // A strength workout, minimised: its bar sits over the tab bar on every tab. On Today a paused one is a card of its own instead.
  const router = useRouter();
  const { active, syncNow } = useStrength();
  // Signed in just now, or opened: what the account has of the strength log, and what it hasn't had from here.
  useEffect(() => { void syncNow(); }, [syncNow]);
  const segments = useSegments() as string[];
  useEffect(() => { noteTab(segments); }, [segments]);
  // Behind something opened over the tabs (the question about discarding) the bar stays as it was.
  const onToday = useRef(false);
  if (segments[0] === '(tabs)') onToday.current = segments[1] === 'today' && segments.length === 2;
  const bar = !!active && !keyboardUp && !(active.runningSince == null && onToday.current);
  // The Coach's thread and memory sit over the tabs, so they outlive switching tabs; both do nothing with the Coach off.
  return (
    <MemoryProvider>
    <CoachProvider>
    <CoachSettle />
    <BottomBarContext.Provider value={bar ? RETURN_BAR_HEIGHT + 12 : 0}>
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
    {bar ? <ReturnBar w={active} onOpen={() => router.push('/strength')} /> : null}
    </BottomBarContext.Provider>
    </CoachProvider>
    </MemoryProvider>
  );
}
