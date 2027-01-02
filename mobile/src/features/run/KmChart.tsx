// The run km by km (Dec 25, as the web app's run page draws it): one bar per km in the session's colour, quicker
// taller, with its pace above; heart rate straight under the bars, each km's point under its own bar, over the easy
// range's band. A run past its plan has a dashed "Plan ends" line and the extra km drawn faint and outlined. Strides
// are short ticks on top of the bar they fell in. Every height is the server's (run_view.km_geometry: h, hy, ylo,
// yhi, bar, frac, 0 to 1); this only places them. One image for a screen reader, named by its paces.
import { View } from 'react-native';
import { G, Line, Polyline, Rect } from 'react-native-svg';

import { segment, sessionType, type SessionTypeName } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, ChartFrame } from '../../ui/chart';
import { Text } from '../../ui/Text';
import type { Chart, Part, RunColour } from './model';

const GAP = 3;
/** The bars' room, then the heart rate's under it. */
const TOP = 30, BASE = 122, HR_TOP = BASE + 22, HR_BASE = BASE + 70;
const TICK = 9;
// A Geist Mono character at 12: a label is drawn only where it fits.
const CHAR = 7.4;

const TONE: Record<RunColour, SessionTypeName> = { easy: 'easy', long: 'long', hard: 'quality', race: 'race' };
const num = (x: number | undefined): x is number => Number.isFinite(x);

/** The km bars, or none when the server sent no heights for them (an answer from before it worked them out). */
export function kmsOf(chart: Chart | undefined): Part[] {
  const kms = chart?.mode === 'km' ? (chart.parts ?? []).filter((p) => p.k === 'km') : [];
  return kms.length >= 2 && kms.every((k) => num(k.h)) ? kms : [];
}

const stridesOf = (chart: Chart): Part[] => (chart.parts ?? []).filter((p) => p.k === 'stride' && num(p.bar) && num(p.frac));
/** How many bars the plan covered, when the run went on past it; else 0. */
const endsAt = (chart: Chart, kms: Part[]): number => (chart.plan_ends && chart.plan_ends < kms.length ? chart.plan_ends : 0);
/** The points of the heart-rate line: two or more, each with its height, or none. */
const pulseOf = (kms: Part[]): Part[] => {
  const hrs = kms.filter((k) => k.hr);
  return hrs.length >= 2 && hrs.every((k) => num(k.hy)) ? hrs : [];
};
const bandOf = (chart: Chart) => (chart.band?.kind === 'hr' && num(chart.band.ylo) && num(chart.band.yhi) ? { text: chart.band.text, ylo: chart.band.ylo, yhi: chart.band.yhi } : null);

/** What a screen reader hears: every pace, where the plan ended, and the heart rate against its target. */
export function kmWords(chart: Chart, miles = false): string {
  const kms = kmsOf(chart), hrs = pulseOf(kms).map((k) => k.hr!), ends = endsAt(chart, kms), band = bandOf(chart);
  const unit = miles ? 'mile' : 'km';
  return [
    chart.bar_label ? `${chart.bar_label}: ${kms.map((k) => k.pace).filter(Boolean).join(', ')}.`
      : `Pace for each ${unit}: ${kms.map((k) => k.pace).filter(Boolean).join(', ')}.`,
    ends ? `The plan ended after ${unit} ${kms[ends - 1].label}.` : null,
    chart.strides ? `${chart.strides}.` : null,
    hrs.length ? `Heart rate ${Math.min(...hrs)} to ${Math.max(...hrs)}${band ? `, target ${band.text.replace('–', ' to ')}` : ''}.` : null,
  ].filter(Boolean).join(' ');
}

export function KmChart({ chart, colour, miles = false }: { chart: Chart; colour: RunColour; miles?: boolean }) {
  const { colors, derived } = useTheme();
  const kms = kmsOf(chart);
  if (!kms.length) return null;
  const tone = TONE[colour] ?? 'easy';
  const fill = sessionType[tone];
  const strides = stridesOf(chart);
  const ends = endsAt(chart, kms);
  const hrs = pulseOf(kms);
  const band = hrs.length ? bandOf(chart) : null;
  const axisY = (hrs.length ? HR_BASE : BASE) + 18;
  const word = miles ? 'Mile' : 'Km';
  const top = (k: Part) => BASE - k.h! * (BASE - TOP);
  const yHr = (share: number) => HR_BASE - share * (HR_BASE - HR_TOP);
  const last = kms.length - 1;
  const peak = hrs.length ? kms.findIndex((k) => k.hr === Math.max(...hrs.map((h) => h.hr!))) : -1;
  return (
    <View style={{ gap: 10 }}>
      <ChartFrame testID="km-chart" label={kmWords(chart, miles)} height={axisY + 6}>
        {(width) => {
          const bar = (width - GAP * last) / kms.length;
          const left = (i: number) => i * (bar + GAP);
          const mid = (i: number) => left(i) + bar / 2;
          // The first and last km's heart rate, and the highest where it has room beside them.
          const hrRoom = 3 * CHAR + 4;
          const named = (i: number) => i === 0 || i === last || (i === peak && mid(i) - mid(0) >= hrRoom && mid(last) - mid(i) >= hrRoom);
          const inside = (x: number, chars: number) => Math.min(width - (chars * CHAR) / 2, Math.max((chars * CHAR) / 2, x));
          const planX = left(ends) - GAP / 2;
          const planLeft = planX >= 9 * CHAR + 5;
          return (
            <>
              {kms.map((k, i) => {
                const y = top(k), past = ends > 0 && i >= ends;
                const ticked = strides.some((s) => s.bar === i);
                return (
                  <G key={i}>
                    <Rect testID={past ? `km-extra-${i}` : `km-bar-${i}`} x={left(i) + (past ? 0.5 : 0)} y={y} width={Math.max(1, bar - (past ? 1 : 0))} height={BASE - y} rx={3}
                      fill={past ? derived.tint(tone) : fill} stroke={past ? fill : undefined} strokeWidth={past ? 1 : undefined} />
                    {k.pace && bar + GAP >= k.pace.length * CHAR ? <AxisText x={mid(i)} y={y - 5 - (ticked ? TICK : 0)} tone="text">{k.pace}</AxisText> : null}
                  </G>
                );
              })}
              {strides.map((s, i) => (kms[s.bar!] ? (
                <Rect key={i} testID={`stride-${i}`} x={Math.min(width - 3, Math.max(0, left(s.bar!) + s.frac! * bar - 1.5))} y={top(kms[s.bar!]) - TICK}
                  width={3} height={TICK + 3} rx={1.5} fill={segment.strides} />
              ) : null))}
              {hrs.length ? (
                <G>
                  {band ? <Rect testID="hr-band" x={0} y={yHr(band.yhi)} width={width} height={yHr(band.ylo) - yHr(band.yhi)} rx={4} fill={derived.band} /> : null}
                  <Polyline testID="hr-line" points={kms.map((k, i) => (k.hr ? `${mid(i).toFixed(1)},${yHr(k.hy!).toFixed(1)}` : '')).filter(Boolean).join(' ')}
                    fill="none" stroke={colors.text2} strokeWidth={1.8} strokeLinejoin="round" strokeLinecap="round" />
                  {kms.map((k, i) => (k.hr && named(i) ? <AxisText key={i} x={inside(mid(i), 3)} y={yHr(k.hy!) - 6} tone="text2">{String(k.hr)}</AxisText> : null))}
                </G>
              ) : null}
              {ends ? (
                <G testID="plan-ends">
                  <Line x1={planX} x2={planX} y1={4} y2={axisY - 14} stroke={colors.text2} strokeWidth={1.2} strokeDasharray="4 3" />
                  <AxisText x={planLeft ? planX - 5 : planX + 5} y={13} anchor={planLeft ? 'end' : 'start'} tone="text2">Plan ends</AxisText>
                </G>
              ) : null}
              <AxisText x={0} y={axisY} anchor="start">{`${word} ${kms[0].label}`}</AxisText>
              <AxisText x={width} y={axisY} anchor="end">{`${word} ${chart.total_km ?? kms[last].label}`}</AxisText>
            </>
          );
        }}
      </ChartFrame>
      <View testID="km-key" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, rowGap: 6 }}>
        <Key swatch={{ backgroundColor: fill }}>{chart.bar_label ?? `${word} pace`}</Key>
        {strides.length ? <Key swatch={{ backgroundColor: segment.strides, width: 3 }}>{chart.strides ?? `${strides.length} × strides`}</Key> : null}
        {hrs.length ? <Key swatch={{ backgroundColor: colors.text2, height: 2 }}>Heart rate</Key> : null}
        {band ? <Key swatch={{ backgroundColor: derived.band }}>{`Target ${band.text}`}</Key> : null}
      </View>
      {chart.caption ? <Text testID="km-caption" variant="t12" tone="muted">{chart.caption}</Text> : null}
    </View>
  );
}

export function Key({ swatch, children }: { swatch: { backgroundColor: string; width?: number; height?: number }; children: string }) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
      <View style={{ width: 12, height: 10, borderRadius: 2, ...swatch }} />
      <Text variant="t12" tone="muted" numeric>{children}</Text>
    </View>
  );
}
