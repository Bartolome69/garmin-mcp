// Goal confidence: the same screen as the web app's #/confidence, from GET /app/api/v1/confidence.
import { useRouter } from 'expo-router';
import { useMemo } from 'react';

import { getJson } from '../../../api/client';
import { kv } from '../../../db/kv';
import { useDb } from '../../../db/DbContext';
import { sampleData } from '../../../data/sample';
import { useResource, type Cached, type ResourceStore } from '../../../data/resource';
import { useFlags } from '../../../flags/FlagsProvider';
import { ConfidenceView } from '../../../features/progress/ConfidenceView';
import { SAMPLE_CONFIDENCE, type ConfidenceAnswer } from '../../../features/progress/confidence';
import { goalQuestion } from '../../../features/connections/model';
import { TodayEmpty } from '../../../features/today/TodayView';
import { FailureBanner } from '../../../ui/StateViews';

export default function ConfidenceScreen() {
  const db = useDb();
  const router = useRouter();
  const { flags } = useFlags();
  const key = 'confidence';
  const source = useMemo(() => async () => {
    if (sampleData()) return SAMPLE_CONFIDENCE;
    return getJson<ConfidenceAnswer>('/app/api/v1/confidence');
  }, []);
  const store = useMemo<ResourceStore<ConfidenceAnswer> | undefined>(() => db ? {
    load: () => kv(db).get<Cached<ConfidenceAnswer>>(key),
    save: (value) => kv(db).set(key, value),
  } : undefined, [db]);
  const r = useResource(source, store, undefined, { key, foreground: true });
  if (!r.data) return <TodayEmpty error={r.error} failure={r.failure} provider={r.provider} what="goal confidence" testID="confidence" onRetry={r.refresh} />;
  return (
    <>
      <FailureBanner failure={r.failure} provider={r.provider} onSignedIn={r.refresh} />
      <ConfidenceView answer={r.data} onSetTarget={() => (flags.coach_enabled
        ? router.push({ pathname: '/coach', params: { draft: goalQuestion(r.data?.race ? { name: r.data.race.name, date: r.data.race.date, target: r.data.race.target } : null) } })
        : router.push('/onboarding/goal?from=plan'))} />
    </>
  );
}
