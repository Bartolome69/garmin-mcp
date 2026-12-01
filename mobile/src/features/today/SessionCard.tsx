import { Pressable, View } from 'react-native';

import { Button, MIN_TOUCH } from '../../ui/Button';

import { Card } from '../../ui/Card';
import { StructureBar } from '../../ui/session/StructureBar';
import { TypeChip } from '../../ui/session/TypeChip';
import { WatchStatus } from '../../ui/session/WatchStatus';
import { Text } from '../../ui/Text';
import type { TodaySession } from './model';

/**
 * Today's session: chip, title (opens the session, no chevron), numbers, structure, watch status.
 * With onShare, a small tonal Share (the session as an image, to show a friend) sits with the chip.
 */
export function SessionCard({ session, onOpen, onShare }: { session: TodaySession; onOpen: () => void; onShare?: () => void }) {
  return (
    <Card testID="session-card">
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <TypeChip type={session.type} label={session.typeLabel} />
        <WatchStatus state={session.watch.state} at={session.watch.at} />
        {onShare ? (
          <Button label="Share" small kind="tonal" icon="share" testID="share-today" onPress={onShare}
            // Still a full-height target, but it adds no height to the card: Today's session card and This week stay above the fold.
            style={{ marginVertical: -10 }}
            accessibilityLabel="Share today’s session as an image" />
        ) : null}
      </View>
      <Pressable testID="session-open" accessibilityRole="link" accessibilityHint="Opens the session" onPress={onOpen}
        hitSlop={{ top: (MIN_TOUCH - 28) / 2, bottom: (MIN_TOUCH - 28) / 2 }}>
        <Text variant="title" numeric>{session.title}</Text>
      </Pressable>
      <Text variant="footnote" tone="muted" numeric style={{ marginTop: -4 }}>{session.meta}</Text>
      <StructureBar parts={session.structure} type={session.type} legend={session.legend} />
    </Card>
  );
}
