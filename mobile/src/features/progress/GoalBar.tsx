// The race estimate's goal bar (design brief): a track, the likely range shaded on it, the goal as a
// white line with its time above, and the estimate as the accent "Now" dot, a dashed accent line from
// the goal to it. The range's ends and "Now" are written under it; an end label that would collide
// with "Now" is left out (the screen reader's label always states all of them).
import { Line, Rect } from 'react-native-svg';

import { finishTime } from '../../domain/format';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, ChartFrame, Dot } from '../../ui/chart';
import { SvgText } from '../../ui/SvgText';
import { goalBarSpoken, type EstimateVM } from './model';

const H = 74;
const TRACK_Y = 30;
const TRACK_H = 10;
const LABEL_GAP = 52;

export function goalBarX(v: number, lo: number, hi: number, width: number, inset = 8): number {
  return inset + ((v - lo) / Math.max(1, hi - lo)) * (width - 2 * inset);
}

export function GoalBar({ e }: { e: EstimateVM }) {
  const { colors, derived } = useTheme();
  const { low, high, now, goal } = e.bar;
  const pad = Math.max(60, (high - low) * 0.4);
  const lo = Math.min(low, goal ?? low) - pad;
  const hi = Math.max(high, goal ?? high) + pad;
  return (
    <ChartFrame testID="goal-bar" label={goalBarSpoken(e)} height={H}>
      {(w) => {
        const x = (v: number) => goalBarX(v, lo, hi, w);
        const mid = TRACK_Y + TRACK_H / 2;
        const anchor = (px: number): 'start' | 'middle' | 'end' => (px < 30 ? 'start' : px > w - 30 ? 'end' : 'middle');
        const nowX = x(now);
        return (
          <>
            <Rect x={0} y={TRACK_Y} width={w} height={TRACK_H} rx={TRACK_H / 2} fill={colors.line} />
            <Rect x={x(low)} y={TRACK_Y} width={x(high) - x(low)} height={TRACK_H} rx={TRACK_H / 2} fill={derived.zones[1]} />
            {goal != null ? (
              <>
                <Line x1={x(goal)} x2={nowX} y1={mid} y2={mid} stroke={colors.redText} strokeWidth={2} strokeDasharray="3 3" />
                <Line x1={x(goal)} x2={x(goal)} y1={TRACK_Y - 10} y2={TRACK_Y + TRACK_H + 6} stroke={colors.text} strokeWidth={2} />
                <SvgText x={x(goal)} y={TRACK_Y - 14} fill={colors.text} fontSize={12} fontWeight="600" textAnchor={anchor(x(goal))}
                  fontFeatureSettings="tnum">{`Goal ${finishTime(goal)}`}</SvgText>
              </>
            ) : null}
            <Dot x={nowX} y={mid} r={7} kind="now" />
            {Math.abs(x(low) - nowX) >= LABEL_GAP ? <AxisText x={x(low)} y={H - 4} anchor={anchor(x(low))}>{finishTime(low)}</AxisText> : null}
            {Math.abs(x(high) - nowX) >= LABEL_GAP ? <AxisText x={x(high)} y={H - 4} anchor={anchor(x(high))}>{finishTime(high)}</AxisText> : null}
            <SvgText x={nowX} y={H - 4} fill={colors.text} fontSize={12} fontWeight="600" textAnchor={anchor(nowX)}
              fontFeatureSettings="tnum">{`Now ${finishTime(now)}`}</SvgText>
          </>
        );
      }}
    </ChartFrame>
  );
}
