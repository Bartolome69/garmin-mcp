// Training load (the plan payload's trends.load: four weeks back through five ahead, as the server's load engine
// works them out): one bar a week, run filled, this week in the accent, planned weeks outlined, each week's band
// drawn as a shaded box behind its bar. Gridlines at nice steps, the x-axis by week start. Whether the weeks sat
// inside their bands is said in words in the card's headline, never by colour alone.
import type { ReactNode } from 'react';
import { View } from 'react-native';
import { G, Rect } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, ChartFrame, chartTop, Gridlines, gridSteps } from '../../ui/chart';
import { Text } from '../../ui/Text';
import type { LoadVM } from './model';
import { weekStartLabel } from './model';

const H = 140;
const BASE = H - 22;
const TOP = 8;
const LEFT = 30;

export function LoadChart({ l }: { l: LoadVM }) {
  const { derived } = useTheme();
  const max = Math.max(...l.weeks.map((w) => Math.max(w.load, w.high ?? 0)), 1);
  const top = chartTop(max);
  const last = l.weeks.length - 1;
  const ticks = [0, Math.floor(last / 2), last].filter((n, i, a) => a.indexOf(n) === i);
  return (
    <ChartFrame testID="load-chart" label={l.spoken} height={H}>
      {(w) => {
        const y = (v: number) => BASE - (v / top) * (BASE - TOP);
        const slot = (w - LEFT) / l.weeks.length;
        const bar = Math.min(18, slot * 0.6);
        const cx = (i: number) => LEFT + i * slot + slot / 2;
        return (
          <>
            <Gridlines ys={gridSteps(max).map(y)} x0={LEFT} x1={w} />
            {gridSteps(max).map((g) => <AxisText key={g} x={0} y={y(g) + 4} anchor="start">{String(g)}</AxisText>)}
            {l.weeks.map((wk, i) => {
              const x = cx(i) - bar / 2;
              return (
                <G key={wk.starts}>
                  {wk.low != null && wk.high != null ? (
                    <Rect x={cx(i) - slot * 0.45} y={y(wk.high)} width={slot * 0.9} height={Math.max(1, y(wk.low) - y(wk.high))} fill={derived.band} />
                  ) : null}
                  {wk.load > 0 ? (wk.state === 'planned'
                    ? <Bar x={x} y={y(wk.load)} width={bar} height={BASE - y(wk.load)} kind="planned" />
                    : <Bar x={x} y={y(wk.load)} width={bar} height={BASE - y(wk.load)} kind={wk.state === 'current' ? 'now' : 'done'} />) : null}
                </G>
              );
            })}
            {ticks.map((i) => (
              <AxisText key={i} x={cx(i)} y={H - 4} anchor={i === last && i > 0 ? 'end' : i === 0 ? 'start' : 'middle'}>{weekStartLabel(l.weeks[i].starts)}</AxisText>
            ))}
          </>
        );
      }}
    </ChartFrame>
  );
}

export function LoadLegend({ l }: { l: LoadVM }) {
  const { colors, derived } = useTheme();
  const box = { width: 10, height: 10, borderRadius: 2 };
  const planned = l.weeks.some((w) => w.state === 'planned' && w.load > 0);
  const current = l.weeks.some((w) => w.state === 'current' && w.load > 0);
  const Item = ({ mark, word }: { mark: ReactNode; word: string }) => (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>{mark}<Text variant="t12" tone="text2">{word}</Text></View>
  );
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 6 }}>
      <Item mark={<View style={[box, { backgroundColor: colors.text }]} />} word="Run" />
      {current ? <Item mark={<View style={[box, { backgroundColor: colors.accent }]} />} word="This week" /> : null}
      {planned ? <Item mark={<View style={[box, { borderWidth: 1.5, borderColor: colors.muted }]} />} word="Planned" /> : null}
      <Item mark={<View style={[box, { backgroundColor: derived.band, borderRadius: 0 }]} />} word="Band" />
    </View>
  );
}
