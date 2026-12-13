// Fitness's three charts (design brief), one per tab, drawn only with the shared chart primitives:
//   - Easy: easy pace at a fixed heart rate, week by week (quicker is higher), the latest point in the accent;
//   - Quality: rep pace (filled dots, quicker higher) over rep heart rate (hollow dots), one kind at a time;
//   - Long runs: the longest run each plan week (filled) against the plan (outlined), the peak weeks shaded.
// Each is one image for a screen reader, labelled with its numbers.
import { View } from 'react-native';
import { G, Line, Polyline, Rect } from 'react-native-svg';

import { mmss } from '../../domain/format';
import { paceSeconds, paceUnit, perUnit, unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, ChartFrame, chartTop, Dot, Gridlines, gridSteps } from '../../ui/chart';
import { Text } from '../../ui/Text';
import { EASY_SHARE_TARGET, easyShareSpoken, easySpoken, longSpoken, peakKmWords, qualitySpoken, type EasyFitness, type LongFitness, type QualityKind } from './model';
import { shortDate } from '../../domain/format';

const LEFT = 40;

/** Two pace gridlines on 10-second steps that hold every point, the quicker first. */
export function paceGrid(paces: number[]): [number, number] {
  const lo = Math.floor(Math.min(...paces) / 10) * 10;
  const hi = Math.ceil(Math.max(...paces) / 10) * 10;
  return [lo, hi === lo ? lo + 10 : hi];
}

export function EasyChart({ e }: { e: EasyFitness }) {
  const { colors } = useTheme();
  const paces = e.points.map((p) => p.paceSeconds);
  const [lo, hi] = paceGrid(paces);
  const H = 110, TOP = 14, BOTTOM = 76;
  return (
    <ChartFrame testID="easy-chart" label={easySpoken(e)} height={H}>
      {(w) => {
        const x = (i: number) => LEFT + (i / Math.max(1, e.points.length - 1)) * (w - LEFT - 8);
        const y = (s: number) => TOP + ((s - lo) / (hi - lo)) * (BOTTOM - TOP);   // quicker (smaller) is higher
        const last = e.points.length - 1;
        return (
          <>
            <Gridlines ys={[y(lo), y(hi)]} x0={LEFT} x1={w} />
            <AxisText x={0} y={y(lo) + 4} anchor="start">{mmss(paceSeconds(lo))}</AxisText>
            <AxisText x={0} y={y(hi) + 4} anchor="start">{mmss(paceSeconds(hi))}</AxisText>
            <Polyline points={paces.map((p, i) => `${x(i)},${y(p)}`).join(' ')} fill="none" stroke={colors.text} strokeWidth={2} strokeLinejoin="round" />
            <Dot x={x(last)} y={y(paces[last])} r={5} kind="now" />
            <AxisText x={LEFT} y={H - 4} anchor="start">{shortDate(e.points[0].date)}</AxisText>
            <AxisText x={w} y={H - 4} anchor="end">This week</AxisText>
          </>
        );
      }}
    </ChartFrame>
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

export function QualityChart({ k }: { k: QualityKind }) {
  useUnits();
  const paces = k.points.map((p) => p.paceSeconds);
  const hrs = k.points.map((p) => p.hr);
  const [plo, phi] = paceGrid(paces);
  const hlo = Math.floor(Math.min(...hrs) / 5) * 5, hhi = Math.max(hlo + 5, Math.ceil(Math.max(...hrs) / 5) * 5);
  const H = 170;
  return (
    <ChartFrame testID={`quality-chart-${k.key}`} label={qualitySpoken(k)} height={H}>
      {(w) => {
        const x = (i: number) => LEFT + 8 + (i / Math.max(1, k.points.length - 1)) * (w - LEFT - 16);
        const py = (s: number) => 24 + ((s - plo) / (phi - plo)) * 36;          // quicker higher
        const hy = (b: number) => 96 + ((hhi - b) / (hhi - hlo)) * 36;          // higher HR higher
        return (
          <>
            <AxisText x={LEFT} y={10} anchor="start">{`Rep pace ${paceUnit()}`}</AxisText>
            <Gridlines ys={[py(plo), py(phi)]} x0={LEFT} x1={w} />
            <AxisText x={0} y={py(plo) + 4} anchor="start">{mmss(paceSeconds(plo))}</AxisText>
            <AxisText x={0} y={py(phi) + 4} anchor="start">{mmss(paceSeconds(phi))}</AxisText>
            {paces.map((p, i) => <Dot key={`p${i}`} x={x(i)} y={py(p)} r={4} />)}
            <AxisText x={LEFT} y={82} anchor="start">Rep HR bpm</AxisText>
            <Gridlines ys={[hy(hhi), hy(hlo)]} x0={LEFT} x1={w} />
            <AxisText x={0} y={hy(hhi) + 4} anchor="start">{String(hhi)}</AxisText>
            <AxisText x={0} y={hy(hlo) + 4} anchor="start">{String(hlo)}</AxisText>
            {hrs.map((b, i) => <Dot key={`h${i}`} x={x(i)} y={hy(b)} r={4} kind="hollow" />)}
            <AxisText x={LEFT + 8} y={H - 4} anchor="start">{shortDate(k.points[0].date)}</AxisText>
            <AxisText x={w - 8} y={H - 4} anchor="end">{shortDate(k.points[k.points.length - 1].date)}</AxisText>
          </>
        );
      }}
    </ChartFrame>
  );
}

export function LongChart({ l }: { l: LongFitness }) {
  useUnits();
  const per = perUnit();  // the figures are km underneath; the bars and gridlines read the runner's unit
  const max = Math.max(...l.weeks.map((w) => Math.max(w.km ?? 0, w.plannedKm ?? 0)), l.peak?.high ?? 0, 1) / per;
  const top = chartTop(max);
  const H = 130, BASE = H - 20, TOP = 18;
  const n = l.weeks.length;
  const ticks = l.weeks.filter((w) => w.n === 1 || w.n % 5 === 0 || w.n === n).map((w) => w.n);
  return (
    <ChartFrame testID="long-chart" label={longSpoken(l)} height={H}>
      {(w) => {
        const slot = (w - 24) / n;
        const bar = Math.max(3, Math.min(14, slot * 0.6));
        const cx = (wn: number) => 24 + (wn - 1) * slot + slot / 2;
        const yu = (value: number) => BASE - (value / top) * (BASE - TOP);
        const y = (km: number) => yu(km / per);
        return (
          <>
            {l.peak ? (
              <>
                <Bar x={cx(l.peak.from) - slot / 2} y={y(l.peak.high)} width={(l.peak.to - l.peak.from + 1) * slot} height={y(l.peak.low) - y(l.peak.high)} kind="band" />
                <AxisText x={w} y={10} anchor="end">{unitText(`peak ${peakKmWords(l.peak)}`)}</AxisText>
              </>
            ) : null}
            <Gridlines ys={gridSteps(max).map(yu)} x0={24} x1={w} />
            {gridSteps(max).map((g) => <AxisText key={g} x={0} y={yu(g) + 4} anchor="start">{String(g)}</AxisText>)}
            {l.weeks.map((wk) => (
              <G key={wk.n}>
                {wk.km != null ? <Bar x={cx(wk.n) - bar / 2} y={y(wk.km)} width={bar} height={BASE - y(wk.km)} />
                  : wk.plannedKm != null ? <Bar x={cx(wk.n) - bar / 2} y={y(wk.plannedKm)} width={bar} height={BASE - y(wk.plannedKm)} kind="planned" /> : null}
              </G>
            ))}
            {ticks.map((t) => <AxisText key={t} x={cx(t)} y={H - 4}>{String(t)}</AxisText>)}
          </>
        );
      }}
    </ChartFrame>
  );
}

/** A legend row: decoration for a screen reader (each chart's label says it). */
export function ChartKey({ items }: { items: { shape: 'dot' | 'ring' | 'done' | 'planned' | 'band'; word: string }[] }) {
  const { colors, derived } = useTheme();
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 6 }}>
      {items.map((it) => (
        <View key={it.word} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
          <View style={it.shape === 'dot' ? { width: 9, height: 9, borderRadius: 5, backgroundColor: colors.text }
            : it.shape === 'ring' ? { width: 9, height: 9, borderRadius: 5, borderWidth: 1.5, borderColor: colors.text }
              : it.shape === 'done' ? { width: 10, height: 10, borderRadius: 2, backgroundColor: colors.text }
                : it.shape === 'planned' ? { width: 10, height: 10, borderRadius: 2, borderWidth: 1.5, borderColor: colors.muted }
                  : { width: 10, height: 10, borderRadius: 2, backgroundColor: derived.band }} />
          <Text variant="t12" tone="text2">{it.word}</Text>
        </View>
      ))}
    </View>
  );
}
