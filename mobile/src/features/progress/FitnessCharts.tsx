// Fitness's three charts (design brief), one per tab, drawn only with the shared chart primitives:
//   - Easy: easy pace at a fixed heart rate, week by week (quicker is higher), the latest point in the accent;
//   - Quality: rep pace (filled dots, quicker higher) over rep heart rate (hollow dots), one kind at a time;
//   - Long runs: the longest run each week (filled) against the plan (outlined), the peak weeks shaded and race
//     weeks in the race colour; with no plan running, the last weeks by date.
// Each can be tapped: see Readout.
// Each is one image for a screen reader, labelled with its numbers.
import { useState } from 'react';
import { Pressable, View } from 'react-native';
import { G, Line, Polyline, Rect } from 'react-native-svg';

import { localToday } from '../../data/today';
import { mmss, shortDate } from '../../domain/format';
import { distance, paceSeconds, paceUnit, perUnit } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, ChartFrame, chartTop, Dot, Gridlines, gridSteps } from '../../ui/chart';
import { Text } from '../../ui/Text';
import {
  alongDates, EASY_SHARE_TARGET, easyPointText, easyShareSpoken, easySpoken, hrGrid, km1, lastWeekLabel, longAxes, longBar, longKey, longSpoken,
  longTicks, longWeekText, nearestPoint, paceGrid, qualitySpoken, repPointText,
  type EasyFitness, type LongFitness, type QualityKind,
} from './model';
import { Readout } from './Readout';

const LEFT = 40;
const DIM = 0.35;     // the rest while one bar or dot is picked

/** Tapping anywhere picks the week nearest along the line; again clears it. */
export function EasyChart({ e }: { e: EasyFitness }) {
  const { colors } = useTheme();
  useUnits();
  const [picked, setPicked] = useState<string | null>(null);
  const sel = e.points.findIndex((p) => p.date === picked);
  const paces = e.points.map((p) => p.paceSeconds);
  const [lo, hi] = paceGrid(paces);
  const at = alongDates(e.points);
  const H = 110, TOP = 14, BOTTOM = 76;
  return (
    <View style={{ gap: 8 }}>
      <Readout testID="easy-readout" picked={sel >= 0 ? easyPointText(e.points[sel]) : null} hint="Tap the line to see that week" lines={1} />
      <ChartFrame testID="easy-chart" label={easySpoken(e)} height={H}
        overlay={(w) => (
          <Pressable testID="easy-points" accessibilityLabel="Pick a week" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
            onPress={(ev) => {
              const { date } = e.points[nearestPoint(at, (ev.nativeEvent.locationX - LEFT) / (w - LEFT - 8))];
              setPicked(picked === date ? null : date);
            }} />
        )}>
        {(w) => {
          const x = (i: number) => LEFT + at[i] * (w - LEFT - 8);
          const y = (s: number) => TOP + ((s - lo) / (hi - lo)) * (BOTTOM - TOP);   // quicker (smaller) is higher
          const last = e.points.length - 1;
          return (
            <>
              {sel >= 0 ? <Bar x={x(sel) - 8} y={TOP - 8} width={16} height={BOTTOM - TOP + 16} kind="band" /> : null}
              <Gridlines ys={[y(lo), y(hi)]} x0={LEFT} x1={w} />
              <AxisText x={0} y={y(lo) + 4} anchor="start">{mmss(paceSeconds(lo))}</AxisText>
              <AxisText x={0} y={y(hi) + 4} anchor="start">{mmss(paceSeconds(hi))}</AxisText>
              <Polyline points={paces.map((p, i) => `${x(i)},${y(p)}`).join(' ')} fill="none" stroke={colors.text} strokeWidth={2} strokeLinejoin="round" />
              <Dot x={x(last)} y={y(paces[last])} r={5} kind="now" />
              {sel >= 0 && sel !== last ? <Dot x={x(sel)} y={y(paces[sel])} r={5} /> : null}
              <AxisText x={LEFT} y={H - 4} anchor="start">{shortDate(e.points[0].date)}</AxisText>
              <AxisText x={w} y={H - 4} anchor="end">{lastWeekLabel(e.points[last].date, localToday())}</AxisText>
            </>
          );
        }}
      </ChartFrame>
    </View>
  );
}

/**
 * Easy days actually easy: the week's share as a bar (the track in line, the share in text) with the 80% target as a
 * subtle dashed line in muted, labelled "80% target" (the owner's answer, 3 Dec). Never the accent or red: the target
 * is a reference, not a judgement. One image for a screen reader, named with the share and the target.
 */
export function EasyShareChart({ share }: { share: number }) {
  const { colors } = useTheme();
  const H = 44, BAR_Y = 24, BAR_H = 10;
  const pct = Math.max(0, Math.min(100, share));
  return (
    <ChartFrame testID="easy-share-chart" label={easyShareSpoken(share)} height={H}>
      {(w) => {
        const x = (p: number) => (p / 100) * w;
        const tx = x(EASY_SHARE_TARGET);
        return (
          <>
            <Rect testID="easy-share-track" x={0} y={BAR_Y} width={w} height={BAR_H} rx={BAR_H / 2} fill={colors.line} />
            <Rect testID="easy-share-fill" x={0} y={BAR_Y} width={x(pct)} height={BAR_H} rx={BAR_H / 2} fill={colors.text} />
            <Line testID="easy-share-target" x1={tx} x2={tx} y1={BAR_Y - 6} y2={BAR_Y + BAR_H + 6}
              stroke={colors.muted} strokeWidth={1.5} strokeDasharray="3 3" />
            <AxisText x={tx} y={12}>{`${EASY_SHARE_TARGET}% target`}</AxisText>
          </>
        );
      }}
    </ChartFrame>
  );
}

/** Tapping anywhere picks the session nearest along the chart, so a small dot is as easy to hit as a bar; again clears it. */
export function QualityChart({ k }: { k: QualityKind }) {
  useUnits();
  const [picked, setPicked] = useState<number | null>(null);
  const sel = picked != null && picked < k.points.length ? picked : null;
  const paces = k.points.map((p) => p.paceSeconds);
  const hrs = k.points.map((p) => p.hr);
  const [plo, phi] = paceGrid(paces);
  const [hlo, hhi] = hrGrid(hrs);
  const at = alongDates(k.points);
  const H = 170, X0 = LEFT + 8;
  return (
    <View style={{ gap: 8 }}>
      <Readout testID="quality-readout" picked={sel != null ? repPointText(k.points[sel]) : null} hint="Tap a dot to see that session" lines={1} />
      <ChartFrame testID={`quality-chart-${k.key}`} label={qualitySpoken(k)} height={H}
        overlay={(w) => (
          <Pressable testID="quality-points" accessibilityLabel="Pick a session" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
            onPress={(e) => {
              const i = nearestPoint(at, (e.nativeEvent.locationX - X0) / (w - LEFT - 16));
              setPicked(sel === i ? null : i);
            }} />
        )}>
        {(w) => {
          const x = (i: number) => X0 + at[i] * (w - LEFT - 16);
          const py = (s: number) => 24 + ((s - plo) / (phi - plo)) * 36;          // quicker higher
          const hy = (b: number) => 96 + ((hhi - b) / (hhi - hlo)) * 36;          // higher HR higher
          const dim = (i: number) => (sel != null && sel !== i ? DIM : 1);
          return (
            <>
              {sel != null ? <Bar testID="quality-picked" x={x(sel) - 8} y={18} width={16} height={120} kind="band" /> : null}
              <AxisText x={LEFT} y={10} anchor="start">{`Rep pace ${paceUnit()}`}</AxisText>
              <Gridlines ys={[py(plo), py(phi)]} x0={LEFT} x1={w} />
              <AxisText x={0} y={py(plo) + 4} anchor="start">{mmss(paceSeconds(plo))}</AxisText>
              <AxisText x={0} y={py(phi) + 4} anchor="start">{mmss(paceSeconds(phi))}</AxisText>
              {paces.map((p, i) => <G key={`p${i}`} opacity={dim(i)}><Dot x={x(i)} y={py(p)} r={4} /></G>)}
              <AxisText x={LEFT} y={82} anchor="start">Rep HR bpm</AxisText>
              <Gridlines ys={[hy(hhi), hy(hlo)]} x0={LEFT} x1={w} />
              <AxisText x={0} y={hy(hhi) + 4} anchor="start">{String(hhi)}</AxisText>
              <AxisText x={0} y={hy(hlo) + 4} anchor="start">{String(hlo)}</AxisText>
              {hrs.map((b, i) => <G key={`h${i}`} opacity={dim(i)}><Dot x={x(i)} y={hy(b)} r={4} kind="hollow" /></G>)}
              <AxisText x={LEFT + 8} y={H - 4} anchor="start">{shortDate(k.points[0].date)}</AxisText>
              <AxisText x={w - 8} y={H - 4} anchor="end">{shortDate(k.points[k.points.length - 1].date)}</AxisText>
            </>
          );
        }}
      </ChartFrame>
    </View>
  );
}

/** Each week a bar, its column the tap target as on Weekly volume: its km on top of it, the week in words above the chart. */
export function LongChart({ l }: { l: LongFitness }) {
  useUnits();
  const [picked, setPicked] = useState<string | null>(null);
  const sel = l.weeks.find((w) => longKey(w) === picked) ?? null;
  const per = perUnit();  // the figures are km underneath; the bars and gridlines read the runner's unit
  const max = Math.max(...l.weeks.map((w) => longBar(w)?.km ?? 0), l.peak?.high ?? 0, 1) / per;
  const top = chartTop(max);
  // The axis's name on top, then room for the picked bar's km; under the bars the weeks, then what they are.
  const H = 172, BASE = H - 38, TOP = 34, X0 = 24;
  const n = l.weeks.length;
  const ticks = longTicks(l), axes = longAxes(l);
  return (
    <View style={{ gap: 8 }}>
      <Readout testID="long-readout" picked={sel ? longWeekText(l, sel) : null} hint="Tap a bar to see that week" />
      <ChartFrame testID="long-chart" label={longSpoken(l)} height={H}
        overlay={(w) => (
          <Pressable testID="long-weeks" accessibilityLabel="Pick a week" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
            onPress={(e) => {
              const week = l.weeks[Math.floor((e.nativeEvent.locationX - X0) / ((w - X0) / n))];
              if (week) setPicked(picked === longKey(week) ? null : longKey(week));
            }} />
        )}>
        {(w) => {
          const slot = (w - X0) / n;
          const bar = Math.max(3, Math.min(14, slot * 0.6));
          const cx = (wn: number) => X0 + (wn - 1) * slot + slot / 2;
          const yu = (value: number) => BASE - (value / top) * (BASE - TOP);
          const y = (km: number) => yu(km / per);
          return (
            <>
              <AxisText x={0} y={10} anchor="start">{axes.y}</AxisText>
              {l.peak ? <Bar x={cx(l.peak.from) - slot / 2} y={y(l.peak.high)} width={(l.peak.to - l.peak.from + 1) * slot} height={y(l.peak.low) - y(l.peak.high)} kind="band" /> : null}
              <Gridlines ys={gridSteps(max).map(yu)} x0={X0} x1={w} />
              {gridSteps(max).map((g) => <AxisText key={g} x={0} y={yu(g) + 4} anchor="start">{String(g)}</AxisText>)}
              {l.weeks.map((wk) => {
                const b = longBar(wk), on = wk === sel;
                return (
                  <G key={wk.n} opacity={sel && !on ? DIM : 1}>
                    {on ? <Bar x={cx(wk.n) - slot / 2} y={TOP - 18} width={slot} height={BASE - TOP + 18} kind="band" /> : null}
                    {b ? <Bar testID={`long-bar-${wk.n}`} x={cx(wk.n) - bar / 2} y={y(b.km)} width={bar} height={BASE - y(b.km)}
                      kind={b.race ? (b.run ? 'race' : 'raceAhead') : b.run ? 'done' : 'planned'} /> : null}
                    {on && b ? <AxisText x={Math.min(cx(wk.n), w - 14)} y={y(b.km) - 5} tone="text">{km1(distance(b.km))}</AxisText> : null}
                  </G>
                );
              })}
              {ticks.map((t) => {
                const first = l.byDate && t.n === 1, last = l.byDate && t.n === n;
                return <AxisText key={t.n} x={first ? X0 : last ? w : Math.min(cx(t.n), w - 8)} y={BASE + 16} anchor={first ? 'start' : last ? 'end' : 'middle'}>{t.label}</AxisText>;
              })}
              <AxisText x={X0 + (w - X0) / 2} y={H - 4}>{axes.x}</AxisText>
            </>
          );
        }}
      </ChartFrame>
    </View>
  );
}

/** A legend row: decoration for a screen reader (each chart's label says it). */
export function ChartKey({ items }: { items: { shape: 'dot' | 'ring' | 'done' | 'planned' | 'race' | 'band'; word: string }[] }) {
  const { colors, derived } = useTheme();
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 6 }}>
      {items.map((it) => (
        <View key={it.word} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
          <View style={it.shape === 'dot' ? { width: 9, height: 9, borderRadius: 5, backgroundColor: colors.text }
            : it.shape === 'ring' ? { width: 9, height: 9, borderRadius: 5, borderWidth: 1.5, borderColor: colors.text }
              : it.shape === 'done' ? { width: 10, height: 10, borderRadius: 2, backgroundColor: colors.text }
                : it.shape === 'planned' ? { width: 10, height: 10, borderRadius: 2, borderWidth: 1.5, borderColor: colors.muted }
                  : it.shape === 'race' ? { width: 10, height: 10, borderRadius: 2, borderWidth: 1.5, borderColor: colors.redText }
                    : { width: 10, height: 10, borderRadius: 2, backgroundColor: derived.band }} />
          <Text variant="t12" tone="text2">{it.word}</Text>
        </View>
      ))}
    </View>
  );
}
