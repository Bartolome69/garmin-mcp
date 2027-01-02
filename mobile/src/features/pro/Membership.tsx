// Membership on You: what the runner has and what Pro adds. No price, no button and no link: the app sells nothing.
import { View } from 'react-native';

import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { Benefits, ProCard, ProMark, ProTable, WithMark } from './ProParts';
import { hasFullConfidence, type Pro } from './pro';

function words(p: Pro): { title: string; sub: string | null } {
  if (p.status === 'free') return { title: 'You’re on Free', sub: p.left == null ? null : `${p.left} of ${p.free} free Coach messages left today` };
  if (p.status === 'trial') return { title: 'You’re trying Daash Pro', sub: p.trial?.ends ? `Everything in Pro is open until ${p.trial.ends}. Then you’re on Free, and nothing is charged.` : null };
  if (p.state === 'cancelled' || p.state === 'ended') return { title: p.until ? `Daash Pro until ${p.until}` : 'Daash Pro, cancelled', sub: 'You won’t be charged again.' };
  if (p.state === 'past_due') return { title: 'You’re on Daash Pro', sub: 'Your last payment didn’t go through. Pro is still active while we try again.' };
  return { title: 'You’re on Daash Pro', sub: p.until ? `Renews ${p.until}` : null };
}

export function Membership({ pro }: { pro: Pro | null }) {
  if (!pro) return null;
  const { title, sub } = words(pro);
  return (
    <View style={{ gap: 8 }}>
      <View style={{ paddingHorizontal: 4 }}><SectionLabel>Membership</SectionLabel></View>
      <ProCard testID="you-membership">
        <View style={{ gap: 4 }}>
          <WithMark mark={<ProMark pro={pro} />}><Text variant="t20" style={{ flexShrink: 1 }}>{title}</Text></WithMark>
          {sub ? <Text variant="t12" tone="text2" numeric>{sub}</Text> : null}
        </View>
        {pro.status === 'pro'
          ? <Benefits items={['Coach, up to 30 messages a day', ...(hasFullConfidence(pro) ? ['Goal confidence in full: why, and what to change'] : []), 'Progress in full: long-range trends, records, recaps and training balance']} />
          : <ProTable pro={pro} />}
      </ProCard>
    </View>
  );
}
