// "Planned and run": one bar per step of the session. A dashed box is what the step planned, the
// shaded band the target, the solid bar what was run (amber when it missed its target, never red).
// Where each bar goes (its width, the height its top sits at, the band's top and bottom) is the
// server's, as fractions (run_view.chart_geometry); this turns them into pixels. The caption under
// it lists the rep paces and the key names each mark, so colour is never the only signal.
import { View } from 'react-native';
import Svg, { G, Rect } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import type { ColorName } from '../../theme/tokens';
import { SvgText } from '../../ui/SvgText';
import { Text } from '../../ui/Text';
import type { Chart } from './model';

const W = 340, H = 150, GAP = 2, MIN_BAR = 3, LABEL_ROOM = 26;
// A pace label needs a bar this wide to sit on, a heart-rate label and a step name more.
const PACE_AT = 26, HR_AT = 40, NAME_AT = 56;

export function PlannedChart({ chart, token }: { chart: Chart; token: ColorName }) {
  const { colors, derived } = useTheme();
  const parts = chart.parts ?? [];
  const band = chart.band && chart.band.kind === 'pace' && chart.band.top != null && chart.band.bottom != null ? chart.band : null;
  const room = W - GAP * (parts.length - 1);
  const bandTop = band ? band.top! * H : 0, bandBot = band ? band.bottom! * H : 0;
  const session = colors[token as Exclude<ColorName, 'band'>];
  const shade = derived.tint(token as Exclude<ColorName, 'band'>);
  let x = 0;
  const bars = parts.map((p, i) => {
    const w = Math.max(MIN_BAR, p.w * room);
    const left = x;
    x += w + GAP;
    const mid = left + w / 2;
    const y = p.y * H;
    if (p.k === 'work') {
      const inset = Math.min(5, w / 6);
      const top = band ? Math.min(bandTop, y) : y;
      return (
        <G key={i}>
          {band ? (
            <>
              <Rect x={left} y={bandTop} width={w} height={H - bandTop} rx={3} fill="none" stroke={colors.button} strokeDasharray="3 3" />
              <Rect x={left} y={bandTop} width={w} height={bandBot - bandTop} fill={shade} />
            </>
          ) : null}
          <Rect x={left + inset} y={y} width={Math.max(2, w - 2 * inset)} height={H - y} rx={3} fill={p.on === false ? colors.warning : session} />
          {w >= PACE_AT && p.pace ? <SvgText x={mid} y={Math.max(8, top - 6)} textAnchor="middle" fill={colors.text} fontSize={11} fontWeight="600">{p.pace}</SvgText> : null}
          {w >= HR_AT && p.hr_text ? <SvgText x={mid} y={H + 16} textAnchor="middle" fill={colors.muted} fontSize={10.5}>{p.hr_text}</SvgText> : null}
        </G>
      );
    }
    if (p.k === 'stride') return <Rect key={i} x={left + 0.5} y={y} width={Math.max(2, w - 1)} height={H - y} rx={1.5} fill={colors.cTempo} />;
    return (
      <G key={i}>
        <Rect x={left} y={y} width={w} height={H - y} rx={2} fill={colors.button} />
        {p.label && w >= NAME_AT ? <SvgText x={left + 2} y={H + 16} fill={colors.muted} fontSize={10.5}>{p.label}</SvgText> : null}
      </G>
    );
  });
  const swatch = { width: 14, height: 10, borderRadius: 2 } as const;
  const key = band
    ? [{ words: 'Planned', mark: <View style={{ ...swatch, borderWidth: 1, borderColor: colors.button, borderStyle: 'dashed' }} /> },
      { words: `Target ${band.text}`, mark: <View style={{ ...swatch, backgroundColor: shade }} /> },
      { words: 'Your rep', mark: <View style={{ ...swatch, backgroundColor: session }} /> }]
    : [{ words: 'Repeats', mark: <View style={{ ...swatch, backgroundColor: session }} /> },
      { words: 'Easy and recoveries', mark: <View style={{ ...swatch, backgroundColor: colors.button }} /> }];
  // One picture for a screen reader, named by the caption; the table under it carries each step.
  return (
    <View testID="planned-chart" accessible accessibilityRole="image" accessibilityLabel={chart.caption ?? 'The session as planned and as run'} style={{ gap: 8 }}>
      <Svg width="100%" viewBox={`0 -4 ${W} ${H + LABEL_ROOM}`} style={{ aspectRatio: W / (H + LABEL_ROOM + 4) }}>
        {bars}
      </Svg>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 4 }}>
        {key.map((k) => (
          <View key={k.words} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            {k.mark}
            <Text variant="caption" tone="muted">{k.words}</Text>
          </View>
        ))}
      </View>
      {chart.caption ? <Text variant="footnote" tone="text2" numeric>{chart.caption}</Text> : null}
    </View>
  );
}
