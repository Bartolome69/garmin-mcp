// You (the restyle, N09): the runner's initial, name and "On Daash since"; the watch card (the
// first of their sources: its name, "Synced 07:02 today", Refresh, and what goes where). Then, since
// Dec 23, what people open most: Connections, the goal race (Dec 26), runs and feedback, the Coach, and rows
// into Training settings and Settings and account (assistants, privacy, help, Sign out), which are
// pages of their own. Every row is one card style: surface, radius 16, lines between rows.
// The header, watch sync, goal race, assistants and zones/threshold come with Connections: when the
// server does not send one (an older server, or Garmin didn't answer) the block is hidden or the row says "From Garmin", never a number.
import { Children, isValidElement, type ReactNode } from 'react';
import { Platform, Pressable, ScrollView, View } from 'react-native';

import { localToday } from '../../data/today';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { SwitchRow } from '../../ui/List';
import { READABLE } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { Mark, Status } from '../../ui/Status';
import { Text } from '../../ui/Text';
import {
  initial, needsReconnect, paceWords, sinceWords, syncedWords, watchProvider, youSummary, zonesWords,
  type ConnectionsVM, type GoalRace, type Provider, type TrainingSettings,
} from './model';
import { dayDate } from '../../domain/format';
import { unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';

export const WATCH_LINE = 'Workouts go to your watch. Runs, sleep and readiness come back from Garmin.';

/** Rows in one card, a line between each (the mockup's lists). Falsy children are skipped. */
export function RowsCard({ children, testID }: { children: ReactNode; testID?: string }) {
  const { colors } = useTheme();
  const items = Children.toArray(children).filter((c) => isValidElement(c));
  return (
    <View testID={testID} style={{ borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, borderRadius: layout.cardRadius, paddingHorizontal: layout.cardPadding, paddingVertical: 4 }}>
      {items.map((c, i) => <View key={i} style={{ borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>{c}</View>)}
    </View>
  );
}

/**
 * One row: a semibold title with a 12 px line under it, a value at the right (text2), a chevron
 * when it opens something. Title and value wrap, never cut. At least 56 tall (44 is the minimum).
 */
export function Row({ title, sub, value, valueTone = 'text2', onPress, testID, label }: {
  title: string; sub?: string | null; value?: string | null; valueTone?: 'text2' | 'good' | 'muted';
  onPress?: () => void; testID?: string;
  /** What a screen reader says, when not the words shown. */
  label?: string;
}) {
  const { derived } = useTheme();
  const spoken = label ?? [title, value, sub].filter(Boolean).join(', ');
  const body = (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: 56, paddingVertical: 10 }}>
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <Text variant="t15" weight="semibold">{title}</Text>
        {sub ? <Text variant="t12" tone="text2" numeric>{sub}</Text> : null}
      </View>
      {value ? <Text variant="t15" tone={valueTone} numeric style={{ flexShrink: 1, textAlign: 'right' }}>{value}</Text> : null}
      {onPress ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
    </View>
  );
  return onPress
    ? <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={spoken} onPress={onPress}
        style={({ pressed }) => ({ minHeight: MIN_TOUCH, marginHorizontal: -layout.cardPadding, paddingHorizontal: layout.cardPadding,
          backgroundColor: pressed ? derived.pressed : 'transparent' })}>{body}</Pressable>
    : <View testID={testID} accessible accessibilityLabel={spoken}>{body}</View>;
}

function Section({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View style={{ gap: 8 }}>
      <View style={{ paddingHorizontal: 4 }}><SectionLabel>{label}</SectionLabel></View>
      {children}
    </View>
  );
}

function Header({ name, since }: { name: string; since: string | null }) {
  const { colors } = useTheme();
  return (
    <View testID="you-header" style={{ flexDirection: 'row', alignItems: 'center', gap: 16, paddingTop: 8 }}
      accessible accessibilityRole="header" accessibilityLabel={since ? `${name}. ${since}` : name}>
      <View style={{ minWidth: 56, minHeight: 56, padding: 8, borderRadius: 999, backgroundColor: colors.surface, alignItems: 'center', justifyContent: 'center' }}>
        <Text variant="t20" weight="semibold">{initial(name)}</Text>
      </View>
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <Text variant="t28">{name}</Text>
        {since ? <Text variant="t15" tone="text2">{since}</Text> : null}
      </View>
    </View>
  );
}

/** The watch card: the first of the runner's sources. A reconnect replaces Refresh (and is the screen's one fill when first). */
export function WatchCard({ p, today, primary, brand, onRefresh, onReconnect, refreshing = false }: {
  p: Provider; today: string; primary: boolean; brand: boolean;
  onRefresh?: () => void; onReconnect: (p: Provider) => void; refreshing?: boolean;
}) {
  const { colors } = useTheme();
  const reconnect = p.state === 'reconnect';
  const synced = reconnect ? null : syncedWords(p.sync?.syncedAt, today);
  const device = p.sync?.device || p.name;
  return (
    <Card testID={`watch-${p.key}`}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, flexGrow: 1, flexShrink: 1, flexBasis: 180, minWidth: 0 }}>
          <View style={{ width: 40, height: 40, borderRadius: 20, backgroundColor: colors.bg, alignItems: 'center', justifyContent: 'center' }}>
            <Icon name="onWatch" tone="text" />
          </View>
          <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
            <Text variant="t20" weight="semibold">{device}</Text>
            {reconnect ? (
              <View testID={`watch-status-${p.key}`} accessible accessibilityLabel={p.status} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                <Mark mark="bang" tone="warn" />
                <Text variant="t12" weight="semibold" tone="warn" style={{ flexShrink: 1 }}>{p.status}</Text>
              </View>
            ) : synced ? <Status testID={`watch-status-${p.key}`} tone="good" word={synced} />
              : <Text testID={`watch-status-${p.key}`} variant="t12" tone="text2" numeric>{p.status}</Text>}
          </View>
        </View>
        {reconnect
          ? <Button label="Reconnect" small kind={primary ? 'primary' : 'secondary'} brand={brand} onPress={() => onReconnect(p)} style={{ borderRadius: layout.pillRadius }} />
          : onRefresh ? <Button label="Refresh" small disabled={refreshing} onPress={onRefresh} style={{ borderRadius: layout.pillRadius }} /> : null}
      </View>
      <View style={{ height: 1, backgroundColor: colors.line, marginHorizontal: -layout.cardPadding }} />
      <Text variant="t15" tone="text2">{reconnect ? 'Your plan is safe. Runs from here wait until it’s back.' : WATCH_LINE}</Text>
    </Card>
  );
}

/** Another connected source that needs a new sign-in (the watch card holds the first source's). */
function TrustCard({ p, primary, brand, onReconnect }: { p: Provider; primary: boolean; brand: boolean; onReconnect: (p: Provider) => void }) {
  return (
    <Card testID={`trust-${p.key}`}>
      <View style={{ gap: 2 }}>
        <Text variant="t15" weight="semibold">{p.name}</Text>
        <View accessible accessibilityLabel={p.status} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
          <Mark mark="bang" tone="warn" />
          <Text variant="t12" weight="semibold" tone="warn" style={{ flexShrink: 1 }}>{p.status}</Text>
        </View>
      </View>
      <Text variant="t15" tone="text2">Your plan is safe. Runs from here wait until it’s back.</Text>
      <Button label="Reconnect" kind={primary ? 'primary' : 'secondary'} brand={brand} onPress={() => onReconnect(p)} />
    </Card>
  );
}

/** The race the plan builds to, its day and target, and the way to change it; "Set one" with none. */
function GoalSection({ goal, onPress, onConfidence }: { goal: GoalRace | null; onPress?: () => void; onConfidence?: () => void }) {
  return (
    <Section label="Goal race">
      <RowsCard testID="you-goal">
        {goal
          ? <Row testID="row-goal" title={goal.name} sub={[dayDate(goal.date), goal.target ? `Target ${goal.target}` : null].filter(Boolean).join(' · ')}
              value={onPress ? 'Change' : undefined} onPress={onPress} />
          : <Row testID="row-goal" title="No goal race" value={onPress ? 'Set one' : undefined} onPress={onPress} />}
        {goal && onConfidence ? <Row testID="row-confidence" title="Goal confidence" sub="How training supports the race" onPress={onConfidence} /> : null}
      </RowsCard>
    </Section>
  );
}

/** Training as Garmin has it; what the server does not send reads "From Garmin". */
export function TrainingRows({ training, today }: { training?: TrainingSettings | null; today: string }) {
  useUnits();
  const t = training ?? {};
  const from = `From ${t.source || 'Garmin'}`;
  const zones = t.zonesText || zonesWords(t.zones);
  const pace = paceWords(t.thresholdPace);
  const updated = t.thresholdUpdated && /^\d{4}-\d{2}-\d{2}$/.test(t.thresholdUpdated) ? t.thresholdUpdated : null;
  // Daash only reads these, so say where they are changed (Dec 23).
  const where = !t.source || t.source === 'Garmin' ? 'Garmin Connect' : t.source === 'Intervals.icu' && (zones || pace) ? t.source : null;
  return (
    <View style={{ gap: 8 }}>
      <RowsCard testID="you-training">
        <Row testID="training-units" title="Units" sub={t.source ? undefined : from} value={unitName() === 'mi' ? 'Miles' : (t.units ?? 'km')} />
        <Row testID="training-week" title="Week starts" value={t.weekStarts ?? 'Monday'} />
        <Row testID="training-zones" title="Heart rate zones" sub={zones} value={from} />
        {pace
          ? <Row testID="training-threshold" title="Threshold pace" sub={updated ? `${from}, updated ${updatedWords(updated, today)}` : from} value={pace} />
          : <Row testID="training-threshold" title="Threshold pace" value={from} />}
      </RowsCard>
      {where ? <Text testID="training-where" variant="t12" tone="text2">{`Change your zones and threshold pace in ${where}.`}</Text> : null}
    </View>
  );
}

const DAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "Sun 15 Nov" (the year only when it isn't this year's). Calendar arithmetic in UTC: no timezone shift. */
function updatedWords(iso: string, today: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  const wd = (new Date(Date.UTC(y, m - 1, d)).getUTCDay() + 6) % 7;
  return `${DAYS[wd]} ${d} ${MONTHS[m - 1]}${String(y) === today.slice(0, 4) ? '' : ` ${y}`}`;
}

/** The Coach (its switch, when the server offers it) and Coach memory, or Training preferences with the Coach off. */
export function CoachRows({ available, coach, onToggle, onOpen }: {
  available: boolean; coach: boolean; onToggle: (on: boolean) => void; onOpen: () => void;
}) {
  return (
    <Section label={available ? 'Coach' : 'Preferences'}>
      <RowsCard>
        {available ? (
          // SwitchRow pads its own 14 sideways: pulled out so its words line up with the other rows.
          <View style={{ marginHorizontal: -14 }}>
            <SwitchRow testID="coach-switch" title="Coach" label="Coach" value={coach} onChange={onToggle} minHeight={60}
              sub="Answers questions about your plan and runs. Off hides it everywhere; no number changes." />
          </View>
        ) : null}
        <Row testID="row-memory" title={coach ? 'What the coach knows' : 'Training preferences'}
          sub={coach ? 'Read before every answer' : 'What you’ve told Daash'}
          label={coach ? 'What the coach knows. Read before every answer' : 'Training preferences. What you’ve told Daash'} onPress={onOpen} />
      </RowsCard>
    </Section>
  );
}

/** The chat assistants linked through the Daash connector, by the names the server sends. Nothing without any. */
export function AssistantsSection({ vm }: { vm: ConnectionsVM | null }) {
  const assistants = (vm?.assistants ?? []).filter((a) => a.name?.trim());
  if (!assistants.length) return null;
  return (
    <Section label="Assistants">
      <RowsCard testID="you-assistants">
        {assistants.map((a) => (
          <Row key={a.name} testID={`assistant-${a.name}`} title={a.name} value={a.connected ? 'Connected' : 'Not connected'}
            valueTone={a.connected ? 'good' : 'muted'} />
        ))}
      </RowsCard>
    </Section>
  );
}

export function YouView({ vm, brand, today = localToday(), actions, children, settings, more, notice, membership, confidence, refreshing = false, topInset = 0, bottomInset = 0, os = Platform.OS }: {
  vm: ConnectionsVM | null; brand: boolean;
  /** The device's day, "YYYY-MM-DD": "Synced 07:02 today", "since Sep". */
  today?: string;
  actions: { connections: () => void; reconnect: (p: Provider) => void; refresh?: () => void; priority?: () => void; goal?: () => void; confidence?: () => void };
  /** Under the watch, as on the web: what needs the runner first. */
  notice?: ReactNode;
  /** What they have of Daash Pro, under Connections. */
  membership?: ReactNode;
  /** The goal confidence score, under the goal race, whose row for it then goes. */
  confidence?: ReactNode;
  /** The Coach rows, after the settings. */
  children?: ReactNode;
  /** Activities, widgets and feedback, under the goal race. */
  settings?: ReactNode;
  /** The ways to Training settings and Settings and account, last. */
  more?: ReactNode;
  refreshing?: boolean;
  /** Android draws no app bar over You: the status bar's height, so the header starts under it. */
  topInset?: number;
  /** Android: the gesture bar's height, so the last row clears it. */
  bottomInset?: number;
  os?: string;
}) {
  const { colors } = useTheme();
  const broken = needsReconnect(vm);
  const first = broken[0]?.key ?? null;
  const watch = watchProvider(vm);
  const profile = vm?.profile?.name?.trim() ? vm.profile : null;
  return (
    <ScrollView testID="you" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: (os === 'ios' ? 8 : 16) + topInset, paddingBottom: 24 + bottomInset, gap: layout.cardGap }}>
      {profile ? <Header name={profile.name.trim()} since={sinceWords(profile.since, today)} />
        : <Text variant="t34" accessibilityRole="header" style={{ paddingTop: 8 }}>You</Text>}
      {watch ? (
        <WatchCard p={watch} today={today} primary={watch.key === first} brand={brand}
          onRefresh={actions.refresh} onReconnect={actions.reconnect} refreshing={refreshing} />
      ) : null}
      {broken.filter((p) => p.key !== watch?.key).map((p) => (
        <TrustCard key={p.key} p={p} primary={p.key === first} brand={brand} onReconnect={actions.reconnect} />
      ))}
      {notice}
      <Section label="Connections">
        <RowsCard>
          <Row testID="row-connections" title="Watches and apps" sub={vm ? youSummary(vm) : 'Not loaded yet'} onPress={actions.connections} />
          {actions.priority ? <Row testID="row-priority" title="Source priority" sub="Which source wins when a run comes twice" onPress={actions.priority} /> : null}
        </RowsCard>
      </Section>
      {membership}
      {vm && vm.goalRace !== undefined ? <GoalSection goal={vm.goalRace} onPress={actions.goal} onConfidence={confidence ? undefined : actions.confidence} /> : null}
      {confidence}
      {settings}
      {children}
      {more}
    </ScrollView>
  );
}
