// Sign out, behind a confirm: the token and everything the phone keeps for the runner go
// (features/settings/forget.ts); the device's appearance stays. Then the welcome, as on a
// new phone.
import { useRouter } from 'expo-router';
import { useState } from 'react';

import { useForgetRunner } from '../../../features/settings/forget';
import { SignOutSheet } from '../../../features/settings/SettingsViews';

export default function YouSignOut() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const forget = useForgetRunner();
  return (
    <SignOutSheet busy={busy} onKeep={() => router.back()} onSignOut={async () => {
      setBusy(true);
      await forget();
      if (router.canDismiss()) router.dismissAll();
      router.replace('/onboarding');
    }} />
  );
}
