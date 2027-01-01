// Run Detail (design brief N03, one take: Dec 19): one recorded run read back by the server's run analysis.
// What the run meant is said once, at the top: the caps line (day, time, session type), the name (28), the
// status line (how it went and what it counts for, one dot: "On target · Counts as done"), the verdict (20)
// and, with the Coach on, the take as its second line (the one thing the run showed and what it means, the
// same words Today's Done today card shows: today/coachNote.ts), then "How did that feel?" and the one primary,
// "Ask the coach", where a runner who wants more goes. Everything under that is numbers: the stats card
// with the rep plan, "Planned and run" (the rep bars
// against the target band, or a run without reps km by km with its heart rate, and the step table; "Km by km" alone
// for a run with no plan), "Last time" (the same kind of session before,
// as a table), the splits (closed). Share is the small icon in the header (RunScreen). Every word and number
// is the server's (model.ts). A ride has the same top and stats, then its own cards (RideCards.tsx). A section whose data the server left out is not drawn, and a value the run
// lacks is "—".
import { useEffect, useRef } from 'react';
import { Pressable, ScrollView, useWindowDimensions, View, type NativeScrollEvent, type NativeSyntheticEvent } from 'react-native';

import { track } from '../../analytics/analytics';
import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { SectionLabel } from '../../ui/SectionLabel';
import { TypeTag } from '../../ui/session/TypeTag';
import { Status, wordsOf, type StatusPart, type StatusTone } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { RaceCards } from './RaceCards';
import { shown } from './format';
import { CompareCard } from './Insights';
import { KmChart, kmsOf } from './KmChart';
import { chipType, runStatus, type RunDetail, type RunResponse, type Stat } from './model';
import { PlannedChart } from './PlannedChart';
import { RideChart, RideSplits, ZonesCard } from './RideCards';
import { Splits } from './Splits';
import { StepTable } from './StepTable';
import { distance, unitName } from '../../domain/units';
import { useUnits } from '../../ui/useUnits';
import { FeelInput } from '../coach/FeelInput';
import { afterText } from '../today/coachNote';
import type { FeelLevel, RunFeel } from '../coach/model';

/** "How did that feel?" (Dec 18): with the Coach on, what the runner said about this run, and how to save it. */
export type FeelProps = { value: RunFeel; save: (level: FeelLevel, note: string) => Promise<void> };

export const ASK_ABOUT_RUN = 'Ask the coach';
export const ASK_ABOUT_RACE = 'Ask the coach';

// From here the four stat tiles go two by two: a pace and its planned range need the room.
const WRAP_AT = 1.5;

/** The status line (Dec 19): how the run went against its targets and what it counts for, as one line with
 * one dot ("On target · Counts as done"). An easy run run harder than planned takes the amber word. A run
 * with no status and no check (part of a session, not on the plan) is a plain muted line. A run well short of
 * its session says so between the two, in amber, and what was on target (Dec 26): "Heart rate on target · 8 of
 * 12 km · Counts as done". */
function statusLine(d: RunDetail): { tone: StatusTone | null; parts: StatusPart[] } | null {
  const status = runStatus(d);
  const easy = d.view === 'easy' && d.easy_check ? { tone: 'warn' as const, word: d.easy_check.head } : null;
  const head = d.effect?.head ?? null;
  const lead = status ?? easy;
  const short = d.effect?.short;
  const rest: StatusPart[] = [...(short ? [{ text: short.text, tone: 'warn' as const }] : []), ...(head ? [{ text: head }] : [])];
  if (lead) return { tone: lead.tone, parts: [{ text: (lead.tone === 'good' && short?.on) || lead.word }, ...rest] };
  if (!head) return null;
  return { tone: head === 'Counts as done' ? 'good' : null, parts: rest };
}

/** A session saved as several runs: "2 runs counted together", then each of the others, opening its own screen. */
function Outing({ outing, onOpen }: { outing: NonNullable<RunDetail['outing']>; onOpen?: (id: string) => void }) {
  return (
    <View testID="outing" style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 8 }}>
      <Text variant="t12" tone="muted">{outing.text}</Text>
      {outing.runs.map((r) => (
        <Pressable key={r.activity_id} testID={`outing-${r.activity_id}`} disabled={!onOpen} accessibilityRole="button" accessibilityLabel={r.text}
          accessibilityHint="Opens this run" onPress={() => onOpen?.(r.activity_id)}
          style={({ pressed }) => ({ minHeight: 48, flexDirection: 'row', alignItems: 'center', gap: 2, opacity: pressed ? 0.6 : 1 })}>
          <Text variant="t12" weight="semibold" numeric>{r.text}</Text>
          {onOpen ? <Icon name="chevronRight" size={14} tone="muted" /> : null}
        </Pressable>
      ))}
    </View>
  );
}

function Header({ d, take, onOpen }: { d: RunDetail; take: string | null; onOpen?: (id: string) => void }) {
  const line = statusLine(d);
  return (
    <View style={{ gap: 16 }}>
      <View testID="run-header" style={{ gap: 4 }}>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center' }}>
          {d.when ? <Text variant="label" numeric>{`${d.when} · `}</Text> : null}
          <TypeTag type={chipType(d)} label={d.type_label} size={12} caps />
        </View>
        <Text variant="t28" accessibilityRole="header">{d.name}</Text>
        {d.planned_line ? <Text variant="t12" tone="muted">{d.planned_line}</Text> : null}
        {d.outing?.runs.length ? <Outing outing={d.outing} onOpen={onOpen} /> : null}
      </View>
      <View style={{ gap: 4 }}>
        {line?.tone ? <Status testID="run-status" tone={line.tone} word={wordsOf(line.parts)} parts={line.parts} />
          : line ? <Text testID="run-status" variant="t12" weight="semibold" tone="muted">{wordsOf(line.parts)}</Text> : null}
        <Text testID="verdict" variant="t20" numeric>{d.verdict}</Text>
        {take ? (
          <View testID="coach-line" style={{ marginTop: 4 }}>
            <Text testID="coach-note-text" variant="t15" tone="text2" numeric>{take}</Text>
          </View>
        ) : null}
      </View>
    </View>
  );
}

/** Three or four figures; the run's plan line under them. A tile keeps its own plan line only when the card has none. */
export function StatRow({ stats, plans = true }: { stats: Stat[]; plans?: boolean }) {
  const { fontScale } = useWindowDimensions();
  const wrap = fontScale >= WRAP_AT || stats.length > 4;
  return (
    <View testID="stats" style={{ flexDirection: 'row', flexWrap: wrap ? 'wrap' : 'nowrap', rowGap: 12, columnGap: 8 }}>
      {stats.map((s, i) => (
        <View key={`${i}:${s.l}`} accessible accessibilityLabel={[`${shown(s.v)} ${s.l}`, s.plan].filter(Boolean).join(', ')}
          style={{ flexBasis: wrap ? '47%' : 0, flexGrow: 1, gap: 2, minWidth: 0 }}>
          <Text variant="t20" numeric>{shown(s.v)}</Text>
          <Text variant="t12" tone="muted">{s.l}</Text>
          {plans && s.plan ? <Text variant="t12" tone="muted" numeric>{s.plan}</Text> : null}
        </View>
      ))}
    </View>
  );
}

/** "Rep plan 3:45–3:55 /km": the target band as the server wrote it, with the pace unit. */
const repPlan = (d: RunDetail): string | null =>
  d.chart?.band?.kind === 'pace' && d.chart.band.text ? `${d.chart.band.text} ${d.pace_unit ?? '/km'}` : null;

function Detail({ d, coach, onAsk, feel, onOpen }: { d: RunDetail; coach: boolean; onAsk: () => void; feel?: FeelProps | null; onOpen?: (id: string) => void }) {
  const view = d.view ?? (d.planned_and_run ? 'steps' : 'plain');
  const chart = d.chart?.mode === 'steps' && (d.chart.parts?.length ?? 0) >= 2 ? d.chart : null;
  // A run without reps is drawn km by km, with where its plan ended (Dec 25, as on the web).
  const kms = kmsOf(d.chart).length ? d.chart! : null;
  const rows = view !== 'plain' && d.planned_and_run?.length ? d.planned_and_run : null;
  const miles = d.unit === 'mi';
  const plan = repPlan(d);
  const take = coach ? afterText(d) : null;
  return (
    <>
      <Header d={d} take={take} onOpen={onOpen} />
      {coach ? (
        // "How did that feel?" and the screen's one primary, under the take.
        <View testID="run-coach" style={{ gap: 12 }}>
          {feel ? <FeelInput testID="feel" quiet feel={feel.value} onSave={feel.save} /> : null}
          <View testID="coach-ask">
            <Button kind="primary" full label={d.race ? ASK_ABOUT_RACE : ASK_ABOUT_RUN} onPress={onAsk} />
          </View>
        </View>
      ) : null}
      {d.stats.length || d.credit ? (
        <Card testID="stats-card">
          {d.stats.length ? <StatRow stats={d.stats} plans={!plan} /> : null}
          {plan || d.credit ? (
            <View style={{ gap: 2 }}>
              {plan ? <Text testID="rep-plan" variant="t12" tone="muted" numeric>{`Rep plan ${plan}`}</Text> : null}
              {d.credit ? <Text testID="credit" variant="t12" tone="muted">{d.credit}</Text> : null}
            </View>
          ) : null}
        </Card>
      ) : null}
      {d.race ? <RaceCards race={d.race} /> : null}
      {rows ? (
        <Card testID="planned-and-run">
          <SectionLabel right={plan ? <Text variant="t12" tone="muted" numeric>{`target ${plan}`}</Text> : undefined}>Planned and run</SectionLabel>
          {chart ? <PlannedChart chart={chart} /> : kms ? <KmChart chart={kms} colour={d.colour} miles={miles} /> : null}
          <StepTable d={d} rows={rows} onOpen={onOpen} />
        </Card>
      ) : kms ? (
        <Card testID="km-by-km">
          <SectionLabel>{d.chart_title ?? (miles ? 'Mile by mile' : 'Km by km')}</SectionLabel>
          <KmChart chart={kms} colour={d.colour} miles={miles} />
        </Card>
      ) : null}
      {d.ride ? <RideChart d={d} /> : null}
      {d.ride ? <ZonesCard zones={d.zones} /> : null}
      {!rows && d.alignment?.note ? <Text testID="alignment-note" variant="t12" tone="muted">{d.alignment.note}</Text> : null}
      <CompareCard compare={d.compare} unit={d.pace_unit ?? '/km'} />
      {d.splits?.length ? d.ride ? <RideSplits d={d} rows={d.splits} /> : <Splits d={d} rows={d.splits} /> : null}
    </>
  );
}

/** A server that doesn't send the analysis yet: what it does send, and a plain line, no numbers of our own. */
function Older({ res }: { res: RunResponse }) {
  useUnits();
  const tiles: Stat[] = [{ v: res.totalKm != null ? distance(res.totalKm).toFixed(1) : '', l: unitName() }, { v: res.duration ?? '', l: 'time' }];
  return (
    <>
      <View testID="run-header" style={{ gap: 4 }}>
        {res.type && res.typeLabel ? <TypeTag type={res.type} label={res.typeLabel} size={12} caps /> : null}
        <Text variant="t28" accessibilityRole="header" own>{shown(res.title)}</Text>
        {res.when ? <Text variant="t12" tone="muted" numeric>{res.when}</Text> : null}
      </View>
      <Card><StatRow stats={tiles} /></Card>
      <Card testID="run-older" style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
        <Icon name="info" tone="muted" />
        <Text variant="t15" tone="text2" style={{ flex: 1 }}>The full run analysis isn’t available yet.</Text>
      </Card>
    </>
  );
}

/** `coach`: the Coach is on (the screen decides; with it off nothing of the Coach's is drawn). */
export function RunView({ res, coach, onAsk, onScrolled, onOpen, feel = null }: {
  res: RunResponse; coach: boolean; onAsk: () => void;
  /** Opens another run the session was saved as (its cool-down on its own). */
  onOpen?: (id: string) => void;
  feel?: FeelProps | null;
  /** Whether the content has scrolled under the header (the screen draws the header's edge then: RunScreen). */
  onScrolled?: (scrolled: boolean) => void;
}) {
  const { colors } = useTheme();
  const under = useRef(false);
  // race_result_viewed: once per view of a race (not per render), two yes/no answers and nothing the card said.
  const race = res.detail?.race;
  const raceId = res.detail?.activity_id;
  useEffect(() => {
    if (race) track('race_result_viewed', { beat_goal: race.beat_goal === true, has_goal: race.has_goal === true });
  }, [raceId, !!race]); // eslint-disable-line react-hooks/exhaustive-deps
  const onScroll = (e: NativeSyntheticEvent<NativeScrollEvent>) => {
    const now = e.nativeEvent.contentOffset.y > 0;
    if (now !== under.current) { under.current = now; onScrolled?.(now); }
  };
  return (
    <ScrollView testID="run" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      onScroll={onScrolled ? onScroll : undefined} scrollEventThrottle={onScrolled ? 32 : undefined}
      contentContainerStyle={{ ...READABLE, paddingHorizontal: layout.screenMargin, paddingTop: 4, paddingBottom: 24, gap: layout.cardGap }}>
      {res.detail ? <Detail d={res.detail} coach={coach} onAsk={onAsk} feel={feel} onOpen={onOpen} /> : <Older res={res} />}
    </ScrollView>
  );
}
