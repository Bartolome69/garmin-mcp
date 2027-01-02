// Pro's two notices. On Today: the trial's cards, each once (it has started, it ends in two days, it has ended), in the
// server's words and with what the runner used counted from Daash's own data. On Today and You: a subscriber's watch has
// needed them for more than two days. Nothing here says a price or where Pro is bought.
import { useEffect } from 'react';
import { View } from 'react-native';

import { useSignIn } from '../../api/useSignIn';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import { Benefits, ProBadge, ProCard } from './ProParts';
import { useProState } from './ProProvider';

export const REFUND_LINE = 'If Daash stops working with your watch, email support@daash.run and we\'ll refund the unused part of your subscription.';

export function BrokenConnection({ onDone }: { onDone?: () => void }) {
  const { pro, refresh } = useProState();
  const auth = useSignIn();
  if (!pro?.broken) return null;
  return (
    <Card testID="pro-broken">
      <View style={{ flexDirection: 'row', gap: 10 }}>
        <Icon name="warning" tone="warn" />
        <View style={{ flex: 1, gap: 4 }}>
          <Text variant="t15" weight="semibold">Your watch has stopped connecting</Text>
          <Text variant="t12" tone="text2">New runs and workouts haven’t synced for over two days. Sign in again to reconnect it. Your Daash Pro is still active.</Text>
        </View>
      </View>
      <Button label="Reconnect" kind="inverse" disabled={auth.busy} onPress={() => { void auth.start({ after: async () => { await refresh(); onDone?.(); } }); }} />
      {auth.problem ? <Text variant="t12" tone="text2" accessibilityLiveRegion="polite">{auth.problem}</Text> : null}
      <Text variant="t12" tone="text2">{REFUND_LINE}</Text>
    </Card>
  );
}

/** `visible`: Today is the screen in front, so the card has been seen. */
export function TrialCardOnToday({ visible, onConfidence }: { visible: boolean; onConfidence?: () => void }) {
  const { pro, card } = useProState();
  const c = pro?.trial?.card ?? null;
  const kind = c?.kind;
  useEffect(() => { if (kind && visible) card(kind, 'seen'); }, [kind, visible, card]);
  if (!c) return null;
  const close = () => card(c.kind, 'closed');
  const look = c.kind === 'started' && c.has.length > 1 && onConfidence;
  return (
    <ProCard testID="pro-trial">
      <View style={{ gap: 6 }}>
        <ProBadge />
        <Text variant="t20" accessibilityRole="header" numeric>{c.title}</Text>
        {c.body ? <Text variant="t15" tone="text2" numeric>{c.body}</Text> : null}
        {c.used ? <Text variant="t15" weight="semibold" numeric>{c.used}</Text> : null}
      </View>
      {c.kind === 'ended' ? <Benefits items={c.has} /> : null}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {look ? <Button label="See goal confidence" small onPress={() => { close(); onConfidence(); }} /> : null}
        <Button label="OK" small kind="inverse" onPress={close} />
      </View>
    </ProCard>
  );
}
