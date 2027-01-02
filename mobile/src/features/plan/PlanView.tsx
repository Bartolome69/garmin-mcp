// The Plan tab (design N05): the in-content title "Plan", Week (default) and Block on the shared
// segmented control, the freshness label when the copy is old. "New workout" is beside the title,
// as on the web (no FAB: the design has no elevation). Offline first: the cached plan draws at once; pull to refresh.
import { useContext, useState, type ReactNode } from 'react';
import { Platform, RefreshControl, ScrollView, View } from 'react-native';
import { SafeAreaInsetsContext } from 'react-native-safe-area-context';

import type { Freshness } from '../../data/freshness';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Text } from '../../ui/Text';
import { useBottomBar } from '../../ui/safeArea';
import { BlockView } from './BlockView';
import type { PlanVM } from './model';
import type { Pending } from './PlanProvider';
import { PULL_COLOURS, usePullRefresh } from '../../ui/usePullRefresh';
import { PlanTabs, type PlanTab } from './PlanTabs';
import { hasSummary } from './summary';
import type { WeekSlots } from './useWeeks';
import { WeekView, type WeekActions } from './WeekView';

export type PlanActions = WeekActions & { refresh: () => void; change: () => void;
  /** Opens the Coach about the plan (Block's coach line); absent with the coach off. */
  askCoach?: () => void };

export function PlanView({ vm, tab, onTab, shown, onShown, slots, pending, brand, fresh, width, os = Platform.OS, coach = false, confidence = null, actions }: {
  vm: PlanVM;
  tab: PlanTab;
  onTab: (t: PlanTab) => void;
  /** The Monday of the week shown on Week. */
  shown: string;
  onShown: (monday: string) => void;
  /** The weeks outside the window, fetched on demand (PlanProvider). */
  slots?: WeekSlots;
  pending: Pending | null;
  /** false while a sheet is open over Plan: the FAB (and iOS's New workout) lose their fill, and the banner's button its fill. */
  brand: boolean;
  fresh: Freshness | null;
  width: number;
  os?: string;
  /** coach_enabled: Week's primary is "Ask the coach". */
  coach?: boolean;
  /** Under the week: the goal confidence score, or the way to it. */
  confidence?: ReactNode;
  actions: PlanActions;
}) {
  const { colors } = useTheme();
  const pull = usePullRefresh(actions.refresh);
  // No provider (a unit test): no inset. Plan's scroll view is not inset by iOS either, so the top inset is used on both.
  const insets = useContext(SafeAreaInsetsContext);
  const top = insets?.top ?? 0;
  const bottom = (os === 'ios' ? 0 : insets?.bottom ?? 0) + useBottomBar();
  const [dragging, setDragging] = useState(false);
  const deciding = pending?.kind === 'warn';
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
        refreshControl={<RefreshControl refreshing={pull.refreshing} onRefresh={pull.onRefresh} {...PULL_COLOURS} progressViewOffset={top} />}
      >
        <View style={{ paddingHorizontal: layout.screenMargin, flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 12 }}>
          <View style={{ gap: 2 }}>
            <Text testID="plan-title" variant="t34" accessibilityRole="header">Plan</Text>
            {fresh?.stale ? <Text testID="plan-stale" variant="t12" tone="muted">{fresh.label}</Text> : null}
          </View>
          {/* Week's one primary with the Coach off ("Ask the coach" is, with it on); Block has none; it loses its fill while a move waits or a sheet is open. */}
          <Button label="New workout" kind={tab === 'Week' && !(coach && actions.askCoach) ? 'primary' : 'secondary'} brand={brand && !deciding} icon="add" small onPress={actions.newWorkout} />
        </View>
        {tabs}
        <View style={{ paddingTop: 16 }}>
          {tab === 'Week' ? (
            <WeekView vm={vm} plan={plan} shown={shown} onShown={onShown} slots={slots} pending={pending} width={width} os={os} brand={brand}
              accent={brand && !deciding} coach={coach} confidence={confidence} actions={actions} onDragging={setDragging} />
          ) : (
            <BlockView block={vm.block} plan={plan} today={vm.today} weeks={vm.weeks} slots={slots} onAsk={actions.askCoach}
              onOpenWeek={(monday) => { onShown(monday); onTab('Week'); }} />
          )}
        </View>
      </ScrollView>
    </View>
  );
}
