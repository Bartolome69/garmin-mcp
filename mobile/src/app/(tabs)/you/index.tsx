import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';

import { devBuild } from '../../../data/sample';
import { useDb } from '../../../db/DbContext';
import { kv } from '../../../db/kv';
import { CoachSection } from '../../../features/coach/MemoryView';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { YouView } from '../../../features/connections/ConnectionsView';
import { reconnect } from '../../../features/connections/reconnect';
import { PREFS_KEY, readPrefs } from '../../../features/settings/notifications';
import { SettingsSection } from '../../../features/settings/SettingsViews';
import { useFlags } from '../../../flags/FlagsProvider';

// You: Connections, then the Coach (its switch, when the server offers it) and Coach
// memory, or Training preferences with the Coach off, then Widgets, Activities, settings,
// privacy, help and Sign out (the You boards). Sample data says so on every screen (ui/SessionGate.tsx). A development
// build also has a Debug row (Try onboarding, Reset to new user); no other build does.
export default function YouScreen() {
  const c = useConnections();
  const { flags, coachAvailable, setCoachOff } = useFlags();
  const coach = flags.coach_enabled;
  const router = useRouter();
  const focused = useIsFocused();
  const db = useDb();
  const [notificationsOn, setNotificationsOn] = useState(4);
  useEffect(() => {
    if (!db || !focused) return;
    kv(db).get(PREFS_KEY).then((raw) => setNotificationsOn(Object.values(readPrefs(raw)).filter(Boolean).length)).catch(() => {});
  }, [db, focused]);
  return (
    <YouView vm={c.vm} brand={focused}
      settings={(
        <SettingsSection notificationsOn={notificationsOn} actions={{
          widgets: () => router.push('/you/widgets'),
          activities: () => router.push('/you/activities'),
          training: () => router.push('/you/training'),
          notifications: () => router.push('/you/notifications'),
          privacy: () => router.push('/you/privacy'),
          help: () => router.push('/you/help'),
          signOut: () => router.push('/you/sign-out'),
          debug: devBuild() ? () => router.push('/you/debug') : undefined,
        }} />
      )} actions={{ connections: () => router.push('/you/connections'), reconnect: (p) => reconnect(p, c.refresh) }}>
      <CoachSection available={coachAvailable} coach={coach}
        onToggle={(on) => setCoachOff(!on)} onOpen={() => router.push('/you/memory')} />
    </YouView>
  );
}
