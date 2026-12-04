// Not feeling 100%: the other ways to spend the day. Go as planned opens the session; Make it easier, Swap a
// day and Rest and recover ask for the change, which opens as the new week, then the watch confirm.
import { useRouter } from 'expo-router';
import { Alert } from 'react-native';

import { OptionsSheet } from '../../../features/today/Sheets';
import { useToday } from '../../../features/today/TodayProvider';
import { useWatch } from '../../../features/watch/WatchProvider';

export default function OtherOptions() {
  const { data } = useToday();
  const watch = useWatch();
  const router = useRouter();
  if (!data) return null;
  return (
    <OptionsSheet
      options={data.options}
      recommended={data.session ? data.readiness.recommended : null}
      onCancel={() => router.back()}
      onChoose={async (o) => {
        if (o.kind === 'as_planned') {
          router.back();
          if (data.session) router.push({ pathname: '/plan/session/[id]', params: { id: data.session.id } });
          return;
        }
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
