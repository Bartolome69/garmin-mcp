// You › Privacy. Delete account is the web app's own (POST /app/api/you/delete, which
// disconnects Garmin and deletes everything Daash keeps, crew included), behind a confirm;
// then the phone signs out as Sign out does. Export is Garmin Connect's.
import { useRouter } from 'expo-router';
import { Alert } from 'react-native';

import { deleteAccount } from '../../../api/session';
import { useDb } from '../../../db/DbContext';
import { useEntitlement } from '../../../features/plus/EntitlementsProvider';
import { PrivacyView } from '../../../features/settings/SettingsViews';
import { useWatch } from '../../../features/watch/WatchProvider';
import { useFlags } from '../../../flags/FlagsProvider';

export default function YouPrivacy() {
  const db = useDb();
  const router = useRouter();
  const watch = useWatch();
  const entitlements = useEntitlement();
  const flags = useFlags();
  const remove = async () => {
    try {
      await deleteAccount(db);
    } catch (err) {
      Alert.alert('Not deleted', err instanceof Error ? err.message : 'Daash didn’t answer. Try again in a moment.');
      return;
    }
    watch.reset();
    entitlements.reset();
    flags.reset();
    if (router.canDismiss()) router.dismissAll();
    router.replace('/onboarding');
  };
  return (
    <PrivacyView onDelete={() => Alert.alert('Delete your account?',
      'This disconnects Garmin and deletes everything Daash keeps for you, crew included. It can’t be undone.', [
        { text: 'Keep my account', style: 'cancel' },
        { text: 'Delete account', style: 'destructive', onPress: () => { void remove(); } },
      ])} />
  );
}
