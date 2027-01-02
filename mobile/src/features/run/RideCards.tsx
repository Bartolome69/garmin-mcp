// A ride on Run Detail (Jan 1), as the web app draws it: an indoor ride's power over time with its heart rate (or the
// heart rate alone), a structured ride's laps in watts, the time in each zone, and the table under a ride's bars. Every
// height (0 to 1), place, label and word is the server's (garmin_mcp/ride_view.py); this only places them. A stretch with
// nothing recorded is a gap in the line. Each chart is one image for a screen reader, named by the server's words.
import { useState } from 'react';
import { View } from 'react-native';
import { Circle, G, Line, Path, Rect } from 'react-native-svg';

import { segment, sessionType } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { AccordionRow } from '../../ui/AccordionRow';
import { AxisText, ChartFrame } from '../../ui/chart';
import { Card } from '../../ui/Card';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { bpm, shown } from './format';
import { Key } from './KmChart';
import type { Chart, RunDetail, Split, Zones } from './model';
import { SPLIT_COL } from './Splits';

// A character at 12: a label is drawn only where it fits.
const CHAR = 7.4;
const TOP = 18, BASE = 158;
const LAPS_TOP = 20, LAPS_BASE = 130, GAP = 2;

/** The stretches of a line that were recorded, as points: a null ends one. */
export function stretches(values: (number | null)[], width: number): [number, number][][] {
  const out: [number, number][][] = [[]];
  values.forEach((h, i) => {
    if (h == null) out.push([]);
    else out[out.length - 1].push([((i + 0.5) * width) / values.length, BASE - h * (BASE - TOP)]);
  });
  return out.filter((r) => r.length > 1);
}
const lineOf = (r: [number, number][]) => r.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)} ${y.toFixed(1)}`).join('');

function TimeChart({ chart }: { chart: Chart }) {
  const { colors } = useTheme();
  const { power, hr, hr_peak: peak } = chart;
  return (
    <View style={{ gap: 10 }}>
      <ChartFrame testID="ride-time-chart" label={chart.words ?? 'The ride over time'} height={BASE + 22}>
        {(width) => {
          const y = (h: number) => BASE - h * (BASE - TOP);
          const half = peak ? (peak.label.length * CHAR) / 2 : 0;
          const end = chart.end ?? '';
          return (
            <>
              {(chart.grid ?? []).map((g) => <Line key={g.label} x1={0} x2={width} y1={y(g.h)} y2={y(g.h)} stroke={colors.line} />)}
              {power ? stretches(power, width).map((r, i) => (
                <G key={`p${i}`}>
                  <Path testID="ride-power" d={`${lineOf(r)}L${r[r.length - 1][0].toFixed(1)} ${BASE}L${r[0][0].toFixed(1)} ${BASE}Z`} fill={sessionType.easy} fillOpacity={0.45} />
                  <Path d={lineOf(r)} fill="none" stroke={sessionType.easy} strokeWidth={1.4} strokeLinejoin="round" />
                </G>
              )) : null}
              {hr ? stretches(hr, width).map((r, i) => (
                <Path key={`h${i}`} testID="ride-hr" d={lineOf(r)} fill="none" stroke={colors.text} strokeWidth={1.8} strokeLinejoin="round" strokeLinecap="round" />
              )) : null}
              {/* Over the line and the shape, so each stands on a little of the card's own colour. */}
              {(chart.grid ?? []).map((g) => (
                <G key={g.label}>
                  <Rect x={0} y={y(g.h) - 15} width={g.label.length * CHAR + 3} height={14} rx={3} fill={colors.surface} fillOpacity={0.75} />
                  <AxisText x={0} y={y(g.h) - 4} anchor="start" tone="text2">{g.label}</AxisText>
                </G>
              ))}
              {hr && peak ? (
                <G>
                  <Circle cx={((peak.i + 0.5) * width) / hr.length} cy={y(peak.h)} r={3} fill={colors.text} />
                  <AxisText x={Math.min(width - half, Math.max(half + 5 * CHAR, ((peak.i + 0.5) * width) / hr.length))} y={y(peak.h) - 7} tone="text">{peak.label}</AxisText>
                </G>
              ) : null}
              <Line x1={0} x2={width} y1={BASE} y2={BASE} stroke={colors.line} />
              {(chart.ticks ?? []).filter((t) => t.x * width + (t.label.length * CHAR) / 2 < width - end.length * CHAR - 6)
                .map((t) => <AxisText key={t.label} x={t.x * width} y={BASE + 17}>{t.label}</AxisText>)}
              <AxisText x={width} y={BASE + 17} anchor="end">{end}</AxisText>
            </>
          );
        }}
      </ChartFrame>
      <View testID="ride-key" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, rowGap: 6 }}>
        {power ? <Key swatch={{ backgroundColor: sessionType.easy }}>Power</Key> : null}
        {hr ? <Key swatch={{ backgroundColor: colors.text, height: 2 }}>Heart rate</Key> : null}
      </View>
    </View>
  );
}

function LapsChart({ chart }: { chart: Chart }) {
  const parts = chart.parts ?? [];
  return (
    <View style={{ gap: 10 }}>
      <ChartFrame testID="ride-laps-chart" label={chart.words ?? 'Each lap in watts'} height={LAPS_BASE + 2}>
        {(width) => {
          const room = width - GAP * (parts.length - 1);
          let x = 0;
          return parts.map((p, i) => {
            const left = x, w = p.w * room, h = Math.max(2, (p.h ?? 0) * (LAPS_BASE - LAPS_TOP)), work = p.k === 'work';
            x += w + GAP;
            return (
              <G key={i}>
                <Rect testID={work ? `ride-interval-${i}` : `ride-easy-${i}`} x={left} y={LAPS_BASE - h} width={Math.max(1, w)} height={h} rx={Math.min(3, w / 3)}
                  fill={work ? sessionType.easy : segment.rec} />
                {p.v && w + GAP >= p.v.length * CHAR + (work ? 0 : 10)
                  ? <AxisText x={left + w / 2} y={LAPS_BASE - h - 5} tone={work ? 'text' : 'muted'}>{p.v}</AxisText> : null}
              </G>
            );
          });
        }}
      </ChartFrame>
      <View testID="ride-key" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 16, rowGap: 6 }}>
        <Key swatch={{ backgroundColor: sessionType.easy }}>Intervals, in watts</Key>
        <Key swatch={{ backgroundColor: segment.rec }}>Easy and recoveries</Key>
      </View>
    </View>
  );
}

/** A ride's own chart, or nothing when the server sent none this app draws (an outdoor ride's bars are KmChart's). */
export function RideChart({ d }: { d: RunDetail }) {
  const c = d.chart;
  const time = c?.mode === 'time' && ((c.power ?? c.hr)?.length ?? 0) >= 2;
  const laps = c?.mode === 'laps' && (c.parts?.length ?? 0) >= 2;
  if (!c || !(time || laps)) return null;
  return (
    <Card testID="ride-chart">
      <SectionLabel>{d.chart_title ?? 'The ride'}</SectionLabel>
      {time ? <TimeChart chart={c} /> : <LapsChart chart={c} />}
    </Card>
  );
}

/** Time in each power or heart rate zone, as Garmin counted it. */
export function ZonesCard({ zones }: { zones?: Zones }) {
  const { colors } = useTheme();
  if (!zones?.rows?.length) return null;
  return (
    <Card testID="ride-zones">
      <SectionLabel>{zones.title}</SectionLabel>
      <View style={{ gap: 14 }}>
        {zones.rows.map((r) => {
          const name = r.name ?? r.range ?? `Zone ${r.zone}`;
          return (
            <View key={r.zone} testID={`zone-${r.zone}`} accessible style={{ gap: 6 }}
              accessibilityLabel={[`Zone ${r.zone}`, r.name, r.range, r.time, r.percent].filter(Boolean).join(', ')}>
              {/* With large text the time goes under the name rather than over it. */}
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 8 }}>
                <View style={{ flexGrow: 1, maxWidth: '100%', flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 8 }}>
                  <Text variant="t12" tone="muted" numeric style={{ minWidth: 12 }}>{String(r.zone)}</Text>
                  <Text variant="t15" weight="semibold" numeric>{name}</Text>
                  {r.name && r.range ? <Text variant="t12" tone="muted" numeric>{r.range}</Text> : null}
                </View>
                <View style={{ marginLeft: 'auto', flexDirection: 'row', alignItems: 'baseline', columnGap: 8 }}>
                  <Text variant="t15" weight="semibold" numeric>{r.time}</Text>
                  <Text variant="t12" tone="muted" numeric style={{ minWidth: 34, textAlign: 'right' }}>{r.percent}</Text>
                </View>
              </View>
              <View style={{ marginLeft: 20, height: 6, borderRadius: 3, backgroundColor: colors.line, overflow: 'hidden' }}>
                <View style={{ width: `${r.w * 100}%`, height: 6, borderRadius: 3, backgroundColor: sessionType.easy }} />
              </View>
            </View>
          );
        })}
      </View>
      {zones.note ? <Text testID="zones-note" variant="t12" tone="muted" numeric>{zones.note}</Text> : null}
    </Card>
  );
}

const capital = (s: string) => (s === 'HR' ? s : s.charAt(0) + s.slice(1).toLowerCase());

/** The table under a ride's bars, closed until opened: each stretch's speed, or each lap's watts, with its heart rate. */
export function RideSplits({ d, rows }: { d: RunDetail; rows: Split[] }) {
  const { colors } = useTheme();
  const [open, setOpen] = useState(false);
  const label = d.splits_title ?? (d.km != null ? `Splits · ${d.km} ${d.unit ?? 'km'}` : 'Splits');
  const count = `${rows.length} ${rows.length === 1 ? 'row' : 'rows'}`;
  const [first, second, third] = (d.split_cols ?? ['KM', 'SPEED', 'HR']).map(capital);
  const cols = { pace: { width: SPLIT_COL.pace + 12, textAlign: 'right' as const }, hr: { width: SPLIT_COL.hr, textAlign: 'right' as const } };
  return (
    <Card style={{ paddingVertical: 6 }}>
      <AccordionRow testID="ride-splits" caps label={label} value={open ? 'Hide rows' : `Show ${count}`} spoken={`${label}, ${count}`}
        expanded={open} onToggle={() => setOpen(!open)}>
        <View testID="ride-splits-table" style={{ paddingBottom: 12 }}>
          <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 6 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
            <Text variant="t12" tone="muted" style={{ flex: 1 }}>{first}</Text>
            <Text variant="t12" tone="muted" style={cols.pace}>{second}</Text>
            <Text variant="t12" tone="muted" style={cols.hr}>{third}</Text>
          </View>
          {rows.map((r, i) => (
            <View key={i} testID={`ride-split-${i}`} accessible accessibilityLabel={[`${d.splits_title ? '' : `${first} `}${r.km}`, r.pace, r.hr ? `${r.hr} bpm` : null].filter(Boolean).join(', ')}
              style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8, paddingVertical: 6, borderTopWidth: i ? 1 : 0, borderTopColor: colors.line }}>
              <Text variant="t15" tone="muted" numeric style={{ flexGrow: 1, maxWidth: '100%' }}>{r.km}</Text>
              <View style={{ flexDirection: 'row', gap: 8, marginLeft: 'auto' }}>
                <Text variant="t15" weight="semibold" numeric style={cols.pace}>{shown(r.pace)}</Text>
                <Text variant="t15" tone="text2" numeric style={cols.hr}>{bpm(r.hr)}</Text>
              </View>
            </View>
          ))}
        </View>
      </AccordionRow>
    </Card>
  );
}
