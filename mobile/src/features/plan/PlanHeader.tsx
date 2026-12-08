// The header both Plan tabs share, under the Week / Block control, so switching tabs moves nothing: the title (20),
// the subtitle (15, secondary), then one meta line (Week's "This week" or the way back, Block's race day). The right-hand
// slot (Week's previous and next buttons) keeps its height on Block too, and the meta line its height when empty, so the
// title and the first block under the header start at the same place on both tabs.
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { layout } from '../../theme/calm';
import { MIN_TOUCH } from '../../ui/Button';
import { Text } from '../../ui/Text';

/** The meta line's height: a 44 pt (48 dp) target pulled in by 8 above and below, as Week's "This week" is drawn. */
export const PLAN_META_HEIGHT = MIN_TOUCH - 16;

export function PlanHeader({ title, titleLabel, titleID, subtitle, subtitleLabel, subtitleID, right, meta }: {
  title: string;
  /** What a screen reader says for the title, when the drawn words differ. */
  titleLabel?: string;
  titleID: string;
  subtitle: string;
  subtitleLabel?: string;
  subtitleID: string;
  /** Week's previous and next buttons; Block has none, and the row keeps the same height. */
  right?: ReactNode;
  meta?: ReactNode;
}) {
  return (
    <View testID="plan-header" style={{ paddingHorizontal: layout.screenMargin, gap: 12 }}>
      <View style={{ flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between', gap: 12, minHeight: MIN_TOUCH }}>
        <View style={{ flexShrink: 1, gap: 2 }}>
          {/* Wraps, never cut: "Week 12 of 25 · Race week" is two lines at 200% text. */}
          <Text variant="t20" accessibilityRole="header" numeric testID={titleID} accessibilityLabel={titleLabel} style={{ flexShrink: 1 }}>{title}</Text>
          <Text variant="t15" tone="text2" numeric testID={subtitleID} accessibilityLabel={subtitleLabel}>{subtitle}</Text>
        </View>
        {right ? <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>{right}</View> : null}
      </View>
      <View testID="plan-header-meta" style={{ minHeight: PLAN_META_HEIGHT, justifyContent: 'center' }}>{meta}</View>
    </View>
  );
}
