import { useIsFocused, useRouter } from 'expo-router';
import { useState } from 'react';

import { track } from '../../../analytics/analytics';
import type { YouRow } from '../../../analytics/serverSink';
import { localToday } from '../../../data/today';
import { useConnections } from '../../../features/connections/ConnectionsProvider';
import { CoachRows, YouView } from '../../../features/connections/YouView';
import { reconnect } from '../../../features/connections/reconnect';
import { goalQuestion } from '../../../features/connections/model';
import { MoreSection, SettingsSection } from '../../../features/settings/SettingsViews';
import { Membership } from '../../../features/pro/Membership';
import { BrokenConnection } from '../../../features/pro/ProNotice';
import { usePro } from '../../../features/pro/ProProvider';
import { ConfidenceCard, useConfidenceCard } from '../../../features/progress/ConfidenceCard';
import { useFlags } from '../../../flags/FlagsProvider';
import { useScreenInsets } from '../../../ui/safeArea';

// You (the restyle, N09; the order, Dec 23): the runner, their watch and Connections, the goal race, Activities, feedback, then the
// Coach (its switch, when the server offers it) and one row into What the coach knows (Training preferences with the
// Coach off), then rows into Training settings and Settings and account. Each tap is counted by its row's word. Sample data says so on every
// screen (ui/SessionGate.tsx).
export default function YouScreen() {
  const c = useConnections();
  const { flags, coachAvailable, setCoachOff } = useFlags();
  const coach = flags.coach_enabled;
  const pro = usePro();
  const router = useRouter();
  const focused = useIsFocused();
  const score = useConfidenceCard(focused);
  const insets = useScreenInsets();
  const [refreshing, setRefreshing] = useState(false);
  const refresh = () => { setRefreshing(true); c.refresh().finally(() => setRefreshing(false)); };
  // Which row was tapped, as one known word (analytics/serverSink.ts).
  const tapped = (row: YouRow, go: () => void) => () => { track('you_row_tapped', { row }); go(); };
  return (
    <YouView vm={c.vm} brand={focused} today={localToday()} refreshing={refreshing}
      topInset={insets.top}
      bottomInset={insets.bottom}
      notice={<BrokenConnection onDone={refresh} />}
      membership={<Membership pro={pro} />}
      confidence={score ? <ConfidenceCard answer={score} onOpen={tapped('goal_confidence', () => router.push('/progress/confidence'))} /> : null}
      settings={(
        <SettingsSection actions={{
          widgets: tapped('widgets', () => router.push('/you/widgets')),
          activities: tapped('activities', () => router.push('/you/activities')),
          feedback: tapped('feedback', () => router.push({ pathname: '/you/feedback', params: { from: 'you' } })),
        }} />
      )}
      more={(
        <MoreSection actions={{
          training: tapped('training', () => router.push('/you/training')),
          account: tapped('settings', () => router.push('/you/account')),
        }} />
      )} actions={{
        connections: tapped('connections', () => router.push('/you/connections')),
        priority: tapped('priority', () => router.push('/you/priority')),
        reconnect: (p) => tapped('connections', () => { void reconnect(p, c.refresh); })(),
        refresh: tapped('refresh', refresh),
        // With no goal race, the plan builder: a goal race is part of a plan (Dec 30). Otherwise the question goes in the
        // Coach's box, not sent; with the Coach off, onboarding's goal step.
        goal: tapped('goal_race', () => (c.vm?.canBuild && !c.vm.goalRace ? router.push({ pathname: '/build', params: { from: 'you' } }) : coach
          ? router.push({ pathname: '/coach', params: { draft: goalQuestion(c.vm?.goalRace ?? null) } })
          : router.push('/onboarding/goal?from=plan'))),
        confidence: tapped('goal_confidence', () => router.push('/progress/confidence')),
      }}>
      <CoachRows available={coachAvailable} coach={coach}
        onToggle={(on) => tapped('coach_switch', () => setCoachOff(!on))()} onOpen={tapped('coach', () => router.push('/you/memory'))} />
    </YouView>
  );
}
