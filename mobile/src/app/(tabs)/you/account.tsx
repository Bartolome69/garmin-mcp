// You › Settings and account (Dec 23): assistants, privacy (with Delete account inside it), help and Sign out.
// A development build also has a Debug row; no other build does.
import { useRouter } from 'expo-router';

import { track } from '../../../analytics/analytics';
import type { YouRow } from '../../../analytics/serverSink';
import { devBuild } from '../../../data/sample';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { AssistantsSection } from '../../../features/connections/YouView';
import { AccountView } from '../../../features/settings/SettingsViews';

export default function YouAccount() {
  const { vm } = useConnections();
  const router = useRouter();
  const tapped = (row: YouRow, go: () => void) => () => { track('you_row_tapped', { row }); go(); };
  return (
    <AccountView assistants={<AssistantsSection vm={vm} />} actions={{
      privacy: tapped('data_use', () => router.push('/you/privacy')),
      help: tapped('help', () => router.push('/you/help')),
      signOut: tapped('sign_out', () => router.push('/you/sign-out')),
      debug: devBuild() ? () => router.push('/you/debug') : undefined,
    }} />
  );
}
