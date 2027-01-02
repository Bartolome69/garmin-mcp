// Free's goal confidence under the score, in the server's words (pro.confidence_teaser), for both the screen and its older self.
import { View } from 'react-native';

import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { LockedRow, ProBadge, ProCard } from '../pro/ProParts';
import type { ConfidenceTeaser } from './confidence';

/** The first thing that would help, whole: theirs on Free too. */
export function FirstChange({ teaser }: { teaser: ConfidenceTeaser }) {
  if (!teaser.first) return null;
  return (
    <Card testID="confidence-first">
      <Text variant="label">{teaser.first_title}</Text>
      <View style={{ gap: 2 }}>
        <Text variant="t15" weight="semibold" numeric>{teaser.first.text}</Text>
        {teaser.first.why ? <Text variant="t12" tone="text2" numeric>{teaser.first.why}</Text> : null}
      </View>
    </Card>
  );
}

/** The rest is Pro's: each heading with one line of the runner's own, then what Pro is. No price and no way to buy it here. */
export function Locked({ teaser }: { teaser: ConfidenceTeaser }) {
  return (
    <>
      <Card testID="confidence-locked">
        <Text variant="t15" weight="semibold" numeric>{teaser.hook}</Text>
        {teaser.locked.map((r, i) => <LockedRow key={r.key} title={r.title} hook={r.hook} first={!i} />)}
      </Card>
      <ProCard testID="confidence-pro">
        <View style={{ gap: 6 }}>
          <ProBadge />
          <Text variant="t20">Pro shows why, and what to change</Text>
          <Text variant="t12" tone="text2">Your score and finish time are free. Pro also gives you up to 30 Coach messages a day.</Text>
        </View>
      </ProCard>
    </>
  );
}
