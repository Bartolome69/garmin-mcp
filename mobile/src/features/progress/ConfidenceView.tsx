// Goal confidence, the same content and order as the web app's #/confidence, in the server's words: the race and the weeks
// to go, the estimate beside the goal with the gap and the range, what would help, the factors, a short trend, and how it
// is worked out. An answer without a version is the old one, drawn by ConfidenceViewV1.tsx.
import { useState } from 'react';
import { Linking, TextInput, View } from 'react-native';
import { Circle, Line, Polygon, Polyline } from 'react-native-svg';

import { useTheme } from '../../theme/ThemeProvider';
import { BODY_FONT } from '../../theme/typography';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { ChartFrame } from '../../ui/chart';
import { Screen } from '../../ui/Screen';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { ConfidenceSummaryV1 } from './ConfidenceViewV1';
import { hasPro } from '../pro/pro';
import { LockedRow, ProBadge, ProCard, WithMark } from '../pro/ProParts';
import { usePro } from '../pro/ProProvider';
import type { ConfidenceAnswer, ConfidenceChange, ConfidenceFactor, ConfidenceFeel, ConfidenceTeaser, ConfidenceTrend } from './confidence';

/** On track green, Building amber, Behind the harder orange: always beside its label, never on its own. */
function useLevelColor() {
  const { colors } = useTheme();
  return (level?: string | null) => (level === 'on_track' ? colors.good : level === 'building' ? colors.warn : level === 'behind' ? colors.over : colors.text);
}

function Band({ answer }: { answer: ConfidenceAnswer }) {
  const color = useLevelColor();
  return (
    <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 12, rowGap: 4 }}>
      <Text testID="confidence-band" variant="t20" weight="semibold" style={{ color: color(answer.band) }}>{answer.band_said}</Text>
      {answer.score_said ? <Text testID="confidence-score" variant="t12" tone="text2" numeric>{`Readiness ${answer.score_said} of 100`}</Text> : null}
    </View>
  );
}

function Times({ answer }: { answer: ConfidenceAnswer }) {
  const goal = answer.goal?.said;
  if (!answer.estimate && !goal) return null;
  const cell = (label: string, value: string) => (
    <View style={{ flexGrow: 1, flexBasis: 120, gap: 2 }}>
      <Text variant="t12" tone="muted">{label}</Text>
      <Text variant="t28" numeric>{value}</Text>
    </View>
  );
  return (
    <View testID="confidence-estimate" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 12 }}>
      {answer.estimate ? cell('Estimate now', answer.estimate.said) : null}
      {goal ? cell('Your goal', goal) : null}
    </View>
  );
}

export function ConfidenceSummary({ answer, onOpen }: { answer: ConfidenceAnswer; onOpen: () => void }) {
  const pro = hasPro(usePro());
  if (!answer.version) return <ConfidenceSummaryV1 answer={answer} onOpen={onOpen} />;
  return (
    <Card testID="goal-confidence">
      <WithMark mark={pro && !answer.locked ? <ProBadge /> : null}><Text variant="label">Goal confidence</Text></WithMark>
      {answer.race ? (
        <Text variant="t15" tone="text2" numeric>{[answer.race.name, answer.race.distance].filter(Boolean).join(' · ')}</Text>
      ) : null}
      <Band answer={answer} />
      <Times answer={answer} />
      {answer.gap ? <Text variant="t15" numeric>{answer.gap.line}</Text> : answer.teaser?.gap_line ? <Text variant="t15" numeric>{answer.teaser.gap_line}</Text> : null}
      {answer.locked && answer.teaser ? <WithMark mark={<ProBadge />}><Text variant="t12" tone="text2" numeric style={{ flexShrink: 1 }}>{answer.teaser.hook}</Text></WithMark> : null}
      <TextLink testID="confidence-open" label="See goal confidence" onPress={onOpen} />
    </Card>
  );
}

const H = 84;

function Trend({ trend, goal }: { trend: ConfidenceTrend; goal: number | null }) {
  const { colors } = useTheme();
  const all = trend.weeks.flatMap((w) => [w.low, w.high]).concat(goal ? [goal] : []);
  const lo = Math.min(...all);
  const hi = Math.max(...all);
  const n = trend.weeks.length - 1;
  // Quicker is higher.
  const y = (s: number) => 8 + ((s - lo) / (hi - lo || 1)) * (H - 16);
  return (
    <ChartFrame testID="confidence-trend-chart" label={trend.line} height={H}>
      {(w) => {
        const at = (key: 'seconds' | 'low' | 'high') => trend.weeks.map((p, i) => `${6 + (i / n) * (w - 12)},${y(p[key])}`);
        return (
          <>
            <Polygon points={[...at('low'), ...at('high').reverse()].join(' ')} fill={colors.sunken} />
            {goal ? <Line x1={6} x2={w - 6} y1={y(goal)} y2={y(goal)} stroke={colors.muted} strokeWidth={1.5} strokeDasharray="4 4" /> : null}
            <Polyline points={at('seconds').join(' ')} fill="none" stroke={colors.text} strokeWidth={2} strokeLinejoin="round" />
            <Circle cx={w - 6} cy={y(trend.weeks[n].seconds)} r={4} fill={colors.text} />
          </>
        );
      }}
    </ChartFrame>
  );
}

function Factor({ f }: { f: ConfidenceFactor }) {
  const { colors } = useTheme();
  const color = useLevelColor();
  return (
    <View accessible style={{ gap: 6 }}>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', columnGap: 12 }}>
        <Text variant="t15" weight="semibold">{f.title}</Text>
        {f.label ? <Text variant="t12" weight="semibold" style={{ color: color(f.level) }}>{f.label}</Text> : null}
      </View>
      <View style={{ height: 6, borderRadius: 3, backgroundColor: colors.sunken, overflow: 'hidden' }}>
        <View style={{ height: 6, borderRadius: 3, width: `${Math.max(4, Math.min(100, f.score))}%`, backgroundColor: f.level ? color(f.level) : colors.muted }} />
      </View>
      <Text variant="t12" tone="text2" numeric>{f.line}</Text>
    </View>
  );
}

type SaveFeel = (answer: string, why: string) => Promise<ConfidenceFeel>;

/** Does this estimate feel right? A tap keeps the answer; why is asked after it, and is optional. */
function Feel({ feel, onFeel }: { feel: ConfidenceFeel; onFeel: SaveFeel }) {
  const { colors, layout } = useTheme();
  const [kept, setKept] = useState(feel);
  const [why, setWhy] = useState(feel.why ?? '');
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<{ text: string; wrong: boolean } | null>(null);
  const save = async (answer: string, thanks: string) => {
    if (busy) return;
    setBusy(true);
    setSaid(null);
    try {
      setKept(await onFeel(answer, why.trim()));
      setSaid({ text: thanks, wrong: false });
    } catch (err) {
      setSaid({ text: err instanceof Error && err.message ? err.message : 'That didn’t save. Try again.', wrong: true });
    }
    setBusy(false);
  };
  return (
    <Card testID="confidence-feel">
      <Text variant="t15" weight="semibold">{kept.question}</Text>
      <View accessibilityRole="radiogroup" accessibilityLabel={kept.question} style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {kept.options.map((o) => (
          <Button key={o.key} testID={`confidence-feel-${o.key}`} label={o.label} small kind={o.key === kept.said ? 'inverse' : 'secondary'}
            accessibilityRole="radio" accessibilityState={{ checked: o.key === kept.said }}
            onPress={() => { if (o.key !== kept.said) save(o.key, 'Thanks, saved.'); }} />
        ))}
      </View>
      {kept.said ? (
        <View style={{ gap: 10 }}>
          <Text variant="t12" tone="muted">{kept.why_label}</Text>
          <TextInput testID="confidence-feel-why" accessibilityLabel={kept.why_label} value={why} onChangeText={setWhy} maxLength={kept.why_max} multiline
            style={{ minHeight: 72, paddingHorizontal: 16, paddingVertical: 12, borderRadius: layout.nestedRadius, backgroundColor: colors.sunken, color: colors.text,
              fontSize: 15, fontFamily: BODY_FONT, textAlignVertical: 'top' }} />
          <Button label="Save reason" disabled={busy} onPress={() => save(kept.said as string, 'Thanks, reason saved.')} />
        </View>
      ) : null}
      {said ? <Text testID="confidence-feel-said" variant="t12" tone={said.wrong ? 'redText' : 'text2'} accessibilityRole="alert">{said.text}</Text> : null}
      <Text variant="t12" tone="muted">{kept.note}</Text>
    </Card>
  );
}

function Change({ change }: { change: ConfidenceChange }) {
  const { colors } = useTheme();
  return (
    <Card testID="confidence-change">
      <Text variant="label">What changed this week</Text>
      <View style={{ gap: 4 }}>
        <Text variant="t15" weight="semibold" numeric>{change.line}</Text>
        <Text variant="t12" tone="text2" numeric>{[change.score_line, change.week].filter(Boolean).join(' ')}</Text>
      </View>
      {change.reasons.map((r) => (
        <View key={r.key} accessible testID={`confidence-change-${r.key}`} style={{ gap: 2 }}>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'baseline', columnGap: 12 }}>
            <Text variant="t15" weight="semibold">{r.title}</Text>
            {r.label ? <Text variant="t12" weight="semibold" style={{ color: r.way === 'up' ? colors.good : r.way === 'down' ? colors.warn : colors.text }}>{r.label}</Text> : null}
          </View>
          <Text variant="t12" tone="text2" numeric>{r.text}</Text>
        </View>
      ))}
    </Card>
  );
}

/** The goal time, changed where it's judged. onTarget rejects with the server's own words when it can't read the time. */
function GoalForm({ answer, onTarget, onDone }: { answer: ConfidenceAnswer; onTarget: (target: string) => Promise<void>; onDone: () => void }) {
  const { colors, layout } = useTheme();
  const km = answer.race?.km ?? 0;
  const like = km > 30 ? '3:45' : km > 15 ? '1:52' : km > 7.5 ? '49:30' : '24:30';
  const [time, setTime] = useState(answer.goal?.status === 'ok' ? answer.goal.said ?? '' : '');
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const save = async (target: string) => {
    if (busy) return;
    if (!target) { setProblem(`Write a finish time like ${like}.`); return; }
    setBusy(true);
    setProblem(null);
    try {
      await onTarget(target);
      onDone();
    } catch (err) {
      setProblem(err instanceof Error && err.message ? err.message : 'That didn’t save. Try again.');
      setBusy(false);
    }
  };
  return (
    <View testID="confidence-goal-form" style={{ gap: 10 }}>
      <Text variant="t12" tone="muted">Finish time</Text>
      <TextInput testID="confidence-goal-time" accessibilityLabel="Finish time" accessibilityHint={`A time like ${like}, or a range`} value={time} onChangeText={setTime}
        placeholder={like} placeholderTextColor={colors.muted} maxLength={40} autoCorrect={false} autoCapitalize="none" autoFocus returnKeyType="done"
        onSubmitEditing={() => save(time.trim())}
        style={{ minHeight: 48, paddingHorizontal: 16, borderRadius: layout.nestedRadius, backgroundColor: colors.sunken, color: colors.text, fontSize: 15, fontFamily: BODY_FONT }} />
      <Text variant="t12" tone="muted">{`A time like ${like}, a range, or "sub ${like}".`}</Text>
      {problem ? <Text testID="confidence-goal-problem" variant="t12" tone="redText" accessibilityRole="alert">{problem}</Text> : null}
      <Button label="Save goal" kind="inverse" disabled={busy} onPress={() => save(time.trim())} />
      <Button label="I just want to finish" disabled={busy} onPress={() => save('finish')} />
      <Button label="Cancel" disabled={busy} onPress={onDone} />
    </View>
  );
}

/** The first thing that would help, whole: theirs on Free too. */
function FirstChange({ teaser }: { teaser: ConfidenceTeaser }) {
  if (!teaser.first) return null;
  return (
    <Card testID="confidence-first">
      <Text variant="label">{teaser.first_title}</Text>
      <View style={{ gap: 2 }}>
        <Text variant="t15" weight="semibold" numeric>{teaser.first.text}</Text>
        {teaser.first.why ? <Text variant="t12" tone="text2" numeric>{teaser.first.why}</Text> : null}
      </View>
    </Card>
  );
}

/** The rest is Pro's: its headings, then what Pro is. No price and no way to buy it here. */
function Locked({ teaser }: { teaser: ConfidenceTeaser }) {
  return (
    <>
      <Card testID="confidence-locked">
        <Text variant="t15" weight="semibold" numeric>{teaser.hook}</Text>
        {teaser.locked.map((r, i) => <LockedRow key={r.key} title={r.title} hook={r.hook} first={!i} />)}
      </Card>
      <ProCard testID="confidence-pro">
        <View style={{ gap: 6 }}>
          <ProBadge />
          <Text variant="t20">Pro shows why, and what to change</Text>
          <Text variant="t12" tone="text2">Your score and finish time are free. Pro also gives you up to 30 Coach messages a day.</Text>
        </View>
      </ProCard>
    </>
  );
}

export function ConfidenceView({ answer, onTarget, onFeel, onBuild }: {
  answer: ConfidenceAnswer; onTarget?: (target: string) => Promise<void>; onFeel?: SaveFeel; onBuild?: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const pro = hasPro(usePro()) && !answer.locked;
  const teaser = answer.locked ? answer.teaser ?? null : null;
  const race = answer.race;
  const goal = answer.goal;
  const left = !race || (race.days_left ?? 0) < 0 || !race.weeks_said ? null : race.weeks_said === 'today' ? 'Today' : race.weeks_said.replace(/^with /, '');
  const notes = [goal?.note, answer.set_target].filter((t, i, a): t is string => !!t && a.indexOf(t) === i);
  const actions = answer.actions?.length ? answer.actions : answer.next_step ? [{ key: 'next', text: answer.next_step, why: null }] : [];
  const open = (url: string) => { Linking.openURL(url).catch(() => {}); };
  // Under the score for Pro, whose estimate week by week it is; further down where the whole screen is everyone's.
  const trend = answer.trend || (pro && answer.trend_wait) ? (
    <Card testID="confidence-trend">
      <Text variant="label">Your estimate over time</Text>
      {answer.trend ? <Trend trend={answer.trend} goal={race?.target_seconds ?? null} /> : null}
      <Text variant="t12" tone="text2" numeric>{answer.trend ? `${answer.trend.line}${goal?.said ? ' The dashed line is your goal.' : ''}` : answer.trend_wait}</Text>
    </Card>
  ) : null;
  return (
    <Screen testID="confidence-screen" form>
      <View style={{ gap: 4 }}>
        <WithMark mark={pro ? <ProBadge /> : null}><Text variant="label">Goal confidence</Text></WithMark>
        <Text variant="t28" accessibilityRole="header">{race ? race.name : answer.headline}</Text>
        {race ? <Text variant="t15" tone="text2" numeric>{[race.distance, race.date_said, left].filter(Boolean).join(' · ')}</Text> : null}
      </View>
      <Card testID="confidence-result">
        <Band answer={answer} />
        {race ? <Text variant="t15" weight="semibold" numeric>{answer.headline}</Text> : null}
        <Times answer={answer} />
        {answer.gap ? <Text testID="confidence-gap" variant="t15" weight="semibold" numeric>{answer.gap.line}</Text>
          : teaser?.gap_line ? <Text testID="confidence-gap" variant="t15" weight="semibold" numeric>{teaser.gap_line}</Text> : null}
        {answer.estimate ? (
          <Text variant="t12" tone="text2" numeric>{`Likely range ${answer.estimate.range_said}.${answer.estimate.from ? ` ${answer.estimate.from}.` : ''}`}</Text>
        ) : null}
        {answer.result ? <Text variant="t15" weight="semibold" numeric>{answer.result.line}</Text> : null}
        {notes.map((t) => <Text key={t} variant="t12" tone="text2" numeric>{t}</Text>)}
        {answer.data_note ? <Text variant="t12" tone="text2">{answer.data_note}</Text> : null}
        {answer.garmin ? <Text variant="t12" tone="text2" numeric>{answer.garmin.line}</Text> : null}
        {answer.can_target && onTarget ? (
          editing ? <GoalForm answer={answer} onTarget={onTarget} onDone={() => setEditing(false)} />
            : <Button label={goal?.status === 'ok' ? 'Change goal' : 'Set a goal time'} onPress={() => setEditing(true)} />
        ) : null}
        {answer.score_said ? <Text variant="t12" tone="muted">{answer.honest}</Text> : null}
      </Card>
      {pro ? trend : null}
      {teaser ? <><FirstChange teaser={teaser} /><Locked teaser={teaser} /></> : null}
      {answer.feel && onFeel ? <Feel key={`${race?.date}-${answer.feel.said}-${answer.feel.why}`} feel={answer.feel} onFeel={onFeel} /> : null}
      {answer.change ? <Change change={answer.change} /> : null}
      {actions.length ? (
        <Card testID="confidence-next">
          <Text variant="label">{answer.state === 'ok' && actions.length > 1 ? 'What would help most' : 'What to do next'}</Text>
          {actions.map((a, i) => (
            <View key={a.key} style={{ flexDirection: 'row', gap: 10 }}>
              {actions.length > 1 ? <Text variant="t15" tone="muted" numeric>{String(i + 1)}</Text> : null}
              <View style={{ flex: 1, gap: 2 }}>
                <Text variant="t15" weight="semibold" numeric>{a.text}</Text>
                {a.why ? <Text variant="t12" tone="text2" numeric>{a.why}</Text> : null}
              </View>
            </View>
          ))}
          {answer.build && onBuild ? <Button label="Build a plan" kind="primary" onPress={onBuild} /> : null}
        </Card>
      ) : null}
      {answer.factors.length ? (
        <Card testID="confidence-factors">
          <Text variant="label">What it’s based on</Text>
          <View style={{ gap: 16 }}>{answer.factors.map((f) => <Factor key={f.key} f={f} />)}</View>
          {answer.past_line ? <Text testID="confidence-past" variant="t12" tone="text2" numeric>{answer.past_line}</Text> : null}
        </Card>
      ) : null}
      {pro ? null : trend}
      {answer.import_history ? (
        <Card testID="confidence-history">
          <Text variant="t15" weight="semibold">Add your past runs</Text>
          <Text variant="t12" tone="text2">Garmin only sends runs from the day you connected. A file from Garmin Connect fills in the rest.</Text>
          <TextLink label="Add past runs" hint="Opens the page in your browser" onPress={() => open(answer.import_history as string)} />
        </Card>
      ) : null}
      <Card testID="confidence-how">
        <Text variant="label">How it’s calculated</Text>
        <Text variant="t12" tone="text2">{answer.how}</Text>
        {answer.typical ? <Text variant="t12" tone="text2" numeric>{answer.typical.line}</Text> : null}
        {answer.targets_from ? <Text variant="t12" tone="text2">{answer.targets_from}</Text> : null}
        {(answer.sources ?? []).map((s) => <TextLink key={s.url} size={12} label={s.title} hint="Opens the study in your browser" onPress={() => open(s.url)} />)}
      </Card>
    </Screen>
  );
}
