// A planned day, opened by its date (from Today's week strip, which has the day and not a session id).
// It finds that day's planned session in the plan the stack holds, the first one when there are several,
// and hands over to the session screen the Plan tab opens: same route, same params, so Back returns to
// the screen it came from. Nothing planned on that day: the same words the session screen says.
import { Redirect, useLocalSearchParams } from 'expo-router';

import { allSessions } from '../../../features/plan/model';
import { usePlan } from '../../../features/plan/PlanProvider';
import { LoadState } from '../../../ui/StateViews';
import { Screen } from '../../../ui/Screen';
import { Text } from '../../../ui/Text';

export default function PlannedDayScreen() {
  const { date } = useLocalSearchParams<{ date?: string }>();
  const plan = usePlan();
  const vm = plan.shown;
  if (!vm) return <LoadState what="your plan" failure={plan.failure} provider={plan.provider} error={plan.error} onRetry={plan.refresh} testID="day" />;
  const session = date ? allSessions(vm).find((s) => s.date === date && !s.done && s.type !== 'rest') : null;
  if (!session) {
    return <Screen testID="session-missing"><Text variant="body" tone="muted">This session isn’t in your plan any more.</Text></Screen>;
  }
  return <Redirect href={{ pathname: '/plan/session/[id]', params: { id: session.id } }} />;
}
