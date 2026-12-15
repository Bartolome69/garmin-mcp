// Readiness (design brief, N01): "Readiness" and "from Garmin" over one card split in three, each column a
// label, a value (28) and a note: Garmin's readiness number with the decision's word, Sleep (with Garmin's
// sleep score when the server sends it), and Resting HR when it does, else the app's HRV (or Load) signal.
// Never an invented number. Each column is a button (at least 44) that opens the readiness sheet on that
// signal; the sheet holds the ring, the reasons, the Coach line and "Ask why". At large text the columns stack.
import { Pressable, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { MIN_TOUCH } from '../../ui/Button';
import { Text } from '../../ui/Text';
import { columnSignals, type Readiness, type Signal, type SignalKey } from './model';

const DECISION_TONE = { push: 'good', hold: 'text2', back_off: 'warn' } as const;
const NOTE_TONE = { low: 'warn', usual: 'good', missing: 'muted' } as const;

/** Garmin's readiness number in a ring (the readiness sheet). Neutral whatever the decision: the word beside it carries the decision's colour and says it. */
export function ReadinessRing({ score, large }: { score: number | null; large?: boolean }) {
  const { colors } = useTheme();
  const size = large ? 60 : 40;
  return (
    <View accessible accessibilityLabel={score != null ? `Garmin readiness ${score}` : 'Garmin readiness not available'}
      testID="readiness-ring"
      style={{ width: size, height: size, borderRadius: size / 2, borderWidth: large ? 3.5 : 2.5, borderColor: colors.muted,
        alignItems: 'center', justifyContent: 'center' }}>
      <Text variant="t12" tone="text" numeric style={{ fontWeight: '700' }} maxFontSizeMultiplier={1.4}>
        {score != null ? String(score) : '–'}
      </Text>
    </View>
  );
}

/** "49 ms": the number in 28, its unit in 15. A value with no unit is all number. */
function Value({ value }: { value: string | null }) {
  if (value == null) return <Text variant="t28" tone="muted" numeric>–</Text>;
  const [num, ...unit] = value.split(' ');
  return (
    <Text variant="t15" tone="text2" numeric>
      <Text variant="t28" numeric>{num}</Text>{unit.length ? ` ${unit.join(' ')}` : ''}
    </Text>
  );
}

function Column({ label, value, note, noteTone, spoken, onPress, first, stacked, testID }: {
  label: string; value: string | null; note: string; noteTone: 'good' | 'warn' | 'text2' | 'muted';
  spoken: string; onPress: () => void; first: boolean; stacked: boolean; testID: string;
}) {
  const { colors, derived } = useTheme();
  return (
    <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={spoken} accessibilityHint="Opens details" onPress={onPress}
      style={({ pressed }) => ({
        flexGrow: 1, flexBasis: stacked ? 'auto' : 0, minWidth: MIN_TOUCH, minHeight: MIN_TOUCH, gap: 4, paddingVertical: 14, paddingHorizontal: 12,
        ...(first ? null : stacked ? { borderTopWidth: 1, borderTopColor: colors.line } : { borderLeftWidth: 1, borderLeftColor: colors.line }),
        backgroundColor: pressed ? derived.pressed : 'transparent',
      })}>
      <Text variant="t12" tone="muted">{label}</Text>
      <Value value={value} />
      <Text variant="t15" tone={noteTone} numeric>{note}</Text>
    </Pressable>
  );
}

const signalNote = (s: Signal) => (s.score != null ? `Score ${s.score}` : s.note);

export function ReadinessCard({ readiness, stacked, onReadiness, onSignal }: {
  readiness: Readiness;
  /** Large text: the three columns stack. */
  stacked: boolean;
  onReadiness: () => void;
  onSignal: (key: SignalKey) => void;
}) {
  const { colors } = useTheme();
  const r = readiness;
  const { sleep, third } = columnSignals(r);
  const word = r.word ?? 'Not enough data yet';
  const cols = [
    <Column key="readiness" testID="signal-readiness" first stacked={stacked} label="Readiness"
      value={r.garminScore != null ? String(r.garminScore) : null} note={word} noteTone={r.decision ? DECISION_TONE[r.decision] : 'muted'}
      spoken={`Garmin readiness ${r.garminScore ?? 'not available'}, ${word}. ${r.summary}`} onPress={onReadiness} />,
    ...[sleep, third].filter((s): s is Signal => !!s).map((s) => (
      <Column key={s.key} testID={`signal-${s.key}`} first={false} stacked={stacked} label={s.key === 'rhr' ? 'Resting HR' : s.label}
        value={s.value} note={signalNote(s)} noteTone={s.key === 'rhr' && s.status !== 'low' ? 'muted' : NOTE_TONE[s.status]}
        spoken={`${s.key === 'rhr' ? 'Resting HR' : s.label} ${s.value ?? 'missing'}, ${signalNote(s)}`} onPress={() => onSignal(s.key)} />
    )),
  ];
  return (
    <View style={{ gap: 8 }}>
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', columnGap: 12 }}>
        <Text variant="t20" accessibilityRole="header" testID="readiness-heading">Readiness</Text>
        <Text variant="t12" tone="muted">from Garmin</Text>
      </View>
      <View testID="readiness" style={{ borderWidth: layout.cardBorder, borderColor: colors.line, backgroundColor: colors.surface, borderRadius: layout.cardRadius, overflow: 'hidden' }}>
        <View testID="signals" style={{ flexDirection: stacked ? 'column' : 'row' }}>{cols}</View>
      </View>
    </View>
  );
}
