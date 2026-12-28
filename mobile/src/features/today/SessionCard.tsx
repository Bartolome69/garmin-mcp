// The next session (design brief, N01): its caps label and the watch status on one line at the left
// ("Next · Today · On your watch"), and the share icon alone at the top right (Dec 7); the type tag; the title (28) with a chevron, which opens the session; its distance and time
// when the server sends them; the workout bar; then the screen's one primary, "See the session", and two
// secondary buttons side by side: "Not feeling 100%" (the web app's sheet, only when the server offers it; it stands
// out on a back-off day, with the warning colour and its icon, never acting by itself) and "Move". A Not feeling 100%
// change Garmin refused shows under them, as the watch's failed state does elsewhere, with Retry and Dismiss.
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { track } from '../../analytics/analytics';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton, SHARE_GLYPH } from '../../ui/IconButton';
import { structureSegments, WorkoutBar } from '../../ui/session/WorkoutBar';
import { TypeTag } from '../../ui/session/TypeTag';
import { WatchStatus } from '../../ui/session/WatchStatus';
import { distance, unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { Text } from '../../ui/Text';
import { PlannedLines } from '../strength/cards';
import type { PlannedExercise } from '../strength/model';
import { nextLabel, type TodaySession } from './model';
import { onWhat, sourceName } from '../source';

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

export function SessionCard({ session, today, brand = true, stack = false, prominent = false, failed = null, strength = null, onOpen, onShare, onOptions, onMove, onRetry, onDismissFailed }: {
  session: TodaySession;
  /** The device's date (ISO): the label says Today, Tomorrow or the weekday from it. */
  today: string;
  /** false while a sheet is open over Today: "See the session" loses its fill. */
  brand?: boolean;
  /** Large text: the two secondary buttons stack instead of sharing a row. */
  stack?: boolean;
  /** Readiness says back off today: "Not feeling 100%" stands out (the warning colour and icon). */
  prominent?: boolean;
  /** A Not feeling 100% change Garmin refused: what it was ("Lighter run"). */
  failed?: { label: string } | null;
  /** A strength session (features/strength): what is in it, and Start, which is today's main action. The watch and Move are left to the session's own screen. */
  strength?: { about: string; exercises: PlannedExercise[]; onStart?: () => void } | null;
  onOpen: () => void;
  onShare?: () => void;
  /** Not feeling 100%; absent when the server doesn't offer it, and then there is no button. */
  onOptions?: () => void;
  onMove?: () => void;
  onRetry?: () => void;
  onDismissFailed?: () => void;
}) {
  useUnits();
  const { colors, derived } = useTheme();
  const hasKm = session.km != null && session.km > 0;
  const hasMin = session.minutes != null && session.minutes > 0;
  return (
    <Card testID="session-card">
      {/* One line at the left: the label, a dot, the watch status ("Next · Today · On your watch"); they wrap among themselves, never cut.
          The top right is the share icon alone (Dec 7): 20 pt, muted, in a 44 pt square that hangs outside the line so the card is no taller. */}
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', columnGap: 8, minHeight: 24 }}>
        <View testID="next-line" style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', columnGap: 6, rowGap: 4, flex: 1, minWidth: 0 }}>
          <Text variant="label" testID="next-label">{nextLabel(session, today)}</Text>
          {/* The dot is for the eye: a screen reader goes from the label to the watch status. */}
          {strength ? null : (
            <>
              <Text variant="label" tone="muted" accessibilityElementsHidden importantForAccessibility="no-hide-descendants">·</Text>
              <View style={{ flexShrink: 1 }}><WatchStatus state={session.watch.state} at={session.watch.at} /></View>
            </>
          )}
        </View>
        {onShare ? (
          <IconButton icon="share" variant="share" label="Share this session" testID="share-run"
            style={{ marginVertical: -(MIN_TOUCH - 24) / 2, marginRight: -(MIN_TOUCH - SHARE_GLYPH) / 2, zIndex: 1 }}
            onPress={() => { track('today_share_tapped', { source: 'today_card' }); onShare(); }} />
        ) : null}
      </View>
      <View style={{ gap: 2 }}>
        <TypeTag type={session.type} label={session.typeLabel} />
        <Pressable testID="session-open" accessibilityRole="link" accessibilityLabel={session.title} accessibilityHint="Opens the session" onPress={onOpen}
          style={{ flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: MIN_TOUCH }}>
          <Text variant="t28" numeric own style={{ flex: 1 }}>{session.title}</Text>
          <Icon name="chevronRight" size={20} tone="muted" />
        </Pressable>
      </View>
      {strength ? <Text testID="strength-about" variant="t15" own numeric tone="text2">{`${strength.about} · no watch needed`}</Text> : hasKm || hasMin ? (
        <View testID="session-stats" style={{ flexDirection: 'row', flexWrap: 'wrap', rowGap: 8, columnGap: 16 }}>
          {hasKm ? <Stat testID="session-km" value={kmText(session.km!)} unit={unitName()} caption="Total" /> : null}
          {hasMin ? <Stat testID="session-minutes" value={`~${Math.round(session.minutes!)}`} unit="min" caption="Time" /> : null}
        </View>
      ) : (
        // An older server: its one line of numbers, as sent.
        <Text variant="t12" tone="muted" numeric testID="session-meta">{session.meta}</Text>
      )}
      {strength ? <PlannedLines exercises={strength.exercises} /> : <WorkoutBar segments={structureSegments(session.structure, session.type)} label={session.legend.join(', ')}
        caption={hasKm ? `${kmText(session.km!)} ${unitName()}` : undefined} />}
      <View style={{ gap: 8 }}>
        {strength?.onStart ? <Button label="Start workout" kind="primary" brand={brand} onPress={strength.onStart} /> : null}
        <Button label="See the session" kind={strength?.onStart ? 'secondary' : 'inverse'} brand={brand} onPress={onOpen} />
        {onOptions || (onMove && !strength) ? (
          <View style={{ flexDirection: stack ? 'column' : 'row', gap: 8 }}>
            {onOptions ? (
              <Button label="Not feeling 100%" small full={!stack} icon={prominent ? 'warning' : undefined}
                accessibilityHint={prominent ? 'Readiness says back off today' : undefined}
                style={stack && !prominent ? undefined : { ...(stack ? null : { flexGrow: 1.6 }), ...(prominent ? { borderColor: colors.warn } : null) }}
                onPress={onOptions} />
            ) : null}
            {onMove && !strength ? <Button label="Move" small full={!stack} onPress={onMove} /> : null}
          </View>
        ) : null}
      </View>
      {failed ? (
        // The watch's failed state (watch/WatchCard.tsx): words and an icon in the warning colour on the band, what didn't change, then the way on.
        <View testID="not100-failed" style={{ gap: 8 }}>
          <View accessible accessibilityRole="alert" accessibilityLabel={`Couldn’t update ${onWhat()}. ${failed.label} didn’t reach ${sourceName()}, so nothing changed yet.`}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 8, padding: 12, borderRadius: 12, backgroundColor: derived.band }}>
            <Icon name="warning" tone="warn" />
            <View style={{ flex: 1, gap: 2 }}>
              <Text variant="t15" tone="warn" style={{ fontWeight: '600' }}>{`Couldn’t update ${onWhat()}`}</Text>
              <Text variant="t12" tone="muted">{`${failed.label} didn’t reach ${sourceName()}, so nothing changed yet.`}</Text>
            </View>
          </View>
          <View style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
            {onRetry ? <Button label="Retry" small onPress={onRetry} /> : null}
            {onDismissFailed ? <Button label="Dismiss" small onPress={onDismissFailed} /> : null}
          </View>
        </View>
      ) : null}
    </Card>
  );
}
