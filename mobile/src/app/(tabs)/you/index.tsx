import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';

import { devBuild } from '../../../data/sample';
import { localToday } from '../../../data/today';
import { useDb } from '../../../db/DbContext';
import { kv } from '../../../db/kv';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { CoachRows, YouView } from '../../../features/connections/YouView';
import { KnowsView, useKnown } from '../../../features/coach/KnowsView';
import { reconnect } from '../../../features/connections/reconnect';
import { PREFS_KEY, readPrefs } from '../../../features/settings/notifications';
import { SettingsSection } from '../../../features/settings/SettingsViews';
import { useFlags } from '../../../flags/FlagsProvider';
import { useScreenInsets } from '../../../ui/safeArea';

// You (the restyle, N09): the runner, their watch, assistants and Training, then the Coach (its
// switch, when the server offers it) and Coach memory, or Training preferences with the Coach off, then What the
// coach knows (the server's lines, with the Coach on),
// Connections, Activities, settings, privacy, help and Sign out. Sample data says so on every
// screen (ui/SessionGate.tsx). A development build also has a Debug row; no other build does.
export default function YouScreen() {
  const c = useConnections();
  const { flags, coachAvailable, setCoachOff } = useFlags();
  const coach = flags.coach_enabled;
  const router = useRouter();
  const focused = useIsFocused();
  const db = useDb();
  const insets = useScreenInsets();
  // What the coach knows: read with You in focus and the Coach on (the server keeps it).
  const known = useKnown(focused && coach && coachAvailable);
  const [refreshing, setRefreshing] = useState(false);
  const [notificationsOn, setNotificationsOn] = useState(4);
  useEffect(() => {
    if (!db || !focused) return;
    kv(db).get(PREFS_KEY).then((raw) => setNotificationsOn(Object.values(readPrefs(raw)).filter(Boolean).length)).catch(() => {});
  }, [db, focused]);
  const refresh = () => { setRefreshing(true); c.refresh().finally(() => setRefreshing(false)); };
  return (
    <YouView vm={c.vm} brand={focused} today={localToday()} refreshing={refreshing}
      topInset={insets.top}
      bottomInset={insets.bottom}
      settings={(
        <SettingsSection notificationsOn={notificationsOn} actions={{
          widgets: () => router.push('/you/widgets'),
          activities: () => router.push('/you/activities'),
          notifications: () => router.push('/you/notifications'),
          privacy: () => router.push('/you/privacy'),
          help: () => router.push('/you/help'),
          feedback: () => router.push({ pathname: '/you/feedback', params: { from: 'you' } }),
          signOut: () => router.push('/you/sign-out'),
          debug: devBuild() ? () => router.push('/you/debug') : undefined,
        }} />
      )} actions={{
        connections: () => router.push('/you/connections'), priority: () => router.push('/you/priority'),
        reconnect: (p) => reconnect(p, c.refresh), refresh,
      }}>
      <CoachRows available={coachAvailable} coach={coach}
        onToggle={(on) => setCoachOff(!on)} onOpen={() => router.push('/you/memory')} />
      {coach && coachAvailable && known.available
        ? <KnowsView lines={known.lines} failed={known.failed} onForget={(id) => { known.forget(id); }} /> : null}
    </YouView>
  );
}
