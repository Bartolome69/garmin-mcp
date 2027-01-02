// Progress (design brief, N07), each section a card:
//   1. Goal confidence, opening its own screen; without it, Garmin's estimate (or the race estimate of a model that
//      doesn't exist yet: the tests only).
//   2. The plan's phases as a strip, then the number tiles and the month recap.
//   3. Weekly volume (collapsible, option D): the 4-week average, a 10% build and this week's plan against it; 12 weeks
//      of bars with the band between the first two; one line; how many recent planned weeks reached 80% of plan.
//   4. Fitness (collapsible): Easy / Quality / Long runs, one headline and one chart per tab.
//   5. Strength, training load against each week's band, and the best of the last 12 weeks.
// The web app draws the same sections in the same order (garmin_mcp/app/progress.js) from the same model.
// Every number is the server's or computed from its numbers (model.ts); a section without data is left
// out, and the screen with nothing says so in one line. No primary action here: nothing takes the accent
// but the chart's "now" marks.
import { useState, type ReactNode } from 'react';
import { Pressable, View } from 'react-native';
import Svg, { Circle, Polyline } from 'react-native-svg';

import { shortDate } from '../../domain/format';
import { unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { Screen } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { Segmented } from '../../ui/Segmented';
import { Mark, Status } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { ChartKey, EasyChart, EasyShareChart, LongChart, QualityChart } from './FitnessCharts';
import { GoalBar } from './GoalBar';
import { LoadChart, LoadLegend } from './LoadChart';
import { PlanStrip } from './PlanStrip';
import {
  COMING_NOTE, COMING_TITLE, comingSpoken, DRIFT_NOTE, driftLine, easyHeadline, longBar, peakKmWords, TILE_HINT, EMPTY_WORDS, FITNESS_TABS, fitnessTabs, hitWords, LOAD_NOTE, longHeadline, QUALITY_NOTE, qualityHeadline,
  RECORDS_TITLE, recordWhen, tileFigures, volumeNote, volumeStats,
  type ComingVM, type EstimateVM, type Fitness, type FitnessTab, type GarminEstimateVM, type LoadVM, type ProgressVM, type TileBar, type RecordRow, type Tile, type TileViz as TileVizVM, type VolumeVM,
} from './model';
import { ConfidenceSummary } from './ConfidenceView';
import type { ConfidenceAnswer } from './confidence';
import { diffWords } from './tiles';
import { VolumeChart, VolumeLegend } from './VolumeChart';

/** Which sections start open: none, or (a deep link, the "-open" boards) every collapsible one with a Fitness tab chosen. */
export type ProgressOpen = 'quality' | 'long' | 'easy' | null;

export type ProgressActions = {
  /** "Trim week N" under the load warning: the watch proposal, as Trends had it. */
  trim?: () => void;
  /** "Ask the coach about this week" under the ramp line (only with Coach on). */
  askWeek?: () => void;
  /** The month recap's share icon. */
  shareRecap?: (text: string) => void;
  /** A tile about one run (Longest run): opens that run's page. */
  openRun?: (id: string) => void;
  /** The plan strip's link: opens that week in Plan. */
  openWeek?: (monday: string) => void;
  /** A Fitness tab was opened (counted, by its word). */
  fitnessTab?: (tab: FitnessTab) => void;
  /** Opens the goal confidence screen, when the server has answered. */
  openConfidence?: () => void;
};

const Divider = () => {
  const { colors } = useTheme();
  return <View style={{ height: 1, backgroundColor: colors.line }} />;
};

export function ProgressView({ vm, open = null, actions = {}, confidence = null, strength = null }: {
  vm: ProgressVM; open?: ProgressOpen; actions?: ProgressActions; confidence?: ConfidenceAnswer | null;
  /** The Strength card, for a runner who has logged a workout (strength/cards.tsx). */
  strength?: ReactNode;
}) {
  return (
    <Screen testID="progress-screen">
      <View style={{ gap: 4 }}>
        {vm.label ? <Text testID="progress-label" variant="label" numeric>{vm.label}</Text> : null}
        <Text variant="t34" accessibilityRole="header">Progress</Text>
        {vm.sync ? (
          <View testID="progress-sync" style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
            <Icon name="check" size={14} tone="muted" />
            <Text variant="t12" tone="text2" numeric style={{ flexShrink: 1 }}>{vm.sync}</Text>
          </View>
        ) : null}
      </View>

      {vm.problem ? (
        <Card testID="progress-problem"><Text variant="t15" tone="text2">{vm.problem}</Text></Card>
      ) : null}
      {vm.empty && !strength ? (
        <Card testID="progress-empty"><Text variant="t15" tone="text2">{EMPTY_WORDS}</Text></Card>
      ) : null}

      {confidence && actions.openConfidence ? <ConfidenceSummary answer={confidence} onOpen={actions.openConfidence} /> : null}
      {!confidence && vm.estimate?.kind === 'estimate' ? <EstimateCard e={vm.estimate} label={vm.raceLabel} open={!!open} /> : null}
      {!confidence && vm.estimate?.kind === 'garmin' ? <GarminEstimateCard g={vm.estimate} label={vm.raceLabel} /> : null}

      {vm.plan ? <Card testID="progress-plan"><SectionLabel>Your plan</SectionLabel><PlanStrip p={vm.plan} onOpenWeek={actions.openWeek} /></Card> : null}

      {vm.tiles.length ? <Tiles tiles={vm.tiles} onOpenRun={actions.openRun} /> : null}
      {vm.recap ? <RecapRow recap={vm.recap} onShare={actions.shareRecap} /> : null}

      {vm.volume ? <VolumeCard v={vm.volume} open={!!open} onTrim={actions.trim} onAsk={actions.askWeek} /> : null}
      {vm.fitness ? <FitnessCard f={vm.fitness} first={vm.first} open={open} onTab={actions.fitnessTab} /> : null}
      {vm.coming.length ? <ComingCard rows={vm.coming} /> : null}
      {strength}
      {vm.load ? <LoadCard l={vm.load} /> : null}
      {vm.records.length ? <Records rows={vm.records} /> : null}
    </Screen>
  );
}

// -- race estimate --------------------------------------------------------------------------------------------------

function EstimateCard({ e, label, open }: { e: EstimateVM; label: string; open: boolean }) {
  const [expanded, setExpanded] = useState(open);
  return (
    <Card variant="collapsible" testID="race-estimate" label={label} expanded={expanded} onToggle={setExpanded}
      detail={(e.sharpen || e.footnote) ? (
        <View testID="race-estimate-detail" style={{ gap: 12 }}>
          {e.sharpen ? <Text variant="t15">{e.sharpen}</Text> : null}
          {e.footnote ? <Text variant="t12" tone="muted">{e.footnote}</Text> : null}
        </View>
      ) : undefined}>
      <Text variant="t20" accessibilityRole="header" numeric>{e.headline}</Text>
      <View style={{ gap: 2 }}>
        <Text testID="estimate-value" variant="t28" numeric>{e.value}</Text>
        <Text variant="t15" tone="text2" numeric>{[e.range, e.forLine].filter(Boolean).join(' ')}</Text>
      </View>
      {e.status.tone === 'muted' ? (
        <View accessible accessibilityLabel={e.status.word} style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
          <MutedDot />
          <Text variant="t12" tone="text2" weight="semibold" style={{ flexShrink: 1 }}>{e.status.word}</Text>
        </View>
      ) : <Status testID="estimate-status" tone={e.status.tone} word={e.status.word} />}
      <GoalBar e={e} />
      <Text variant="t12" tone="text2" numeric>{e.gap}</Text>
      {e.garmin ? (
        <>
          <Divider />
          <View style={{ gap: 4 }}>
            <Text variant="label">Garmin</Text>
            <Text testID="estimate-garmin" variant="t15" numeric>{e.garmin}</Text>
          </View>
        </>
      ) : null}
      {e.signals.map((s, i) => (
        <View key={s.title} style={{ gap: 12 }}>
          {i > 0 || e.garmin ? <Divider /> : null}
          <View testID={`signal-${i}`} accessible accessibilityLabel={`${s.title}, ${s.tone === 'good' ? 'supports the estimate' : 'holds it back'}. ${expanded && s.detail ? s.detail : s.line}`}
            style={{ flexDirection: 'row', gap: 10 }}>
            <View style={{ paddingTop: 3 }}><Mark mark={s.tone === 'good' ? 'check' : 'bang'} tone={s.tone} /></View>
            <View style={{ flex: 1, gap: 2 }}>
              <Text variant="t15" weight="semibold">{s.title}</Text>
              <Text variant="t12" tone="text2" numeric>{expanded && s.detail ? s.detail : s.line}</Text>
            </View>
          </View>
        </View>
      ))}
    </Card>
  );
}

function MutedDot() {
  const { colors } = useTheme();
  return <View style={{ width: 8, height: 8, borderRadius: 4, backgroundColor: colors.muted }} />;
}

/** Until Daash's model exists: Garmin's prediction, its reason when stale, the target. No range, no signals, no goal bar. */
function GarminEstimateCard({ g, label }: { g: GarminEstimateVM; label: string }) {
  return (
    <Card testID="garmin-estimate">
      <SectionLabel>{label}</SectionLabel>
      {g.distance ? <Text testID="garmin-estimate-distance" variant="t15" tone="text2">{g.distance}</Text> : null}
      <View style={{ flexDirection: 'row', columnGap: 40, rowGap: 12, flexWrap: 'wrap' }}>
        <View testID="garmin-estimate-value" accessible accessibilityLabel={`Garmin’s ${g.distance ? `${g.distance.toLowerCase()} ` : ''}estimate ${g.value}${g.note ? `, ${g.note}` : ''}`} style={{ gap: 2 }}>
          <Text variant="t28" numeric>{g.value}</Text>
          <Text variant="t12" tone="text2">Garmin’s estimate</Text>
        </View>
        {g.target ? (
          <View accessible accessibilityLabel={`Your ${g.distance ? `${g.distance.toLowerCase()} ` : ''}target ${g.target}`} style={{ gap: 2 }}>
            <Text variant="t28" numeric>{g.target}</Text>
            <Text variant="t12" tone="text2">Your target</Text>
          </View>
        ) : null}
      </View>
      {g.note ? (
        <Text testID="garmin-estimate-note" variant="t12" tone="muted" numeric importantForAccessibility="no" accessibilityElementsHidden>
          {g.note.charAt(0).toUpperCase() + g.note.slice(1)}
        </Text>
      ) : null}
    </Card>
  );
}

// -- snapshot -------------------------------------------------------------------------------------------------------

function Tiles({ tiles, onOpenRun }: { tiles: Tile[]; onOpenRun?: (id: string) => void }) {
  return (
    <View testID="snapshot" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
      {tiles.map((t) => <TileCard key={t.key} t={t} onOpenRun={onOpenRun} />)}
    </View>
  );
}

function TileCard({ t, onOpenRun }: { t: Tile; onOpenRun?: (id: string) => void }) {
  const miles = useUnits() === 'mi';
  const { colors, derived } = useTheme();
  // A tile with a bar a week: a tapped one turns the figure and the line under it into that week's, so nothing moves.
  const [picked, setPicked] = useState<string | null>(null);
  const bars = t.viz?.kind === 'bars' ? t.viz.bars : null;
  const on = bars?.find((b) => b.start === picked) ?? null;
  const f = on ? { value: on.week.value, of: undefined, unit: on.week.unit } : tileFigures(t);
  const sub = on ? on.week.sub : t.sub;
  const opens = !!(t.runId && onOpenRun);
  const body = (
    <View style={{ gap: 6 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
        <Text variant="t12" tone="text2" style={{ flexShrink: 1 }}>{t.label}</Text>
        {opens ? <Icon name="chevronRight" size={16} tone="muted" /> : null}
      </View>
      <Text variant="t28" tone={(on ? on.is === 'over' : t.tone === 'warn') ? 'warn' : 'text'} numeric>
        {f.value}
        {f.of || f.unit ? <Text variant="t15" tone="text2" numeric>{` ${[f.of, f.unit].filter(Boolean).join(' ')}`}</Text> : null}
      </Text>
      {bars ? <RoomFor testID={`tile-${t.key}-sub`} tone="text2" lines={[t.sub, ...bars.map((b) => b.week.sub)]} now={sub} />
        : sub ? <Text testID={`tile-${t.key}-sub`} variant="t12" tone="text2" numeric>{sub}</Text> : null}
      {t.diff ? <Text testID={`tile-${t.key}-diff`} variant="t12" tone="muted" numeric own>{diffWords(t.diff, miles)}</Text> : null}
      {bars ? <TileBars bars={bars} on={on} onPick={(b) => setPicked(picked === b.start ? null : b.start)} /> : t.viz && t.viz.kind !== 'bars' ? <TileViz v={t.viz} /> : null}
      {bars ? <RoomFor testID={`tile-${t.key}-hint`} tone="muted" lines={[TILE_HINT.all, TILE_HINT.one]} now={on ? TILE_HINT.one : TILE_HINT.all} /> : null}
      {t.note ? <Text testID={`tile-${t.key}-note`} variant="t12" tone={t.note.tone === 'good' ? 'good' : t.note.tone === 'warn' ? 'warn' : 'text'}>{t.note.text}</Text> : null}
    </View>
  );
  const style = { flexGrow: 1, flexBasis: '40%', minWidth: 140 } as const;
  if (opens) {
    const id = t.runId!;
    // The whole tile is the button (well over 44 pt tall); pressed, it takes the card's pressed tint.
    return (
      <Pressable testID={`tile-${t.key}`} onPress={() => onOpenRun?.(id)} accessibilityRole="button"
        accessibilityLabel={unitText(t.spoken)} accessibilityHint="Opens the run"
        style={({ pressed }) => [{ ...style, backgroundColor: pressed ? derived.pressed : colors.surface, borderRadius: layout.cardRadius,
          borderWidth: layout.cardBorder, borderColor: colors.line, padding: layout.cardPadding, minHeight: MIN_TOUCH }]}>
        {body}
      </Pressable>
    );
  }
  return (
    <Card testID={`tile-${t.key}`} style={{ ...style, gap: 6 }}>
      <View accessible accessibilityLabel={unitText(t.spoken)}>{body}</View>
    </Card>
  );
}

/** One of several lines, in the room the tallest of them needs: swapping them never moves what is under it. */
function RoomFor({ testID, lines, now, tone }: { testID: string; lines: (string | null | undefined)[]; now?: string | null; tone: 'text2' | 'muted' }) {
  // Side by side in one row, each pulled back over the last, so the row is as tall as the tallest.
  return (
    <View style={{ flexDirection: 'row' }}>
      {[...new Set(lines)].map((l) => l ? (
        <View key={l} style={{ width: '100%', marginRight: '-100%', opacity: l === now ? 1 : 0 }}
          {...(l === now ? null : { accessibilityElementsHidden: true, importantForAccessibility: 'no-hide-descendants' as const })}>
          <Text testID={l === now ? testID : undefined} variant="t12" tone={tone} numeric>{l}</Text>
        </View>
      ) : null)}
    </View>
  );
}

/** A tile's bar a week, each in a column tall enough to tap. */
function TileBars({ bars, on, onPick }: { bars: TileBar[]; on: TileBar | null; onPick: (b: TileBar) => void }) {
  const t = useTheme();
  const fill = { long: t.sessionType.long, over: t.colors.warn, race: t.colors.button, hard: t.sessionType.quality, none: t.colors.line };
  return (
    <View testID="tile-viz-bars" style={{ flexDirection: 'row', gap: 4, marginTop: 30 - MIN_TOUCH }}>
      {bars.map((b, i) => (
        <Pressable key={b.start} testID={`tile-bar-${i}`} accessibilityLabel={unitText(b.week.sub)} onPress={() => onPick(b)}
          style={{ flex: 1, height: MIN_TOUCH, justifyContent: 'flex-end' }}>
          <View style={{ height: Math.max(3, Math.round(b.h * 30)), borderRadius: 2, backgroundColor: fill[b.is], opacity: on && on !== b ? 0.35 : 1 }} />
        </Pressable>
      ))}
    </View>
  );
}

/** A tile's small picture: decoration, the tile's words say what it shows. */
function TileViz({ v }: { v: Exclude<TileVizVM, { kind: 'bars' }> }) {
  const t = useTheme();
  if (v.kind === 'split') {
    return (
      <View testID="tile-viz-split" style={{ flexDirection: 'row', height: 8, borderRadius: 4, overflow: 'hidden', backgroundColor: t.colors.line }}>
        <View style={{ flex: v.easy, backgroundColor: t.sessionType.easy }} />
        <View style={{ flex: v.mid, backgroundColor: t.colors.button }} />
        <View style={{ flex: v.hard, backgroundColor: t.sessionType.quality }} />
      </View>
    );
  }
  if (v.kind === 'goal') {
    // How far the longest run is toward the plan's longest: the long-run colour on the line colour.
    return (
      <View testID="tile-viz-goal" style={{ height: 8, borderRadius: 4, overflow: 'hidden', backgroundColor: t.colors.line }}>
        <View style={{ width: `${Math.round(v.done * 100)}%`, height: 8, backgroundColor: t.sessionType.long }} />
      </View>
    );
  }
  const w = 140, h = 28;
  const lo = Math.min(...v.points), hi = Math.max(...v.points);
  const span = hi - lo || 1;
  const pts = v.points.map((p, i) => [2 + (i * (w - 4)) / (v.points.length - 1), h - 3 - ((p - lo) / span) * (h - 6)]);
  const color = v.tone === 'good' ? t.colors.good : v.tone === 'warn' ? t.colors.warn : t.colors.muted;
  const [lx, ly] = pts[pts.length - 1];
  return (
    <Svg testID="tile-viz-spark" width={w} height={h} viewBox={`0 0 ${w} ${h}`}>
      <Polyline points={pts.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ')} fill="none" stroke={color} strokeWidth={2}
        strokeLinejoin="round" strokeLinecap="round" />
      <Circle cx={lx} cy={ly} r={3} fill={color} />
    </Svg>
  );
}

function RecapRow({ recap, onShare }: { recap: { month: string; text: string }; onShare?: (text: string) => void }) {
  const [shown, setShown] = useState(false);
  return (
    <View testID="recap" style={{ gap: 4 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <TextLink testID="recap-link" label={`Month recap · ${recap.month}`} onPress={() => setShown(!shown)}
          hint={shown ? 'Hides the recap' : 'Shows the recap'} style={{ flexShrink: 1 }} />
        {onShare ? <IconButton testID="recap-share" icon="share" variant="small" label={`Share the ${recap.month} recap`} onPress={() => onShare(unitText(`${recap.month}: ${recap.text}`))} /> : null}
      </View>
      {shown ? <Text testID="recap-text" variant="t15" tone="text2" numeric>{recap.text}</Text> : null}
    </View>
  );
}

// -- fitness --------------------------------------------------------------------------------------------------------

function FitnessCard({ f, first, open, onTab }: { f: Fitness; first: boolean; open: ProgressOpen; onTab?: (tab: FitnessTab) => void }) {
  const tabs = fitnessTabs(f);
  const [tab, setTab] = useState<FitnessTab>(open && tabs.includes(open) ? open : tabs[0]);
  const [expanded, setExpanded] = useState(!!open);
  const [kind, setKind] = useState(0);
  const options = FITNESS_TABS.filter((t) => tabs.includes(t.key)).map((t) => ({ key: t.key, label: t.label, testID: `fitness-tab-${t.key}` }));
  const quality = f.quality?.kinds ?? [];
  const k = quality[Math.min(kind, quality.length - 1)];
  const drift = f.long?.drift?.length ? driftLine(f.long.drift) : null;
  const detail = tab === 'long' && f.long?.drift?.length ? (
    <View testID="long-detail" style={{ gap: 8 }}>
      {f.long.drift.map((r) => (
        <View key={r.date} accessible accessibilityLabel={unitText(`${shortDate(r.date)}, ${r.km} kilometres, drift ${r.bpm} beats per minute`)}
          style={{ flexDirection: 'row', gap: 12 }}>
          <Text variant="t12" tone="muted" numeric style={{ width: 52 }}>{shortDate(r.date)}</Text>
          <Text variant="t15" numeric style={{ flex: 1 }}>{`${r.km} km`}</Text>
          <Text variant="t15" weight="semibold" numeric>{`${r.bpm >= 0 ? '+' : '−'}${Math.abs(r.bpm)} bpm`}</Text>
        </View>
      ))}
      <Text variant="t12" tone="muted">{DRIFT_NOTE}</Text>
    </View>
  ) : tab === 'quality' ? (
    <Text testID="quality-detail" variant="t12" tone="muted">{QUALITY_NOTE}</Text>
  ) : undefined;
  return (
    <Card variant="collapsible" testID="fitness" label="Fitness" expanded={expanded} onToggle={setExpanded} detail={detail}>
      {options.length > 1 ? <Segmented testID="fitness-tabs" options={options} value={tab} onChange={(t) => { setTab(t); onTab?.(t); }} tone="bg" /> : null}
      {tab === 'easy' && f.easy ? (
        <>
          <Text variant="t20" accessibilityRole="header" numeric>{easyHeadline(f.easy, first)}</Text>
          <EasyChart e={f.easy} />
          {f.easy.easyShare != null ? (
            <Status testID="easy-share" size={15} tone={f.easy.easyShare >= 80 ? 'good' : 'warn'} mark={f.easy.easyShare >= 80 ? 'check' : 'up'}
              word={`Easy days actually easy: ${Math.round(f.easy.easyShare)}% this week`} />
          ) : null}
          {f.easy.easyShare != null ? <EasyShareChart share={f.easy.easyShare} /> : null}
        </>
      ) : null}
      {tab === 'quality' && k ? (
        <>
          <Text variant="t20" accessibilityRole="header" numeric>{qualityHeadline(k)}</Text>
          {quality.length > 1 ? (
            <View accessibilityRole="tablist" style={{ flexDirection: 'row', gap: 8, flexWrap: 'wrap' }}>
              {quality.map((q, i) => <Chip key={q.key} label={q.label} on={q.key === k.key} onPress={() => setKind(i)} testID={`quality-kind-${q.key}`} />)}
            </View>
          ) : null}
          <QualityChart key={k.key} k={k} />
          <ChartKey items={[{ shape: 'dot', word: 'Rep pace' }, { shape: 'ring', word: 'Rep heart rate' }]} />
        </>
      ) : null}
      {tab === 'long' && f.long ? (
        <>
          <Text variant="t20" accessibilityRole="header" numeric>{longHeadline(f.long)}</Text>
          <LongChart l={f.long} />
          {drift ? <Text testID="drift" variant="t15" numeric>{drift}</Text> : null}
          <ChartKey items={[{ shape: 'done', word: 'Longest run' }, ...(f.long.weeks.some((w) => w.plannedKm != null) ? [{ shape: 'planned' as const, word: 'Planned' }] : []), ...(f.long.weeks.some((w) => longBar(w)?.race) ? [{ shape: 'race' as const, word: 'Race' }] : []), ...(f.long.peak ? [{ shape: 'band' as const, word: `Peak ${peakKmWords(f.long.peak)}` }] : [])]} />
        </>
      ) : null}
    </Card>
  );
}

function Chip({ label, on, onPress, testID }: { label: string; on: boolean; onPress: () => void; testID: string }) {
  const { colors } = useTheme();
  const slop = (MIN_TOUCH - 30) / 2;
  return (
    <Pressable testID={testID} onPress={onPress} accessibilityRole="tab" accessibilityLabel={label} accessibilityState={{ selected: on }}
      hitSlop={{ top: slop, bottom: slop }}
      style={{ minHeight: 30, minWidth: MIN_TOUCH, paddingHorizontal: 12, borderRadius: 999, alignItems: 'center', justifyContent: 'center',
        backgroundColor: on ? colors.text : 'transparent', borderWidth: 1, borderColor: on ? colors.text : colors.muted }}>
      <Text variant="t12" weight="semibold" tone={on ? 'bg' : 'text'} style={{ fontWeight: '600' }}>{label}</Text>
    </Pressable>
  );
}

// -- weekly volume and records --------------------------------------------------------------------------------------

function VolumeCard({ v, open, onTrim, onAsk }: { v: VolumeVM; open: boolean; onTrim?: () => void; onAsk?: () => void }) {
  const [expanded, setExpanded] = useState(open);
  const stats = volumeStats(v);
  return (
    <Card variant="collapsible" testID="volume" label="Weekly volume" expanded={expanded} onToggle={setExpanded}
      detail={(
        <View testID="volume-detail" style={{ gap: 12 }}>
          <Text variant="t12" tone="muted">{volumeNote(v)}</Text>
        </View>
      )}>
      {stats.length ? (
        <View testID="volume-stats" accessible accessibilityLabel={v.headline} style={{ flexDirection: 'row', gap: 12 }}>
          {stats.map((st) => <Stat key={st.label} label={st.label} value={st.value} sub={st.sub} tone={st.warn ? 'warn' : 'text'} />)}
        </View>
      ) : <Text variant="t20" accessibilityRole="header" numeric>{v.headline}</Text>}
      <VolumeChart v={v} />
      <VolumeLegend v={v} />
      {v.line ? (
        <View testID="volume-line" style={{ flexDirection: 'row', gap: 10 }}>
          {v.line.warn ? <View style={{ paddingTop: 3 }}><Mark mark="bang" tone="warn" /></View> : null}
          <View style={{ flex: 1, gap: 4 }}>
            <Text variant="t15" numeric>{v.line.text}</Text>
            {v.line.warn && onAsk ? <TextLink testID="volume-ask" label="Ask the coach about this week" onPress={onAsk} /> : null}
          </View>
        </View>
      ) : null}
      {v.warning ? (
        <View testID="load-warning" style={{ flexDirection: 'row', gap: 10 }}>
          <View style={{ paddingTop: 3 }}><Mark mark="bang" tone="warn" /></View>
          <View style={{ flex: 1 }}>
            <Text variant="t15">{v.warning}</Text>
            {v.trim && onTrim ? <TextLink testID="trim" label={v.trim} onPress={onTrim} /> : null}
          </View>
        </View>
      ) : null}
      {v.hits ? <HitDots hits={v.hits} /> : null}
    </Card>
  );
}

function Stat({ label, value, sub, tone = 'text' }: { label: string; value: string; sub: string; tone?: 'text' | 'warn' }) {
  return (
    <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
      <Text variant="label" numeric>{label}</Text>
      <Text variant="t20" tone={tone} numeric>{value}</Text>
      <Text variant="t12" tone="text2" numeric>{sub}</Text>
    </View>
  );
}

/** What there isn't enough for yet: each with what it will show and how close it is. Quiet, and gone once everything shows. */
function ComingCard({ rows }: { rows: ComingVM[] }) {
  return (
    <Card testID="coming">
      <View style={{ gap: 4 }}>
        <SectionLabel>{COMING_TITLE}</SectionLabel>
        <Text variant="t12" tone="muted">{COMING_NOTE}</Text>
      </View>
      {rows.map((c, i) => (
        <View key={c.key} style={{ gap: 12 }}>
          {i > 0 ? <Divider /> : null}
          <View testID={`coming-${c.key}`} accessible accessibilityLabel={unitText(comingSpoken(c))} style={{ gap: 6 }}>
            <Text variant="t15" weight="semibold">{c.title}</Text>
            <Text variant="t12" tone="text2" numeric>{c.text}</Text>
            {c.dots ? (
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
                {Array.from({ length: c.dots.need }, (_, n) => <Dot key={n} on={n < c.dots!.have} />)}
                <Text variant="t12" tone="text2" numeric style={{ marginLeft: 4, flexShrink: 1 }}>{c.dots.words}</Text>
              </View>
            ) : null}
          </View>
        </View>
      ))}
    </Card>
  );
}

function Dot({ on }: { on: boolean }) {
  const { colors } = useTheme();
  return <View style={on ? { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.text }
    : { width: 10, height: 10, borderRadius: 5, borderWidth: 1.5, borderColor: colors.muted }} />;
}

/** "Plan reached ● ● ○ ● ○ ○ 3 of last 6 weeks": filled where the week reached 80% of its plan, oldest first. */
function HitDots({ hits }: { hits: NonNullable<VolumeVM['hits']> }) {
  const { colors } = useTheme();
  const words = hitWords(hits);
  return (
    <View testID="volume-hits" accessible accessibilityLabel={words.spoken}
      style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12, borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 12 }}>
      <Text variant="t15" tone="text2">Plan reached</Text>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6, flexShrink: 1 }}>
        {hits.marks.map((ok, i) => <Dot key={i} on={ok} />)}
        <Text variant="t15" numeric style={{ marginLeft: 4, flexShrink: 1 }}>{words.text}</Text>
      </View>
    </View>
  );
}

function LoadCard({ l }: { l: LoadVM }) {
  return (
    <Card testID="load">
      <SectionLabel>Training load</SectionLabel>
      <Text variant="t15" numeric>{l.headline}</Text>
      <LoadChart l={l} />
      <LoadLegend l={l} />
      <Text variant="t12" tone="muted">{LOAD_NOTE}</Text>
    </Card>
  );
}

const RECORDS_SHOWN = 3;

function Records({ rows }: { rows: RecordRow[] }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, RECORDS_SHOWN);
  const more = rows.length > RECORDS_SHOWN;
  return (
    <Card testID="records">
      <SectionLabel right={more ? <TextLink testID="records-all" size={12} label={all ? 'Show fewer' : `See all ${rows.length}`} onPress={() => setAll(!all)} /> : undefined}>
        {RECORDS_TITLE}
      </SectionLabel>
      {shown.map((r, i) => (
        <View key={`${r.title}-${r.date}`} style={{ gap: 12 }}>
          {i > 0 ? <Divider /> : null}
          <View testID={`record-${i}`} accessible accessibilityLabel={`${r.title}, ${r.value}, ${recordWhen(r)}`}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <View style={{ flex: 1, gap: 2 }}>
              <Text variant="t15" weight="semibold">{r.title}</Text>
              <Text variant="t12" tone="muted" numeric>{recordWhen(r)}</Text>
            </View>
            <Text variant="t15" weight="semibold" numeric>{r.value}</Text>
          </View>
        </View>
      ))}
    </Card>
  );
}
