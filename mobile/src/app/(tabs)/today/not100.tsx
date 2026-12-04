// Not feeling 100% from Today's next session (the web app's, ported 4 Dec 2026): the server's choices for that session
// (features/today/not100.ts), then "Change my week" sends the one picked. The sheet closes on the answer: the toast says
// what changed and what the watch gets, with Undo; a change Garmin refused stays on Today's card with Retry.
// ?off=1 opens it with the days off showing.
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';

import { DAYS, weekday } from '../../../domain/format';
import { loadNot100, type Not100Sheet } from '../../../features/today/not100';
import { useNot100 } from '../../../features/today/Not100Provider';
import { Not100SheetView } from '../../../features/today/Not100Sheet';
import { useToday } from '../../../features/today/TodayProvider';
import { useFlags } from '../../../flags/FlagsProvider';

export default function NotFeeling100() {
  const { data } = useToday();
  const { flags } = useFlags();
  const n100 = useNot100();
  const router = useRouter();
  const params = useLocalSearchParams<{ off?: string }>();
  const session = data?.session?.not100 ? data.session : null;
  const [sheet, setSheet] = useState<Not100Sheet | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!session) return;
    let live = true;
    loadNot100(session.date, session.scheduleId ?? null, { prominent: !!session.not100?.prominent, coach: flags.coach_enabled })
      .then((s) => { if (live) setSheet(s); })
      .catch((err) => { if (live) setError(err instanceof Error ? err.message : 'Try again in a moment.'); });
    return () => { live = false; };
  }, [session?.date, session?.scheduleId]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!data) return null;
  return (
    <Not100SheetView
      sheet={sheet}
      error={error ?? (session ? null : 'Nothing to change here.')}
      busy={busy}
      initialOff={params.off === '1'}
      onCancel={() => router.back()}
      onAsk={session && flags.coach_enabled ? (o) => {
        router.back();
        const when = session.date === data.date ? 'Today' : DAYS[weekday(session.date)];
        router.push({ pathname: '/coach', params: { session: session.id, label: `${when} · ${session.title}`, draft: o.coach?.text ?? '', entry: 'today' } });
      } : undefined}
      onConfirm={async (body, label) => {
        if (!session) return;
        setBusy(true);
        setError(null);
        try {
          await n100.apply(session.date, { ...body, schedule_id: sheet?.schedule_id ?? session.scheduleId ?? null }, label);
          router.back();
        } catch (err) {
          setError(err instanceof Error ? err.message : 'Try again in a moment.');
          setBusy(false);
        }
      }}
    />
  );
}
