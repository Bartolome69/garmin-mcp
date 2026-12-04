// Today's two sheets (build prompt, sections 5.1 and 5.2), drawn from the view model.
//  - Readiness: what Today's readiness card no longer holds (design brief, N01): Garmin's number in its ring
//    with the decision's word and how many signals are below usual, the Coach's observation and "Ask why"
//    (Coach on only), then the signal that was tapped, its 14 nights and how readiness is worked out.
//  - Not feeling 100%: the other ways to spend the day. The server's recommended action is the sheet's one
//    primary ("Make it easier" on a back-off day, else "Go as planned"); Swap a day and Rest and recover are rows.
//  - Not feeling 100% from the next session (feeling.ts): how the runner feels, then two or three choices for it.
import { Pressable, ScrollView, View } from 'react-native';

import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { coachText } from '../coach/lines';
import { MEDICAL } from '../watch/proposals';
import { FEELING_LINES, FEELINGS, feelingTitle, type Feeling, type FeelingChoice } from './feeling';
import type { Readiness, Signal, TodayOption } from './model';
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

/** The sheet's choices: the recommended one first (its primary), then the server's others. */
export function optionsFor(options: TodayOption[], recommended: Readiness['recommended'] | null): { primary: TodayOption | null; rest: TodayOption[] } {
  if (!recommended) return { primary: null, rest: options };
  const primary: TodayOption = recommended.kind === 'easier'
    ? { kind: 'easier', title: recommended.label, sub: 'An easier session, see the new week first' }
    : options.find((o) => o.kind === 'as_planned') ?? { kind: 'as_planned', title: recommended.label, sub: '' };
  return { primary, rest: options.filter((o) => o.kind !== primary.kind) };
}

export function OptionsSheet({ options, recommended = null, onChoose, onCancel }: {
  options: TodayOption[];
  /** The server's recommended action, when something is planned: the sheet's one primary. */
  recommended?: Readiness['recommended'] | null;
  onChoose: (o: TodayOption) => void; onCancel: () => void;
}) {
  const { colors, derived } = useTheme();
  const { primary, rest } = optionsFor(options, recommended);
  return (
    <SheetBody testID="options-sheet">
      <Text variant="t20" accessibilityRole="header">Not feeling 100%?</Text>
      {primary ? (
        <View style={{ gap: 4 }}>
          <Button label={primary.title} kind="primary" onPress={() => onChoose(primary)} />
          {primary.sub ? <Text variant="t12" tone="muted" numeric style={{ textAlign: 'center' }}>{primary.sub}</Text> : null}
        </View>
      ) : null}
      {rest.length ? (
        <View style={{ backgroundColor: colors.surface, borderColor: colors.line, borderWidth: 1, borderRadius: 12, overflow: 'hidden' }}>
          {rest.map((o, i) => (
            <Pressable key={o.kind} accessibilityRole="button" accessibilityLabel={`${o.title}. ${o.sub}`} testID={`option-${o.kind}`}
              onPress={() => onChoose(o)}
              style={({ pressed }) => ({ minHeight: Math.max(56, MIN_TOUCH), paddingHorizontal: 14, paddingVertical: 12,
                justifyContent: 'center', borderTopWidth: i ? 1 : 0, borderTopColor: colors.line,
                backgroundColor: pressed ? derived.pressed : 'transparent' })}>
              <Text variant="t15" weight="semibold">{o.title}</Text>
              <Text variant="t15" tone="muted" numeric>{o.sub}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}
      <Text variant="t12" tone="muted">Any change to the watch is confirmed first.</Text>
      <Button label="Cancel" onPress={onCancel} />
    </SheetBody>
  );
}

/** A list of tappable rows in a bordered box: a title and the line under it. */
function Rows<T extends { key: string; title: string; sub: string }>({ items, onPress, testID }: {
  items: T[]; onPress: (item: T) => void; testID: (item: T) => string;
}) {
  const { colors, derived } = useTheme();
  return (
    <View style={{ backgroundColor: colors.surface, borderColor: colors.line, borderWidth: 1, borderRadius: 12, overflow: 'hidden' }}>
      {items.map((o, i) => (
        <Pressable key={o.key} accessibilityRole="button" accessibilityLabel={`${o.title}. ${o.sub}`} testID={testID(o)}
          onPress={() => onPress(o)}
          style={({ pressed }) => ({ minHeight: Math.max(56, MIN_TOUCH), paddingHorizontal: 14, paddingVertical: 12,
            justifyContent: 'center', borderTopWidth: i ? 1 : 0, borderTopColor: colors.line,
            backgroundColor: pressed ? derived.pressed : 'transparent' })}>
          <Text variant="t15" weight="semibold">{o.title}</Text>
          <Text variant="t15" tone="muted">{o.sub}</Text>
        </Pressable>
      ))}
    </View>
  );
}

/** Not feeling 100%: how the runner feels. Each one opens its own choices; nothing changes from here. */
export function FeelingSheet({ onChoose, onCancel }: { onChoose: (f: Feeling) => void; onCancel: () => void }) {
  return (
    <SheetBody testID="feeling-sheet">
      <Text variant="t20" accessibilityRole="header">Not feeling 100%?</Text>
      <Text variant="t15" tone="text2">How are you feeling? Daash suggests a lighter day or week for it.</Text>
      <Rows items={FEELINGS} onPress={(f) => onChoose(f.key)} testID={(f) => `feeling-${f.key}`} />
      <Text variant="t12" tone="muted">Any change to the watch is confirmed first.</Text>
      <Button label="Cancel" onPress={onCancel} />
    </SheetBody>
  );
}

/** The choices for one feeling: the first is the sheet's one primary, the others rows. "A bit sick" and "Sore" carry the medical line. */
export function FeelingOptionsSheet({ feeling, choices, busy = false, onChoose, onBack }: {
  feeling: Feeling; choices: FeelingChoice[]; busy?: boolean;
  onChoose: (c: FeelingChoice) => void; onBack: () => void;
}) {
  const [first, ...rest] = choices;
  return (
    <SheetBody testID="feeling-options">
      <Text variant="t12" tone="muted">Not feeling 100%</Text>
      <Text variant="t20" accessibilityRole="header" testID="feeling-title">{feelingTitle(feeling)}</Text>
      <Text variant="t15" tone="text2">{FEELING_LINES[feeling]}</Text>
      {first ? (
        <View style={{ gap: 4 }}>
          <Button label={busy ? 'Working it out…' : first.title} kind="primary" disabled={busy} testID={`feeling-choice-${first.key}`}
            onPress={() => onChoose(first)} />
          <Text variant="t12" tone="muted" style={{ textAlign: 'center' }}>{first.sub}</Text>
        </View>
      ) : null}
      {rest.length ? <Rows items={rest} onPress={(c) => { if (!busy) onChoose(c); }} testID={(c) => `feeling-choice-${c.key}`} /> : null}
      {feeling === 'sick' || feeling === 'sore' ? <Text variant="t12" tone="muted" testID="feeling-medical">{MEDICAL}</Text> : null}
      <Button label="Back" onPress={onBack} />
    </SheetBody>
  );
}
