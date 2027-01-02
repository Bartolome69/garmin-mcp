// Pro's own look, in one place: the badge, the trial chip, the lock and the outlined card, in the one colour nothing else
// in the app uses (theme/calm.ts `pro`; scripts/check-colours.js keeps it to this folder).
import type { ReactNode } from 'react';
import { View, type ViewStyle } from 'react-native';
import Svg, { Path, Rect } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import { hasFullConfidence, hasPro, type Pro } from './pro';

/** The web app's own lock and tick, drawn so they are the same on every phone. The words beside them say what they mean. */
function Glyph({ name }: { name: 'lock' | 'check' }) {
  const { colors } = useTheme();
  const line = { stroke: colors.pro, strokeWidth: 2, strokeLinecap: 'round', strokeLinejoin: 'round', fill: 'none' } as const;
  return (
    <View style={{ width: 16, paddingTop: 2 }} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <Svg width={16} height={16} viewBox="0 0 24 24">
        {name === 'lock' ? <><Rect x={4} y={11} width={16} height={10} rx={2} {...line} /><Path d="M8 11V7a4 4 0 0 1 8 0v4" {...line} /></> : <Path d="M20 6 9 17l-5-5" {...line} />}
      </Svg>
    </View>
  );
}

export function ProBadge() {
  const { colors } = useTheme();
  return (
    <View testID="pro-badge" accessible accessibilityLabel="Daash Pro"
      style={{ alignSelf: 'flex-start', flexShrink: 0, paddingHorizontal: 6, paddingVertical: 1, borderRadius: 5, backgroundColor: colors.pro }}>
      <Text variant="label" tone="bg">Pro</Text>
    </View>
  );
}

function ProChip({ words }: { words: string }) {
  const { colors } = useTheme();
  return (
    <View testID="pro-chip" style={{ alignSelf: 'flex-start', paddingHorizontal: 10, paddingVertical: 4, borderRadius: 999, borderWidth: 1, borderColor: colors.pro }}>
      <Text variant="t12" weight="semibold" tone="pro" numeric>{words}</Text>
    </View>
  );
}

/** What stands beside a title: how long a trial has left, the badge for Pro, nothing on Free. */
export function ProMark({ pro }: { pro: Pro | null }) {
  if (pro?.status === 'trial' && pro.trial?.chip) return <ProChip words={pro.trial.chip} />;
  return hasPro(pro) ? <ProBadge /> : null;
}

/** A title with the badge or the chip beside it, and under it once the words need the room. */
export function WithMark({ children, mark }: { children: ReactNode; mark: ReactNode }) {
  return <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 8, rowGap: 6 }}>{children}{mark}</View>;
}

/** What Pro added to a screen says so, small, beside its heading. */
export function ProLabel() {
  return <Text testID="pro-label" variant="t12" weight="semibold" tone="pro" accessibilityLabel="Daash Pro">Pro</Text>;
}

/** The goal confidence card's gold top, while Pro or the trial has it open. */
export function useProEdge(on: boolean): ViewStyle | undefined {
  const { colors } = useTheme();
  return on ? { borderTopColor: colors.pro, borderTopWidth: 2 } : undefined;
}

export function ProCard({ children, testID }: { children: ReactNode; testID?: string }) {
  const { colors } = useTheme();
  return <Card testID={testID} style={{ borderColor: colors.pro }}>{children}</Card>;
}

/** One part of Goal confidence that is Pro's: its real heading and what is there, never what it says. */
export function LockedRow({ title, hook, first }: { title: string; hook: string; first: boolean }) {
  const { colors } = useTheme();
  return (
    <View accessible accessibilityLabel={`${title}, in Daash Pro. ${hook}`}
      style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 12, paddingTop: first ? 0 : 12, borderTopWidth: first ? 0 : 1, borderTopColor: colors.line }}>
      <Glyph name="lock" />
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <Text variant="t15" weight="semibold">{title}</Text>
        <Text variant="t12" tone="text2" numeric>{hook}</Text>
      </View>
      <ProBadge />
    </View>
  );
}

export function Benefits({ items }: { items: string[] }) {
  return (
    <View style={{ gap: 8 }}>
      {items.map((b) => (
        <View key={b} style={{ flexDirection: 'row', gap: 8 }}>
          <Glyph name="check" />
          <Text variant="t15" style={{ flex: 1 }}>{b}</Text>
        </View>
      ))}
    </View>
  );
}

/** What Pro adds, and only that. */
export function ProTable({ pro }: { pro: Pro }) {
  const { colors } = useTheme();
  const rows = [['Coach messages', `${pro.free} a day`, '30 a day'],
    ...(hasFullConfidence(pro) ? [['Goal confidence', 'Score and finish time', 'In full: why, and what to change']] : []),
    ['Progress', 'Your last 12 weeks', 'Long-range trends, records, recaps and balance']];
  const cell = (flex: number, child: ReactNode) => <View style={{ flex, minWidth: 0 }}>{child}</View>;
  return (
    <View style={{ gap: 10 }}>
      <View testID="pro-table">
        <View style={{ flexDirection: 'row', gap: 10, paddingBottom: 8 }}>
          {cell(9, <Text variant="t12" tone="muted">What you get</Text>)}
          {cell(7, <Text variant="t12" tone="muted">Free</Text>)}
          {cell(9, <ProBadge />)}
        </View>
        {rows.map(([what, free, full]) => (
          <View key={what} accessible accessibilityLabel={`${what}. Free: ${free}. Pro: ${full}`}
            style={{ flexDirection: 'row', gap: 10, paddingVertical: 10, borderTopWidth: 1, borderTopColor: colors.line }}>
            {cell(9, <Text variant="t12" weight="semibold">{what}</Text>)}
            {cell(7, <Text variant="t12" tone="muted">{free}</Text>)}
            {cell(9, <Text variant="t12" weight="semibold">{full}</Text>)}
          </View>
        ))}
      </View>
      <Text variant="t12" tone="text2">Sending workouts and changing your plan stay free.</Text>
    </View>
  );
}
