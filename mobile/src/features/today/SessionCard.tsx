// The next session (design brief, N01): its caps label ("Next · Tomorrow"), the watch status and the small
// share icon; the type tag; the title (28) with a chevron, which opens the session; its distance and time
// when the server sends them; the workout bar; then the screen's one primary, "See the session", and two
// secondary buttons side by side: "Not feeling 100%" (the other ways to spend the day) and "Move".
import { Pressable, View } from 'react-native';

import { track } from '../../analytics/analytics';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { structureSegments, WorkoutBar } from '../../ui/session/WorkoutBar';
import { TypeTag } from '../../ui/session/TypeTag';
import { WatchStatus } from '../../ui/session/WatchStatus';
import { distance, unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { Text } from '../../ui/Text';
import { nextLabel, type TodaySession } from './model';

/** A number in 20 and its unit in 15 ("6 km", "~31 min"), with its caption under it. */
function Stat({ value, unit, caption, testID }: { value: string; unit: string; caption: string; testID: string }) {
  return (
    <View testID={testID} accessible accessibilityLabel={`${caption} ${value.replace('~', 'about ')} ${unit === 'min' ? 'minutes' : unit === 'mi' ? 'miles' : 'kilometres'}`}
      style={{ flexGrow: 1, flexBasis: 0, minWidth: 96 }}>
      <Text variant="t15" tone="text2" numeric>
        <Text variant="t20" numeric style={{ fontWeight: '700' }}>{value}</Text>{` ${unit}`}
      </Text>
      <Text variant="t12" tone="muted">{caption}</Text>
    </View>
  );
}

/** A km figure in the runner's unit (3.7 for 6 km on miles), without its unit. */
const kmText = (km: number) => { const d = distance(km); return Number.isInteger(d) ? String(d) : d.toFixed(1); };

export function SessionCard({ session, today, brand = true, stack = false, onOpen, onShare, onOptions, onMove }: {
  session: TodaySession;
  /** The device's date (ISO): the label says Today, Tomorrow or the weekday from it. */
  today: string;
  /** false while a sheet is open over Today: "See the session" loses its fill. */
  brand?: boolean;
  /** Large text: the two secondary buttons stack instead of sharing a row. */
  stack?: boolean;
  onOpen: () => void;
  onShare?: () => void;
  onOptions: () => void;
  onMove?: () => void;
}) {
  useUnits();
  const hasKm = session.km != null && session.km > 0;
  const hasMin = session.minutes != null && session.minutes > 0;
  return (
    <Card testID="session-card">
      {/* The label, then the watch status and the share icon at the right; they wrap among themselves, never cut. */}
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', columnGap: 12, rowGap: 4, minHeight: 24 }}>
        <Text variant="label" testID="next-label">{nextLabel(session, today)}</Text>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, flexShrink: 1 }}>
          <View style={{ flexShrink: 1 }}><WatchStatus state={session.watch.state} at={session.watch.at} /></View>
          {onShare ? (
            // The small share icon (design brief: share is always a small icon button): 36 drawn, 44 with its slop, never accent.
            <IconButton icon="share" variant="small" label="Share run" testID="share-run" style={{ marginVertical: -6, marginRight: -8, zIndex: 1 }}
              onPress={() => { track('today_share_tapped', { where: 'next_run' }); onShare(); }} />
          ) : null}
        </View>
      </View>
      <View style={{ gap: 2 }}>
        <TypeTag type={session.type} label={session.typeLabel} />
        <Pressable testID="session-open" accessibilityRole="link" accessibilityLabel={session.title} accessibilityHint="Opens the session" onPress={onOpen}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: MIN_TOUCH }}>
          <Text variant="t28" numeric own style={{ flex: 1 }}>{session.title}</Text>
          <Icon name="chevronRight" size={20} tone="muted" />
        </Pressable>
      </View>
      {hasKm || hasMin ? (
        <View testID="session-stats" style={{ flexDirection: 'row', flexWrap: 'wrap', rowGap: 8, columnGap: 16 }}>
          {hasKm ? <Stat testID="session-km" value={kmText(session.km!)} unit={unitName()} caption="Total" /> : null}
          {hasMin ? <Stat testID="session-minutes" value={`~${Math.round(session.minutes!)}`} unit="min" caption="Time" /> : null}
        </View>
      ) : (
        // An older server: its one line of numbers, as sent.
        <Text variant="t12" tone="muted" numeric testID="session-meta">{session.meta}</Text>
      )}
      <WorkoutBar segments={structureSegments(session.structure, session.type)} label={session.legend.join(', ')}
        caption={hasKm ? `${kmText(session.km!)} ${unitName()}` : undefined} />
      <View style={{ gap: 8 }}>
        <Button label="See the session" kind="primary" brand={brand} onPress={onOpen} />
        <View style={{ flexDirection: stack ? 'column' : 'row', gap: 8 }}>
          <Button label="Not feeling 100%" small full={!stack} style={stack ? undefined : { flexGrow: 1.6 }} onPress={onOptions} />
          {onMove ? <Button label="Move" small full={!stack} onPress={onMove} /> : null}
        </View>
      </View>
    </Card>
  );
}
