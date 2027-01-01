// You's settings, below Connections and the Coach (the You boards; build prompt,
// sections 3, 4 and 8): Activities, units and zones, notifications, privacy,
// help and Sign out. Pure views: the routes in app/(tabs)/you/ hold the data and actions.
// Several are sketches until the server has their endpoints (each route says what's missing).
import Constants from 'expo-constants';
import type { ReactNode } from 'react';
import { Pressable, ScrollView, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Icon } from '../../ui/Icon';
import { ListGroup, ListRow, SectionTitle, SwitchRow } from '../../ui/List';
import { TypeTag } from '../../ui/session/TypeTag';
import { Text } from '../../ui/Text';
import type { ActivityListItem } from '../run/source';
import { MEDICAL } from '../watch/proposals';
import { NOTIFICATION_KINDS, type NotificationKind, type NotificationPrefs } from './notifications';
import { READABLE } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { Row, RowsCard } from '../connections/YouView';
import { distanceText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';

export const INDEPENDENT = 'Daash is independent and not endorsed by any watch maker.';
export const APP_VERSION = `Daash ${Constants.expoConfig?.version ?? ''}`.trim();

export function Page({ testID, children }: { testID: string; children: React.ReactNode }) {
  const { colors } = useTheme();
  return (
    <ScrollView testID={testID} contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingVertical: 16, gap: layout.cardGap }}>
      {children}
    </ScrollView>
  );
}

export type SettingsActions = {
  widgets: () => void; activities: () => void;
  privacy: () => void; help: () => void; signOut: () => void;
  /** Send feedback: the form that emails the note to support. */
  feedback?: () => void;
  /** The debug menu: development builds only (the route passes it only then). */
  debug?: () => void;
};

function Group({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <View style={{ gap: 8 }}>
      <View style={{ paddingHorizontal: 4 }}><SectionLabel>{label}</SectionLabel></View>
      <RowsCard>{children}</RowsCard>
    </View>
  );
}

/**
 * You's rows people open most (Dec 23): their runs and feedback. Notifications has no row until the server sends
 * them (Dec 26): its four switches were only kept on the phone, and the row said "4 of 4 on". The screen is kept.
 */
export function SettingsSection({ actions }: { actions: Pick<SettingsActions, 'activities' | 'widgets' | 'feedback'> }) {
  return (
    <View style={{ gap: 16 }} testID="you-settings">
      <Group label="Runs">
        <Row testID="row-activities" title="Activities" sub="Your recent activities" onPress={actions.activities} />
        <Row testID="row-widgets" title="Widgets" sub="Readiness, week and countdown" onPress={actions.widgets} />
      </Group>
      {actions.feedback ? (
        <Group label="Daash">
          <Row testID="row-feedback" title="Send feedback" sub="What’s working, what isn’t, what’s missing" onPress={actions.feedback} />
        </Group>
      ) : null}
    </View>
  );
}

/** You's last rows (Dec 23): the ways to its two longer pages, then the version. */
export function MoreSection({ actions }: { actions: { training: () => void; account: () => void } }) {
  return (
    <View style={{ gap: 16 }}>
      <RowsCard>
        <Row testID="row-training" title="Training settings" sub="Zones, threshold pace and units" onPress={actions.training} />
        <Row testID="row-account" title="Settings and account" sub="Assistants, privacy, help and sign out" onPress={actions.account} />
      </RowsCard>
      <Independent />
    </View>
  );
}

function Independent() {
  return (
    <View style={{ gap: 4 }}>
      <Text variant="t12" tone="muted" style={{ textAlign: 'center' }}>{APP_VERSION}</Text>
      <Text variant="t12" tone="muted" style={{ textAlign: 'center' }}>{INDEPENDENT}</Text>
    </View>
  );
}

/** You › Settings and account: assistants, privacy, help and Sign out. Delete account is inside What Daash uses, at its end. */
export function AccountView({ assistants, actions }: {
  assistants: ReactNode; actions: Pick<SettingsActions, 'privacy' | 'help' | 'signOut' | 'debug'>;
}) {
  return (
    <Page testID="account">
      {assistants}
      <Group label="Privacy">
        <Row testID="row-privacy" title="What Daash uses" sub="Runs, sleep and readiness from Garmin" onPress={actions.privacy} />
        <Row testID="row-help" title="Help" onPress={actions.help} />
      </Group>
      {actions.debug ? (
        <Group label="Development">
          <Row testID="row-debug" title="Debug" sub="Only in development builds" onPress={actions.debug} />
        </Group>
      ) : null}
      <Button label="Sign out" onPress={actions.signOut} />
      <Independent />
    </Page>
  );
}

/**
 * The debug menu (milestone 14): what a tester needs and a runner never should see.
 * Development builds only; the route sends everyone else back to You.
 */
export function DebugView({ busy = false, actions }: { busy?: boolean; actions: { tryOnboarding: () => void; reset: () => void; components?: () => void } }) {
  return (
    <Page testID="debug">
      <Text variant="t12" tone="muted">Development builds only. Nothing here is in a preview or store build.</Text>
      <Button label="Try onboarding" onPress={actions.tryOnboarding} />
      <Text variant="t12" tone="muted">Walks the onboarding steps. Your data stays as it is.</Text>
      <Button label="Reset to new user" disabled={busy} onPress={actions.reset} />
      <Text variant="t12" tone="muted">Signs out and takes everything Daash keeps on this phone, then starts at the welcome. Nothing changes on your watch or your account.</Text>
      {actions.components ? <Button label="Components" onPress={actions.components} /> : null}
      {actions.components ? <Text variant="t12" tone="muted">Every shared component of the design, with invented values.</Text> : null}
    </Page>
  );
}

/** Sign out asks first: what goes and what stays. */
export function SignOutSheet({ onSignOut, onKeep, busy = false, strength = 0 }: { onSignOut: () => void; onKeep: () => void; busy?: boolean;
  /** Strength workouts the account doesn't have (not sent yet, or still in progress): signing out loses them. */
  strength?: number }) {
  return (
    <View testID="sign-out-sheet" style={{ padding: 20, gap: 12 }}>
      <Text variant="t20" accessibilityRole="header">Sign out?</Text>
      <Text variant="t15" tone="muted">Daash takes your plan, runs and the watch queue off this phone. They’re still on your account; sign in again to get them back.</Text>
      {strength ? <Text testID="sign-out-strength" variant="t15">{`${strength === 1 ? 'A strength workout is' : `${strength} strength workouts are`} only on this phone. Signing out deletes ${strength === 1 ? 'it' : 'them'}.`}</Text> : null}
      <Text variant="t12" tone="muted">Nothing changes on your watch.</Text>
      {/* Secondary, not the accent and not red: signing out is not the main action (the owner's answer, 3 Dec). */}
      <Button label="Sign out" kind="secondary" disabled={busy} onPress={onSignOut} />
      <Button label="Stay signed in" onPress={onKeep} />
    </View>
  );
}

/** The four kinds, each switchable. */
export function NotificationsView({ prefs, allowed, onChange }: {
  prefs: NotificationPrefs; allowed: boolean | null; onChange: (kind: NotificationKind, on: boolean) => void;
}) {
  return (
    <Page testID="notifications">
      {allowed === false ? (
        <Text testID="notifications-blocked" variant="t12" tone="muted">Notifications are off for Daash in your phone’s settings. These choices apply once they’re on.</Text>
      ) : null}
      <ListGroup>
        {NOTIFICATION_KINDS.map((k) => (
          <SwitchRow key={k.kind} testID={`notify-${k.kind}`} title={k.title} sub={k.sub} value={prefs[k.kind]} onChange={(on) => onChange(k.kind, on)} />
        ))}
      </ListGroup>
      <Text variant="t12" tone="muted">No reminders about streaks or sessions you didn’t do. Rest days count.</Text>
    </Page>
  );
}

/** What Daash uses, export and deleting the account (the You board's Privacy). */
export function PrivacyView({ onDelete }: { onDelete?: () => void } = {}) {
  return (
    <Page testID="privacy">
      <SectionTitle>What Daash uses</SectionTitle>
      <ListGroup>
        <ListRow title="Runs, sleep and readiness" sub="From Garmin. Nothing is sold or shared." />
        <ListRow title="Kept on this phone" sub="A copy of your plan and recent runs, so Daash opens offline. Sign out removes it." />
      </ListGroup>
      <SectionTitle>Export</SectionTitle>
      <ListGroup>
        <ListRow title="Your runs" sub="They’re in Garmin Connect, which exports them." />
      </ListGroup>
      <SectionTitle>Delete account</SectionTitle>
      <ListGroup>
        <ListRow testID="delete-account" title="Delete account" sub="Disconnects Garmin and deletes everything Daash keeps for you." onPress={onDelete} chevron={!!onDelete} />
      </ListGroup>
      <Text variant="t12" tone="muted">{INDEPENDENT}</Text>
    </Page>
  );
}

/** Help: the trust sheets and the version. */
export function HelpView({ actions }: { actions: { trouble: () => void; see: () => void } }) {
  return (
    <Page testID="help">
      <ListGroup>
        <ListRow testID="help-trouble" title="Trouble connecting?" sub="Steps for Garmin sign-in and syncing" onPress={actions.trouble} />
        <ListRow testID="help-see" title="What Daash can and can’t see" onPress={actions.see} />
      </ListGroup>
      {/* The same words as every other screen that says it (the server's engine has them). */}
      <Text testID="help-medical" variant="t12" tone="muted">{MEDICAL}</Text>
      <Text variant="t12" tone="muted">{APP_VERSION}</Text>
      <Text variant="t12" tone="muted">{INDEPENDENT}</Text>
    </Page>
  );
}

/** Recent activities in every sport, newest first; a run, a ride or a strength session opens its own screen, the rest have none here. */
export function ActivitiesView({ items, onOpen }: { items: ActivityListItem[]; onOpen: (id: string) => void }) {
  useUnits();
  if (!items.length) {
    return (
      <Page testID="activities">
        <Text testID="activities-empty" variant="t15" weight="semibold" accessibilityRole="header">No activities yet</Text>
        <Text variant="t15" tone="muted">Activities come back from your watch after each sync and show here.</Text>
      </Page>
    );
  }
  return (
    <Page testID="activities">
      <ListGroup>
        {items.map((r) => {
          const opens = r.opens !== false || r.type === 'strength' || r.sport === 'ride';
          const figures = [r.when, r.distance ?? (r.totalKm != null ? distanceText(r.totalKm) : null), r.duration].filter(Boolean);
          return (
            <Pressable key={r.id} testID={`activity-${r.id}`} accessible accessibilityRole={opens ? 'button' : undefined} disabled={!opens}
              onPress={opens ? () => onOpen(r.id) : undefined}
              accessibilityLabel={[r.typeLabel, r.title, ...figures].join(', ')}
              style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 64, paddingVertical: 12, paddingHorizontal: 16 }}>
              <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
                <TypeTag type={r.type} label={r.typeLabel} size={12} testID={`activity-type-${r.id}`} />
                <Text variant="t15" weight="semibold" own>{r.title}</Text>
                <Text variant="t12" tone="muted" numeric>{figures.join(' · ')}</Text>
              </View>
              {opens ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
            </Pressable>
          );
        })}
      </ListGroup>
    </Page>
  );
}
