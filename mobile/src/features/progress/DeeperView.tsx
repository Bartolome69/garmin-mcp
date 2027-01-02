// What Daash Pro adds to Progress (deeper.ts has the words and the scales, the server the figures), under everything that
// is there for everyone. Open, each section is a card with the Pro badge: long-range trends, the goal estimate week by
// week, records, a card's worth of each finished month, and the balance of easy, long and quality. Locked, each is its
// title and one line, which is all the server sent, and one card says what Pro is: no price, no button, no link to buy.
// The web app draws the same sections in the same order (garmin_mcp/app/progress.js, deeper).
import { useState, type ReactNode } from 'react';
import { Linking, Pressable, View } from 'react-native';
import { G, Line, Polyline } from 'react-native-svg';

import { localToday } from '../../data/today';
import { mmss, shortDate } from '../../domain/format';
import { distance, paceSeconds, perUnit, unitText } from '../../domain/units';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { AxisText, Bar, ChartFrame, chartTop, Dot as Point, Gridlines, gridSteps } from '../../ui/chart';
import { Icon } from '../../ui/Icon';
import { SectionLabel } from '../../ui/SectionLabel';
import { Seen } from '../../ui/Seen';
import { Segmented } from '../../ui/Segmented';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { useUnits } from '../../ui/useUnits';
import { LockedRow, ProBadge, ProCard, WithMark } from '../pro/ProParts';
import {
  alongWeeks, BALANCE_NOTE, bestSince, bestWhen, estimateAxis, estimateGrid, estimatePointText, estimateSpoken, hintParts, monthLabel, paceInRange, rangeOf,
  recapFigures, RECAPS_SHOWN, SHARES, sharesWords, spanTitle, STEADY_TITLE, steadyNote, steadyPointText, steadySpoken, targetTitle, trendBars, trendBarText,
  trendHeadline, trendNote, TRENDS, trendRanges, trendSpoken, trendTicks, WEEK_TITLE,
  type BalanceSection, type BestRow, type Deeper, type EstimateSection, type OpenSection, type RangeKey, type RecapsSection, type RecordsSection, type Shares,
  type SteadyPace, type TrendKey, type TrendsSection, type WeekVM,
} from './deeper';
import { alongDates, km1, nearestPoint, paceGrid } from './model';
import { Chip, Divider, Dot, Stat } from './parts';
import { Readout } from './Readout';

export type DeeperActions = {
  openRun?: (id: string) => void;
  /** A section came into view, locked or open. */
  sectionSeen?: (section: string, locked: boolean) => void;
  rangeChanged?: (range: RangeKey) => void;
};

/** This week against last week: three figures, each over last week's. For everyone. */
export function WeekCard({ w }: { w: WeekVM }) {
  useUnits();
  return (
    <Card testID="week">
      <SectionLabel>{WEEK_TITLE}</SectionLabel>
      <View testID="week-figures" accessible accessibilityLabel={unitText(w.spoken)} style={{ flexDirection: 'row', gap: 12 }}>
        {w.rows.map((r) => <Stat key={r.key} label={r.label} value={r.value} sub={r.last} />)}
      </View>
    </Card>
  );
}

export function DeeperView({ d, actions = {}, live = true }: { d: Deeper; actions?: DeeperActions; live?: boolean }) {
  const hint = d.hint ? hintParts(d.hint) : null;
  return (
    <View testID="deeper" style={{ gap: 16 }}>
      {d.locked && d.sections.length ? (
        <Card testID="deeper-locked">
          {d.sections.map((s, i) => (
            <Seen key={s.key} live={live} onSeen={() => actions.sectionSeen?.(s.key, true)}>
              <View testID={`deeper-locked-${s.key}`}><LockedRow title={s.title} hook={unitText(s.headline)} first={i === 0} /></View>
            </Seen>
          ))}
        </Card>
      ) : null}
      {d.locked && d.card ? (
        <ProCard testID="deeper-pro">
          <ProBadge />
          <Text variant="t20" accessibilityRole="header">{d.card.title}</Text>
          <Text variant="t12" tone="text2">{d.card.text}</Text>
        </ProCard>
      ) : null}
      {d.locked ? null : d.sections.map((s) => (
        <Seen key={s.key} live={live} onSeen={() => actions.sectionSeen?.(s.key, false)}>
          <Card testID={`deeper-${s.key}`}>
            <WithMark mark={<ProBadge />}><SectionLabel>{s.title}</SectionLabel></WithMark>
            <Open s={s} actions={actions} />
          </Card>
        </Seen>
      ))}
      {hint ? (
        <View testID="deeper-hint">
          <Text variant="t12" tone="text2">{hint.text}</Text>
          {hint.link ? <TextLink testID="deeper-import" label={hint.link.label} onPress={() => { Linking.openURL(hint.link!.href).catch(() => {}); }} /> : null}
        </View>
      ) : null}
    </View>
  );
}

function Open({ s, actions }: { s: OpenSection; actions: DeeperActions }) {
  if (s.key === 'trends') return <Trends s={s} onRange={actions.rangeChanged} />;
  if (s.key === 'estimate') return <Estimate s={s} />;
  if (s.key === 'records') return <Records s={s} onOpenRun={actions.openRun} />;
  if (s.key === 'recaps') return <Recaps s={s} />;
  return <Balance s={s} />;
}

// -- charts ---------------------------------------------------------------------------------------------------------

const LEFT = 40;

/** A line with a dot at every point: along and down are 0 to 1, the quicker at the top. goal: a dashed line across. */
function LineChart({ testID, label, along, down, axis, ends, goal = null, on, onPick }: {
  testID: string; label: string; along: number[]; down: number[]; axis: [string, string]; ends: [string, string]; goal?: number | null; on: number; onPick: (i: number) => void;
}) {
  const { colors } = useTheme();
  const H = 132, last = down.length - 1, y = (n: number) => 14 + n * 84;
  return (
    <ChartFrame testID={testID} label={label} height={H}
      overlay={(w) => (
        <Pressable testID={`${testID}-points`} accessibilityLabel="Pick a point" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
          onPress={(e) => onPick(nearestPoint(along, (e.nativeEvent.locationX - LEFT) / (w - LEFT - 8)))} />
      )}>
      {(w) => {
        const x = (i: number) => LEFT + along[i] * (w - LEFT - 8);
        return (
          <>
            {on >= 0 ? <Bar x={x(on) - 8} y={6} width={16} height={100} kind="band" /> : null}
            <Gridlines ys={[y(0), y(1)]} x0={LEFT} x1={w} />
            <AxisText x={0} y={y(0) + 4} anchor="start">{axis[0]}</AxisText>
            <AxisText x={0} y={y(1) + 4} anchor="start">{axis[1]}</AxisText>
            {goal !== null ? <Line testID={`${testID}-goal`} x1={LEFT} x2={w} y1={y(goal)} y2={y(goal)} stroke={colors.muted} strokeWidth={1.5} strokeDasharray="3 3" /> : null}
            <Polyline points={down.map((n, i) => `${x(i)},${y(n)}`).join(' ')} fill="none" stroke={colors.text} strokeWidth={2} strokeLinejoin="round" />
            {down.map((n, i) => <Point key={i} x={x(i)} y={y(n)} r={i === last || i === on ? 5 : 3} kind={i === last ? 'now' : 'done'} />)}
            <AxisText x={LEFT} y={H - 4} anchor="start">{ends[0]}</AxisText>
            <AxisText x={w} y={H - 4} anchor="end">{ends[1]}</AxisText>
          </>
        );
      }}
    </ChartFrame>
  );
}

// -- long-range trends ----------------------------------------------------------------------------------------------

function Trends({ s, onRange }: { s: TrendsSection; onRange?: (range: RangeKey) => void }) {
  useUnits();
  const [asked, setAsked] = useState<RangeKey | null>(null);
  const [what, setWhat] = useState<TrendKey>('km');
  const [picked, setPicked] = useState<string | null>(null);
  const today = localToday(), ranges = trendRanges(s.weeks), range = rangeOf(s.weeks, asked), bars = trendBars(s.weeks, range, what, today);
  const sel = bars.find((b) => b.start === picked) ?? null, note = trendNote(bars, what);
  const per = what === 'load' ? 1 : perUnit(), max = Math.max(...bars.map((b) => b.value), 1) / per, top = chartTop(max);
  const H = 170, BASE = H - 22, LANE = 18, X0 = 30, last = bars.length - 1;
  return (
    <>
      {ranges.length > 1 ? (
        <Segmented testID="trend-range" options={ranges.map((r) => ({ key: r.key, label: r.label, testID: `trend-range-${r.key}` }))} value={range}
          onChange={(k) => { setAsked(k); setPicked(null); onRange?.(k); }} />
      ) : null}
      <View accessibilityRole="tablist" style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
        {TRENDS.map((t) => <Chip key={t.key} testID={`trend-${t.key}`} label={t.label} on={t.key === what} onPress={() => { setWhat(t.key); setPicked(null); }} />)}
      </View>
      <Text testID="trend-headline" variant="t20" accessibilityRole="header" numeric>{trendHeadline(bars, what)}</Text>
      <View style={{ gap: 8 }}>
        <Readout testID="trend-readout" picked={sel ? trendBarText(sel, what) : null} hint="Tap a bar to see it" />
        <ChartFrame testID="trend-chart" label={trendSpoken(bars, what)} height={H}
          overlay={(w) => (
            <Pressable testID="trend-bars" accessibilityLabel="Pick a bar" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
              onPress={(e) => {
                const b = bars[Math.floor((e.nativeEvent.locationX - X0) / ((w - X0) / bars.length))];
                if (b) setPicked(picked === b.start ? null : b.start);
              }} />
          )}>
          {(w) => {
            const y = (n: number) => BASE - (n / top) * (BASE - LANE), slot = (w - X0) / bars.length, wide = Math.max(1.5, Math.min(22, slot * 0.7));
            const cx = (i: number) => X0 + i * slot + slot / 2;
            return (
              <>
                <Gridlines ys={gridSteps(max).map(y)} x0={X0} x1={w} />
                {gridSteps(max).map((g) => <AxisText key={g} x={0} y={y(g) + 4} anchor="start">{String(g)}</AxisText>)}
                {bars.map((b, i) => (
                  <G key={b.start} opacity={sel && b !== sel ? 0.35 : 1}>
                    {b.value > 0 ? <Bar x={cx(i) - wide / 2} y={y(b.value / per)} width={wide} height={BASE - y(b.value / per)} radius={Math.min(2, wide / 2)} kind={b.current ? 'now' : 'done'} /> : null}
                    {b === sel ? <AxisText x={Math.max(X0 + 12, Math.min(cx(i), w - 16))} y={y(b.value / per) - 5} tone="text">{what === 'load' ? String(Math.round(b.value)) : km1(distance(b.value))}</AxisText> : null}
                  </G>
                ))}
                {trendTicks(bars).map((i) => (
                  <AxisText key={i} x={i === 0 ? X0 : i === last ? w : cx(i)} y={H - 4} anchor={i === 0 ? 'start' : i === last ? 'end' : 'middle'}>{monthLabel(bars[i].start)}</AxisText>
                ))}
              </>
            );
          }}
        </ChartFrame>
      </View>
      {note ? <Text variant="t12" tone="muted">{note}</Text> : null}
      {s.pace ? <><Divider /><Steady key={range} p={s.pace} range={range} today={today} /></> : null}
    </>
  );
}

function Steady({ p, range, today }: { p: SteadyPace; range: RangeKey; today: string }) {
  const [picked, setPicked] = useState<string | null>(null);
  const points = paceInRange(p, range, today), sel = points.findIndex((x) => x.date === picked), [lo, hi] = paceGrid(points.map((x) => x.paceSeconds));
  return (
    <View testID="steady" style={{ gap: 12 }}>
      <Text variant="t15" weight="semibold">{STEADY_TITLE}</Text>
      {p.line ? <Text testID="steady-line" variant="t15" numeric>{p.line}</Text> : null}
      <View style={{ gap: 8 }}>
        <Readout testID="steady-readout" picked={sel >= 0 ? steadyPointText(points[sel]) : null} hint="Tap the line to see that month" lines={1} />
        <LineChart testID="steady-chart" label={steadySpoken(points, p.line)} along={alongDates(points)} down={points.map((x) => (x.paceSeconds - lo) / (hi - lo))}
          axis={[mmss(paceSeconds(lo)), mmss(paceSeconds(hi))]} ends={[monthLabel(points[0].date), monthLabel(points[points.length - 1].date)]}
          on={sel} onPick={(i) => setPicked(picked === points[i].date ? null : points[i].date)} />
      </View>
      <Text variant="t12" tone="muted">{steadyNote(p)}</Text>
    </View>
  );
}

// -- the goal estimate ----------------------------------------------------------------------------------------------

function Estimate({ s }: { s: EstimateSection }) {
  const { colors } = useTheme();
  const [picked, setPicked] = useState<string | null>(null);
  const points = s.points ?? [];
  if (s.wait || !points.length) {
    return (
      <>
        <Text testID="estimate-wait" variant="t15">{s.wait ?? ''}</Text>
        {s.need ? (
          <View accessible accessibilityLabel={`${s.have ?? 0} of ${s.need} weeks`} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            {Array.from({ length: s.need }, (_, n) => <Dot key={n} on={n < (s.have ?? 0)} />)}
            <Text variant="t12" tone="text2" numeric style={{ marginLeft: 4 }}>{`${s.have ?? 0} of ${s.need} weeks`}</Text>
          </View>
        ) : null}
      </>
    );
  }
  const goal = s.goal?.seconds ?? null, [lo, hi] = estimateGrid(points, goal), sel = points.findIndex((p) => p.week === picked);
  return (
    <>
      <Text testID="estimate-line" variant="t20" accessibilityRole="header" numeric>{s.line ?? ''}</Text>
      <View style={{ gap: 8 }}>
        <Readout testID="estimate-readout" picked={sel >= 0 ? estimatePointText(points[sel]) : null} hint="Tap the line to see that week" lines={1} />
        <LineChart testID="estimate-chart" label={estimateSpoken(s)} along={alongWeeks(points)} down={points.map((p) => (p.seconds - lo) / (hi - lo))}
          axis={[estimateAxis(lo), estimateAxis(hi)]} ends={[shortDate(points[0].week), shortDate(points[points.length - 1].week)]}
          goal={goal ? (goal - lo) / (hi - lo) : null} on={sel} onPick={(i) => setPicked(picked === points[i].week ? null : points[i].week)} />
      </View>
      <Key items={[
        { word: 'Estimated finish', mark: <View style={{ width: 9, height: 9, borderRadius: 5, backgroundColor: colors.text }} /> },
        ...(s.goal ? [{ word: `Goal ${s.goal.said}`, mark: <View style={{ flexDirection: 'row', gap: 2 }}>{[0, 1, 2].map((n) => <View key={n} style={{ width: 3, height: 2, backgroundColor: colors.muted }} />)}</View> }] : []),
      ]} />
    </>
  );
}

function Key({ items }: { items: { word: string; mark: ReactNode }[] }) {
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 14, rowGap: 6 }}>
      {items.map((it) => <View key={it.word} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>{it.mark}<Text variant="t12" tone="text2" numeric>{it.word}</Text></View>)}
    </View>
  );
}

// -- records, recaps and balance ------------------------------------------------------------------------------------

function Records({ s, onOpenRun }: { s: RecordsSection; onOpenRun?: (id: string) => void }) {
  return (
    <>
      {s.rows.map((r, i) => <View key={r.key} style={{ gap: 12 }}>{i > 0 ? <Divider /> : null}<Best r={r} onOpenRun={onOpenRun} /></View>)}
      <Text variant="t12" tone="muted" numeric>{bestSince(s)}</Text>
    </>
  );
}

function Best({ r, onOpenRun }: { r: BestRow; onOpenRun?: (id: string) => void }) {
  const { colors } = useTheme();
  const opens = !!(onOpenRun && r.runId && /^\d+$/.test(r.runId));
  const label = `${r.label}${r.isNew ? ', new' : ''}, ${r.value}, ${bestWhen(r)}`;
  const body = (
    <>
      <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
          <Text variant="t15" weight="semibold" own>{r.label}</Text>
          {r.isNew ? <View testID={`best-${r.key}-new`} style={{ paddingHorizontal: 7, paddingVertical: 1, borderWidth: 1, borderColor: colors.good, borderRadius: 999 }}><Text variant="t12" weight="semibold" tone="good">New</Text></View> : null}
        </View>
        <Text variant="t12" tone="muted" numeric>{bestWhen(r)}</Text>
      </View>
      <Text variant="t15" weight="semibold" numeric>{r.value}</Text>
      {opens ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
    </>
  );
  const row = { flexDirection: 'row', alignItems: 'center', gap: 12 } as const;
  return opens ? (
    <Pressable testID={`best-${r.key}`} onPress={() => onOpenRun!(r.runId!)} accessibilityRole="button" accessibilityLabel={label} accessibilityHint="Opens the run"
      style={({ pressed }) => [row, { minHeight: MIN_TOUCH, opacity: pressed ? 0.6 : 1 }]}>{body}</Pressable>
  ) : <View testID={`best-${r.key}`} accessible accessibilityLabel={label} style={row}>{body}</View>;
}

function Recaps({ s }: { s: RecapsSection }) {
  const [all, setAll] = useState(false);
  return (
    <>
      {(all ? s.months : s.months.slice(0, RECAPS_SHOWN)).map((m, i) => (
        <View key={m.month} style={{ gap: 12 }}>
          {i > 0 ? <Divider /> : null}
          <View testID={`recap-${m.month}`} accessible accessibilityLabel={unitText(`${m.title}. ${m.text}`)} style={{ gap: 8 }}>
            <Text variant="t15" weight="semibold">{m.title}</Text>
            <View style={{ flexDirection: 'row', gap: 12 }}>
              {recapFigures(m).map((f) => (
                <View key={f.label} style={{ flex: 1, minWidth: 0, gap: 2 }}>
                  <Text variant="t12" tone="text2">{f.label}</Text>
                  <Text variant="t15" weight="semibold" numeric>{f.value}</Text>
                </View>
              ))}
            </View>
            <Text variant="t15" numeric>{m.text}</Text>
          </View>
        </View>
      ))}
      {s.months.length > RECAPS_SHOWN ? <TextLink testID="recaps-all" chevron={false} label={all ? 'Show fewer' : `See all ${s.months.length} months`} onPress={() => setAll(!all)} /> : null}
    </>
  );
}

function Balance({ s }: { s: BalanceSection }) {
  const { sessionType } = useTheme();
  const bar = (title: string, x: Shares, line: string | null, target = false) => (
    <View key={title} testID={target ? 'balance-target' : undefined} accessible accessibilityLabel={[title, sharesWords(x), line].filter(Boolean).join('. ')} style={{ gap: 6 }}>
      <Text variant="t15" weight="semibold">{title}</Text>
      <View style={{ flexDirection: 'row', height: 8, borderRadius: 4, overflow: 'hidden', opacity: target ? 0.55 : 1 }}>
        {SHARES.map((k) => <View key={k.key} style={{ flex: x[k.key], backgroundColor: sessionType[k.key] }} />)}
      </View>
      <Text variant="t12" tone="text2" numeric>{sharesWords(x)}</Text>
      {line ? <Text variant="t15" numeric>{line}</Text> : null}
    </View>
  );
  return (
    <>
      {s.spans.map((x) => bar(spanTitle(x), x, x.line))}
      {bar(targetTitle(s), s.target, null, true)}
      <Key items={SHARES.map((k) => ({ word: k.label, mark: <View style={{ width: 10, height: 10, borderRadius: 2, backgroundColor: sessionType[k.key] }} /> }))} />
      <Text variant="t12" tone="muted">{BALANCE_NOTE}</Text>
    </>
  );
}
