// Done today (design brief, N01 and N02): a row card for a run recorded today, which opens its Run detail.
// On target: a green check. Slightly off: an amber up arrow, and a 12 pt amber line that says what was off.
// The mark is never alone: the card's spoken label says "on target" or "slightly off", and the slightly-off
// line starts with its word. Only when the server sends today's run (a typed placeholder): else no card.
//
// With the Coach on (Dec 18), the coach's take on the run is the card's next line, under the run's own words with no
// heading of its own: the take (coachNote.ts afterText, never the distance and pace the row already shows), "How did
// that feel?" and "Ask the coach about this run". One unit for one run, instead of a second box under it.
// The row is still the one button that opens the run; the take's own controls sit outside it, so a screen
// reader reaches each of them.
import { Pressable, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import type { FeelProps } from '../run/RunView';
import { CoachTake } from './CoachNoteCard';
import type { DoneOther, DoneToday } from './model';

export function doneLabel(done: DoneToday): string {
  if (done.strength) return `Done today, ${done.time}. ${done.title}, ${done.summary}`;
  const status = done.status === 'on_target' ? 'on target' : `slightly off${done.note ? `, ${done.note}` : ''}`;
  return `Done today, ${done.time}. ${done.title}, ${done.summary}. ${status}`;
}

/** The coach's part of the card: its take (or null while the run is read back), the feel input and the way into the Coach. */
export type DoneTake = { text: string | null; onAsk?: () => void; feel?: FeelProps | null };

const MARK = 28;
const TEXT_GAP = 12;
const doneMark = (off: boolean) => <Mark mark={off ? 'up' : 'check'} tone={off ? 'over' : 'good'} size={MARK} testID={`done-mark-${off ? 'off' : 'on'}`} />;

function DoneWords({ done }: { done: DoneToday }) {
  const off = done.status === 'slightly_off';
  return (
    <>
      <Text variant="label" numeric>{`Done today · ${done.time}`}</Text>
      <Text variant="t15" weight="semibold" numeric>{`${done.title} · ${done.summary}`}</Text>
      {off ? (
        <Text variant="t12" tone="over" numeric testID="done-note" style={{ fontWeight: '600' }}>
          {done.note ? `Slightly off · ${done.note}` : 'Slightly off'}
        </Text>
      ) : null}
    </>
  );
}

export function DoneTodayCard({ done, onOpen, take = null }: { done: DoneToday; onOpen: () => void; take?: DoneTake | null }) {
  const { derived } = useTheme();
  const off = done.status === 'slightly_off';
  const hint = done.strength ? 'Opens the workout' : 'Opens the run';
  if (!take || done.strength) {
    // Coach off: the row card as it always was.
    return (
      <Card variant="row" testID="done-today" onPress={onOpen} label={doneLabel(done)} hint={hint} icon={doneMark(off)}>
        <DoneWords done={done} />
      </Card>
    );
  }
  // One column: the take, the question and the link line up under the run's own words, not under its mark, so
  // the card reads as one run with a word from the coach rather than two sections.
  return (
    <Card testID="done-unit">
      <Pressable testID="done-today" onPress={onOpen} accessibilityRole="button" accessibilityLabel={doneLabel(done)} accessibilityHint={hint}
        style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: TEXT_GAP, minHeight: MIN_TOUCH, borderRadius: layout.cardRadius - 4,
          margin: -6, padding: 6, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
        {doneMark(off)}
        <View style={{ flex: 1, minWidth: 0, gap: 2 }}><DoneWords done={done} /></View>
        <Icon name="chevronRight" size={16} tone="muted" />
      </Pressable>
      <CoachTake text={take.text} onAsk={take.onAsk} feel={take.feel ?? null} style={{ marginLeft: MARK + TEXT_GAP }} />
    </Card>
  );
}

/** A ride, a swim or strength that wasn't planned: the same card with no coach's words. Only strength has a page to open. */
export function DoneOtherCard({ done, onOpen }: { done: DoneOther; onOpen?: () => void }) {
  const line = [done.title, done.summary].filter(Boolean).join(' · ');
  const label = `Done today${done.time ? `, ${done.time}` : ''}. ${line.replace(/ · /g, ', ')}`;
  const words = (
    <>
      <Text variant="label" numeric>{['Done today', done.time].filter(Boolean).join(' · ')}</Text>
      <Text variant="t15" weight="semibold" numeric>{line}</Text>
    </>
  );
  if (done.sport === 'strength' && onOpen) return <Card variant="row" testID="done-other" onPress={onOpen} label={label} hint="Opens the workout" icon={doneMark(false)}>{words}</Card>;
  return (
    <Card testID="done-other">
      <View accessible accessibilityLabel={label} style={{ flexDirection: 'row', alignItems: 'center', gap: TEXT_GAP }}>
        {doneMark(false)}
        <View style={{ flex: 1, minWidth: 0, gap: 2 }}>{words}</View>
      </View>
    </Card>
  );
}
