// "Your plan starts Mon 7 Dec": Today when week 1 is after this week. It says when, that
// nothing is planned before then, and offers this week's sessions (the server's own lead-in:
// week 1's easy and long runs on the same weekdays, harder days as easy runs). The offer is a
// secondary button, never the accent fill (the readiness action keeps the one), and goes
// through the same watch confirm as every other write: nothing is sent without it.
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import type { TodayVM } from './model';

export function PlanStartCard({ start, onFill, planned = false }: {
  start: NonNullable<TodayVM['planStart']>; onFill: () => void;
  /** Something is already planned today (a session from before): then "Nothing is planned" isn't said. */
  planned?: boolean;
}) {
  return (
    <Card testID="plan-start" style={{ gap: 6 }}>
      <Text variant="t15" weight="semibold" accessibilityRole="header">{`Your plan starts ${start.label}`}</Text>
      {planned ? null : <Text variant="t12" tone="muted">Nothing is planned before then.</Text>}
      {start.fill.length ? <Button label="Fill this week" onPress={onFill} /> : null}
    </Card>
  );
}
