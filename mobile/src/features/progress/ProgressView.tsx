// Progress (design brief, N07): at most four sections, each a card, and at most three charts in view:
//   1. Race estimate (collapsible): the headline, the estimate with its range and status, the goal bar,
//      Garmin's own line and three signals; open, the longer signal lines, what would sharpen it and how
//      it is worked out. Until Daash's model exists (no estimate from the server): Garmin's estimate, with its reason
//      when stale, and no range or signals.
//   2. Snapshot: four number tiles, then the month recap link and its share icon.
//   3. Fitness (collapsible): Easy / Quality / Long runs, one headline and one chart per tab.
//   4. Weekly volume (collapsible): 12 weeks of bars, each planned week's 80% target as a dashed mark and how many
//      weeks reached it; open, the week-on-week changes. Then training load against each week's band, and PBs and firsts.
// With a plan, a strip of its phases (Block's, initials where a name does not fit) sits under the race estimate.
// Every number is the server's or computed from its numbers (model.ts); a section without data is left
// out, and the screen with nothing says so in one line. No primary action here: nothing takes the accent
// but the chart's "now" marks.
import { useState } from 'react';
import { Pressable, View } from 'react-native';

import { mmss, shortDate } from '../../domain/format';
import { distance, paceSeconds, unitText } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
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
  driftLine, easyHeadline, km1, peakKmWords, EMPTY_WORDS, FITNESS_TABS, fitnessTabs, longHeadline, qualityHeadline,
  type EstimateVM, type Fitness, type FitnessTab, type GarminEstimateVM, type LoadVM, type ProgressVM, type RecordRow, type Tile, type VolumeVM,
} from './model';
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
};

const Divider = () => {
  const { colors } = useTheme();
  return <View style={{ height: 1, backgroundColor: colors.line }} />;
};

export function ProgressView({ vm, open = null, actions = {} }: { vm: ProgressVM; open?: ProgressOpen; actions?: ProgressActions }) {
  const first = !!vm.sync;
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

      {vm.empty ? (
        <Card testID="progress-empty"><Text variant="t15" tone="text2">{EMPTY_WORDS}</Text></Card>
      ) : null}

      {vm.estimate?.kind === 'estimate' ? <EstimateCard e={vm.estimate} label={vm.raceLabel} open={!!open} /> : null}
      {vm.estimate?.kind === 'garmin' ? <GarminEstimateCard g={vm.estimate} label={vm.raceLabel} /> : null}

      {vm.plan ? <Card testID="progress-plan"><SectionLabel>Your plan</SectionLabel><PlanStrip p={vm.plan} /></Card> : null}

      {vm.tiles.length ? <Tiles tiles={vm.tiles} /> : null}
      {vm.recap ? <RecapRow recap={vm.recap} onShare={actions.shareRecap} /> : null}

      {vm.fitness ? <FitnessCard f={vm.fitness} first={first} open={open} /> : null}
      {vm.volume ? <VolumeCard v={vm.volume} open={!!open} onTrim={actions.trim} onAsk={actions.askWeek} /> : null}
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

/** A tile's figures, in the runner's unit: km and pace per km underneath (model.ts), miles and per mile for a Garmin set to miles. */
function tileFigures(t: Tile, miles: boolean): { value: string; of?: string; unit?: string } {
  if (!miles) return { value: t.value, of: t.of, unit: t.unit };
  if (t.km != null) return { value: km1(distance(t.km)), of: t.ofKm != null ? `of ${km1(distance(t.ofKm))}` : t.of, unit: 'mi' };
  if (t.paceKm != null) return { value: mmss(paceSeconds(t.paceKm)), of: t.of, unit: '/mi' };
  return { value: t.value, of: t.of, unit: t.unit };
}

function Tiles({ tiles }: { tiles: Tile[] }) {
  const miles = useUnits() === 'mi';
  return (
    <View testID="snapshot" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
      {tiles.map((t) => {
        const f = tileFigures(t, miles);
        return (
          <Card key={t.key} testID={`tile-${t.key}`} style={{ flexGrow: 1, flexBasis: '40%', minWidth: 140, gap: 4 }}>
            <View accessible accessibilityLabel={unitText(t.spoken)} style={{ gap: 4 }}>
              <Text variant="t12" tone="text2">{t.label}</Text>
              <Text variant="t20" numeric>
                {f.value}
                {f.of || f.unit ? <Text variant="t15" tone="text2" numeric>{` ${[f.of, f.unit].filter(Boolean).join(' ')}`}</Text> : null}
              </Text>
              {t.sub ? <Text variant="t12" tone="text2" numeric>{t.sub}</Text> : null}
            </View>
          </Card>
        );
      })}
    </View>
  );
}

function RecapRow({ recap, onShare }: { recap: { month: string; text: string }; onShare?: (text: string) => void }) {
  const [shown, setShown] = useState(false);
  return (
    <View testID="recap" style={{ gap: 4 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <TextLink testID="recap-link" label={`Month recap · ${recap.month}`} onPress={() => setShown(!shown)}
          hint={shown ? 'Hides the recap' : 'Shows the recap'} style={{ flexShrink: 1 }} />
        {onShare ? <IconButton testID="recap-share" icon="share" variant="small" label={`Share the ${recap.month} recap`} onPress={() => onShare(recap.text)} /> : null}
      </View>
      {shown ? <Text testID="recap-text" variant="t15" tone="text2" numeric>{recap.text}</Text> : null}
    </View>
  );
}

// -- fitness --------------------------------------------------------------------------------------------------------

function FitnessCard({ f, first, open }: { f: Fitness; first: boolean; open: ProgressOpen }) {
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
      <Text variant="t12" tone="muted">Cardiac drift: how much heart rate rose in the second half of a long run at steady pace. Runs with big pace changes are left out.</Text>
    </View>
  ) : tab === 'quality' ? (
    <Text testID="quality-detail" variant="t12" tone="muted">Reps only, warm-up and recoveries left out. Sessions are grouped by type from the plan, or by pace and structure for imported runs.</Text>
  ) : undefined;
  return (
    <Card variant="collapsible" testID="fitness" label="Fitness" expanded={expanded} onToggle={setExpanded} detail={detail}>
      {options.length > 1 ? <Segmented testID="fitness-tabs" options={options} value={tab} onChange={setTab} tone="bg" /> : null}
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
          <QualityChart k={k} />
          <ChartKey items={[{ shape: 'dot', word: 'Rep pace' }, { shape: 'ring', word: 'Rep heart rate' }]} />
        </>
      ) : null}
      {tab === 'long' && f.long ? (
        <>
          <Text variant="t20" accessibilityRole="header" numeric>{longHeadline(f.long)}</Text>
          <LongChart l={f.long} />
          {drift ? <Text testID="drift" variant="t15" numeric>{drift}</Text> : null}
          <ChartKey items={[{ shape: 'done', word: 'Longest run' }, { shape: 'planned', word: 'Planned' }, ...(f.long.peak ? [{ shape: 'band' as const, word: `Peak ${peakKmWords(f.long.peak)}` }] : [])]} />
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
  return (
    <Card variant="collapsible" testID="volume" label="Weekly volume" expanded={expanded} onToggle={setExpanded}
      detail={(
        <View testID="volume-detail" style={{ gap: 12 }}>
          {v.changes ? <Text variant="t15" tone="text2" numeric>{v.changes}</Text> : null}
          <Text variant="t12" tone="muted">Bars marked ↑ are more than 10% up on the km run the week before (this week by its plan). An observation to watch, not a rule. Weeks before your plan started have no planned outline.</Text>
        </View>
      )}>
      <Text variant="t20" accessibilityRole="header" numeric>{v.headline}</Text>
      {v.insight ? <Text testID="volume-insight" variant="t15" tone="text2" numeric>{v.insight}</Text> : null}
      <VolumeChart v={v} />
      <VolumeLegend v={v} />
      {v.consistency ? <Text testID="volume-consistency" variant="t15" numeric>{v.consistency}</Text> : null}
      {v.ramp ? (
        <View testID="volume-ramp" style={{ flexDirection: 'row', gap: 10 }}>
          <View style={{ paddingTop: 3 }}><Mark mark="bang" tone="warn" /></View>
          <View style={{ flex: 1 }}>
            <Text variant="t15" numeric>{v.ramp}</Text>
            {onAsk ? <TextLink testID="volume-ask" label="Ask the coach about this week" onPress={onAsk} /> : null}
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
    </Card>
  );
}

function LoadCard({ l }: { l: LoadVM }) {
  return (
    <Card testID="load">
      <SectionLabel>Training load</SectionLabel>
      <Text variant="t15" numeric>{l.headline}</Text>
      <LoadChart l={l} />
      <LoadLegend l={l} />
      <Text variant="t12" tone="muted">Each week’s load against the band its plan allows. An observation to watch, not a rule.</Text>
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
        PBs and firsts
      </SectionLabel>
      {shown.map((r, i) => (
        <View key={`${r.title}-${r.date}`} style={{ gap: 12 }}>
          {i > 0 ? <Divider /> : null}
          <View testID={`record-${i}`} accessible accessibilityLabel={`${r.title}, ${r.value}, ${shortDate(r.date)}`}
            style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <View style={{ flex: 1, gap: 2 }}>
              <Text variant="t15" weight="semibold">{r.title}</Text>
              <Text variant="t12" tone="muted" numeric>{shortDate(r.date)}</Text>
            </View>
            <Text variant="t15" weight="semibold" numeric>{r.value}</Text>
          </View>
        </View>
      ))}
    </Card>
  );
}
