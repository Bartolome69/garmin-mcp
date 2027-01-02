// Pro's two notices. On Today: the trial's cards, each once (it has started, it ends in two days, it has ended), in the
// server's words and with what the runner used counted from Daash's own data. On Today and You: a subscriber's watch has
// needed them for more than two days. Nothing here says a price or where Pro is bought.
import { useEffect } from 'react';
import { Pressable, View } from 'react-native';

import { useSignIn } from '../../api/useSignIn';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { Text } from '../../ui/Text';
import { Benefits, ProBadge, ProCard, WithMark } from './ProParts';
import { hasFullConfidence, type TrialCard } from './pro';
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
export function TrialCardOnToday({ place, visible, onConfidence, onPro }: {
  /** Which side of today's session this is: the card says where it goes. */
  place: TrialCard['place']; visible: boolean; onConfidence?: () => void;
  /** Membership on You. */
  onPro?: () => void;
}) {
  const { pro, card } = useProState();
  const c = pro?.trial?.card?.place === place ? pro.trial.card : null;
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
        {c.kind === 'ending' && onPro ? <Button label="See Pro" small onPress={() => { close(); onPro(); }} /> : null}
        <Button label={c.kind === 'ended' ? 'Stay on Free' : 'OK'} small kind="inverse" onPress={close} />
      </View>
    </ProCard>
  );
}

/** Today's small card about Pro on Free, under the session: gone for a week once closed. The server says when it is due. */
export function ProTeaser({ onPro }: { onPro: () => void }) {
  const { pro, hideTeaser } = useProState();
  if (!pro?.teaser) return null;
  return (
    <Card testID="pro-teaser" style={{ flexDirection: 'row', alignItems: 'center' }}>
      <Pressable accessibilityRole="button" onPress={onPro} style={{ flex: 1, minWidth: 0, minHeight: MIN_TOUCH, justifyContent: 'center', gap: 2 }}>
        <WithMark mark={<ProBadge />}><Text variant="t15" weight="semibold">Daash Pro</Text></WithMark>
        <Text variant="t12" tone="text2">{`${hasFullConfidence(pro) && pro.gates.includes('confidence') ? 'Goal confidence in full, and more' : 'More'} Coach messages`}</Text>
      </Pressable>
      <IconButton icon="close" label="Hide for a week" testID="pro-teaser-close" onPress={hideTeaser} />
    </Card>
  );
}
