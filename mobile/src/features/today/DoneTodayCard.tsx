// Done today (design brief, N01 and N02): a row card for a run recorded today, which opens its Run detail.
// On target: a green check. Slightly off: an amber up arrow, and a 12 pt amber line that says what was off.
// The mark is never alone: the card's spoken label says "on target" or "slightly off", and the slightly-off
// line starts with its word. Only when the server sends today's run (a typed placeholder): else no card.
import { Card } from '../../ui/Card';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import type { DoneToday } from './model';

export function doneLabel(done: DoneToday): string {
  const status = done.status === 'on_target' ? 'on target' : `slightly off${done.note ? `, ${done.note}` : ''}`;
  return `Done today, ${done.time}. ${done.title}, ${done.summary}. ${status}`;
}

export function DoneTodayCard({ done, onOpen }: { done: DoneToday; onOpen: () => void }) {
  const off = done.status === 'slightly_off';
  return (
    <Card variant="row" testID="done-today" onPress={onOpen} label={doneLabel(done)} hint="Opens the run"
      icon={<Mark mark={off ? 'up' : 'check'} tone={off ? 'warn' : 'good'} size={28} testID={`done-mark-${off ? 'off' : 'on'}`} />}>
      <Text variant="label" numeric>{`Done today · ${done.time}`}</Text>
      <Text variant="t15" weight="semibold" numeric>{`${done.title} · ${done.summary}`}</Text>
      {off ? (
        <Text variant="t12" tone="warn" numeric testID="done-note" style={{ fontWeight: '600' }}>
          {done.note ? `Slightly off · ${done.note}` : 'Slightly off'}
        </Text>
      ) : null}
    </Card>
  );
}
