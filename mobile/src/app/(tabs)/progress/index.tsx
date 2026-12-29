// Progress: the plan payload and the runs list, cached on the device (offline first), worked out into
// the screen by buildProgress (features/progress/model.ts). `?open=easy|quality|long` opens every section
// with that Fitness tab chosen (a deep link; the design's "-open" boards).
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useMemo, useState } from 'react';

import { getJson } from '../../../api/client';
import { sampleData } from '../../../data/sample';
import { sampleConfidence, type ConfidenceAnswer } from '../../../features/progress/confidence';
import { Alert, Share } from 'react-native';

import { kv } from '../../../db/kv';
import { useDb } from '../../../db/DbContext';
import { localToday } from '../../../data/today';
import { useResource, type Cached, type ResourceStore } from '../../../data/resource';
import { useFlags } from '../../../flags/FlagsProvider';
import { trimWeek } from '../../../features/plan/model';
import { buildProgress } from '../../../features/progress/model';
import { ProgressView, type ProgressOpen } from '../../../features/progress/ProgressView';
import { progressSource, type ProgressData } from '../../../features/progress/source';
import { TodayEmpty } from '../../../features/today/TodayView';
import { StrengthProgressCard } from '../../../features/strength/cards';
import { strengthCard } from '../../../features/strength/history';
import { withLogged } from '../../../features/strength/logged';
import { useStrength } from '../../../features/strength/StrengthProvider';
import { useWatch } from '../../../features/watch/WatchProvider';
import { FailureBanner } from '../../../ui/StateViews';

const OPEN: readonly string[] = ['easy', 'quality', 'long'];

export default function ProgressScreen() {
  const db = useDb();
  const { flags } = useFlags();
  const router = useRouter();
  const watch = useWatch();
  const params = useLocalSearchParams<{ open?: string }>();
  const coach = flags.coach_enabled;
  const key = `progress:${coach ? 'coach' : 'plain'}`;
  const source = useMemo(() => progressSource(coach), [coach]);
  const store = useMemo<ResourceStore<ProgressData> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<ProgressData>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key]);
  const r = useResource(source, store, undefined, { key, foreground: true });
  const vm = useMemo(() => (r.data ? buildProgress({ plan: r.data.plan, runs: r.data.runs, today: localToday() }) : null), [r.data]);
  const [confidence, setConfidence] = useState<ConfidenceAnswer | null>(() => (sampleData() ? sampleConfidence() : null));
  useEffect(() => {
    let live = true;
    const load = sampleData()
      ? Promise.resolve(sampleConfidence())
      : getJson<ConfidenceAnswer>('/app/api/v1/confidence', { headers: { 'X-Daash-Ahead': '1' } });   // the summary card: not a view of the screen
    load.then((answer) => { if (live) setConfidence(answer); }).catch(() => { if (live) setConfidence(null); });
    return () => { live = false; };
  }, [r.fetchedAt]);

  // Strength is from this phone's own workouts, with the plan's sessions they were for.
  const { saved, unit } = useStrength();
  const strength = useMemo(() => strengthCard(saved, r.data?.plan ? withLogged(r.data.plan, saved) : null, localToday(), unit), [saved, r.data, unit]);

  if (!vm) return <TodayEmpty error={r.error} failure={r.failure} provider={r.provider} what="your progress" testID="progress" onRetry={r.refresh} />;
  const open = (OPEN.includes(params.open ?? '') ? params.open : null) as ProgressOpen;
  return (
    <>
      <FailureBanner failure={r.failure} provider={r.provider} onSignedIn={r.refresh} />
      <ProgressView vm={vm} open={open} confidence={confidence} strength={strength ? <StrengthProgressCard vm={strength} onExercises={() => router.push('/progress/exercises')}
        onOpen={(id) => router.push({ pathname: '/progress/strength/[id]', params: { id } })} /> : null} actions={{
        openConfidence: () => router.push('/progress/confidence'),
        shareRecap: (message) => { Share.share({ message }).catch(() => {}); },
        askWeek: flags.coach_enabled ? () => router.push({ pathname: '/coach', params: { draft: 'This week\'s plan is a big step up on what I ran lately. Should I trim it? ', entry: 'plan' } }) : undefined,
        trim: async () => {
          const week = r.data?.plan ? trimWeek(r.data.plan.trends.load.weeks) : null;
          if (!week) return;
          try {
            const p = await watch.propose({ kind: 'trim', week: week.starts });
            router.push({ pathname: '/plan/new-week', params: { id: p.id } });
          } catch (err) {
            Alert.alert('Couldn’t work out the trim', err instanceof Error ? err.message : 'Try again in a moment.');
          }
        },
      }} />
    </>
  );
}
