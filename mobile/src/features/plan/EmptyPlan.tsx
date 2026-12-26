// No plan yet (the board's "Empty plan"): what a plan is, and that nothing reaches
// the watch without a confirm. "Create a plan" starts onboarding's plan steps (goal,
// paces, reveal, week 1 to the watch); the assistant last used can build one too
// (Dec 8); sessions can still be planned one by one.
import { ScrollView } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { useScreenInsets } from '../../ui/safeArea';
import type { RecentRuns } from './model';
import { NoPlanCard, type AskPlan } from './NoPlanCard';
import { RecentRunsCard } from './RecentRunsCard';

export function EmptyPlan({ brand, ask = null, recent = null, onOpenRun, onCreate, onWeekByWeek }: {
  brand: boolean; ask?: AskPlan | null; recent?: RecentRuns | null; onOpenRun?: (id: string) => void; onCreate?: () => void; onWeekByWeek: () => void;
}) {
  const { colors } = useTheme();
  const insets = useScreenInsets();
  return (
    <ScrollView testID="plan-empty" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ paddingHorizontal: layout.screenMargin, paddingTop: 16 + insets.top, paddingBottom: 16 + insets.bottom, gap: layout.cardGap }}>
      <NoPlanCard brand={brand} ask={ask} onCreate={onCreate} onWeekByWeek={onWeekByWeek} testID="plan-no-plan" />
      <RecentRunsCard recent={recent} onOpen={onOpenRun} />
    </ScrollView>
  );
}
