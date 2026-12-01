// The plan as a timeline: one segment per week, side by side, so a week is a week whatever the
// plan's length and nothing is written on or under it. Neutral tones step by phase (steps of the
// text colour's opacity, never the session colours); the one accent on it is the current week
// (the reference's "current value in a chart"), which also stands taller. The peak week has a
// dot above it and the current week a small caret below it, both in the text colour, so neither
// is colour alone. The whole drawing is one image to a screen reader with one spoken summary;
// the phase rows under it are the readable content. No animation, so nothing to hold for
// Reduce Motion.
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { timelineSpoken, type PlanModel, type WeekInfo } from './planModel';

/** Text-colour opacity per phase index (repeating every four), lightest first. Adjacent phases always differ, and 0.46 keeps 3:1 on the card in both themes. */
export const PHASE_TONES = [0.46, 0.62, 0.8, 1];
export const toneOf = (phaseIndex: number): number => PHASE_TONES[phaseIndex % PHASE_TONES.length];

/** Heights, in points: the lane for the peak dot, the bars (a week, and the current week), and the lane for the now caret. */
export const TIMELINE = { peakLane: 8, bar: 28, segment: 16, nowLane: 6, mark: 6, gap: 1 } as const;

/** One segment's width on a card `inner` points wide: the room less a point between each, shared equally. */
export const segmentWidth = (inner: number, weeks: number): number => (inner - TIMELINE.gap * (weeks - 1)) / weeks;

const lane = { flexDirection: 'row', gap: TIMELINE.gap } as const;

export function PlanTimeline({ model }: { model: PlanModel }) {
  const { colors } = useTheme();
  const weeks = model.weekList;
  const cell = (w: WeekInfo, children: ReactNode, height: number) => (
    <View key={w.n} style={{ flex: 1, minWidth: 0, height, alignItems: 'center', justifyContent: 'center' }}>{children}</View>
  );
  return (
    <View testID="block-timeline" accessible accessibilityRole="image" accessibilityLabel={timelineSpoken(model)}>
      <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        <View style={lane}>
          {weeks.map((w) => cell(w, w.peak ? (
            <View testID="timeline-peak" style={{ width: TIMELINE.mark, height: TIMELINE.mark, borderRadius: TIMELINE.mark / 2, backgroundColor: colors.text }} />
          ) : null, TIMELINE.peakLane))}
        </View>
        <View style={lane}>
          {weeks.map((w) => cell(w, (
            <View testID={`timeline-week-${w.n}`} style={w.current
              ? { alignSelf: 'stretch', height: TIMELINE.bar, borderRadius: 2, backgroundColor: colors.accent }
              : w.phaseIndex < 0
                ? { alignSelf: 'stretch', height: TIMELINE.segment, borderRadius: 2, backgroundColor: colors.muted }
                : { alignSelf: 'stretch', height: TIMELINE.segment, borderRadius: 2, backgroundColor: colors.text, opacity: toneOf(w.phaseIndex) }} />
          ), TIMELINE.bar))}
        </View>
        <View style={lane}>
          {weeks.map((w) => cell(w, w.current ? (
            <View testID="timeline-now" style={{ width: 0, height: 0, borderLeftWidth: TIMELINE.mark / 2, borderRightWidth: TIMELINE.mark / 2, borderBottomWidth: 4,
              borderLeftColor: 'transparent', borderRightColor: 'transparent', borderBottomColor: colors.text }} />
          ) : null, TIMELINE.nowLane))}
        </View>
      </View>
    </View>
  );
}
