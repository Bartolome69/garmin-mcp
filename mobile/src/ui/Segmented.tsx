// The segmented control (design brief): a pill track in surface (bg when it sits inside a card), the
// selected segment filled with the text colour and its word in bg; the others muted. Plain Pressables
// (no native control, so Expo Go needs nothing), a tablist of tabs. The track is 48 tall (the mockups):
// a 40 pt segment in 4 pt of padding, and each segment's touch area takes that padding (hit slop), so
// every target is 48 tall, over MIN_TOUCH on both platforms. The track itself is not a stop for a
// screen reader (no name of its own): each tab is, with its word and its selected state.
import { Pressable, View } from 'react-native';

import { layout } from '../theme/calm';
import { useTheme } from '../theme/ThemeProvider';
import { Text } from './Text';

export type SegmentOption<K extends string> = { key: K; label: string; testID?: string };

const PAD = 4;
export const SEGMENT_HEIGHT = 40;
/** The height a finger can hit: the segment and the track's padding above and below it. */
export const SEGMENT_TARGET = SEGMENT_HEIGHT + 2 * PAD;

export function Segmented<K extends string>({ options, value, onChange, tone = 'surface', testID }: {
  options: readonly SegmentOption<K>[];
  value: K;
  onChange: (key: K) => void;
  /** The track's colour: surface on the screen, bg inside a card. */
  tone?: 'surface' | 'bg';
  testID?: string;
}) {
  const { colors } = useTheme();
  return (
    <View testID={testID} accessibilityRole="tablist"
      style={{ flexDirection: 'row', padding: PAD, borderRadius: layout.pillRadius, backgroundColor: colors[tone] }}>
      {options.map((o) => {
        const on = o.key === value;
        return (
          <Pressable key={o.key} testID={o.testID ?? `segment-${o.key}`} onPress={() => { if (!on) onChange(o.key); }}
            accessibilityRole="tab" accessibilityLabel={o.label} accessibilityState={{ selected: on }} hitSlop={{ top: PAD, bottom: PAD }}
            style={{ flex: 1, minHeight: SEGMENT_HEIGHT, paddingHorizontal: 8, borderRadius: layout.pillRadius, alignItems: 'center', justifyContent: 'center',
              backgroundColor: on ? colors.text : 'transparent' }}>
            <Text variant="t15" weight="semibold" tone={on ? 'bg' : 'muted'} style={{ fontWeight: '600', textAlign: 'center' }}>{o.label}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}
