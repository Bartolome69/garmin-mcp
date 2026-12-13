// The Plan tab (design N05): the in-content title "Plan", Week (default) and Block on the shared
// segmented control, the freshness label when the copy is old. "New workout" sits in the week with
// "Life happened" (no FAB: the design has no elevation). Offline first: the cached plan draws at once;
// pull to refresh.
import { useContext, useState } from 'react';
import { Platform, RefreshControl, ScrollView, View } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';

import type { Freshness } from '../../data/freshness';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Text } from '../../ui/Text';
import { BlockView } from './BlockView';
import type { PlanVM } from './model';
import type { Pending } from './PlanProvider';
import { usePullRefresh } from '../../ui/usePullRefresh';
import { PlanTabs, type PlanTab } from './PlanTabs';
import { hasSummary } from './summary';
import type { WeekSlots } from './useWeeks';
import { WeekView, type WeekActions } from './WeekView';

export type PlanActions = WeekActions & { refresh: () => void; change: () => void;
  /** Opens the Coach about the plan (Block's coach line); absent with the coach off. */
  askCoach?: () => void };

export function PlanView({ vm, tab, onTab, shown, onShown, slots, pending, proposalText, brand, fresh, width, os = Platform.OS, coach = false, actions }: {
  vm: PlanVM;
  tab: PlanTab;
  onTab: (t: PlanTab) => void;
  /** The Monday of the week shown on Week. */
  shown: string;
  onShown: (monday: string) => void;
  /** The weeks outside the window, fetched on demand (PlanProvider). */
  slots?: WeekSlots;
  pending: Pending | null;
  proposalText: string | null;
  /** false while a sheet is open over Plan: the FAB (and iOS's New workout) lose their fill, and the banner's button its fill. */
  brand: boolean;
  fresh: Freshness | null;
  width: number;
  os?: string;
  /** coach_enabled: Week's primary is "Ask the coach". */
  coach?: boolean;
  actions: PlanActions;
}) {
  const { colors } = useTheme();
  const pull = usePullRefresh(actions.refresh);
  // No provider (a unit test): no inset. Plan's scroll view is not inset by iOS either, so the top inset is used on both.
  const insets = useContext(SafeAreaInsetsContext);
  const top = insets?.top ?? 0;
  const bottom = os === 'ios' ? 0 : insets?.bottom ?? 0;
  const [dragging, setDragging] = useState(false);
  const deciding = pending?.kind === 'warn' || !!proposalText;
  // The plan in one object, when the payload has it (an older server's doesn't).
  const plan = hasSummary(vm.plan) ? vm.plan : null;
  const tabs = <PlanTabs value={tab} onChange={onTab} />;
  return (
    <View testID="plan" style={{ flex: 1, backgroundColor: colors.bg }}>
      <ScrollView
        testID="plan-scroll"
        scrollEnabled={!dragging}
        style={{ flex: 1 }}
        contentContainerStyle={{ paddingTop: top + 16, paddingBottom: 24 + bottom }}
        // Android draws the spinner from the top of the view: under the status bar, not behind it.
        refreshControl={<RefreshControl refreshing={pull.refreshing} onRefresh={pull.onRefresh} tintColor={colors.muted} colors={[colors.text]} progressViewOffset={top} />}
      >
        <View style={{ paddingHorizontal: layout.screenMargin, gap: 2 }}>
          <Text testID="plan-title" variant="t28" accessibilityRole="header">Plan</Text>
          {fresh?.stale ? <Text testID="plan-stale" variant="t12" tone="muted">{fresh.label}</Text> : null}
        </View>
        {tabs}
        <View style={{ paddingTop: 16 }}>
          {tab === 'Week' ? (
            <WeekView vm={vm} plan={plan} shown={shown} onShown={onShown} slots={slots} pending={pending} proposalText={proposalText} width={width} os={os} brand={brand}
              accent={brand && !deciding} coach={coach} actions={actions} onDragging={setDragging} />
          ) : (
            <BlockView block={vm.block} plan={plan} today={vm.today} weeks={vm.weeks} slots={slots} onAsk={actions.askCoach}
              onOpenWeek={(monday) => { onShown(monday); onTab('Week'); }} />
          )}
        </View>
      </ScrollView>
    </View>
  );
}
