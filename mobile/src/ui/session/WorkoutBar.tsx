// The workout bar (design system): an effort profile. Segments in the session-type colours, each as long as its share
// of the distance, 3 pt apart, bottom-aligned, as tall as their effort (hard full height, easy half, a recovery jog a
// small grey step); 12 pt on Today and Plan rows, 44 pt on Session detail. Warm-up and cool-down are easy (green), the
// recovery jogs between reps rec grey so the reps stand apart; the work, and a race's or long run's steady body, take
// the session's colour (a race's is red). An optional caption under it ("6 km"). A screen reader hears the bar once,
// as its label.
import { View } from 'react-native';

import { raceSegment, segment, tones } from '../../theme/calm';
import type { SessionType, StructurePart } from '../../features/today/model';
import { Text } from '../Text';
import { TYPE_TOKEN } from './types';

/** A stretch of the session; rec marks a recovery jog between reps (drawn grey and low). */
export type WorkoutSegment = { type: SessionType; km: number; rec?: boolean };

/** The bar's height: 12 on Today, Plan rows and Next week, 44 on Session detail (design system profileSize). */
export const BAR_SIZE = { plan: 12, detail: 44 } as const;
export const BAR_HEIGHT = BAR_SIZE.plan;
export const BAR_GAP = 3;

/** How tall a segment stands, as a share of the bar (design system profileHeight). */
export function effort(type: SessionType, rec = false): number {
  if (rec) return 0.25;
  const token = TYPE_TOKEN[type];
  return type === 'race' ? 0.9 : token === 'quality' ? 1 : token === 'long' ? 0.55 : 0.5;
}

/** The shares the bar draws: segments with no distance are left out; neighbours of one colour are one segment. */
export function barShares(segments: WorkoutSegment[]): { type: SessionType; share: number; rec?: boolean }[] {
  const merged: WorkoutSegment[] = [];
  for (const s of segments) {
    if (!Number.isFinite(s.km) || s.km <= 0) continue;
    const last = merged[merged.length - 1];
    if (last && TYPE_TOKEN[last.type] === TYPE_TOKEN[s.type] && !!last.rec === !!s.rec) last.km += s.km;
    else merged.push({ ...s });
  }
  const total = merged.reduce((a, s) => a + s.km, 0);
  return total > 0 ? merged.map((s) => ({ type: s.type, share: s.km / total, ...(s.rec ? { rec: true } : null) })) : [];
}

/** The session types whose steady body (a part the server calls "easy") is the session itself, not an easy run around it. */
const OWN_BODY: readonly SessionType[] = ['race', 'long'];

/** Whether a structure part is drawn in the session's colour: the work, and a race's or long run's steady body. Warm-up, cool-down and recoveries are easy. */
export function inSessionColour(part: StructurePart['part'], type: SessionType): boolean {
  return part === 'work' || (part === 'easy' && OWN_BODY.includes(type));
}

/** A bar segment's colour: the type's, with a race's own segment in red (theme/calm.ts raceSegment). */
export function segmentColour(type: SessionType): string {
  return type === 'race' ? raceSegment : tones[TYPE_TOKEN[type]];
}

/** The existing session structure (warm-up, work, recoveries, cool-down by weight) as bar segments. */
export function structureSegments(parts: StructurePart[], type: SessionType): WorkoutSegment[] {
  return parts.map((p) => p.part === 'rec'
    ? { type: 'easy', km: p.weight, rec: true }
    : { type: inSessionColour(p.part, type) ? type : 'easy', km: p.weight });
}

export function WorkoutBar({ segments, caption, label, size = 'plan', testID }: {
  segments: WorkoutSegment[];
  /** plan (12) on Today and Plan rows; detail (44) on Session detail. */
  size?: keyof typeof BAR_SIZE;
  caption?: string;
  /** What a screen reader says: the session's parts in words ("Warm-up 2 km, 4 × 1 km at threshold, cool-down 2 km"). */
  label: string;
  testID?: string;
}) {
  const shares = barShares(segments);
  if (!shares.length) return null;
  return (
    <View testID={testID ?? 'workout-bar'} accessible accessibilityRole="image" accessibilityLabel={label} style={{ gap: 6 }}>
      <View style={{ flexDirection: 'row', alignItems: 'flex-end', gap: BAR_GAP, height: BAR_SIZE[size] }}>
        {shares.map((s, i) => (
          <View key={i} testID={`workout-bar-${i}`}
            style={{ flexGrow: s.share, flexBasis: 0, height: Math.max(3, Math.round(BAR_SIZE[size] * effort(s.type, s.rec))), borderRadius: 2,
              backgroundColor: s.rec ? segment.rec : segmentColour(s.type) }} />
        ))}
      </View>
      {caption ? <Text variant="t12" tone="muted" numeric style={{ textAlign: 'center' }}>{caption}</Text> : null}
    </View>
  );
}
