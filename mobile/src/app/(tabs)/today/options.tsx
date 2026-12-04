// Not feeling 100%: the other ways to spend the day. Go as planned opens the session; Make it easier, Swap a
// day and Rest and recover ask for the change, which opens as the new week, then the watch confirm.
// With ?feeling= (from the feeling sheet, feeling.tsx): two or three choices for that feeling (features/today/feeling.ts),
// each the same new week and watch confirm as Life happened, its caps line starting with the feeling.
import { useLocalSearchParams, useRouter } from 'expo-router';
import { useState } from 'react';
import { Alert } from 'react-native';

import { feelingChoices, feelingKicker, isFeeling } from '../../../features/today/feeling';
import { FeelingOptionsSheet, OptionsSheet } from '../../../features/today/Sheets';
import { useToday } from '../../../features/today/TodayProvider';
import { useWatch } from '../../../features/watch/WatchProvider';

export default function OtherOptions() {
  const { data } = useToday();
  const watch = useWatch();
  const router = useRouter();
  const params = useLocalSearchParams<{ feeling?: string }>();
  const [busy, setBusy] = useState(false);
  if (!data) return null;
  const openSession = () => {
    router.back();
    if (data.session) router.push({ pathname: '/plan/session/[id]', params: { id: data.session.id } });
  };
  if (isFeeling(params.feeling)) {
    const feeling = params.feeling;
    return (
      <FeelingOptionsSheet
        feeling={feeling}
        choices={feelingChoices(feeling, data.session, data.date, data.options)}
        busy={busy}
        onBack={() => router.replace('/today/feeling')}
        onChoose={async (c) => {
          if (!c.request) { openSession(); return; }
          setBusy(true);
          try {
            const p = await watch.propose(c.request);
            watch.stage({ ...p, kicker: feelingKicker(feeling, p.kicker) });
            router.back();
            router.push({ pathname: '/today/new-week', params: { id: p.id } });
          } catch (err) {
            Alert.alert('Couldn’t work out the change', err instanceof Error ? err.message : 'Try again in a moment.');
          } finally {
            setBusy(false);
          }
        }}
      />
    );
  }
  return (
    <OptionsSheet
      options={data.options}
      recommended={data.session ? data.readiness.recommended : null}
      onCancel={() => router.back()}
      onChoose={async (o) => {
        if (o.kind === 'as_planned') { openSession(); return; }
        try {
          const p = await watch.propose({ kind: o.kind });
          router.back();
          router.push({ pathname: '/today/new-week', params: { id: p.id } });
        } catch (err) {
          Alert.alert(o.kind === 'easier' ? 'Couldn’t work out an easier day' : 'Couldn’t work out the change',
            err instanceof Error ? err.message : 'Try again in a moment.');
        }
      }}
    />
  );
}
