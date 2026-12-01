// The Plan tab: Week (default), Block and Trends under the platform's switch, the
// freshness label when the copy is old, and on Android the "New workout" FAB on
// Week. Offline first: the cached plan draws at once; pull to refresh.
import { useState } from 'react';
import { Platform, RefreshControl, ScrollView, View } from 'react-native';

import type { Freshness } from '../../data/freshness';
import { useTheme } from '../../theme/ThemeProvider';
import { Fab } from '../../ui/Fab';
import { Text } from '../../ui/Text';
import { BlockView } from './BlockView';
import type { PlanVM } from './model';
import type { Pending } from './PlanProvider';
import { PlanTabs, type PlanTab } from './PlanTabs';
import { hasSummary } from './summary';
import { TrendsView } from './TrendsView';
import { WeekView, type WeekActions } from './WeekView';

export type PlanActions = WeekActions & { refresh: () => void; trim: () => void;
  /** Opens the paywall; `from` names the locked feature tapped. */
  plus: (from: string) => void; change: () => void };

export function PlanView({ vm, tab, onTab, index, onIndex, pending, proposalText, plus, brand, fresh, refreshing, width, os = Platform.OS, actions }: {
  vm: PlanVM;
  tab: PlanTab;
  onTab: (t: PlanTab) => void;
  index: number;
  onIndex: (i: number) => void;
  pending: Pending | null;
  proposalText: string | null;
  plus: boolean;
  /** false while a sheet is open over Plan: the FAB loses its brand fill. */
  brand: boolean;
  fresh: Freshness | null;
  refreshing: boolean;
  width: number;
  os?: string;
  actions: PlanActions;
}) {
  const { colors } = useTheme();
  const [dragging, setDragging] = useState(false);
  const deciding = pending?.kind === 'warn' || !!proposalText;
  // The plan in one object, when the payload has it (an older server's doesn't).
  const plan = hasSummary(vm.plan) ? vm.plan : null;
  const tabs = <PlanTabs value={tab} onChange={onTab} os={os} />;
  return (
    <View testID="plan" style={{ flex: 1, backgroundColor: colors.bg }}>
      {os !== 'ios' ? tabs : null}
      <ScrollView
        testID="plan-scroll"
        contentInsetAdjustmentBehavior="automatic"
        scrollEnabled={!dragging}
        style={{ flex: 1 }}
        contentContainerStyle={{ paddingBottom: os !== 'ios' && tab === 'Week' ? 88 : 16 }}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={actions.refresh} tintColor={colors.muted} />}
      >
        {os === 'ios' ? tabs : null}
        {fresh?.stale ? (
          <Text testID="plan-stale" variant="footnote" tone="muted" style={{ paddingHorizontal: 16, paddingTop: 8 }}>{fresh.label}</Text>
        ) : null}
        <View style={{ paddingTop: 8 }}>
          {tab === 'Week' ? (
            <WeekView vm={vm} index={index} onIndex={onIndex} pending={pending} proposalText={proposalText} width={width} os={os} brand={brand}
              actions={actions} onDragging={setDragging} />
          ) : tab === 'Block' ? (
            <BlockView block={vm.block} plan={plan} onChange={actions.change} plus={plus} onPlanStyles={() => actions.plus('plan_styles')} />
          ) : (
            <TrendsView vm={vm.trends} plan={plan} plus={plus} onTrim={actions.trim} onPlus={() => actions.plus('trend')} />
          )}
        </View>
      </ScrollView>
      {/* One brand fill: while a move waits for a decision, its banner has it and the FAB steps aside. */}
      {os !== 'ios' && tab === 'Week' && !deciding ? <Fab label="New workout" icon="add" brand={brand} onPress={actions.newWorkout} /> : null}
    </View>
  );
}
