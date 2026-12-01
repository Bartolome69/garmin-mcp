// Run Detail: one recorded run read back by the server's run analysis, top to bottom: the header,
// the verdict (one sentence), the stat row, then for a structured session "Planned and run" (the
// chart and the step table), what the reps showed, how it compares with last time and the splits,
// closed; for an easy or unstructured run its pace at heart rate against the runner's recent easy
// runs, and the splits. Then what the run counts for, and the two buttons. Every word and number is
// the server's (model.ts): this file lays them out and works nothing out. A section whose data the
// server left out is not drawn, and a value the run lacks is "—".
import { ScrollView, useWindowDimensions, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { READABLE } from '../../ui/Screen';
import { TypeChip } from '../../ui/session/TypeChip';
import { Text } from '../../ui/Text';
import { EasyCheck, EffectCard } from './Cards';
import { sessionToken } from './colour';
import { shown } from './format';
import { CompareLine, EasyTrendNote, RepInsights, SectionTitle } from './Insights';
import { chipType, type RunDetail, type RunResponse, type Stat } from './model';
import { PlannedChart } from './PlannedChart';
import { Splits } from './Splits';
import { StepTable } from './StepTable';

// From here the four stat tiles go two by two: a pace and its planned range need the room.
const WRAP_AT = 1.5;

function Header({ d }: { d: RunDetail }) {
  const meta = [d.when, d.credit].filter(Boolean).join(' · ');
  return (
    <View testID="run-header" style={{ gap: 6 }}>
      <TypeChip type={chipType(d)} label={d.type_label} />
      <Text variant="title" accessibilityRole="header">{d.name}</Text>
      {d.planned_line ? <Text variant="footnote" tone="muted">{d.planned_line}</Text> : null}
      {meta ? <Text variant="footnote" tone="muted" numeric>{meta}</Text> : null}
    </View>
  );
}

/** Three or four tiles; the rep pace (or the average heart rate, on an easy run) has its planned range below it. */
export function StatRow({ stats }: { stats: Stat[] }) {
  const { fontScale } = useWindowDimensions();
  const wrap = fontScale >= WRAP_AT || stats.length > 4;
  return (
    <View testID="stats" style={{ flexDirection: 'row', flexWrap: wrap ? 'wrap' : 'nowrap', rowGap: 12, columnGap: 8 }}>
      {stats.map((s, i) => (
        <View key={`${i}:${s.l}`} accessible accessibilityLabel={[`${shown(s.v)} ${s.l}`, s.plan].filter(Boolean).join(', ')}
          style={{ flexBasis: wrap ? '47%' : 0, flexGrow: 1, gap: 1, minWidth: 0 }}>
          <Text variant="title" numeric>{shown(s.v)}</Text>
          <Text variant="caption" tone="muted">{s.l}</Text>
          {s.plan ? <Text variant="caption" tone="muted" numeric>{s.plan}</Text> : null}
        </View>
      ))}
    </View>
  );
}

function Actions({ share, coach, onShare, onAsk }: { share: boolean; coach: boolean; onShare: () => void; onAsk: () => void }) {
  const { fontScale } = useWindowDimensions();
  if (!share && !coach) return null;
  const row = fontScale < WRAP_AT;
  return (
    <View style={{ flexDirection: row ? 'row' : 'column', gap: 10 }}>
      {share ? <Button kind="primary" full={row} label="Share this run" icon="share" onPress={onShare} /> : null}
      {coach ? (
        // The only Coach thing on the screen, and only with the Coach on.
        <View testID="coach-ask" style={row ? { flexGrow: 1, flexBasis: 0, flexDirection: 'row' } : undefined}>
          <Button kind="tonal" full={row} label="Ask the coach" onPress={onAsk} />
        </View>
      ) : null}
    </View>
  );
}

function Detail({ d, coach, onShare, onAsk }: { d: RunDetail; coach: boolean; onShare: () => void; onAsk: () => void }) {
  const view = d.view ?? (d.planned_and_run ? 'steps' : 'plain');
  const token = sessionToken(d);
  const chart = d.chart?.mode === 'steps' && (d.chart.parts?.length ?? 0) >= 2 ? d.chart : null;
  const rows = view === 'steps' && d.planned_and_run?.length ? d.planned_and_run : null;
  // The tick is the server's own word for it: only a run that counts as done is ticked (a run that is
  // not on the plan, or part of a session, is a plain note, whatever the view).
  const done = d.effect?.head === 'Counts as done';
  return (
    <>
      <Header d={d} />
      <Text testID="verdict" variant="headline" numeric>{d.verdict}</Text>
      {d.stats.length ? <StatRow stats={d.stats} /> : null}
      {rows ? (
        <View testID="planned-and-run" style={{ gap: 10 }}>
          <SectionTitle>Planned and run</SectionTitle>
          {chart ? <PlannedChart chart={chart} token={token} /> : null}
          <StepTable d={d} rows={rows} />
        </View>
      ) : d.alignment?.note ? <Text testID="alignment-note" variant="footnote" tone="muted">{d.alignment.note}</Text> : null}
      {view === 'easy' && d.easy_check ? <EasyCheck card={d.easy_check} /> : null}
      {view === 'easy' && d.easy_trend ? <EasyTrendNote trend={d.easy_trend} /> : null}
      {d.insights?.length ? <RepInsights items={d.insights} /> : null}
      {d.compare ? <CompareLine compare={d.compare} /> : null}
      {d.splits?.length ? <Splits d={d} rows={d.splits} /> : null}
      {d.effect ? <EffectCard effect={d.effect} done={done} token={token} /> : null}
      <Actions share={!!(d.share_text || d.share_url)} coach={coach} onShare={onShare} onAsk={onAsk} />
    </>
  );
}

/** A server that doesn't send the analysis yet: what it does send, and a plain line, no numbers of our own. */
function Older({ res }: { res: RunResponse }) {
  const tiles: Stat[] = [{ v: res.totalKm != null ? res.totalKm.toFixed(1) : '', l: 'km' }, { v: res.duration ?? '', l: 'time' }];
  return (
    <>
      <View testID="run-header" style={{ gap: 6 }}>
        {res.type && res.typeLabel ? <TypeChip type={res.type} label={res.typeLabel} /> : null}
        <Text variant="title" accessibilityRole="header">{shown(res.title)}</Text>
        {res.when ? <Text variant="footnote" tone="muted" numeric>{res.when}</Text> : null}
      </View>
      <StatRow stats={tiles} />
      <Card testID="run-older" style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
        <Icon name="info" tone="muted" />
        <Text variant="subhead" tone="text2" style={{ flex: 1 }}>The full run analysis isn’t available yet.</Text>
      </Card>
    </>
  );
}

/** `coach`: the Coach is on and the server sent the run's question (the screen decides; with it off nothing of the Coach's is drawn). */
export function RunView({ res, coach, onShare, onAsk }: { res: RunResponse; coach: boolean; onShare: () => void; onAsk: () => void }) {
  const { colors } = useTheme();
  return (
    <ScrollView testID="run" contentInsetAdjustmentBehavior="automatic" style={{ flex: 1, backgroundColor: colors.bg }}
      contentContainerStyle={{ ...READABLE, padding: 16, paddingTop: 4, gap: 14 }}>
      {res.detail ? <Detail d={res.detail} coach={coach} onShare={onShare} onAsk={onAsk} /> : <Older res={res} />}
    </ScrollView>
  );
}
