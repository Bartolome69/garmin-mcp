// You › Privacy. Delete account is the web app's own (POST /app/api/you/delete, which
// disconnects Garmin and deletes everything Daash keeps), behind a confirm;
// then the phone signs out as Sign out does. Export is Garmin Connect's.
import { useRouter } from 'expo-router';
import { Alert } from 'react-native';

import { deleteAccount } from '../../../api/session';
import { useCoachOptional } from '../../../features/coach/CoachProvider';
import { useDb } from '../../../db/DbContext';
import { PrivacyView } from '../../../features/settings/SettingsViews';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';

export default function YouPrivacy() {
  const db = useDb();
  const router = useRouter();
  const watch = useWatch();
  const flags = useFlags();
  const coach = useCoachOptional();
  const consent = flags.flags.coach_enabled ? coach?.consent ?? null : null;
  // Turning the Coach's AI off (Dec 20): kept on the server for the web app too; the Coach asks again before its next message.
  const coachAi = consent ? {
    on: consent.given, company: consent.company, model: consent.model,
    onPress: () => Alert.alert('Turn off the Coach’s AI?',
      `The Coach stops sending your messages and training data to ${consent.company}. It asks again before your next message.`, [
        { text: 'Keep it on', style: 'cancel' },
        { text: 'Turn off', style: 'destructive', onPress: () => {
          coach?.withdraw().catch(() => Alert.alert('Not changed', 'Daash didn’t answer. Try again in a moment.'));
        } },
      ]),
  } : null;
  const remove = async () => {
    try {
      await deleteAccount(db);
    } catch (err) {
      Alert.alert('Not deleted', err instanceof Error ? err.message : 'Daash didn’t answer. Try again in a moment.');
      return;
    }
    watch.reset();
    flags.reset();
    if (router.canDismiss()) router.dismissAll();
    router.replace('/onboarding');
  };
  return (
    <PrivacyView coachAi={coachAi} onDelete={() => Alert.alert('Delete your account?',
      'This disconnects Garmin and deletes everything Daash keeps for you. It can’t be undone.', [
        { text: 'Keep my account', style: 'cancel' },
        { text: 'Delete account', style: 'destructive', onPress: () => { void remove(); } },
      ])} />
  );
}
