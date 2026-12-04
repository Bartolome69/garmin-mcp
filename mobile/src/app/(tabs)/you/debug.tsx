// The debug menu (milestone 14): "Try onboarding" and "Reset to new user". Development
// builds only (__DEV__): a preview or store build, and an update opened in the store
// Expo Go app, has neither the row in You nor this screen (a link to it goes back to You).
//   - Try onboarding walks the steps over whatever the phone has; nothing is taken away.
//   - Reset to new user is Sign out without the confirm: the token and everything the
//     phone keeps for the runner go, sample data is decided again, and the app starts at
//     the welcome. Nothing changes on the watch or the account.
import { Redirect, useRouter } from 'expo-router';
import { useState } from 'react';

import { devBuild, resolveSampleData } from '../../../data/sample';
import { useForgetRunner } from '../../../features/settings/forget';
import { DebugView } from '../../../features/settings/SettingsViews';

export default function YouDebug() {
  return devBuild() ? <Debug /> : <Redirect href="/you" />;
}

function Debug() {
  const router = useRouter();
  const [busy, setBusy] = useState(false);
  const forget = useForgetRunner();
  return (
    <DebugView busy={busy} actions={{
      tryOnboarding: () => router.push('/onboarding'),
      components: () => router.push('/you/components'),
      reset: async () => {
        setBusy(true);
        await forget();
        await resolveSampleData().catch(() => {});
        if (router.canDismiss()) router.dismissAll();
        router.replace('/onboarding');
      },
    }} />
  );
}
