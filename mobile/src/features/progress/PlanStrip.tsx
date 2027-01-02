// Progress's plan strip: the plan's phases end to end, as Block draws them (the full name where it fits, else
// its initial, else nothing; never a cut word: stripLabel), with this week marked by a tick above the strip and
// named in words above it. Over it, when the plan says its km, a bar a week: tap one for its km and its longest run, and
// open that week in Plan from the link. One image for a screen reader, said as the week, the phases, what comes next and the km.
import { useState } from 'react';
import { Pressable, View, type LayoutChangeEvent } from 'react-native';
import { G } from 'react-native-svg';

import { distance, unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { useTheme } from '../../theme/ThemeProvider';
import { AxisText, Bar, CHART_FALLBACK_WIDTH, ChartFrame } from '../../ui/chart';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { stripLabel } from '../plan/blockModel';
import { km1, planAxis, planLink, planWeekText, type PlanBar, type PlanStripVM } from './model';
import { Readout } from './Readout';

const STRIP = 20;
const TICK = 8;
const BARS = 92;
const DIM = 0.35;     // the other weeks while one is picked

/** Planned km, week by week, each bar over its own week of the strip. The biggest week says its km until one is tapped. */
function PlanBars({ bars, label, sel, onPick }: { bars: PlanBar[]; label: string; sel: PlanBar | null; onPick: (b: PlanBar) => void }) {
  const TOP = 32, max = Math.max(...bars.map((b) => b.km ?? 0));
  const biggest = bars.find((b) => b.km === max);
  return (
    <ChartFrame testID="plan-bars" label={label} height={BARS}
      overlay={(w) => (
        <Pressable testID="plan-weeks" accessibilityLabel="Pick a week" style={{ position: 'absolute', left: 0, top: 0, width: w, height: BARS }}
          onPress={(e) => { const b = bars[Math.floor(e.nativeEvent.locationX / (w / bars.length))]; if (b) onPick(b); }} />
      )}>
      {(w) => {
        const slot = w / bars.length, bar = Math.max(3, Math.min(18, slot * 0.6));
        return (
          <>
            <AxisText x={0} y={10} anchor="start">{planAxis()}</AxisText>
            {bars.map((b, i) => {
              const x = i * slot + slot / 2, h = b.km ? (b.km / max) * (BARS - TOP) : 0, on = b === sel;
              return (
                <G key={b.start} opacity={sel && !on ? DIM : 1}>
                  {on ? <Bar x={i * slot} y={TOP - 16} width={slot} height={BARS - TOP + 16} kind="band" /> : null}
                  {b.km ? <Bar x={x - bar / 2} y={BARS - h} width={bar} height={h} kind="planned" /> : null}
                  {b.km && (sel ? on : b === biggest) ? <AxisText x={Math.max(12, Math.min(x, w - 12))} y={BARS - h - 5} tone={on ? 'text' : 'muted'}>{km1(distance(b.km))}</AxisText> : null}
                </G>
              );
            })}
          </>
        );
      }}
    </ChartFrame>
  );
}

export function PlanStrip({ p, onOpenWeek }: { p: PlanStripVM; onOpenWeek?: (monday: string) => void }) {
  useUnits();
  const [picked, setPicked] = useState<string | null>(null);
  const sel = p.bars?.find((b) => b.start === picked) ?? null;
  const link = onOpenWeek ? planLink(p, picked) : null;
  const { colors, derived } = useTheme();
  const [width, setWidth] = useState<number | null>(null);
  const w = width ?? CHART_FALLBACK_WIDTH;
  const slot = w / p.weeks;
  const onLayout = (e: LayoutChangeEvent) => {
    const next = Math.round(e.nativeEvent.layout.width);
    if (next > 0 && next !== width) setWidth(next);
  };
  return (
    <View style={{ gap: 4 }}>
    <View testID="plan-strip" accessible accessibilityRole="image" accessibilityLabel={unitText(p.spoken)} style={{ gap: 8 }}>
      <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ gap: 4 }}>
        <Text testID="plan-strip-title" variant="t15" weight="semibold" numeric>{p.title}</Text>
        {p.next ? <Text testID="plan-strip-next" variant="t12" tone="text2" numeric>{p.next}</Text> : null}
      </View>
      {p.bars ? (
        <View style={{ gap: 8 }}>
          <Readout testID="plan-readout" picked={sel ? planWeekText(sel) : null} hint="Tap a bar to see that week" />
          <PlanBars bars={p.bars} label={p.spoken} sel={sel} onPick={(b) => setPicked(picked === b.start ? null : b.start)} />
        </View>
      ) : null}
      {/* Segments sit in a row with a minimum height (text may grow with the font size, never clipped); the tick sits above them and just into the strip's top edge, clear of the phase name. */}
      <View onLayout={onLayout} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden
        style={{ width: '100%', paddingTop: TICK + 2, flexDirection: 'row' }}>
        {p.segments.map((s) => {
          const sw = (s.to - s.from + 1) * slot;
          const label = stripLabel(s.label, sw);
          return (
            <View key={s.key} testID={`plan-strip-${s.key}`}
              style={{ width: sw, paddingRight: 1 }}>
              <View style={{ flex: 1, minHeight: STRIP, alignItems: 'center', justifyContent: 'center', backgroundColor: s.index % 2 ? derived.band : colors.line }}>
                {label ? <Text variant="t12" tone="text2">{label}</Text> : null}
              </View>
            </View>
          );
        })}
        {p.current > 0 ? (
          <View testID="plan-strip-now" style={{ position: 'absolute', top: 0, height: TICK + 6, left: Math.max(0, Math.min(w - 2, (p.current - 0.5) * slot - 1)), width: 2, backgroundColor: colors.text }} />
        ) : null}
      </View>
    </View>
    {link ? <TextLink testID="plan-open-week" label={link.label} onPress={() => onOpenWeek!(link.start)} /> : null}
    </View>
  );
}
