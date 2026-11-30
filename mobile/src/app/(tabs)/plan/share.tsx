// Share a session as an image (milestone 15). Opened from a session's detail ("Share"),
// Today's session card, and "Share tomorrow's run" on Today: ?id= a session, or ?date= the
// planned session on that day (tomorrow's shortcut has the day, not an id). It lives in the
// plan stack because it reads the plan the stack holds. Not part of any confirm or send flow.
import { useLocalSearchParams, useRouter } from 'expo-router';

import { localToday } from '../../../data/today';
import { allSessions, findSession } from '../../../features/plan/model';
import { usePlan } from '../../../features/plan/PlanProvider';
import { ShareSheet, type ShareWhere } from '../../../features/share/ShareSheet';
import { LoadState } from '../../../ui/StateViews';
import { Screen } from '../../../ui/Screen';
import { Text } from '../../../ui/Text';

const WHERE: ShareWhere[] = ['session', 'today', 'tomorrow'];

export default function ShareScreen() {
  const { id, date, where } = useLocalSearchParams<{ id?: string; date?: string; where?: string }>();
  const plan = usePlan();
  const router = useRouter();
  const vm = plan.shown;
  if (!vm) return <LoadState what="your plan" failure={plan.failure} provider={plan.provider} error={plan.error} onRetry={plan.refresh} testID="share" />;
  const session = id ? findSession(vm, id)
    : date ? allSessions(vm).find((s) => s.date === date && !s.done && s.type !== 'rest') ?? null : null;
  if (!session) {
    return <Screen testID="share-missing"><Text variant="body" tone="muted">This session isn’t in your plan any more.</Text></Screen>;
  }
  const from = WHERE.find((w) => w === where) ?? 'session';
  return <ShareSheet session={session} today={localToday()} where={from} onClose={() => router.back()} />;
}
