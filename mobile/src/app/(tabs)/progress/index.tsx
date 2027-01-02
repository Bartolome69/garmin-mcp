// Progress: the server's one Progress answer (features/progress/source.ts), cached on the device (offline first), worked out into
// the screen by buildProgress (features/progress/model.ts). `?open=easy|quality|long` opens every section
// with that Fitness tab chosen (a deep link; the design's "-open" boards).
import { useIsFocused, useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useMemo, useRef, useState } from 'react';

import { track } from '../../../analytics/analytics';
import { getJson } from '../../../api/client';
import { sampleData } from '../../../data/sample';
import { shownSample } from '../../../features/pro/pro';
import type { ConfidenceAnswer } from '../../../features/progress/confidence';
import { Alert, Share } from 'react-native';

import { kv } from '../../../db/kv';
import { useDb } from '../../../db/DbContext';
import { localToday } from '../../../data/today';
import { useResource, type Cached, type ResourceStore } from '../../../data/resource';
import { useFlags } from '../../../flags/FlagsProvider';
import { trimWeek } from '../../../features/plan/model';
import { askAgainIn, buildProgress, sectionsSeen } from '../../../features/progress/model';
import { ProgressView, type ProgressOpen } from '../../../features/progress/ProgressView';
import { progressData, progressSource, type ProgressData } from '../../../features/progress/source';
import { TodayEmpty } from '../../../features/today/TodayView';
import { StrengthProgressCard } from '../../../features/strength/cards';
import { strengthCard } from '../../../features/strength/history';
import { withLogged } from '../../../features/strength/logged';
import { useStrength } from '../../../features/strength/StrengthProvider';
import { useWatch } from '../../../features/watch/WatchProvider';
import { harnessAnswer } from '../../../ui/simInsets';
import { FailureBanner } from '../../../ui/StateViews';

const sample = () => harnessAnswer<ConfidenceAnswer>('confidence', sampleData()) ?? shownSample();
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
    load: async () => {
      const kept = await kv(db).get<Cached<ProgressData>>(key);
      return kept ? { ...kept, data: progressData(kept.data) } : kept;
    },
    save: (value) => kv(db).set(key, value),
  } : undefined, [db, key]);
  const r = useResource(source, store, undefined, { key, foreground: true });
  const vm = useMemo(() => (r.data ? buildProgress({ plan: r.data.plan, runs: r.data.runs, missing: r.data.missing, today: localToday(), deeper: r.data.deeper }) : null), [r.data]);
  const [confidence, setConfidence] = useState<ConfidenceAnswer | null>(() => (sampleData() ? sample() : null));
  const [asked, setAsked] = useState(sampleData());
  useEffect(() => {
    let live = true;
    const load = sampleData()
      ? Promise.resolve(sample())
      // The header says this is for the summary here, not the confidence screen being opened.
      : getJson<ConfidenceAnswer>('/app/api/v1/confidence', { headers: { 'X-Daash-Ahead': '1' } });
    load.then((answer) => { if (live) setConfidence(answer); }).catch(() => { if (live) setConfidence(null); }).finally(() => { if (live) setAsked(true); });
    return () => { live = false; };
  }, [r.fetchedAt]);

  // Strength is from this phone's own workouts, with the plan's sessions they were for.
  const { saved, unit } = useStrength();
  const strength = useMemo(() => strengthCard(saved, r.data?.plan ? withLogged(r.data.plan, saved) : null, localToday(), unit), [saved, r.data, unit]);

  // progress_seen: once each time the tab is opened, when what it draws is known (goal confidence answered, or didn't).
  // Tabs are made before anyone opens them, so only a screen in front counts.
  const focused = useIsFocused();
  const counted = useRef(false);
  useEffect(() => {
    if (!focused) { counted.current = false; return; }
    if (counted.current || !vm || !asked) return;
    counted.current = true;
    track('progress_seen', { action: 'shown', ...sectionsSeen(vm, { confidence: !!confidence, strength: !!strength }) });
  }, [focused, vm, asked, confidence, strength]);

  // While the server is still reading past sessions, ask again so what they add appears without a pull.
  const again = useRef(0);
  const { refresh, refreshing, fetchedAt } = r;
  useEffect(() => {
    if (!focused) { again.current = 0; return; }
    const wait = refreshing ? null : askAgainIn(r.data?.plan, again.current);
    if (wait == null) return;
    const timer = setTimeout(() => { again.current += 1; refresh(); }, wait);
    return () => clearTimeout(timer);
  }, [focused, refreshing, fetchedAt, r.data, refresh]);

  if (!vm) return <TodayEmpty error={r.error} failure={r.failure} provider={r.provider} what="your progress" testID="progress" onRetry={r.refresh} />;
  const open = (OPEN.includes(params.open ?? '') ? params.open : null) as ProgressOpen;
  return (
    <>
      <FailureBanner failure={r.failure} provider={r.provider} onSignedIn={r.refresh} />
      <ProgressView vm={vm} open={open} live={focused} confidence={confidence} strength={strength ? <StrengthProgressCard vm={strength} onExercises={() => router.push('/progress/exercises')}
        onOpen={(id) => router.push({ pathname: '/progress/strength/[id]', params: { id } })} /> : null} actions={{
        openConfidence: () => router.push('/progress/confidence'),
        fitnessTab: (tab) => track('progress_seen', { action: 'fitness_tab', tab }),
        sectionSeen: (section, locked) => track('progress_section_viewed', { section, locked }),
        rangeChanged: (range) => track('progress_range_changed', { range }),
        shareRecap: (message) => { Share.share({ message }).catch(() => {}); },
        openRun: (id) => router.push({ pathname: '/progress/run/[id]', params: { id } }),
        openWeek: (week) => router.navigate({ pathname: '/plan', params: { week } }),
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
