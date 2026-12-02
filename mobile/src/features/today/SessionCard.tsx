import { Pressable, View } from 'react-native';

import { track } from '../../analytics/analytics';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { IconButton } from '../../ui/IconButton';
import { StructureBar } from '../../ui/session/StructureBar';
import { TypeChip } from '../../ui/session/TypeChip';
import { WatchStatus } from '../../ui/session/WatchStatus';
import { Text } from '../../ui/Text';
import type { TodaySession } from './model';

/**
 * The next run: chip, title (opens the session, no chevron), numbers, structure, watch status.
 * With onShare, a small ghost share icon (the session as an image, to show a friend) sits at the card's
 * top right: quiet, so it never competes with the screen's one primary.
 */
export function SessionCard({ session, onOpen, onShare }: { session: TodaySession; onOpen: () => void; onShare?: () => void }) {
  return (
    <Card testID="session-card">
      <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 8 }}>
        {/* The chip and the watch status wrap among themselves, never under the icon. */}
        <View style={{ flex: 1, flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <TypeChip type={session.type} label={session.typeLabel} />
          <WatchStatus state={session.watch.state} at={session.watch.at} />
        </View>
        {onShare ? (
          // A full-size target that adds no height to the card, and whose glyph lines up with the card's edge:
          // Today's next-run card and This week stay above the fold. The target reaches below the row, into the gap
          // above the title, where the title's own hit slop begins: zIndex puts the icon above it, so the whole
          // 44 pt is the icon's and a tap there never opens the session.
          <IconButton icon="share" label="Share run" testID="share-run" style={{ marginVertical: -12, marginRight: -10, zIndex: 1 }}
            onPress={() => { track('today_share_tapped', { where: 'next_run' }); onShare(); }} />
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
