// Weekly volume (option D, the owner's pick on 21 Dec): up to 12 weeks of km run as bars, a green band from the base
// (the last 4 finished weeks' average km run) up to a 10% build, and this week's plan as a dashed outline with its km
// above it (amber when it is a big step up). No "so far" for a planned week: Plan shows that. Gridlines at nice
// steps, the x-axis by week start. Tapping a week (its whole column, so thin bars are easy to hit) shows its km
// above the chart and on top of its bar: that week stays bright with a quiet band behind it, the rest dim; tap it again
// to clear. This week's planned bar keeps its planned km on top. A screen reader already hears every week's figures in the chart's label.
import { useState } from 'react';
import { Pressable, View } from 'react-native';
import { G, Line, Rect } from 'react-native-svg';

import { distance, perUnit } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, ChartFrame, chartTop, Gridlines, gridSteps } from '../../ui/chart';
import { Text } from '../../ui/Text';
import { km1, volumeKey, volumeSpoken, volumeTicks, volumeWeekText, weekStartLabel, type VolumeVM } from './model';

const H = 164;
const LANE = 24;      // room above the tallest bar for the km on top of it
const BAND = 6;       // the picked week's band starts here, above its km
const BASE = H - 22;  // the bars' foot; the x labels under it
const LEFT = 26;      // the y labels
const DIM = 0.35;     // the other weeks while one is picked

export function VolumeChart({ v }: { v: VolumeVM }) {
  useUnits();
  const { colors } = useTheme();
  // Drawn in the runner's unit: the figures are km underneath, the bars and the gridlines read 10, 20, 30 of whichever.
  const per = perUnit();
  const max = Math.max(...v.weeks.map((w) => w.current ? Math.max(w.done, w.planned ?? 0) : w.done), v.build ?? 0, 1) / per;
  const top = chartTop(max);
  // "This week" is a long label: no other week's label within 3 columns of it.
  const last = v.weeks.length - 1;
  const ticks = volumeTicks(v.weeks).filter((i) => !(v.weeks[last]?.current && i !== last && last - i < 4));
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
          const big = v.thisWeek?.tone === 'big';
          return (
            <>
              <Gridlines ys={gridSteps(max).map(yu)} x0={LEFT} x1={w} />
              {gridSteps(max).map((g) => <AxisText key={g} x={0} y={yu(g) + 4} anchor="start">{String(g)}</AxisText>)}
              {/* The band: the base (last 4 weeks' average km run) up to a 10% build. */}
              {v.base && v.build ? (
                <G testID="volume-band">
                  <Rect x={LEFT} y={y(v.build)} width={w - LEFT} height={y(v.base.km) - y(v.build)} fill={colors.good} opacity={0.2} />
                  <Line x1={LEFT} x2={w} y1={y(v.base.km)} y2={y(v.base.km)} stroke={colors.good} strokeWidth={1} strokeDasharray="3 3" />
                </G>
              ) : null}
              {v.weeks.map((wk, i) => {
                const x = cx(i) - bar / 2;
                const on = sel?.start === wk.start;
                // This week with a plan: the plan as a dashed outline (amber when it's a big step up), never "so far" (Plan shows that).
                const plannedNow = wk.current && wk.planned != null;
                return (
                  <G key={wk.start} opacity={sel && !on ? DIM : 1}>
                    {on ? <Bar x={LEFT + i * slot + 1} y={BAND} width={slot - 2} height={BASE - BAND} kind="band" radius={0} /> : null}
                    {plannedNow ? (
                      <>
                        <Rect x={x} y={y(wk.planned as number)} width={bar} height={BASE - y(wk.planned as number)} rx={3} fill="none"
                          stroke={big ? colors.warn : colors.muted} strokeWidth={1.5} strokeDasharray="4 3" />
                        <AxisText x={cx(i)} y={y(wk.planned as number) - 6} tone={big ? 'warn' : 'muted'}>{km1(distance(wk.planned as number))}</AxisText>
                      </>
                    ) : wk.done > 0 ? <Bar x={x} y={y(wk.done)} width={bar} height={BASE - y(wk.done)} kind={wk.current ? 'now' : 'done'} /> : null}
                    {/* The picked week's km run, on top of its bar, kept inside the chart's edge on a narrow phone. */}
                    {on && !plannedNow ? <AxisText x={Math.min(cx(i), w - 14)} y={y(wk.done) - 6} tone="text">{km1(distance(wk.done))}</AxisText> : null}
                  </G>
                );
              })}
              {ticks.map((i) => (
                <AxisText key={i} x={cx(i)} y={H - 4} anchor={i === v.weeks.length - 1 && i > 0 ? 'end' : i === 0 ? 'start' : 'middle'}>{i === v.weeks.length - 1 && v.weeks[i].current ? 'This week' : weekStartLabel(v.weeks[i].start)}</AxisText>
              ))}
            </>
          );
        }}
      </ChartFrame>
    </View>
  );
}

/** The one key under the chart: what the green band is (decoration for a screen reader: the chart's label says it). */
export function VolumeLegend({ v }: { v: VolumeVM }) {
  const { colors } = useTheme();
  const words = volumeKey(v);
  if (!words) return null;
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
      <View style={{ width: 14, height: 10, borderRadius: 2, backgroundColor: colors.good, opacity: 0.45 }} />
      <Text variant="t12" tone="text2" numeric>{words}</Text>
    </View>
  );
}
