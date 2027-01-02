// You › Privacy. Delete account is the web app's own (POST /app/api/you/delete, which
// disconnects Garmin and deletes everything Daash keeps), behind a confirm;
// then the phone signs out as Sign out does. Export is Garmin Connect's.
import { useRouter } from 'expo-router';
import { Alert } from 'react-native';

import { track } from '../../../analytics/analytics';
import { deleteAccount } from '../../../api/session';
import { useDb } from '../../../db/DbContext';
import { PrivacyView } from '../../../features/settings/SettingsViews';
import { useStrength } from '../../../features/strength/StrengthProvider';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useProState } from '../../../features/pro/ProProvider';
import { useFlags } from '../../../flags/FlagsProvider';

export default function YouPrivacy() {
  const db = useDb();
  const router = useRouter();
  const watch = useWatch();
  const flags = useFlags();
  const pro = useProState();
  const strength = useStrength();
  const remove = async () => {
    try {
      await deleteAccount(db);
    } catch (err) {
      Alert.alert('Not deleted', err instanceof Error ? err.message : 'Daash didn’t answer. Try again in a moment.');
      return;
    }
    watch.reset();
    flags.reset();
    pro.reset();
    await strength.reset();
    if (router.canDismiss()) router.dismissAll();
    router.replace('/onboarding');
  };
  return (
    <PrivacyView onDelete={() => { track('you_row_tapped', { row: 'delete' }); Alert.alert('Delete your account?',
      'This disconnects Garmin and deletes everything Daash keeps for you. It can’t be undone.', [
        { text: 'Keep my account', style: 'cancel' },
        { text: 'Delete account', style: 'destructive', onPress: () => { void remove(); } },
      ]); }} />
  );
}
