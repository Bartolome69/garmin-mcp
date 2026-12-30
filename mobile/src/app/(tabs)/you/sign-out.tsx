// Sign out, behind a confirm: the token and everything the phone keeps for the runner go
// (features/settings/forget.ts). Then the welcome, as on a
// new phone.
import { useRouter } from 'expo-router';
import { useEffect, useState } from 'react';

import { useForgetRunner } from '../../../features/settings/forget';
import { useStrength } from '../../../features/strength/StrengthProvider';
import { SignOutSheet } from '../../../features/settings/SettingsViews';

export default function YouSignOut() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const { waitingCount, active, syncNow } = useStrength();
  // What hasn't reached the account goes now, if it can, so signing out loses as little as possible.
  useEffect(() => { void syncNow(); }, [syncNow]);
  const forget = useForgetRunner();
  return (
    <SignOutSheet busy={busy} strength={waitingCount + (active ? 1 : 0)} onKeep={() => router.back()} onSignOut={async () => {
      setBusy(true);
      await forget();
      if (router.canDismiss()) router.dismissAll();
      router.replace('/onboarding');
    }} />
  );
}
