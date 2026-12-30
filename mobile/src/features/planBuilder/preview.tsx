// The last step: the whole plan before anything is sent (the web app's step 7). When it starts, what it takes the
// place of, the weeks as a chart, one week at a time, and why it looks like this.
import { useState } from 'react';
import { Pressable, View } from 'react-native';
import { Circle, Line, Rect } from 'react-native-svg';

import { perUnit } from '../../domain/units';
import { tones, type ToneName } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { AxisText, ChartFrame, chartTop, Gridlines, gridSteps } from '../../ui/chart';
import { Icon } from '../../ui/Icon';
import { IconButton } from '../../ui/IconButton';
import { ListGroup } from '../../ui/List';
import { Text } from '../../ui/Text';
import { useUnits } from '../../ui/useUnits';
import {
  chartSpoken, elsewhereWords, phaseLine, replaceLine, STEPS, weekChange, type Answers, type PlanAnswer, type Preview, type SessionKind, type Start, type StepId,
} from './model';
import { Caution, GroupHead, Pill } from './parts';
import { assistantNote } from './sendWords';
import { calendarName, StartCard } from './steps';

const H = 170;
const FOOT = H - 22;
const LEFT = 26;

function WeeksChart({ p, sel, onPick }: { p: Preview; sel: number; onPick: (k: number) => void }) {
  const { colors, sessionType } = useTheme();
  useUnits();
  const per = perUnit();
  const max = Math.max(...p.weeks.map((w) => w.km), p.now_km) / per;
  const top = chartTop(max);
  const n = p.weeks.length;
  const slot = (w: number) => (w - LEFT) / n;
  const y = (v: number) => FOOT - (v / top) * (FOOT - 14);
  // Each month under its first week, unless the last name is too close to fit beside it.
  const months: { k: number; m: string }[] = [];
  p.weeks.forEach((w, k) => {
    if (k && w.month === p.weeks[k - 1].month) return;
    const next = p.weeks.findIndex((x, j) => j > k && x.month !== w.month);
    if ((k === 0 && next !== -1 && next < 3) || (months.length && k - months[months.length - 1].k < 3)) return;
    months.push({ k, m: w.month });
  });
  return (
    <ChartFrame testID="build-chart" label={chartSpoken(p)} height={H} overlay={(w) => (
      // One target over the whole plot, so a thin bar is as easy to hit as a wide one. A screen reader uses the week's own arrows.
      <Pressable testID="build-chart-weeks" accessibilityLabel="Pick a week" style={{ position: 'absolute', left: 0, top: 0, width: w, height: H }}
        onPress={(e) => { const k = Math.floor((e.nativeEvent.locationX - LEFT) / slot(w)); if (k >= 0 && k < n) onPick(k); }} />
    )}>
      {(w) => {
        const s = slot(w), bar = Math.min(20, s * 0.68), x = (k: number) => LEFT + k * s + s / 2;
        return (
          <>
            <Gridlines ys={gridSteps(max).map(y)} x0={LEFT} x1={w} />
            {gridSteps(max).map((g) => <AxisText key={g} x={0} y={y(g) + 4} anchor="start">{String(g)}</AxisText>)}
            {p.weeks.map((wk, k) => {
              const v = wk.km / per;
              return <Rect key={wk.n} x={x(k) - bar / 2} y={y(v)} width={bar} height={Math.max(3, FOOT - y(v))} rx={3} fill={k === sel ? colors.text : colors.button} />;
            })}
            {p.weeks.map((wk, k) => (wk.race ? <Circle key={wk.n} cx={x(k)} cy={y(wk.km / per) - 7} r={3.5} fill={sessionType.race} /> : null))}
            <Line x1={LEFT} x2={w} y1={y(p.now_km / per)} y2={y(p.now_km / per)} stroke={colors.muted} strokeWidth={1.5} strokeDasharray="4 4" />
            {months.map((m) => {
              // Under its week's bar, or up against the right edge when it would run off it.
              const start = Math.max(LEFT, x(m.k) - bar / 2), off = start + 26 > w;
              return <AxisText key={m.k} x={off ? w : start} y={H - 4} anchor={off ? 'end' : 'start'}>{m.m}</AxisText>;
            })}
          </>
        );
      }}
    </ChartFrame>
  );
}

const KIND: Record<SessionKind, ToneName> = { race: 'race', hard: 'quality', long: 'long', easy: 'easy' };

function WeekCard({ p, sel, onPick }: { p: Preview; sel: number; onPick: (k: number) => void }) {
  const { colors } = useTheme();
  const w = p.weeks[sel];
  const change = weekChange(p, sel);
  return (
    <Card testID="build-week">
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
        <IconButton variant="round" icon="chevronLeft" label="Previous week" disabled={sel === 0} onPress={() => onPick(sel - 1)} testID="build-week-prev" />
        <View accessible accessibilityLiveRegion="polite" style={{ flex: 1, alignItems: 'center' }}>
          <Text variant="label" style={{ textAlign: 'center' }}>{`Week ${w.n} of ${p.weeks.length} · ${w.phase}`}</Text>
          <Text testID="build-week-dates" variant="t15" weight="semibold" style={{ textAlign: 'center' }}>{w.dates}</Text>
        </View>
        <IconButton variant="round" icon="chevronRight" label="Next week" disabled={sel === p.weeks.length - 1} onPress={() => onPick(sel + 1)} testID="build-week-next" />
      </View>
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', justifyContent: 'space-between', columnGap: 12 }}>
        <Text variant="t20" numeric>{`${w.km} km`}</Text>
        <Text variant="t12" tone={change.tone}>{change.text}</Text>
      </View>
      <View>
        {w.sessions.map((s, k) => (
          <View key={`${s.type}-${k}`} accessible style={{ flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8, borderTopWidth: k ? 1 : 0, borderTopColor: colors.line }}>
            <View style={{ width: 4, alignSelf: 'stretch', borderRadius: 2, backgroundColor: tones[KIND[s.kind]] }} />
            <View style={{ flex: 1, minWidth: 0 }}>
              <Text variant="t12" tone={KIND[s.kind]}>{s.day ? `${s.type} · ${s.day}` : s.type}</Text>
              <Text variant="t15" own={s.kind === 'race'}>{s.name}</Text>
            </View>
            <Text variant="t15" numeric tone="text2">{`${s.km} km`}</Text>
          </View>
        ))}
      </View>
    </Card>
  );
}

const sentence = (s: string) => s.charAt(0) + s.slice(1).toLowerCase();

export function PreviewStep({ a, p, start, replacing, existing, adult, onStart, onExisting, onAdult, onJump, onWeek }: {
  a: Answers; p: PlanAnswer & { preview: Preview }; start?: Start | null; replacing: boolean; existing: 'replace' | 'keep' | null; adult: boolean;
  onStart: () => void; onExisting: (v: 'replace' | 'keep') => void; onAdult: (on: boolean) => void; onJump: (s: StepId) => void; onWeek: () => void;
}) {
  const { colors, derived } = useTheme();
  const pv = p.preview;
  // The week showing belongs to this plan: another plan opens on its own peak.
  const [pick, setPick] = useState<{ of: Preview; k: number } | null>(null);
  const sel = pick?.of === pv ? pick.k : pv.peak_week - 1;
  const show = (k: number) => { onWeek(); setPick({ of: pv, k }); };
  const elsewhere = elsewhereWords(p, calendarName());
  return (
    <>
      {start ? <StartCard start={start} onPress={onStart} /> : null}
      {replacing && p.replacing ? <Text testID="build-replaces" variant="t15" tone="text2">{replaceLine(p.replacing, a)}</Text> : null}
      {elsewhere ? (
        <Caution testID="build-elsewhere" action={elsewhere.ask ? (
          <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', columnGap: 8 }}>
            <Pill label="Take those off" on={existing === 'replace'} onPress={() => onExisting('replace')} testID="build-existing-replace" />
            <Pill label="Keep both" on={existing === 'keep'} onPress={() => onExisting('keep')} testID="build-existing-keep" />
          </View>
        ) : undefined}>{elsewhere.text}</Caution>
      ) : null}
      <Card>
        <View style={{ gap: 2 }}>
          <Text variant="t12" tone="muted">Weekly distance</Text>
          <Text variant="t20" numeric>{`${pv.start_km} to ${pv.peak_km} km`}</Text>
          <Text variant="t12" tone="muted">{`Peaks in week ${pv.peak_week}. ${phaseLine(pv)}`}</Text>
        </View>
        <WeeksChart p={pv} sel={sel} onPick={show} />
        <Text variant="t12" tone="muted">{`Dashed line: you now, ${pv.now_km} km. ${pv.weeks.some((w) => w.race) ? 'Dot: race week. ' : ''}Tap a week.`}</Text>
      </Card>
      <WeekCard p={pv} sel={sel} onPick={show} />
      <View style={{ gap: 8 }}>
        <GroupHead title="Why it looks like this" />
        <ListGroup>
          {pv.whys.map((w, k) => (
            <Pressable key={`${w.k}-${k}`} testID={`build-why-${k}`} accessibilityRole="button" accessibilityLabel={`${sentence(w.k)}. ${w.t}`} accessibilityHint="Opens this step"
              onPress={() => { if ((STEPS as readonly string[]).includes(w.step)) onJump(w.step as StepId); }}
              style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH, paddingHorizontal: 14, paddingVertical: 10, backgroundColor: pressed ? derived.pressed : 'transparent' })}>
              <View style={{ flex: 1, minWidth: 0, gap: 2 }}>
                <Text variant="label">{w.k}</Text>
                <Text variant="t15" tone="text2">{w.t}</Text>
              </View>
              <Icon name="chevronRight" size={16} tone="muted" />
            </Pressable>
          ))}
        </ListGroup>
      </View>
      {pv.checks.length ? (
        <View style={{ gap: 8 }}>
          <GroupHead title="Worth a look" />
          {pv.checks.map((c) => <Caution key={c}>{c}</Caution>)}
        </View>
      ) : null}
      <Text testID="build-assistant" variant="t12" tone="muted">{assistantNote(calendarName())}</Text>
      <Text variant="t12" tone="muted">General guidance for healthy adults, not medical advice. If you’re unwell or pregnant, check with a doctor first.</Text>
      <Pressable testID="build-adult" accessibilityRole="checkbox" accessibilityLabel="I’m 18 or over" accessibilityState={{ checked: adult }} onPress={() => onAdult(!adult)}
        style={{ flexDirection: 'row', alignItems: 'center', gap: 12, minHeight: MIN_TOUCH }}>
        <View style={{ width: 24, height: 24, borderRadius: 6, borderWidth: 2, borderColor: adult ? colors.text : colors.muted, backgroundColor: adult ? colors.text : 'transparent', alignItems: 'center', justifyContent: 'center' }}>
          {adult ? <Icon name="check" size={14} tone="bg" /> : null}
        </View>
        <Text variant="t15">I’m 18 or over</Text>
      </Pressable>
    </>
  );
}
