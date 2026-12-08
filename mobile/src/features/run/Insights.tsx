// The run read back (design brief "What it shows"): one card with the comparison against the last
// session of the same type as one sentence (20) and a small table (the earlier day and today), then
// what the reps showed (fade, heart-rate drift, even pacing, an opening rep that went too fast: only
// those that apply). An easy run is set against the runner's recent easy runs in its own card. Every
// number and every note is the server's; the sentence is put together from its two differences
// (compareSentence) only when it added no caveat, else its own line is drawn.
import { View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Card } from '../../ui/Card';
import { SectionLabel } from '../../ui/SectionLabel';
import { Mark } from '../../ui/Status';
import { Text } from '../../ui/Text';
import { compareSentence, type Compare, type EasyTrend, type RepInsight } from './model';

function NoteRow({ good, head, text, testID }: { good: boolean; head: string; text: string; testID: string }) {
  return (
    <View testID={testID} accessible accessibilityLabel={`${head}. ${text}`} style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
      <View style={{ width: 16, paddingTop: 3 }}>{good ? <Mark mark="check" tone="good" /> : null}</View>
      <View style={{ flex: 1, gap: 2 }}>
        <Text variant="t15" weight="semibold">{head}</Text>
        <Text variant="t15" tone="text2" numeric>{text}</Text>
      </View>
    </View>
  );
}

/** The earlier day against today, rep pace and rep heart rate, from the server's two sides. */
function CompareTable({ compare, unit }: { compare: Compare; unit: string }) {
  const { colors } = useTheme();
  const { this: now, before } = compare;
  if (!now?.pace || !before?.pace) return null;
  const reps = compare.basis === 'reps';
  const rows = [
    { what: reps ? 'Rep pace' : 'Pace', then: `${before.pace} ${unit}`, today: `${now.pace} ${unit}` },
    ...(now.hr != null && before.hr != null ? [{ what: reps ? 'Rep HR' : 'HR', then: `${before.hr} bpm`, today: `${now.hr} bpm` }] : []),
  ];
  const cell = { flex: 1, minWidth: 0 } as const;
  return (
    <View testID="compare-table">
      <View style={{ flexDirection: 'row', gap: 8, paddingBottom: 8 }} importantForAccessibility="no-hide-descendants" accessibilityElementsHidden>
        <View style={{ ...cell, flex: 1.35 }} />
        <Text variant="t12" tone="muted" numeric style={cell}>{compare.day_text}</Text>
        <Text variant="t12" tone="muted" style={cell}>Today</Text>
      </View>
      {rows.map((r) => (
        <View key={r.what} accessible accessibilityLabel={`${r.what}: ${compare.day_text} ${r.then}, today ${r.today}`}
          style={{ flexDirection: 'row', gap: 8, paddingVertical: 8, borderTopWidth: 1, borderTopColor: colors.line }}>
          <Text variant="t15" style={{ ...cell, flex: 1.35 }}>{r.what}</Text>
          <Text variant="t15" tone="text2" numeric style={cell}>{r.then}</Text>
          <Text variant="t15" weight="semibold" numeric style={cell}>{r.today}</Text>
        </View>
      ))}
    </View>
  );
}

/** "What it shows": the comparison (when there is one) and the rep notes, in one card. */
export function WhatItShows({ compare, insights, unit = '/km' }: { compare?: Compare; insights?: RepInsight[]; unit?: string }) {
  if (!compare && !insights?.length) return null;
  const sentence = compare ? compareSentence(compare) : null;
  return (
    <Card testID="what-it-shows">
      <SectionLabel>What it shows</SectionLabel>
      {compare ? (
        <View testID="compare" style={{ gap: 12 }}>
          <Text variant="t20" numeric>{sentence ?? compare.text}</Text>
          {compare.note ? <Text testID="compare-note" variant="t12" tone="muted">{compare.note}</Text> : null}
          <CompareTable compare={compare} unit={unit} />
        </View>
      ) : null}
      {insights?.length ? (
        <View testID="insights" style={{ gap: 12 }}>
          {insights.map((i) => <NoteRow key={i.kind} testID={`insight-${i.kind}`} good={i.tone === 'good'} head={i.head} text={i.text} />)}
        </View>
      ) : null}
    </Card>
  );
}

export function EasyTrendNote({ trend }: { trend: EasyTrend }) {
  return (
    <Card testID="easy-trend">
      <SectionLabel>Against your recent easy runs</SectionLabel>
      <NoteRow testID="easy-trend-line" good={trend.direction === 'better'} head={trend.head} text={trend.text} />
    </Card>
  );
}
