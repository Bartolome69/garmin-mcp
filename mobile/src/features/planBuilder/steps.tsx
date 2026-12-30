// The builder's steps as screens draw them (the web app's step1 to step6 in garmin_mcp/app/app.js, in the native
// design): each is given the answers and says what was picked. app/build/[step].tsx gives them their buttons.
import { View } from 'react-native';
import Svg, { Circle, Polyline } from 'react-native-svg';

import { shortDate } from '../../domain/format';
import { distance } from '../../domain/units';
import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { ListGroup, ListRow } from '../../ui/List';
import { Segmented } from '../../ui/Segmented';
import { IconButton } from '../../ui/IconButton';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { useUnits } from '../../ui/useUnits';
import { onGarmin, onWhat, sourceName } from '../source';
import {
  byDate, dateMark, DAYS_LONG, DISTS, fasterNote, goalRace, GOALS, INJURIES, injuryLines, levelLine, LEVELS, noMoreLine, outside, STYLES, twoGoals,
  type Amount, type Answers, type Dist, type Injury, type Inputs, type OpenGoal, type PlanAnswer, type Race, type Start, type Style, type Tier, type Verdict,
} from './model';
import { Caution, Choice, DayRow, GroupHead, Pill } from './parts';

/** The calendar the plan goes on, in a sentence. */
export const calendarName = (): string => (onGarmin() ? 'your Garmin calendar' : onWhat());

type Base = { a: Answers; i: Inputs };

// -- 1. the runner's numbers -------------------------------------------------------------------

function WeekBars({ bars }: { bars: { l: string; v: number }[] }) {
  const { colors } = useTheme();
  useUnits();
  const max = Math.max(1, ...bars.map((b) => b.v));
  return (
    <View accessible accessibilityLabel={`The last ${bars.length} weeks: ${bars.map((b) => Math.round(distance(b.v))).join(', ')}`} style={{ flexDirection: 'row', gap: 8, alignItems: 'flex-end' }}>
      {bars.map((b) => (
        <View key={b.l} style={{ flex: 1, alignItems: 'center', gap: 4 }}>
          <Text variant="t12" numeric tone="text2">{String(Math.round(distance(b.v)))}</Text>
          <View style={{ width: '100%', height: Math.max(3, Math.round((b.v / max) * 56)), borderRadius: 3, backgroundColor: colors.button }} />
          <Text variant="t12" tone="muted" maxFontSizeMultiplier={1.4}>{b.l}</Text>
        </View>
      ))}
    </View>
  );
}

export function RunningStep({ a, i, onEdit }: Base & { onEdit: () => void }) {
  const set = !i.none || a.avg_km > 0;
  return (
    <>
      {i.thin && !i.none ? <Caution testID="build-thin">{`${sourceName()} has only a few weeks of your running so far. Check these numbers before you go on.`}</Caution> : null}
      {i.none ? null : (
        <Card testID="build-weekly">
          <View style={{ gap: 2 }}>
            <Text variant="t12" tone="muted">Weekly distance, last 4 weeks</Text>
            <Text variant="t28" numeric>{`${a.avg_km} km`}</Text>
          </View>
          {i.bars?.length ? <WeekBars bars={i.bars} /> : null}
        </Card>
      )}
      <ListGroup>
        {i.none ? <ListRow title="Weekly distance" sub="Your usual week" value={set ? `${a.avg_km} km` : 'Not set'} onPress={onEdit} testID="build-row-week" /> : null}
        <ListRow title="Longest recent run" sub={i.longest_on ?? 'Last 6 weeks'} value={set ? `${a.longest_km} km` : 'Not set'} onPress={onEdit} testID="build-row-longest" />
        {i.none ? null : <ListRow title="Recent races" sub={i.recent ? `${i.recent.name} · ${i.recent.on}` : 'None in the last 12 weeks'} value={i.recent?.time} testID="build-row-recent" />}
        <ListRow title={i.none ? 'Running regularly for' : 'How often you run'} sub={i.none ? 'Sets how gently it builds' : levelLine(a, i)}
          value={i.none ? (set ? LEVELS.find((l) => l.key === a.level)!.label : 'Not set') : `${i.days ?? a.days} days`} onPress={onEdit} testID="build-row-level" />
      </ListGroup>
      {i.predictions?.length ? (
        <View style={{ gap: 8 }}>
          <GroupHead title="Garmin’s race predictions" />
          <Card style={{ flexDirection: 'row', flexWrap: 'wrap', justifyContent: 'space-between' }}>
            {i.predictions.map((p) => (
              <View key={p.l} accessible accessibilityLabel={`${p.l}, ${p.v}`} style={{ gap: 2 }}>
                <Text variant="t12" tone="muted">{p.l}</Text>
                <Text variant="t15" weight="semibold" numeric>{p.v}</Text>
              </View>
            ))}
          </Card>
        </View>
      ) : null}
    </>
  );
}

// -- 2. the races ------------------------------------------------------------------------------

function RaceRow({ r, a, i, onTier, onRemove }: Base & { r: Race; onTier: (id: string, t: Tier) => void; onRemove: (id: string) => void }) {
  const out = outside(r, i);
  const m = dateMark(r.date);
  const sub = out === 'before' ? 'Before this block starts'
    : out === 'after' ? (onGarmin() ? 'Past Garmin’s 30-week calendar' : 'Past the 30 weeks a plan reaches') : r.demoted ? 'Now a fun run' : r.meta;
  return (
    <View testID={`build-race-${r.id}`} style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 12, rowGap: 4, paddingHorizontal: 14, paddingVertical: 10 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 4, flexGrow: 1, flexBasis: 220 }}>
      <View accessible accessibilityLabel={`${r.name}, ${m.day} ${m.month}, ${sub ?? ''}`} style={{ flexDirection: 'row', alignItems: 'center', gap: 12, flex: 1, minWidth: 0 }}>
        <View style={{ minWidth: 34, alignItems: 'center' }}>
          <Text variant="label" maxFontSizeMultiplier={1.4}>{m.month}</Text>
          <Text variant="t20" numeric tone={out ? 'muted' : 'text'} maxFontSizeMultiplier={1.4}>{m.day}</Text>
        </View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text variant="t15" weight="semibold" own tone={out ? 'muted' : 'text'}>{r.name}</Text>
          {sub ? <Text variant="t12" tone={r.demoted && !out ? 'warn' : 'muted'}>{sub}</Text> : null}
        </View>
      </View>
      <IconButton icon="close" label={`Remove ${r.name}, ${shortDate(r.date)}`} onPress={() => onRemove(r.id)} testID={`build-remove-${r.id}`} />
      </View>
      {out ? null : (
        <View accessibilityRole="radiogroup" style={{ flexDirection: 'row' }}>
          {(['A', 'B', 'C'] as const).map((t) => (
            <Pill key={t} label={t} spoken={`${r.name}, ${t} race`} on={r.tier === t && !(a.open && t === 'A')} onPress={() => onTier(r.id, t)} testID={`build-tier-${r.id}-${t}`} />
          ))}
        </View>
      )}
    </View>
  );
}

const VERDICT_TONE: Record<Verdict['kind'], 'good' | 'over' | 'warn'> = { realistic: 'good', stretch: 'over', ambitious: 'warn' };

export function RacesStep({ a, i, p, onTier, onRemove, onRestore, onAdd, onGoal, onNoRace }: Base & {
  p: PlanAnswer; onTier: (id: string, t: Tier) => void; onRemove: (id: string) => void; onRestore: () => void; onAdd: () => void; onGoal: (time: string | null) => void; onNoRace: () => void;
}) {
  const races = byDate(a.races);
  const goal = goalRace(a, i);
  const two = twoGoals(a);
  return (
    <>
      {races.length ? (
        <View style={{ gap: 8 }}>
          <ListGroup>{races.map((r) => <RaceRow key={r.id} r={r} a={a} i={i} onTier={onTier} onRemove={onRemove} />)}</ListGroup>
          <Text variant="t12" tone="muted">A: the goal. B: matters, gets a short taper. C: for fun, run through it.</Text>
        </View>
      ) : null}
      {i.window?.said ? <Text variant="t12" tone="muted">{i.window.said}</Text> : null}
      {a.removed ? (
        <View testID="build-race-removed" accessibilityLiveRegion="polite" style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', columnGap: 12 }}>
          <Text variant="t12" tone="muted" own style={{ flexShrink: 1 }}>{`${a.removed.race.name} is out of this plan.${a.removed.race.key ? ` It stays on ${calendarName()}.` : ''}`}</Text>
          <TextLink label="Put it back" chevron={false} onPress={onRestore} testID="build-race-restore" />
        </View>
      ) : null}
      {two ? (
        <Caution testID="build-two-goals" action={<Button label={`Make the ${two.early.name} a B race`} onPress={() => onTier(two.early.id, 'B')} />}>
          {`Two A races ${two.weeks} weeks apart is too close to peak for both. Make the ${two.early.name} a B race: it still gets a short taper.`}
        </Caution>
      ) : null}
      {a.note ? <Caution testID="build-race-moved">{a.note}</Caution> : null}
      <Button label="Add a race" icon="add" onPress={onAdd} />
      {goal ? (
        <Card testID="build-goal-time">
          <GroupHead title={`Goal time for ${goal.name}`} note="Optional" />
          <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
            {(p.chips ?? []).map((c) => <Pill key={c} label={c} spoken={`Goal time ${c}`} on={a.goal_time === c} onPress={() => onGoal(c)} testID={`build-goal-${c}`} />)}
            <Pill label="No time" on={!a.goal_time} onPress={() => onGoal(null)} testID="build-goal-none" />
          </View>
          {a.goal_time && p.verdict ? (
            <View testID="build-verdict" style={{ gap: 2 }}>
              <Text variant="t15" weight="semibold" tone={VERDICT_TONE[p.verdict.kind]}>{p.verdict.chip}</Text>
              <Text variant="t12" tone="muted">{p.verdict.why}</Text>
            </View>
          ) : null}
        </Card>
      ) : null}
      {goal && (p.race_note || p.too_close) ? (
        <Caution testID="build-race-blocked">{p.race_note || `${goal.name} is too close for a plan. Run easy and enjoy it, or pick a later race.`}</Caution>
      ) : null}
      <TextLink label="No race in mind" onPress={onNoRace} testID="build-no-race" />
    </>
  );
}

export function GoalStep({ a, onGoal, onDist }: { a: Answers; onGoal: (g: OpenGoal) => void; onDist: (d: Dist) => void }) {
  return (
    <>
      <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
        {GOALS.map((g) => <Choice key={g.key} title={g.title} sub={g.sub} on={a.open_goal === g.key} onPress={() => onGoal(g.key)} testID={`build-open-${g.key}`} />)}
      </View>
      {a.open_goal === 'faster' ? (
        <View style={{ gap: 8 }}>
          <GroupHead title="Which distance" />
          <Segmented options={DISTS} value={a.open_distance} onChange={onDist} testID="build-open-distance" />
        </View>
      ) : null}
    </>
  );
}

// -- 3. the days, and when it starts -------------------------------------------------------------

/** When the plan starts, on the days step and the preview: the soonest Monday until another is picked. */
export function StartCard({ start, onPress }: { start: Start; onPress: () => void }) {
  return (
    <Card variant="row" testID="build-start" onPress={onPress} label={`Starts ${start.said}. ${start.note}. Change`} hint="Pick another Monday">
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 12 }}>
        <View style={{ flexGrow: 1 }}>
          <Text variant="t15" weight="semibold">{`Starts ${start.said}`}</Text>
          <Text variant="t12" tone="muted">{start.note}</Text>
        </View>
        <Text variant="t15" tone="text2">Change</Text>
      </View>
    </Card>
  );
}

export function DaysStep({ a, i, start, onDays, onOut, onLong, onStart }: Base & {
  /** Absent on a server that can't be told when to start. */
  start?: Start | null; onDays: (n: number) => void; onOut: (d: number) => void; onLong: (d: number) => void; onStart: () => void;
}) {
  return (
    <>
      <View style={{ gap: 8 }}>
        <GroupHead title="Days a week" note={i.none ? 'Three is a good start' : `You ran ${i.days ?? a.days} most weeks`} />
        <Segmented options={['3', '4', '5', '6'].map((n) => ({ key: n, label: n, testID: `build-days-${n}` }))} value={String(a.days)} onChange={(n) => onDays(Number(n))} testID="build-days" />
      </View>
      <View style={{ gap: 8 }}>
        <GroupHead title="Days you can’t run" note="Tap to mark" />
        <DayRow testID="build-out" role="checkbox" isOn={(d) => a.out.includes(d)} spoken={(l) => `Can’t run ${l}`} onPress={onOut} />
      </View>
      <View style={{ gap: 8 }}>
        <GroupHead title="Long run day" note={i.none ? 'Most people pick a weekend day' : `Your long runs were on ${DAYS_LONG[i.long_day ?? 6]}s`} />
        <DayRow testID="build-long" role="radio" isOn={(d) => a.long_day === d} isOff={(d) => a.out.includes(d)} spoken={(l) => `Long run on ${l}`} onPress={onLong} />
      </View>
      {i.parkrun_day != null ? (
        <Text variant="t12" tone="muted">{`${DAYS_LONG[i.parkrun_day]} parkrun counts as one of your days. It stays easy in the weeks before a race.`}</Text>
      ) : null}
      {start ? (
        <View style={{ gap: 8 }}>
          <GroupHead title="When it starts" />
          <StartCard start={start} onPress={onStart} />
        </View>
      ) : null}
    </>
  );
}

// -- 4. how much ---------------------------------------------------------------------------------

/** From now to the option's peak, all of them on one scale. Decoration: the words say the numbers. */
function Spark({ from, to, flat, lo, hi, on }: { from: number; to: number; flat: boolean; lo: number; hi: number; on: boolean }) {
  const { colors } = useTheme();
  const y = (v: number) => 36 - ((v - lo) / Math.max(1, hi - lo)) * 32;
  const points = Array.from({ length: 8 }, (_, k) => `${k * 9},${y(flat ? from + (k % 2) : from + ((to - from) * k) / 7).toFixed(1)}`).join(' ');
  const ink = on ? colors.text : colors.muted;
  return (
    <View importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
      <Svg width={70} height={40}>
        <Polyline points={points} fill="none" stroke={ink} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        <Circle cx={64} cy={y(flat ? from + 1 : to)} r={3} fill={ink} />
      </Svg>
    </View>
  );
}

export function AmountStep({ a, p, onAmount }: { a: Answers; p: PlanAnswer; onAmount: (id: Amount) => void }) {
  const { colors, layout } = useTheme();
  const options = p.amounts ?? [];
  if (!options.length) {
    return <View testID="build-amounts-loading" accessible accessibilityLabel="Working out how much" style={{ height: 220, borderRadius: layout.cardRadius, backgroundColor: colors.surface }} />;
  }
  const kms = [a.avg_km, ...options.map((o) => o.peak)];
  const lo = Math.min(...kms) - 4, hi = Math.max(...kms);
  const without = noMoreLine(a);
  return (
    <>
      <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
        {options.map((o) => (
          <Choice key={o.id} title={o.t} sub={o.d} tag={o.rec ? 'Suggested' : undefined} on={a.amount === o.id} onPress={() => onAmount(o.id)} testID={`build-amount-${o.id}`}
            right={<Spark from={a.avg_km} to={o.peak} flat={o.id === 'keep'} lo={lo} hi={hi} on={a.amount === o.id} />} />
        ))}
      </View>
      {without ? <Text variant="t12" tone="muted">{without}</Text> : null}
    </>
  );
}

// -- 5. injuries, 6. style -------------------------------------------------------------------------

export function InjuryStep({ a, onInjury }: { a: Answers; onInjury: (v: Injury) => void }) {
  const lines = injuryLines(a);
  return (
    <>
      <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
        {INJURIES.map((x) => <Choice key={x.key} title={x.title} sub={x.sub} on={a.injury === x.key} onPress={() => onInjury(x.key)} testID={`build-injury-${x.key}`} />)}
      </View>
      {lines.length ? (
        <Card testID="build-injury-changes" style={{ gap: 6 }}>
          <Text variant="t15" weight="semibold" accessibilityRole="header">What changes</Text>
          {lines.map((l) => <Text key={l} variant="t15" tone="text2">{l}</Text>)}
        </Card>
      ) : null}
    </>
  );
}

export function StyleStep({ a, i, p, onStyle }: Base & { p: PlanAnswer; onStyle: (s: Style) => void }) {
  const off = fasterNote(a, i, p, sourceName());
  return (
    <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
      {STYLES.map((s) => {
        const disabled = s.key === 'faster' && !!off;
        const on = a.style === s.key && !disabled;
        return (
          <Choice key={s.key} title={s.title} sub={s.sub} foot={s.based || undefined} note={disabled ? off : s.key === 'pick' && on ? p.picked ?? undefined : undefined}
            on={on} disabled={disabled} onPress={() => onStyle(s.key)} testID={`build-style-${s.key}`} />
        );
      })}
    </View>
  );
}
