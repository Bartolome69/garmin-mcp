// Not feeling 100% from Today's next session (restored, Dec 4): how the runner feels, then its choices (options.tsx with
// ?feeling=). Counted once a feeling is picked, as one known word (tired, sore, sick, stressed) and nothing else.
import { useRouter } from 'expo-router';

import { track } from '../../../analytics/analytics';
import { FeelingSheet } from '../../../features/today/Sheets';

export default function NotFeeling100() {
  const router = useRouter();
  return (
    <FeelingSheet
      onCancel={() => router.back()}
      onChoose={(feeling) => {
        track('not_feeling_100_used', { reason: feeling });
        router.replace({ pathname: '/today/options', params: { feeling } });
      }}
    />
  );
}
