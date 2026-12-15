// "Planned and run": one bar per rep against the target band. The band is the target range, shaded, with
// dashed edges and its two paces at the left; each rep is a bar in the session colour (Quality orange, never
// coloured by status: green reads as Easy) whose top is the pace it was run at (quicker is taller), with the
// pace above it (amber when short of target), a 16 pt status mark above that (green ✓ in target, amber ! short
// of target) and "Rep N" below. The paces and the band's edges are the server's (the reps' seconds
// and Band lo/hi); this only places them. One image for a screen reader, named by the server's caption
// that lists the rep paces; the step table under it carries each step.
import { Circle, G, Line, Path, Rect } from 'react-native-svg';

import { sessionType } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, ChartFrame } from '../../ui/chart';
import { paceOf, type Chart, type Part } from './model';

/** Height of the drawing, and the room above the bars (the pace labels) and below them (the rep names). */
export const CHART_HEIGHT = 174;
/** Room above the highest bar: the pace label and the status mark over it. */
const TOP = 44, BASE = 152, AXIS = 34;
const MARK_R = 8;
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

/** Each rep's status in words, as its mark says it: "Rep 4, short of target". */
export function markWords(chart: Chart): string {
  return repsOf(chart).filter((r) => r.on != null)
    .map((r, i) => `${r.label ?? `Rep ${i + 1}`}, ${r.on ? 'in target' : 'short of target'}`).join('. ');
}

/** What the whole chart says: the paces, then each rep's mark. */
export function chartLabel(chart: Chart): string {
  const marks = markWords(chart);
  return marks ? `${chartWords(chart)} ${marks}.` : chartWords(chart);
}

/**
 * Where a pace sits, top to bottom: the band's quicker edge at a fixed height and its slower edge 44
 * below (as drawn in the brief), a pace outside it further out, kept inside the frame.
 */
export function paceScale(lo: number, hi: number) {
  const top = 68, bottom = 112;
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
    <ChartFrame testID="planned-chart" label={chartLabel(chart)} height={CHART_HEIGHT}>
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
                  <Rect testID={`rep-bar-${i}`} x={mid - bar / 2} y={top} width={bar} height={BASE - top} rx={4} fill={sessionType.quality} />
                  {slot >= PACE_AT && r.pace ? <AxisText x={mid} y={top - 5} tone={r.on === false ? 'warn' : 'text'}>{r.pace}</AxisText> : null}
                  {r.on != null ? <RepMark x={mid} y={top - 5 - 12 - 4 - MARK_R} on={r.on} label={`${r.label ?? `Rep ${i + 1}`}, ${r.on ? 'in target' : 'short of target'}`} testID={`rep-mark-${i}`} /> : null}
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

/** The 16 pt status mark over a bar: a green disc with a check (in target), an amber disc with "!" (short of target). */
function RepMark({ x, y, on, label, testID }: { x: number; y: number; on: boolean; label: string; testID?: string }) {
  const { colors } = useTheme();
  return (
    <G testID={testID} accessibilityLabel={label}>
      <Circle cx={x} cy={y} r={MARK_R} fill={on ? colors.good : colors.warn} />
      {on
        ? <Path d={`M${x - 3.5} ${y + 0.2} L${x - 1} ${y + 2.7} L${x + 3.7} ${y - 2.4}`} stroke={colors.bg} strokeWidth={1.8} fill="none" strokeLinecap="round" strokeLinejoin="round" />
        : <G><Line x1={x} x2={x} y1={y - 4} y2={y + 1} stroke={colors.bg} strokeWidth={2} strokeLinecap="round" /><Circle cx={x} cy={y + 3.6} r={1.1} fill={colors.bg} /></G>}
    </G>
  );
}
