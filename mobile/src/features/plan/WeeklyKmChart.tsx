// Plan · Block's weekly km chart (react-native-svg, no animation): a bar for every week 1..M of the
// plan model. Planned km is a muted outline, km run fills it in the text colour, and this week is
// shaded with its "so far" bar in the accent. A "was planned" tick marks a week that changed (typed
// optional, only when the server sends it), a flag stands over the race week (and any other race the
// server names), a dot over the peak week. Under the bars, the phase strip (a phase's full name where it
// fits, else its initial where that fits, else nothing; never cut) and the week numbers. Each strip segment
// is also its own element for a screen reader, named with the phase's full name and weeks.
//
// Touch: the whole chart is one target; a tap picks the nearest week (the bars are narrower than
// 44 pt). A screen reader gets one adjustable element named by the chart's numbers, swiped up or down
// a week at a time, and the phases accordion under it as the list.
import { useState, type ReactNode } from 'react';
import { Pressable, View, type AccessibilityActionEvent, type GestureResponderEvent, type LayoutChangeEvent } from 'react-native';
import Svg, { G, Line, Path, Rect } from 'react-native-svg';

import { perUnit } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, chartTop, CHART_FALLBACK_WIDTH, Dot, Gridlines, gridSteps } from '../../ui/chart';
import { Text } from '../../ui/Text';
import { CHART, CHART_HEIGHT, labelWidth, stripLabel, stripSegments, stripSpoken, xLabels, type BlockWeek, type RaceFlag } from './blockModel';
import type { PlanModel } from './planModel';

export type KmChartLayout = {
  width: number;
  slot: number;
  x0: number;
  /** One per week 1..M: the bar's left edge and width. */
  bars: { n: number; x: number; w: number }[];
  y: (km: number) => number;
  /** The same height for a figure already in the runner's unit (a gridline's value). */
  yu: (value: number) => number;
  base: number;
  grid: number[];
  labels: number[];
  /** label: what is drawn (the full name, its initial, or nothing); spoken: the full name and weeks, always. */
  strip: { key: string; label: string | null; spoken: string; x: number; w: number; index: number }[];
};

/** Where everything sits on a chart `width` points wide: pure, so its invariants are tested without a renderer. */
export function kmChartLayout(model: PlanModel, weeks: BlockWeek[], width: number): KmChartLayout {
  const M = Math.max(1, model.weeks);
  const x0 = CHART.yAxis;
  const slot = Math.max(1, (width - x0 - 2) / M);
  const w = Math.max(2, slot * CHART.bar);
  const bars = Array.from({ length: M }, (_, i) => ({ n: i + 1, x: x0 + slot * i + (slot - w) / 2, w }));
  // Drawn in the runner's unit: the bars are km underneath and the gridlines say 10, 20, 30 of whichever they read.
  const per = perUnit();
  const max = Math.max(1, ...weeks.flatMap((k) => [k.km ?? 0, k.run ?? 0, k.plannedWas ?? 0])) / per;
  const top = chartTop(max);
  const base = CHART.flags + CHART.bars;
  const yu = (value: number) => base - (Math.max(0, value) / top) * CHART.bars;
  const y = (km: number) => yu(km / per);
  const strip = stripSegments(model).map((s) => {
    const sx = x0 + slot * (s.from - 1) + 0.5;
    const sw = Math.max(0, slot * (s.to - s.from + 1) - 1);
    return { key: s.key, label: stripLabel(s.label, sw), spoken: stripSpoken(s), x: sx, w: sw, index: s.index };
  });
  return { width, slot, x0, bars, y, yu, base, grid: gridSteps(max).filter((v) => v <= top), labels: xLabels(M, slot), strip };
}

const flagPath = (x: number, top: number) => `M ${x} ${top} L ${x} ${top + 18} M ${x} ${top} L ${x + 8} ${top} L ${x + 6} ${top + 3} L ${x + 8} ${top + 6} L ${x} ${top + 6}`;

/** The x span a flag's glyph (pole and pennant, stroke included) takes up, with `cx` its pole. */
export const flagGlyph = (cx: number): [number, number] => [cx - 1, cx + 9];

/** Where each flag's name goes: beside its pole, towards the middle (or else the other side), and only where the
 *  whole name fits on the chart clear of every other name and every other flag's glyph (pole and pennant). A name
 *  that fits nowhere is left out, never cut: its flag stays, and the chart's label says the race in words. */
export function flagLabels(flags: RaceFlag[], layout: Pick<KmChartLayout, 'bars' | 'width'>): { week: number; x: number; anchor: 'start' | 'end'; label: string }[] {
  const GAP = 6;
  const poles = flags.map((f) => layout.bars[f.week - 1]).map((b) => (b ? b.x + b.w / 2 : null));
  const out: { week: number; x: number; anchor: 'start' | 'end'; label: string; from: number; to: number }[] = [];
  const order = flags.map((f, i) => ({ f, i })).sort((a, b) => Number(b.f.goal) - Number(a.f.goal));
  for (const { f, i } of order) {
    const cx = poles[i];
    if (cx == null) continue;
    const tw = labelWidth(f.label);
    const glyphs = poles.filter((p, j): p is number => j !== i && p != null).map(flagGlyph);
    const sides: ('end' | 'start')[] = cx > layout.width / 2 ? ['end', 'start'] : ['start', 'end'];
    for (const anchor of sides) {
      const x = anchor === 'end' ? cx - 3 : cx + 10;
      const from = anchor === 'end' ? x - tw : x, to = anchor === 'end' ? x : x + tw;
      if (from < 0 || to > layout.width) continue;
      if (out.some((o) => from < o.to + GAP && to > o.from - GAP)) continue;
      if (glyphs.some(([g0, g1]) => from < g1 + GAP / 2 && to > g0 - GAP / 2)) continue;
      out.push({ week: f.week, x, anchor, label: f.label, from, to });
      break;
    }
  }
  return out.map(({ week, x, anchor, label }) => ({ week, x, anchor, label }));
}

export function WeeklyKmChart({ model, weeks, flags, selected, onSelect, label, value, testID = 'block-timeline' }: {
  model: PlanModel;
  weeks: BlockWeek[];
  flags: RaceFlag[];
  /** The week the panel under the chart shows. */
  selected: number;
  onSelect: (n: number) => void;
  /** The chart's numbers in words. */
  label: string;
  /** The selected week in words (the adjustable element's value). */
  value: string;
  testID?: string;
}) {
  useUnits();  // redraws in miles when the server says the runner reads them (the layout reads the unit)
  const { colors, derived } = useTheme();
  const [measured, setMeasured] = useState<number | null>(null);
  const width = measured ?? CHART_FALLBACK_WIDTH;
  const L = kmChartLayout(model, weeks, width);
  const onLayout = (e: LayoutChangeEvent) => {
    const next = Math.round(e.nativeEvent.layout.width);
    if (next > 0 && next !== measured) setMeasured(next);
  };
  const clamp = (n: number) => Math.max(1, Math.min(model.weeks, n));
  const pick = (e: GestureResponderEvent) => onSelect(clamp(Math.floor((e.nativeEvent.locationX - L.x0) / L.slot) + 1));
  const onAction = (e: AccessibilityActionEvent) => {
    if (e.nativeEvent.actionName === 'increment') onSelect(clamp(selected + 1));
    if (e.nativeEvent.actionName === 'decrement') onSelect(clamp(selected - 1));
  };
  const stripTop = L.base + CHART.gap;
  const labelled = flagLabels(flags, L);
  const anyRun = weeks.some((w) => w.run != null);
  const anyWas = weeks.some((w) => w.plannedWas != null);
  const anyPlanned = weeks.some((w) => w.km != null);
  const now = weeks.find((w) => w.current);
  return (
    <View style={{ gap: 12 }}>
      <Pressable testID={testID} onPress={pick} onLayout={onLayout}
        accessible accessibilityRole="adjustable" accessibilityLabel={label} accessibilityValue={{ text: value }}
        accessibilityHint="Swipe up or down to move a week"
        accessibilityActions={[{ name: 'increment' }, { name: 'decrement' }]} onAccessibilityAction={onAction}
        style={{ width: '100%', height: CHART_HEIGHT }}>
        <Svg width={width} height={CHART_HEIGHT} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
          <Gridlines ys={L.grid.map(L.yu)} x0={L.x0} x1={width - 2} />
          {L.grid.map((v) => <AxisText key={`g${v}`} x={L.x0 - 4} y={L.yu(v) + 4} anchor="end">{`${v}`}</AxisText>)}
          {now ? <Bar kind="band" x={L.bars[now.n - 1].x - (L.slot - L.bars[now.n - 1].w) / 2} y={CHART.flags - 4} width={L.slot} height={CHART.bars + 4} /> : null}
          {weeks.map((w) => {
            const b = L.bars[w.n - 1];
            if (!b) return null;
            return (
              <G key={w.n}>
                {w.km != null ? <Bar kind="planned" x={b.x} y={L.y(w.km)} width={b.w} height={L.base - L.y(w.km)} /> : null}
                {w.run != null && w.run > 0 ? <Bar kind={w.current ? 'now' : 'done'} x={b.x} y={L.y(w.run)} width={b.w} height={L.base - L.y(w.run)} /> : null}
                {w.plannedWas != null ? <Line x1={b.x - 2} x2={b.x + b.w + 2} y1={L.y(w.plannedWas)} y2={L.y(w.plannedWas)} stroke={colors.text} strokeWidth={2} /> : null}
                {w.peak && w.km != null ? <Dot x={b.x + b.w / 2} y={L.y(w.km) - 6} r={2.5} /> : null}
              </G>
            );
          })}
          {/* The selected week: a white underline under its bar (selection is never colour alone, never the accent). */}
          {L.bars[selected - 1] ? <Line x1={L.bars[selected - 1].x - 1} x2={L.bars[selected - 1].x + L.bars[selected - 1].w + 1} y1={L.base + 3} y2={L.base + 3} stroke={colors.text} strokeWidth={2} /> : null}
          {flags.map((f) => {
            const b = L.bars[f.week - 1];
            return b ? <Path key={`f${f.week}`} d={flagPath(b.x + b.w / 2, 3)} stroke={colors.text} strokeWidth={1.5} fill="none" /> : null;
          })}
          {labelled.map((f) => <AxisText key={`fl${f.week}`} x={f.x} y={12} anchor={f.anchor} tone="text2">{f.label}</AxisText>)}
          {L.strip.map((s) => (
            <G key={s.key}>
              <Rect x={s.x} y={stripTop} width={s.w} height={CHART.strip} fill={colors.line} />
              {s.index % 2 ? <Rect x={s.x} y={stripTop} width={s.w} height={CHART.strip} fill={derived.band} /> : null}
              {s.label ? <AxisText x={s.x + s.w / 2} y={stripTop + 12} tone="text2">{s.label}</AxisText> : null}
            </G>
          ))}
          {L.labels.map((n) => <AxisText key={`x${n}`} x={L.bars[n - 1].x + L.bars[n - 1].w / 2} y={stripTop + CHART.strip + 15}>{`${n}`}</AxisText>)}
        </Svg>
      </Pressable>
      {/* Each strip segment for a screen reader: its full name and weeks, whatever fits on it. Over the strip, touch-through
          (a tap still picks the week under it). */}
      {L.strip.map((s) => (
        <View key={`a11y-${s.key}`} testID={`strip-${s.key}`} pointerEvents="none" accessible accessibilityRole="text" accessibilityLabel={s.spoken}
          style={{ position: 'absolute', left: s.x, top: stripTop, width: s.w, height: CHART.strip }} />
      ))}
      <View testID="block-legend" importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
        style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 12, rowGap: 8 }}>
        {anyRun ? <Key label="Run"><View style={{ width: 10, height: 8, borderRadius: 2, backgroundColor: colors.text }} /></Key> : null}
        {anyPlanned ? <Key label="Planned"><View style={{ width: 10, height: 8, borderRadius: 2, borderWidth: 1.5, borderColor: colors.muted }} /></Key> : null}
        {anyWas ? <Key label="Was planned"><View style={{ width: 12, height: 2, backgroundColor: colors.text }} /></Key> : null}
        {now ? <Key label="This week"><View style={{ width: 10, height: 10, borderRadius: 2, backgroundColor: derived.band }} /></Key> : null}
      </View>
    </View>
  );
}

function Key({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
      {children}
      <Text variant="t12" tone="muted">{label}</Text>
    </View>
  );
}
