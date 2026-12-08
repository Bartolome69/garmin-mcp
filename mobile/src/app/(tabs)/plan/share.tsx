// Share a session as an image (milestone 15). Opened from a session's detail ("Share") and from the share icon on Today's next-run card: ?id= a session, or ?date= the
// planned session on that day (a link may carry the day, not an id). It lives in the
// plan stack because it reads the plan the stack holds. Not part of any confirm or send flow.
import { useLocalSearchParams, useRouter } from 'expo-router';

import { localToday } from '../../../data/today';
import { allSessions, findSession } from '../../../features/plan/model';
import { usePlan } from '../../../features/plan/PlanProvider';
import { isUpcoming } from '../../../features/share/model';
import { SHARE_SOURCES, ShareSheet } from '../../../features/share/ShareSheet';
import { LoadState } from '../../../ui/StateViews';
import { Screen } from '../../../ui/Screen';
import { Text } from '../../../ui/Text';

export default function ShareScreen() {
  // ?source= says where the share was started (today_card, plan_row, session), for the share event.
  const { id, date, source } = useLocalSearchParams<{ id?: string; date?: string; source?: string }>();
  const plan = usePlan();
  const router = useRouter();
  const vm = plan.shown;
  if (!vm) return <LoadState what="your plan" failure={plan.failure} provider={plan.provider} error={plan.error} onRetry={plan.refresh} testID="share" />;
  const session = id ? findSession(vm, id)
    : date ? allSessions(vm).find((s) => s.date === date && !s.done && s.type !== 'rest') ?? null : null;
  // The same rule as the buttons that open this screen: a rest day, a recorded run and a day that has
  // passed are not shared, however the screen was reached (a link, a stale back stack).
  if (!session || session.done || session.type === 'rest' || !isUpcoming(session.date, localToday())) {
    return <Screen testID="share-missing"><Text variant="t15" tone="muted">This session isn’t in your plan any more.</Text></Screen>;
  }
  const from = SHARE_SOURCES.find((w) => w === source) ?? 'session';
  return <ShareSheet session={session} today={localToday()} source={from} onClose={() => router.back()} />;
}
