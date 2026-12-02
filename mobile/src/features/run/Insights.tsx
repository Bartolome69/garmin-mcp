// The run read back: what the reps showed (fade, heart-rate drift, even pacing, an opening rep that
// went too fast: only those that apply, three at most), one sentence against the last session of the
// same type, and an easy run against the runner's recent easy runs. Every word is the server's.
import type { ReactNode } from 'react';
import { View } from 'react-native';

import { Card } from '../../ui/Card';
import { Icon } from '../../ui/Icon';
import { Text } from '../../ui/Text';
import type { Compare, EasyTrend, RepInsight } from './model';

/** A section's title, a heading for a screen reader. Nothing is drawn for a section that has no content. */
export function SectionTitle({ children }: { children: string }) {
  return <Text variant="headline" accessibilityRole="header">{children}</Text>;
}

function NoteRow({ good, head, text, testID }: { good: boolean; head: string; text: string; testID: string }) {
  return (
    <View testID={testID} accessible accessibilityLabel={`${head}. ${text}`} style={{ flexDirection: 'row', gap: 10, alignItems: 'flex-start' }}>
      <View style={{ paddingTop: 2 }}><Icon name={good ? 'check' : 'info'} tone={good ? 'success' : 'muted'} /></View>
      <View style={{ flex: 1, gap: 1 }}>
        <Text variant="subhead" style={{ fontWeight: '600' }}>{head}</Text>
        <Text variant="subhead" tone="text2" numeric>{text}</Text>
      </View>
    </View>
  );
}

function Section({ title, children, testID }: { title: string; children: ReactNode; testID: string }) {
  return (
    <View testID={testID} style={{ gap: 8 }}>
      <SectionTitle>{title}</SectionTitle>
      {children}
    </View>
  );
}

export function RepInsights({ items }: { items: RepInsight[] }) {
  return (
    <Section title="Rep insights" testID="insights">
      <Card style={{ gap: 12 }}>
        {items.map((i) => <NoteRow key={i.kind} testID={`insight-${i.kind}`} good={i.tone === 'good'} head={i.head} text={i.text} />)}
      </Card>
    </Section>
  );
}

export function CompareLine({ compare }: { compare: Compare }) {
  return (
    <Section title="Compared with last time" testID="compare">
      <Text variant="body" numeric>{compare.text}</Text>
      {compare.note ? <Text testID="compare-note" variant="footnote" tone="muted">{compare.note}</Text> : null}
    </Section>
  );
}

export function EasyTrendNote({ trend }: { trend: EasyTrend }) {
  return (
    <Section title="Against your recent easy runs" testID="easy-trend">
      <Card style={{ gap: 12 }}>
        <NoteRow testID="easy-trend-line" good={trend.direction === 'better'} head={trend.head} text={trend.text} />
      </Card>
    </Section>
  );
}
