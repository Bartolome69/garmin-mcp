// "Planned and run": one bar per rep against the target band (design brief). The band is the target
// range, shaded, with dashed edges and its two paces at the left; each rep is a bar whose top is the
// pace it was run at (quicker is taller), green inside its target, amber off it (never red), with the
// pace above it and "Rep N" below. The paces and the band's edges are the server's (the reps' seconds
// and Band lo/hi); this only places them. One image for a screen reader, named by the server's caption
// that lists the rep paces; the step table under it carries each step.
import { G, Line, Rect } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, ChartFrame } from '../../ui/chart';
import { paceOf, type Chart, type Part } from './model';

/** Height of the drawing, and the room above the bars (the pace labels) and below them (the rep names). */
export const CHART_HEIGHT = 150;
const TOP = 20, BASE = 128, AXIS = 34;
// A pace label needs a slot this wide, a rep name a bit more.
const PACE_AT = 30, NAME_AT = 40;
const BAR_MAX = 36;

/** The reps the chart draws: the work parts with a pace. */
export const repsOf = (chart: Chart): Part[] => (chart.parts ?? []).filter((p) => p.k === 'work' && Number.isFinite(p.p));

/** What a screen reader hears: the server's caption, or the rep paces and the target in words. */
export function chartWords(chart: Chart): string {
  if (chart.caption?.trim()) return chart.caption;
  const reps = repsOf(chart);
  const band = chart.band?.kind === 'pace' ? `, target ${chart.band.text.replace('–', ' to ')}` : '';
  return `Rep paces${band}: ${reps.map((r) => r.pace ?? paceOf(r.p)).join(', ')}.`;
}

/**
 * Where a pace sits, top to bottom: the band's quicker edge at a fixed height and its slower edge 44
 * below (as drawn in the brief), a pace outside it further out, kept inside the frame.
 */
export function paceScale(lo: number, hi: number) {
  const top = 44, bottom = 88;
  const per = (bottom - top) / Math.max(1, hi - lo);
  return (pace: number) => Math.min(BASE - 8, Math.max(TOP, top + (pace - lo) * per));
}

export function PlannedChart({ chart }: { chart: Chart }) {
  const { colors, derived } = useTheme();
  const reps = repsOf(chart);
  const band = chart.band?.kind === 'pace' && Number.isFinite(chart.band.lo) && Number.isFinite(chart.band.hi) ? chart.band : null;
  if (!reps.length) return null;
  const lo = band?.lo ?? Math.min(...reps.map((r) => r.p));
  const hi = band?.hi ?? Math.max(...reps.map((r) => r.p));
  const y = paceScale(lo, hi);
  return (
    <ChartFrame testID="planned-chart" label={chartWords(chart)} height={CHART_HEIGHT}>
      {(width) => {
        const x0 = band ? AXIS : 0;
        const slot = (width - x0) / reps.length;
        const bar = Math.min(BAR_MAX, slot * 0.5);
        return (
          <>
            {band ? (
              <G>
                <Rect x={x0} y={y(lo)} width={width - x0} height={y(hi) - y(lo)} fill={derived.band} />
                <Line x1={x0} x2={width} y1={y(lo)} y2={y(lo)} stroke={colors.muted} strokeDasharray="3 3" />
                <Line x1={x0} x2={width} y1={y(hi)} y2={y(hi)} stroke={colors.muted} strokeDasharray="3 3" />
                <AxisText x={x0 - 6} y={y(lo) + 4} anchor="end">{paceOf(lo)}</AxisText>
                <AxisText x={x0 - 6} y={y(hi) + 4} anchor="end">{paceOf(hi)}</AxisText>
              </G>
            ) : null}
            {reps.map((r, i) => {
              const mid = x0 + slot * (i + 0.5);
              const top = y(r.p);
              return (
                <G key={i}>
                  <Rect x={mid - bar / 2} y={top} width={bar} height={BASE - top} rx={4}
                    fill={r.on === false ? colors.warn : r.on ? colors.good : colors.muted} />
                  {slot >= PACE_AT && r.pace ? <AxisText x={mid} y={top - 5} tone="text">{r.pace}</AxisText> : null}
                  {slot >= NAME_AT && r.label ? <AxisText x={mid} y={BASE + 17}>{r.label}</AxisText> : null}
                </G>
              );
            })}
          </>
        );
      }}
    </ChartFrame>
  );
}
