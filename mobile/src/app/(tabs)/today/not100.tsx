// Not feeling 100% from Today's next session (the web app's, ported 4 Dec 2026): the server's choices for that session
// (features/today/not100.ts), then "Change my week" sends the one picked. The sheet closes on the answer: the toast says
// what changed and what the watch gets, with Undo; a change Garmin refused stays on Today's card with Retry.
// ?off=1 opens it with the days off showing. A Plan session's screen opens the same sheet (plan/not100.tsx).
import { useLocalSearchParams, useRouter } from 'expo-router';

import { DAYS, weekday } from '../../../domain/format';
import { Not100Route } from '../../../features/today/Not100Route';
import { useToday } from '../../../features/today/TodayProvider';

export default function NotFeeling100() {
  const { data } = useToday();
  const router = useRouter();
  const params = useLocalSearchParams<{ off?: string }>();
  const session = data?.session?.not100 ? data.session : null;
  if (!data) return null;
  return (
    <Not100Route
      target={session ? { date: session.date, scheduleId: session.scheduleId ?? null, prominent: !!session.not100?.prominent } : null}
      from="today"
      initialOff={params.off === '1'}
      onClose={() => router.back()}
      onChanged={() => router.back()}
      onAsk={session ? (o) => {
        router.back();
        const when = session.date === data.date ? 'Today' : DAYS[weekday(session.date)];
        router.push({ pathname: '/coach', params: { session: session.id, label: `${when} · ${session.title}`, draft: o.coach?.text ?? '', entry: 'today' } });
      } : undefined}
    />
  );
}
