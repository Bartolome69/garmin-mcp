// Not feeling 100% from a Plan session's screen (the web app's session screen has it between Move and Ask): the same sheet
// as Today's, for this session, offered only when the server offers it for it (a session on Garmin's calendar, today or
// later, not run, not a race). After a change the toast says what changed, with Undo; Plan and Today fetch again, and
// this lands on the week, since the session may be a different one now.
import { useLocalSearchParams, useRouter } from 'expo-router';

import { DAYS, parseDate, weekday } from '../../../domain/format';
import { findSession } from '../../../features/plan/model';
import { usePlan } from '../../../features/plan/PlanProvider';
import { Not100Route } from '../../../features/today/Not100Route';

export default function PlanNotFeeling100() {
  const { id, off } = useLocalSearchParams<{ id: string; off?: string }>();
  const plan = usePlan();
  const router = useRouter();
  const vm = plan.shown;
  const session = vm ? findSession(vm, id) : null;
  if (!vm) return null;
  const offered = session?.not100 ? session : null;
  return (
    <Not100Route
      target={offered ? { date: offered.date, scheduleId: offered.scheduleId ?? null, prominent: !!offered.not100?.prominent } : null}
      from="session"
      initialOff={off === '1'}
      onClose={() => router.back()}
      onChanged={() => router.dismissTo('/plan')}
      onAsk={offered ? (o) => {
        router.back();
        const when = offered.date === vm.today ? 'Today' : `${DAYS[weekday(offered.date)]} ${parseDate(offered.date).d}`;
        router.push({ pathname: '/coach', params: { session: offered.id, label: `${when} · ${offered.title}`, draft: o.coach?.text ?? '', entry: 'plan' } });
      } : undefined}
    />
  );
}
