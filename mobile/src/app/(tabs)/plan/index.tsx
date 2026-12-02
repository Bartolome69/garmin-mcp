import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Alert, useWindowDimensions } from 'react-native';

import { freshness } from '../../../data/freshness';
import { useFlags } from '../../../flags/FlagsProvider';
import { sampleData } from '../../../data/sample';
import { sampleShownWeek } from '../../../features/sample/planVM';
import { EmptyPlan } from '../../../features/plan/EmptyPlan';
import { findSession, trimWeek } from '../../../features/plan/model';
import { proposalWords } from '../../../features/plan/moves';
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
  const { flags } = useFlags();
  // A screen behind an open sheet loses its accent fill (build prompt, section 2).
  const focused = useIsFocused();
  const { width } = useWindowDimensions();
  const fresh = freshness(plan.fetchedAt, useNow());
  const [tab, setTab] = useState<PlanTab>('Week');
  const [shown, setShown] = useState<string | null>(null);
  const vm = plan.shown;

  if (!vm) return <TodayEmpty error={plan.error} failure={plan.failure} provider={plan.provider} what="your plan" testID="plan" onRetry={plan.refresh} />;
  // A new runner with no plan: the empty state, not a blank week.
  if (!vm.weeks.length) {
    return <EmptyPlan brand={focused} onCreate={() => router.push('/onboarding/goal?from=plan')} onWeekByWeek={() => router.push('/plan/builder')} />;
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
        open: (s) => router.push(s.done ? { pathname: '/plan/run/[id]', params: { id: s.id } } : { pathname: '/plan/session/[id]', params: { id: s.id } }),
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
        askCoach: () => router.push({ pathname: '/coach', params: { draft: 'About my plan this week: ' } }),
        refresh: plan.refresh,
        trim: async () => {
          const week = trimWeek(vm.trends.load.weeks);
          if (!week) return;
          try {
            const p = await watch.propose({ kind: 'trim', week: week.starts });
            router.push({ pathname: '/plan/new-week', params: { id: p.id } });
          } catch (err) {
            Alert.alert('Couldn’t work out the trim', err instanceof Error ? err.message : 'Try again in a moment.');
          }
        },
        change: () => router.push('/plan/life'),
        askCoach: flags.coach_enabled ? () => router.push('/coach') : undefined,
      }}
    />
    </>
  );
}
