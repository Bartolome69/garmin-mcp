import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';
import { Platform, useWindowDimensions } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { freshness } from '../../../data/freshness';
import { useToday } from '../../../features/today/TodayProvider';
import { TodayEmpty, TodayView, type TodayActions } from '../../../features/today/TodayView';
import { fillProposal } from '../../../features/onboarding/week1';
import { applyToToday } from '../../../features/watch/apply';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';
import { useStable, useStableActions } from '../../../ui/hooks';

function useNow(everyMs = 60000) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), everyMs); return () => clearInterval(t); }, [everyMs]);
  return now;
}

export default function TodayScreen() {
  const today = useToday();
  const watch = useWatch();
  const { fetchedAt, refreshing, error, refresh } = today;
  // Confirmed changes and the watch queue's state, over the server's last answer.
  // Kept the same object while what it draws is the same (a queue tick for another day doesn't redraw Today).
  const data = useStable(today.data ? applyToToday(today.data, watch.applied, watch.ops) : null);
  const { flags } = useFlags();
  const insets = useSafeAreaInsets();
  const router = useRouter();
  // A screen behind an open sheet loses its accent fill (build prompt, section 2).
  const focused = useIsFocused();
  const { fontScale } = useWindowDimensions();
  const fresh = useStable(freshness(fetchedAt, useNow()));

  // The same actions across renders (each reads the latest day), so TodayView stays memoised.
  const actions = useStableActions<TodayActions>({
    signal: (key) => router.push({ pathname: '/today/readiness', params: { signal: key } }),
    how: () => router.push({ pathname: '/today/readiness', params: { signal: data!.readiness.signals.find((s) => s.status === 'low')?.key ?? 'sleep' } }),
    options: () => router.push('/today/options'),
    share: () => data?.session && router.push({ pathname: '/plan/share', params: { id: data.session.id, where: 'today' } }),
    openSession: () => data?.session && router.push({ pathname: '/plan/session/[id]', params: { id: data!.session.id } }),
    // The Move sheet the Plan tab opens, for the next session.
    move: () => data?.session && router.push({ pathname: '/plan/move', params: { id: data!.session.id } }),
    // Offers this week's sessions until the plan starts: staged for the confirm, never sent from here.
    fillWeek: () => {
      if (!data?.planStart) return;
      const p = fillProposal(data.planStart);
      watch.stage(p);
      router.push({ pathname: '/today/new-week', params: { id: p.id } });
    },
    openRun: (id) => router.push({ pathname: '/today/run/[id]', params: { id } }),
    // The same screen the Plan tab opens. The next session's id is known here; any other day is found by its date in the plan stack.
    openPlanned: (date) => data?.session?.date === date
      ? router.push({ pathname: '/plan/session/[id]', params: { id: data.session.id } })
      : router.push({ pathname: '/plan/day', params: { date } }),
    refresh,
  });

  if (!data) return <TodayEmpty error={error} failure={today.failure} provider={today.provider} onRetry={refresh} />;
  return (
    <>
      <TodayView
        vm={data}
        coach={flags.coach_enabled}
        brand={focused}
        fontScale={fontScale}
        fresh={fresh}
        refreshing={refreshing}
        error={error}
        actions={actions}
        failure={today.failure}
        provider={today.provider}
        topInset={Platform.OS === 'android' ? insets.top : 0}
      />
    </>
  );
}
