// Today's two sheets (build prompt, sections 5.1 and 5.2), drawn from the view model.
//  - Readiness: what Today's readiness card no longer holds (design brief, N01): Garmin's number in its ring
//    with the decision's word and how many signals are below usual, the Coach's observation and "Ask why"
//    (Coach on only), then the signal that was tapped, its 14 nights and how readiness is worked out.
import { ScrollView, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button } from '../../ui/Button';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { coachText } from '../coach/lines';
import type { Readiness, Signal } from './model';
import { ReadinessRing } from './ReadinessStrip';
import { SignalChart } from './SignalChart';

export const SAME_EITHER_WAY = 'Readiness is worked out the same way with or without the Coach. Not medical advice.';
// With the Coach off nothing mentions a Coach (build prompt, section 1).
export const FIXED_RULES = 'Readiness is worked out by fixed rules from your own data. Not medical advice.';
const RULES: { when: string; word: string; tone: 'warn' | 'text2' | 'good' }[] = [
  { when: '2 or 3 signals below usual', word: 'Back off', tone: 'warn' },
  { when: '1 signal below usual', word: 'Hold', tone: 'text2' },
  { when: 'None below, load in range', word: 'Push', tone: 'good' },
];
const DECISION_TONE = { push: 'good', hold: 'text2', back_off: 'warn' } as const;

function SheetBody({ children, testID }: { children: React.ReactNode; testID: string }) {
  const { colors } = useTheme();
  return (
    <ScrollView testID={testID} style={{ backgroundColor: colors.surface }} contentContainerStyle={{ padding: 20, paddingTop: 16, gap: 12 }}>
      {children}
    </ScrollView>
  );
}

/** The sheet's top: the ring, the word, the summary; with the Coach on, its line and "Ask why". */
function Overview({ readiness, coach, onAskWhy }: { readiness: Readiness; coach: boolean; onAskWhy?: () => void }) {
  const { colors } = useTheme();
  const r = readiness;
  const line = coach ? coachText(r.coachLine) : null;
  const sub = [r.garminScore != null ? `Garmin readiness ${r.garminScore}` : null, r.summary].filter(Boolean).join(' · ');
  return (
    <View testID="readiness-overview" style={{ gap: 8, paddingBottom: 12, borderBottomWidth: 1, borderBottomColor: colors.line }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
        <ReadinessRing score={r.garminScore} />
        <View style={{ flex: 1 }}>
          <Text variant="t20" tone={r.decision ? DECISION_TONE[r.decision] : 'muted'} testID="readiness-word">{r.word ?? 'Not enough data yet'}</Text>
          <Text variant="t12" tone="muted" numeric>{sub}</Text>
        </View>
      </View>
      {/* The whole line at any size, never clamped; none when the server sent null or the guard drops it. */}
      {line ? <Text variant="t15" tone="text2" testID="coach-line">{line}</Text> : null}
      {line && onAskWhy ? <TextLink label="Ask why" testID="ask-why" onPress={onAskWhy} /> : null}
    </View>
  );
}

export function ReadinessSheet({ signal, onDone, coach = true, readiness, onAskWhy }: {
  signal: Signal; onDone: () => void; coach?: boolean;
  /** The day's readiness: the ring, the word and the Coach line at the top. */
  readiness?: Readiness;
  onAskWhy?: () => void;
}) {
  const { derived } = useTheme();
  const badgeTone = signal.status === 'low' ? 'warn' : signal.status === 'usual' ? 'good' : 'muted';
  return (
    <SheetBody testID="readiness-sheet">
      {readiness ? <Overview readiness={readiness} coach={coach} onAskWhy={onAskWhy} /> : null}
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        <Text variant="t20" numeric accessibilityRole="header">{signal.sheet.headline}</Text>
        <View style={{ borderRadius: 7, paddingHorizontal: 8, paddingVertical: 3, backgroundColor: derived.tint(badgeTone === 'muted' ? 'muted' : badgeTone) }}>
          <Text variant="t12" tone={badgeTone} style={{ fontWeight: '600' }}>{signal.sheet.badge}</Text>
        </View>
      </View>
      <SignalChart signal={signal} />
      <Text variant="t12" tone="muted">{signal.sheet.explanation}</Text>
      <Text variant="label" accessibilityRole="header">How it works</Text>
      <View accessibilityRole="summary" style={{ backgroundColor: derived.band, borderRadius: 12, paddingHorizontal: 12, paddingVertical: 4 }}>
        {RULES.map((r) => (
          <View key={r.word} style={{ flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 8, gap: 8 }}>
            <Text variant="t15" style={{ flex: 1 }}>{r.when}</Text>
            <Text variant="t15" tone={r.tone} style={{ fontWeight: '600' }}>{r.word}</Text>
          </View>
        ))}
      </View>
      <Text variant="t12" tone="muted">{coach ? SAME_EITHER_WAY : FIXED_RULES}</Text>
      <Button label="Done" onPress={onDone} />
    </SheetBody>
  );
}
