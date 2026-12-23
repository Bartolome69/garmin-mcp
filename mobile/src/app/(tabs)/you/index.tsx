import { useIsFocused, useRouter } from 'expo-router';
import { useEffect, useState } from 'react';

import { track } from '../../../analytics/analytics';
import type { YouRow } from '../../../analytics/serverSink';
import { devBuild } from '../../../data/sample';
import { localToday } from '../../../data/today';
import { useDb } from '../../../db/DbContext';
import { kv } from '../../../db/kv';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { CoachRows, YouView } from '../../../features/connections/YouView';
import { reconnect } from '../../../features/connections/reconnect';
import { PREFS_KEY, readPrefs } from '../../../features/settings/notifications';
import { AccountSection, SettingsSection } from '../../../features/settings/SettingsViews';
import { useFlags } from '../../../flags/FlagsProvider';
import { useScreenInsets } from '../../../ui/safeArea';

// You (the restyle, N09; the order, Dec 23): the runner, their watch and Connections, Activities, settings, then the
// Coach (its switch, when the server offers it) and one row into What the coach knows (Training preferences with the
// Coach off), Training, assistants, privacy, help and Sign out. Each tap is counted by its row's word. Sample data says so on every
// screen (ui/SessionGate.tsx). A development build also has a Debug row; no other build does.
export default function YouScreen() {
  const c = useConnections();
  const { flags, coachAvailable, setCoachOff } = useFlags();
  const coach = flags.coach_enabled;
  const router = useRouter();
  const focused = useIsFocused();
  const db = useDb();
  const insets = useScreenInsets();
  const [refreshing, setRefreshing] = useState(false);
  const [notificationsOn, setNotificationsOn] = useState(4);
  useEffect(() => {
    if (!db || !focused) return;
    kv(db).get(PREFS_KEY).then((raw) => setNotificationsOn(Object.values(readPrefs(raw)).filter(Boolean).length)).catch(() => {});
  }, [db, focused]);
  const refresh = () => { setRefreshing(true); c.refresh().finally(() => setRefreshing(false)); };
  // Which row was tapped, as one known word (analytics/serverSink.ts).
  const tapped = (row: YouRow, go: () => void) => () => { track('you_row_tapped', { row }); go(); };
  return (
    <YouView vm={c.vm} brand={focused} today={localToday()} refreshing={refreshing}
      topInset={insets.top}
      bottomInset={insets.bottom}
      settings={(
        <SettingsSection notificationsOn={notificationsOn} actions={{
          widgets: tapped('widgets', () => router.push('/you/widgets')),
          activities: tapped('activities', () => router.push('/you/activities')),
          notifications: tapped('notifications', () => router.push('/you/notifications')),
          feedback: tapped('feedback', () => router.push({ pathname: '/you/feedback', params: { from: 'you' } })),
        }} />
      )}
      account={(
        <AccountSection actions={{
          privacy: tapped('data_use', () => router.push('/you/privacy')),
          help: tapped('help', () => router.push('/you/help')),
          signOut: tapped('sign_out', () => router.push('/you/sign-out')),
          debug: devBuild() ? () => router.push('/you/debug') : undefined,
        }} />
      )} actions={{
        connections: tapped('connections', () => router.push('/you/connections')),
        priority: tapped('priority', () => router.push('/you/priority')),
        reconnect: (p) => tapped('connections', () => { void reconnect(p, c.refresh); })(),
        refresh: tapped('refresh', refresh),
      }}>
      <CoachRows available={coachAvailable} coach={coach}
        onToggle={(on) => tapped('coach_switch', () => setCoachOff(!on))()} onOpen={tapped('coach_notes', () => router.push('/you/memory'))} />
    </YouView>
  );
}
