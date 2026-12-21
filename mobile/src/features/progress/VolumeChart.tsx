// Weekly volume (design brief): up to 12 weeks of bars, the kilometres run filled, the plan's week as
// an outline where the plan has one, this week's "so far" in the accent inside its planned outline, the
// average as a dashed line, each planned week's 80% target as a short dashed mark across its bar (muted:
// a reference, not a judgement), and an ↑ mark in its own lane above any week more than 10% up on the week
// before (an observation, never a rule). Gridlines at nice steps, the x-axis by week start. The legend
// names only what is drawn. Tapping a week (its whole column, so thin bars are easy to hit) shows its km
// above the chart, like Strava's splits: that week stays bright with a quiet band behind it, the rest dim;
// tap it again to clear. A screen reader already hears every week's figures in the chart's label.
import { useState } from 'react';
import { Pressable, View } from 'react-native';
import { Circle, G, Line, Path } from 'react-native-svg';

import { perUnit } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, ChartFrame, chartTop, Gridlines, gridSteps } from '../../ui/chart';
import { Text } from '../../ui/Text';
import { volumeSpoken, volumeTicks, volumeWeekText, weekStartLabel, type VolumeVM } from './model';

const H = 164;
const LANE = 24;      // the ↑ marks' own lane
const BASE = H - 22;  // the bars' foot; the x labels under it
const LEFT = 26;      // the y labels
const DIM = 0.35;     // the other weeks while one is picked

/** The ↑ mark: a warn disc with an arrow in the background colour (the legend and the label say what it means). */
export function UpMark({ x, y, r = 8 }: { x: number; y: number; r?: number }) {
  const { colors } = useTheme();
  return (
    <>
      <Circle cx={x} cy={y} r={r} fill={colors.warn} />
      <Path d={`M ${x} ${y + r * 0.5} L ${x} ${y - r * 0.5} M ${x - r * 0.4} ${y - r * 0.1} L ${x} ${y - r * 0.5} L ${x + r * 0.4} ${y - r * 0.1}`}
        stroke={colors.bg} strokeWidth={1.6} fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </>
  );
}

export function VolumeChart({ v }: { v: VolumeVM }) {
  useUnits();
  const { colors } = useTheme();
  // Drawn in the runner's unit: the figures are km underneath, the bars and the gridlines read 10, 20, 30 of whichever.
  const per = perUnit();
  const max = Math.max(...v.weeks.map((w) => Math.max(w.done, w.planned ?? 0)), v.average, 1) / per;
  const top = chartTop(max);
  const ticks = volumeTicks(v.weeks);
  // The picked week, by its start (so a refresh that moves the weeks along never points at the wrong one).
  const [picked, setPicked] = useState<string | null>(null);
  const sel = v.weeks.find((wk) => wk.start === picked) ?? null;
  const geometry = (w: number) => {
    const slot = (w - LEFT) / v.weeks.length;
    return { slot, bar: Math.min(22, slot * 0.68), cx: (i: number) => LEFT + i * slot + slot / 2 };
  };
  return (
    <View style={{ gap: 8 }}>
      {/* One line, always there, so the chart never jumps when a week is picked. Hidden from a screen reader: the
          chart's own label already says every week's figures. */}
      <Text testID="volume-readout" variant={sel ? 't15' : 't12'} tone={sel ? 'text' : 'muted'} numeric
        importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ minHeight: 22 }}>
        {sel ? volumeWeekText(sel) : 'Tap a bar to see that week'}
      </Text>
      <ChartFrame testID="volume-chart" label={volumeSpoken(v)} height={H}
        overlay={(w) => {
          // One target over the whole plot: a tap anywhere in a week's column picks that week, so a thin bar is as
          // easy to hit as a wide one, and the control is the chart's full size (never under the 44/48 pt minimum).
          const { slot } = geometry(w);
          const pick = (x: number) => {
            const i = Math.floor((x - LEFT) / slot);
            if (i < 0 || i >= v.weeks.length) return;
            const start = v.weeks[i].start;
            setPicked(picked === start ? null : start);
          };
          return (
            <Pressable testID="volume-weeks" accessibilityLabel="Pick a week" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
              onPress={(e) => pick(e.nativeEvent.locationX)} />
          );
        }}>
        {(w) => {
          const yu = (value: number) => BASE - (value / top) * (BASE - LANE - 4);
          const y = (km: number) => yu(km / per);
          const { slot, bar, cx } = geometry(w);
          return (
            <>
              <Gridlines ys={gridSteps(max).map(yu)} x0={LEFT} x1={w} />
              {gridSteps(max).map((g) => <AxisText key={g} x={0} y={yu(g) + 4} anchor="start">{String(g)}</AxisText>)}
              {v.weeks.map((wk, i) => {
                const x = cx(i) - bar / 2;
                const on = sel?.start === wk.start;
                return (
                  <G key={wk.start} opacity={sel && !on ? DIM : 1}>
                    {on ? <Bar x={LEFT + i * slot + 1} y={LANE} width={slot - 2} height={BASE - LANE} kind="band" radius={0} /> : null}
                    {wk.planned != null && (wk.current || wk.planned > wk.done) ? <Bar x={x} y={y(wk.planned)} width={bar} height={BASE - y(wk.planned)} kind="planned" /> : null}
                    {wk.done > 0 ? <Bar x={x} y={y(wk.done)} width={bar} height={BASE - y(wk.done)} kind={wk.current ? 'now' : 'done'} /> : null}
                    {wk.target != null ? <Line x1={x - 3} x2={x + bar + 3} y1={y(wk.target)} y2={y(wk.target)} stroke={colors.muted} strokeWidth={1.5} strokeDasharray="3 2" /> : null}
                    {wk.up ? <UpMark x={cx(i)} y={LANE / 2} /> : null}
                  </G>
                );
              })}
              <Line x1={LEFT} x2={w} y1={y(v.average)} y2={y(v.average)} stroke={colors.text} strokeWidth={1.5} strokeDasharray="5 4" />
              {ticks.map((i) => (
                <AxisText key={i} x={cx(i)} y={H - 4} anchor={i === v.weeks.length - 1 && i > 0 ? 'end' : i === 0 ? 'start' : 'middle'}>{weekStartLabel(v.weeks[i].start)}</AxisText>
              ))}
            </>
          );
        }}
      </ChartFrame>
    </View>
  );
}

function Key({ shape, word }: { shape: 'done' | 'planned' | 'now' | 'avg' | 'up' | 'target'; word: string }) {
  const { colors } = useTheme();
  const box = { width: 10, height: 10, borderRadius: 2 };
  const mark = shape === 'done' ? <View style={[box, { backgroundColor: colors.text }]} />
    : shape === 'planned' ? <View style={[box, { borderWidth: 1.5, borderColor: colors.muted }]} />
      : shape === 'now' ? <View style={[box, { backgroundColor: colors.redText }]} />
        : shape === 'up' ? <View style={{ width: 14, height: 14, borderRadius: 7, backgroundColor: colors.warn, alignItems: 'center', justifyContent: 'center' }}><Text variant="t12" tone="bg" style={{ lineHeight: 14, fontWeight: '700' }}>↑</Text></View>
          : shape === 'target' ? <View style={{ width: 14, borderTopWidth: 1.5, borderStyle: 'dashed', borderColor: colors.muted }} />
            : <View style={{ width: 14, borderTopWidth: 1.5, borderStyle: 'dashed', borderColor: colors.text }} />;
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
      {mark}
      <Text variant="t12" tone="text2" numeric>{word}</Text>
    </View>
  );
}

/** The legend under the chart: decoration for a screen reader (the chart's label already says it). */
export function VolumeLegend({ v }: { v: VolumeVM }) {
  const planned = v.weeks.some((w) => w.planned != null);
  const current = v.weeks.some((w) => w.current && w.done > 0);
  const up = v.weeks.some((w) => w.up);
  const target = v.weeks.some((w) => w.target != null);
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ gap: 8 }}>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 6 }}>
        <Key shape="done" word="Run" />
        {planned ? <Key shape="planned" word="Planned" /> : null}
        {current ? <Key shape="now" word="This week so far" /> : null}
        <Key shape="avg" word={v.span ? `${v.span}-week avg ${v.average} km` : `Avg ${v.average} km`} />
      </View>
      {up || target ? (
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 6 }}>
          {target ? <Key shape="target" word="80% target" /> : null}
          {up ? <Key shape="up" word="+10% on week before" /> : null}
        </View>
      ) : null}
    </View>
  );
}
