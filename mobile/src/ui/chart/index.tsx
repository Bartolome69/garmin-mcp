// Chart primitives (design brief, react-native-svg): gridlines in line, axis text 12 muted, data in the
// text colour, the current point (the "now" dot, the "this week so far" bar) in the accent. Only these
// draw charts. Every chart is one image for a screen reader, named by a sentence that states its
// numbers (the caller builds it with a spoken() helper next to its model; ChartFrame refuses none).
import { useState, type ReactNode } from 'react';
import { View, type LayoutChangeEvent } from 'react-native';
import Svg, { Circle, Line, Rect } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import { type as scale } from '../../theme/calm';
import { unitText } from '../../domain/units';
import { useUnits } from '../useUnits';
import { SvgText } from '../SvgText';

/** The width a chart is drawn at before its first layout (and in tests, where nothing lays out). */
export const CHART_FALLBACK_WIDTH = 318;

/**
 * The frame every chart is drawn in: one accessible image, labelled with its numbers, as wide as its
 * column (measured), at a fixed height. Children get the width to draw at.
 */
export function ChartFrame({ label, height, width, children, overlay, testID }: {
  /** The numbers in words ("Weekly km: 12 weeks, 30 to 60 km, this week 19 so far of 60 planned"). */
  label: string;
  height: number;
  /** A fixed width; leave out to fill the column. */
  width?: number;
  children: (width: number) => ReactNode;
  /** Touch targets laid over the drawing (absolutely placed, at the same width); the chart stays one image to a screen reader. */
  overlay?: (width: number) => ReactNode;
  testID?: string;
}) {
  if (!label.trim()) throw new Error('ChartFrame needs a label that states the numbers');
  useUnits();
  const [measured, setMeasured] = useState<number | null>(null);
  const w = width ?? measured ?? CHART_FALLBACK_WIDTH;
  const onLayout = width ? undefined : (e: LayoutChangeEvent) => {
    const next = Math.round(e.nativeEvent.layout.width);
    if (next > 0 && next !== measured) setMeasured(next);
  };
  return (
    <View testID={testID} accessible accessibilityRole="image" accessibilityLabel={unitText(label)} onLayout={onLayout}
      style={{ width: width ?? '100%', height }}>
      <Svg width={w} height={height} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        {children(w)}
      </Svg>
      {overlay ? overlay(w) : null}
    </View>
  );
}

/** Horizontal gridlines at the given y positions, in the line colour, across [x0, x1]. */
export function Gridlines({ ys, x0 = 0, x1, dashed = false }: { ys: number[]; x0?: number; x1: number; dashed?: boolean }) {
  const { colors } = useTheme();
  return (
    <>
      {ys.map((y) => (
        <Line key={y} x1={x0} x2={x1} y1={y} y2={y} stroke={colors.line} strokeWidth={1} strokeDasharray={dashed ? '4 4' : undefined} />
      ))}
    </>
  );
}

/** Axis text: 12, weight 500, muted, the system sans (SvgText), tabular figures. */
export function AxisText({ x, y, children, anchor = 'middle', tone = 'muted' }: {
  x: number; y: number; children: string; anchor?: 'start' | 'middle' | 'end'; tone?: 'muted' | 'text' | 'text2' | 'warn';
}) {
  const { colors } = useTheme();
  return (
    <SvgText x={x} y={y} fill={colors[tone]} fontSize={scale.t12.fontSize} fontWeight={scale.t12.fontWeight} textAnchor={anchor}
      fontFeatureSettings="tnum">{children}</SvgText>
  );
}

/** A data point: filled text, hollow (a ring in text), or the accent "now" dot. */
export function Dot({ x, y, r = 4, kind = 'done' }: { x: number; y: number; r?: number; kind?: 'done' | 'hollow' | 'now' }) {
  const { colors } = useTheme();
  if (kind === 'hollow') return <Circle cx={x} cy={y} r={r} fill={colors.surface} stroke={colors.text} strokeWidth={1.5} />;
  return <Circle cx={x} cy={y} r={r} fill={kind === 'now' ? colors.redText : colors.text} />;
}

/**
 * A bar from its top (y) down height: done is filled text, planned a 1.5 pt muted outline (drawn inside its
 * box), now the accent ("this week so far"), band the quiet shade behind the current week.
 */
export function Bar({ x, y, width, height, kind = 'done', radius = 2, testID }: {
  x: number; y: number; width: number; height: number; kind?: 'done' | 'planned' | 'now' | 'band'; radius?: number;
  /** Optional: lets a test find one bar. */
  testID?: string;
}) {
  const { colors, derived } = useTheme();
  const h = Math.max(0, height);
  if (kind === 'planned') {
    const s = 1.5;
    return <Rect testID={testID} x={x + s / 2} y={y + s / 2} width={Math.max(0, width - s)} height={Math.max(0, h - s)} rx={radius}
      fill="none" stroke={colors.muted} strokeWidth={s} />;
  }
  const fill = kind === 'now' ? colors.redText : kind === 'band' ? derived.band : colors.text;
  return <Rect testID={testID} x={x} y={y} width={Math.max(0, width)} height={h} rx={kind === 'band' ? 0 : radius} fill={fill} />;
}

/** Nice gridline values for a maximum: steps of 10, 20, 30 or 50 so there are two or three lines (30 / 60 / 90 km). */
export function gridSteps(max: number): number[] {
  if (!(max > 0)) return [];
  const step = gridStep(max);
  const out: number[] = [];
  for (let v = step; v <= max + 1e-9; v += step) out.push(v);
  return out;
}

const gridStep = (max: number) => [5, 10, 20, 30, 50, 100].find((s) => max / s <= 3.2) ?? Math.ceil(max / 3 / 100) * 100;

/** The value a chart's top edge stands for: the maximum, with a little room above (never below the highest gridline). */
export function chartTop(max: number): number {
  if (!(max > 0)) return 1;
  return Math.max(max * 1.08, gridSteps(max).slice(-1)[0] ?? 0);
}
