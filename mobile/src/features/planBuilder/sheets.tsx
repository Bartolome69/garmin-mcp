// The builder's three sheets: when the plan starts, the runner's numbers, and a race the calendar doesn't have.
import { useState } from 'react';
import { TextInput, View } from 'react-native';

import { dayDate } from '../../domain/format';
import { isMiles, KM_PER_MI, unitName } from '../../domain/units';
import { useTheme } from '../../theme/ThemeProvider';
import { BODY_FONT } from '../../theme/typography';
import { Button } from '../../ui/Button';
import { Segmented } from '../../ui/Segmented';
import { Text } from '../../ui/Text';
import { parseRaceDate } from '../onboarding/model';
import { sourceName } from '../source';
import { DISTS, LEVELS, monthWords, raceProblem, stepKm, type Answers, type CoachRace, type Inputs, type Level, type Race, type RaceDist, type Start } from './model';
import { Caution, Choice, GroupHead, SheetFrame, Stepper } from './parts';

export function StartSheet({ start, goal, onPick }: { start: Start; goal: string | null; onPick: (date: string, weeksLater: number) => void }) {
  return (
    <SheetFrame testID="build-start-sheet" title="When should it start?"
      sub={goal ? `Plans start on a Monday. The later it starts, the shorter the build to ${goal}.` : 'Plans start on a Monday.'}>
      <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
        {start.options.map((o, k) => (
          <Choice key={o.date} title={o.said} sub={o.note} tag={k ? undefined : 'Soonest'} on={o.date === start.date} onPress={() => onPick(o.date, k)} testID={`build-start-${o.date}`} />
        ))}
      </View>
    </SheetFrame>
  );
}

export type Numbers = Pick<Answers, 'avg_km' | 'longest_km' | 'level'>;

export function NumbersSheet({ a, i, onSave }: { a: Answers; i: Inputs; onSave: (n: Numbers) => void }) {
  // Nothing from the watch and nothing typed yet: a modest week to start from.
  const [n, setN] = useState<Numbers>(i.none && !(a.avg_km > 0) ? { avg_km: 20, longest_km: 8, level: a.level } : { avg_km: a.avg_km, longest_km: a.longest_km, level: a.level });
  const by = (key: 'avg_km' | 'longest_km', d: 1 | -1) => () => setN((was) => ({ ...was, [key]: stepKm(was[key], d, key === 'avg_km' ? 250 : 60) }));
  return (
    <SheetFrame testID="build-numbers-sheet" title="Adjust your numbers">
      <Stepper title="Weekly average" sub={i.none ? 'A usual week lately' : 'Last 4 weeks'} value={`${n.avg_km} km`} onLess={by('avg_km', -1)} onMore={by('avg_km', 1)} testID="build-avg" />
      <Stepper title="Longest recent run" sub="Last 6 weeks" value={`${n.longest_km} km`} onLess={by('longest_km', -1)} onMore={by('longest_km', 1)} testID="build-longest" />
      <View style={{ gap: 8 }}>
        <GroupHead title="Running regularly for" />
        <View accessibilityRole="radiogroup" style={{ gap: 8 }}>
          {LEVELS.map((l) => <Choice key={l.key} title={l.label} on={n.level === l.key} onPress={() => setN({ ...n, level: l.key as Level })} testID={`build-level-${l.key}`} />)}
        </View>
      </View>
      <Text variant="t12" tone="muted">
        {i.none ? `Only for this plan. Once ${sourceName()} has your runs, the next plan starts from those.` : `Only changes this plan. ${sourceName()} keeps its own numbers.`}
      </Text>
      <Button label="Save" kind="inverse" onPress={() => onSave(n)} />
    </SheetFrame>
  );
}

function Field({ label, value, onChange, placeholder, hint, number = false, testID }: {
  label: string; value: string; onChange: (t: string) => void; placeholder?: string; hint?: string; number?: boolean; testID: string;
}) {
  const { colors, layout } = useTheme();
  return (
    <View style={{ gap: 4 }}>
      <Text variant="t12" tone="muted">{label}</Text>
      <TextInput testID={testID} accessibilityLabel={label} accessibilityHint={hint} value={value} onChangeText={onChange} placeholder={placeholder} placeholderTextColor={colors.muted}
        keyboardType={number ? 'number-pad' : 'default'} maxLength={60} autoCorrect={false}
        style={{ minHeight: 48, paddingHorizontal: 16, borderRadius: layout.nestedRadius, backgroundColor: colors.sunken, color: colors.text, fontSize: 15, fontFamily: BODY_FONT }} />
      {hint ? <Text variant="t12" tone="muted">{hint}</Text> : null}
    </View>
  );
}

const RACE_DISTS: readonly { key: RaceDist; label: string }[] = [{ key: '5k', label: '5K' }, { key: '10k', label: '10K' }, { key: 'half', label: 'Half' },
  { key: 'marathon', label: 'Marathon' }, { key: 'ultra', label: 'Ultra' }];

export function RaceSheet({ i, races, known, onAdd }: { i: Inputs; races: readonly Race[]; known: CoachRace | null; onAdd: (r: { name: string; date: string; dist: RaceDist; km: number }) => void }) {
  const [name, setName] = useState(known?.name ?? '');
  const [when, setWhen] = useState('');
  const [dist, setDist] = useState<RaceDist>(known?.dist ?? '10k');
  const [far, setFar] = useState(isMiles() ? '31' : '50');
  const [problem, setProblem] = useState<string | null>(null);
  const date = parseRaceDate(when);
  const add = () => {
    const km = dist === 'ultra' ? Math.round(Number(far) * (isMiles() ? KM_PER_MI : 1)) : DISTS.find((d) => d.key === dist)!.km;
    const wrong = raceProblem(name, date, dist, km, i, races);
    setProblem(wrong);
    if (!wrong) onAdd({ name: name.trim(), date: date!, dist, km });
  };
  return (
    <SheetFrame testID="build-race-sheet" title="Add a race">
      <Field label="Name" value={name} onChange={setName} placeholder="Riverside 10K" testID="build-race-name" />
      <Field label="Date" value={when} onChange={setWhen} placeholder="14 Mar 2027" testID="build-race-date"
        hint={date ? dayDate(date) : known?.month ? `Type the day in ${monthWords(known.month)}, like 14 ${monthWords(known.month)}.` : 'Type it like 14 Mar 2027.'} />
      <View style={{ gap: 8 }}>
        <GroupHead title="Distance" />
        <Segmented options={RACE_DISTS} value={dist} onChange={setDist} testID="build-race-dist" />
      </View>
      {dist === 'ultra' ? <Field label={`How far, in ${unitName() === 'mi' ? 'miles' : 'km'}`} value={far} onChange={setFar} number testID="build-race-km" /> : null}
      {problem ? <Caution testID="build-race-problem">{problem}</Caution> : null}
      <Button label="Add it" kind="inverse" onPress={add} />
    </SheetFrame>
  );
}
