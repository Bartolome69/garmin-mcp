// The workout bar (design brief): 8 pt rounded segments in the session-type colours, each as long as
// its share of the distance, 3 pt apart; an optional caption under it ("6 km"). Warm-up, cool-down
// and recoveries are easy (green) at their share; the work takes the session's colour. A screen
// reader hears the bar once, as its label (what the old legend said).
import { View } from 'react-native';

import { tones } from '../../theme/calm';
import type { SessionType, StructurePart } from '../../features/today/model';
import { Text } from '../Text';
import { TYPE_TOKEN } from './types';

export type WorkoutSegment = { type: SessionType; km: number };

export const BAR_HEIGHT = 8;
export const BAR_GAP = 3;

/** The shares the bar draws: segments with no distance are left out; neighbours of one colour are one segment. */
export function barShares(segments: WorkoutSegment[]): { type: SessionType; share: number }[] {
  const merged: WorkoutSegment[] = [];
  for (const s of segments) {
    if (!Number.isFinite(s.km) || s.km <= 0) continue;
    const last = merged[merged.length - 1];
    if (last && TYPE_TOKEN[last.type] === TYPE_TOKEN[s.type]) last.km += s.km;
    else merged.push({ ...s });
  }
  const total = merged.reduce((a, s) => a + s.km, 0);
  return total > 0 ? merged.map((s) => ({ type: s.type, share: s.km / total })) : [];
}

/** The existing session structure (warm-up, work, recoveries, cool-down by weight) as bar segments. */
export function structureSegments(parts: StructurePart[], type: SessionType): WorkoutSegment[] {
  return parts.map((p) => ({ type: p.part === 'work' ? type : 'easy', km: p.weight }));
}

export function WorkoutBar({ segments, caption, label, testID }: {
  segments: WorkoutSegment[];
  caption?: string;
  /** What a screen reader says: the session's parts in words ("Warm-up 2 km, 4 × 1 km at threshold, cool-down 2 km"). */
  label: string;
  testID?: string;
}) {
  const shares = barShares(segments);
  if (!shares.length) return null;
  return (
    <View testID={testID ?? 'workout-bar'} accessible accessibilityRole="image" accessibilityLabel={label} style={{ gap: 6 }}>
      <View style={{ flexDirection: 'row', gap: BAR_GAP, height: BAR_HEIGHT }}>
        {shares.map((s, i) => (
          <View key={i} testID={`workout-bar-${i}`}
            style={{ flexGrow: s.share, flexBasis: 0, borderRadius: BAR_HEIGHT / 2, backgroundColor: tones[TYPE_TOKEN[s.type]] }} />
        ))}
      </View>
      {caption ? <Text variant="t12" tone="muted" numeric style={{ textAlign: 'center' }}>{caption}</Text> : null}
    </View>
  );
}
