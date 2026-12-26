// SKETCH: Sitemap ("Activities is reached from Today, Plan and You") — no board for the list
// itself; GET /app/api/v1/runs?sport=all (the last 12 weeks, every sport). Development builds and sample
// data list the persona's runs; each run opens its post-run screen in You's stack.
import { useRouter } from 'expo-router';
import { useMemo } from 'react';

import { useResource } from '../../../data/resource';
import { activityListSource } from '../../../features/run/source';
import { ActivitiesView } from '../../../features/settings/SettingsViews';
import { LoadState } from '../../../ui/StateViews';

export default function YouActivities() {
  const router = useRouter();
  const fetcher = useMemo(() => activityListSource(), []);
  const r = useResource(fetcher);
  if (!r.data) return <LoadState what="your activities" failure={r.failure} provider={r.provider} error={r.error} onRetry={r.refresh} testID="activities" />;
  return <ActivitiesView items={r.data} onOpen={(id) => router.push({ pathname: '/you/run/[id]', params: { id } })} />;
}
