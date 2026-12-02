// The compact readiness strip (build prompt, section 5.1): a neutral ring with Garmin's
// number, the decision word in its colour, three tappable signals, the recommended
// action and a secondary "Other options". The recommended action is the screen's
// primary (the accent, never red: red is for destructive actions) when it is "Go as planned"; "Make it easier" is tonal
// (milestone 14), so a back-off day has no primary on Today. With the Coach on, one serif
// observation line and "Ask why"; nothing else changes.
import { Pressable, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { typeStyle } from '../../theme/typography';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Card } from '../../ui/Card';
import { Text } from '../../ui/Text';
import type { Readiness, Signal, SignalKey } from './model';
import { coachText } from '../coach/lines';

const DECISION_TONE = { push: 'success', hold: 'text2', back_off: 'warning' } as const;

const FOOTNOTE_LINE = typeStyle('footnote').lineHeight ?? 18;

/** Garmin's readiness number in a ring. Neutral whatever the decision: the word beside it carries the decision's colour and says it. */
export function ReadinessRing({ score, large }: { score: number | null; large?: boolean }) {
  const { colors } = useTheme();
  const size = large ? 60 : 40;
  return (
    <View accessible accessibilityLabel={score != null ? `Garmin readiness ${score}` : 'Garmin readiness not available'}
      testID="readiness-ring"
      style={{ width: size, height: size, borderRadius: size / 2, borderWidth: large ? 3.5 : 2.5, borderColor: colors.muted,
        alignItems: 'center', justifyContent: 'center' }}>
      <Text variant="caption" tone="text" numeric style={{ fontWeight: '700' }} maxFontSizeMultiplier={1.4}>
        {score != null ? String(score) : '–'}
      </Text>
    </View>
  );
}

function SignalLink({ s, onPress, row }: { s: Signal; onPress: () => void; row: boolean }) {
  const noteTone = s.status === 'low' ? 'warning' : s.status === 'usual' ? 'success' : 'muted';
  const label = `${s.label} ${s.value ?? 'missing'}, ${s.note}. Opens details`;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={label} onPress={onPress} testID={`signal-${s.key}`}
      style={{ minHeight: MIN_TOUCH, justifyContent: 'center', flex: row ? undefined : 1, paddingHorizontal: 2 }}>
      <Text variant="caption" tone="muted">{s.label}</Text>
      <Text variant="headline" numeric>{s.value ?? '–'}</Text>
      <Text variant="caption" tone={noteTone} style={{ fontWeight: '600', textDecorationLine: 'underline', textDecorationStyle: 'dotted' }}>
        {s.note}
      </Text>
    </Pressable>
  );
}

export function ReadinessStrip({ readiness, coach, brand, xl, planned = true, onSignal, onRecommended, onOptions, onHow, onAskWhy }: {
  readiness: Readiness;
  coach: boolean;
  brand: boolean;
  xl: boolean;
  /** Something is planned today. With nothing planned there is nothing to go ahead with or to make easier, so no recommended button. */
  planned?: boolean;
  onSignal: (key: SignalKey) => void;
  onRecommended: () => void;
  onOptions: () => void;
  onHow: () => void;
  onAskWhy: () => void;
}) {
  const { colors } = useTheme();
  const r = readiness;
  const coachLine = coach ? coachText(r.coachLine) : null;
  const tone = r.decision ? DECISION_TONE[r.decision] : 'muted';
  const sub = [r.garminScore != null ? `Garmin readiness ${r.garminScore}` : null, r.summary].filter(Boolean) as string[];
  return (
    <Card tone={r.decision === 'back_off' ? 'warning' : 'surface'} testID="readiness" style={{ gap: 6 }}>
      {/* Wraps: at large text "How it works" drops under the word instead of leaving it a column too narrow for its own words. */}
      <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 12 }}>
        <ReadinessRing score={r.garminScore} large={xl} />
        <View style={{ flexGrow: 1, flexShrink: 1, flexBasis: 150 }}>
          <Text variant="title" tone={tone} testID="readiness-word">{r.word ?? 'Not enough data yet'}</Text>
          <Text variant="footnote" tone="muted" numeric>{xl ? sub.map((p) => p.replace(/ /g, ' ')).join(' · ') : sub.join(' · ')}</Text>
        </View>
        {!xl && (
          <Pressable accessibilityRole="link" onPress={onHow} style={{ minHeight: MIN_TOUCH, alignSelf: 'flex-start' }}>
            <Text variant="footnote" tone="text2">How it works</Text>
          </Pressable>
        )}
      </View>
      <View testID="signals" style={{ flexDirection: xl ? 'column' : 'row', gap: xl ? 8 : 4 }}>
        {r.signals.map((s) => (
          xl ? (
            <View key={s.key} style={{ backgroundColor: colors.surface, borderRadius: 12, paddingHorizontal: 14, paddingVertical: 6 }}>
              <SignalLink s={s} row onPress={() => onSignal(s.key)} />
            </View>
          ) : <SignalLink key={s.key} s={s} row={false} onPress={() => onSignal(s.key)} />
        ))}
      </View>
      {/* The whole line at any size (never cut mid-word or clamped, milestone 14); none when the server sent null
          or the guard drops it, so nothing above or below moves. It is an observation of a sentence or two. */}
      {coachLine ? (
        <View style={{ gap: 2 }}>
          <Text variant="coach" tone="text2" testID="coach-line">{coachLine}</Text>
          {/* Its own control rather than a link inside the line, so it has a full-size target. */}
          <Pressable testID="ask-why" accessibilityRole="link" onPress={onAskWhy} hitSlop={{ top: (MIN_TOUCH - FOOTNOTE_LINE) / 2, bottom: (MIN_TOUCH - FOOTNOTE_LINE) / 2 }}
            style={{ alignSelf: 'flex-start', minWidth: MIN_TOUCH }}>
            <Text variant="footnote" style={{ textDecorationLine: 'underline' }}>Ask why</Text>
          </Pressable>
        </View>
      ) : null}
      <View style={{ flexDirection: xl ? 'column' : 'row', gap: 8, marginTop: 2 }}>
        {planned ? <Button label={r.recommended.label} kind={r.recommended.kind === 'easier' ? 'tonal' : 'accent'} brand={brand} full={!xl} onPress={onRecommended} /> : null}
        <Button label="Other options" full={!xl} onPress={onOptions} />
      </View>
      {xl && <Button label="How it works" onPress={onHow} />}
    </Card>
  );
}
