import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { useWindowDimensions } from 'react-native';

import { freshness } from '../../../data/freshness';
import { sampleData } from '../../../data/sample';
import { sampleShownWeek } from '../../../features/sample/planVM';
import { EmptyPlan } from '../../../features/plan/EmptyPlan';
import { findSession, noPlanAhead } from '../../../features/plan/model';
import { openTarget } from '../../../features/plan/open';
import { proposalWords } from '../../../features/plan/moves';
import { changeLinkLabel } from '../../../features/plan/removePlan';
import { usePlan } from '../../../features/plan/PlanProvider';
import type { PlanTab } from '../../../features/plan/PlanTabs';
import { PlanView } from '../../../features/plan/PlanView';
import { TodayEmpty } from '../../../features/today/TodayView';
import { moveProposal } from '../../../features/watch/proposals';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';
import { FailureBanner } from '../../../ui/StateViews';

function useNow(everyMs = 60000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), everyMs); return () => clearInterval(t); }, [everyMs]);
  return now;
}

export default function PlanScreen() {
  const plan = usePlan();
  const { flags } = useFlags();
  const watch = useWatch();
  const router = useRouter();
  // A screen behind an open sheet loses its accent fill (build prompt, section 2).
  const focused = useIsFocused();
  const { width } = useWindowDimensions();
  const fresh = freshness(plan.fetchedAt, useNow());
  const [tab, setTab] = useState<PlanTab>('Week');
  const [shown, setShown] = useState<string | null>(null);
  const vm = plan.shown;

  if (!vm) return <TodayEmpty error={plan.error} failure={plan.failure} provider={plan.provider} what="your plan" testID="plan" onRetry={plan.refresh} />;
  // A new runner with no plan: the empty state, not a blank week.
  if (noPlanAhead(vm)) {
    return <EmptyPlan brand={focused} ask={vm.askPlan} onCreate={() => router.push('/onboarding/goal?from=plan')} onWeekByWeek={() => router.push('/plan/builder')} />;
  }
  return (
    <>
    <FailureBanner failure={plan.failure} provider={plan.provider} onSignedIn={plan.refresh} />
    <PlanView
      vm={vm}
      tab={tab}
      onTab={setTab}
      shown={shown ?? (sampleData() ? sampleShownWeek(vm) : null) ?? vm.currentWeek}
      onShown={setShown}
      slots={plan.weekSlots}
      pending={plan.pending}
      proposalText={plan.proposal ? proposalWords(vm, plan.proposal) : null}
      brand={focused}
      fresh={fresh}
      refreshing={plan.refreshing}
      width={width}
      coach={flags.coach_enabled}
      actions={{
        // A recorded run opens by its activity id (features/plan/open.ts), never the session's own id.
        open: (s) => { const to = openTarget(s); if (to) router.push(to); },
        openRun: (id) => router.push({ pathname: '/plan/run/[id]', params: { id } }),
        // The share icon on a row: the same sheet as Today's and the session's, told where it was opened from.
        share: (s) => router.push({ pathname: '/plan/share', params: { id: s.id, source: 'plan_row' } }),
        changeMatch: (id) => router.push({ pathname: '/plan/change', params: { id } }),
        move: (id, to) => { plan.move(id, to); },
        moveAnyway: plan.confirmPending,
        keep: plan.clearPending,
        undo: plan.clearProposal,
        review: () => {
          const p = plan.proposal;
          const s = p ? findSession(vm, p.id) : null;
          if (!p || !s) return;
          const staged = moveProposal(vm, { ...s, date: p.from }, p.to, plan.warned);
          watch.stage(staged);
          router.push({ pathname: '/plan/new-week', params: { id: staged.id } });
        },
        life: () => router.push('/plan/life'),
        newWorkout: () => router.push('/plan/builder'),
        // Week's primary and Block's coach line; only with the coach on.
        askCoach: flags.coach_enabled ? () => router.push({ pathname: '/coach', params: { draft: 'About my plan this week: ', entry: 'plan' } }) : undefined,
        refresh: plan.refresh,
        // "Change or remove this plan" only when this server can remove it (GET /plan/remove answered); the sheet holds both.
        change: () => router.push('/plan/life'),
        changeLabel: changeLinkLabel(plan.removal.support),
      }}
    />
    </>
  );
}
