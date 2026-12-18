// "How did that feel?" (Dec 18): four choices and an optional one-line note, kept per run on the server
// (garmin_mcp/run_feel.py) and read by the Coach's run review as the runner's own words. Drawn on Run detail and under
// the Coach's latest run review. Saving is the only thing it does: no change to the plan, nothing sent to the watch.
import { useEffect, useState } from 'react';
import { Pressable, TextInput, View } from 'react-native';

import { BODY_FONT } from '../../theme/typography';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { Text } from '../../ui/Text';
import { FEEL_LEVELS, FEEL_NOTE_MAX, type FeelLevel, type RunFeel } from './model';

export function FeelInput({ feel, onSave, testID = 'feel', quiet = false }: {
  /** What was saved before (level null: nothing yet). */
  feel: RunFeel | null;
  /** Throws with words to show when the server refuses. */
  onSave: (level: FeelLevel, note: string) => Promise<void>;
  testID?: string;
  /** Inside the coach's take (Dec 18): the question as a quiet line in sentence case, not a caps label, so the card
   * doesn't read as heading, text, heading, text. */
  quiet?: boolean;
}) {
  const { colors, derived } = useTheme();
  const [level, setLevel] = useState<FeelLevel | null>(feel?.level ?? null);
  const [note, setNote] = useState(feel?.note ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { setLevel(feel?.level ?? null); setNote(feel?.note ?? ''); }, [feel?.level, feel?.note]);

  const saved = !!feel?.level && feel.level === level && (feel.note ?? '') === note.trim();
  const save = async () => {
    if (!level || saving) return;
    setSaving(true);
    setError(null);
    try { await onSave(level, note.trim()); } catch (err) {
      setError(err instanceof Error && err.message ? err.message : 'Couldn’t save that. Try again.');
    } finally { setSaving(false); }
  };

  return (
    <View testID={testID} style={{ alignSelf: 'stretch', gap: 8 }}>
      {quiet
        ? <Text variant="t12" tone="muted" accessibilityRole="header">How did that feel?</Text>
        : <Text variant="label" accessibilityRole="header">How did that feel?</Text>}
      <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {FEEL_LEVELS.map((l) => {
          const on = level === l.level;
          return (
            <Pressable key={l.level} testID={`${testID}-${l.level}`} accessibilityRole="radio" accessibilityLabel={l.label}
              accessibilityState={{ selected: on, checked: on }} onPress={() => setLevel(l.level)}
              style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
              <View style={{ minHeight: 36, paddingHorizontal: 14, paddingVertical: 6, justifyContent: 'center', borderRadius: 999, borderWidth: 1,
                borderColor: on ? colors.text : colors.muted, backgroundColor: on ? derived.band : 'transparent' }}>
                <Text variant="t15" weight={on ? 'semibold' : undefined}>{l.label}</Text>
              </View>
            </Pressable>
          );
        })}
      </View>
      {level ? (
        <>
          <TextInput testID={`${testID}-note`} value={note} onChangeText={(t) => setNote(t.replace(/\n/g, ' '))} maxLength={FEEL_NOTE_MAX}
            placeholder="Anything to add? (optional)" placeholderTextColor={colors.muted} accessibilityLabel="A note about how it felt, optional"
            style={{ color: colors.text, fontSize: 15, fontFamily: BODY_FONT, minHeight: MIN_TOUCH, paddingHorizontal: 14, paddingVertical: 10,
              borderRadius: 16, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line }} />
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
            <Button label={saved ? 'Saved' : saving ? 'Saving' : 'Save'} testID={`${testID}-save`} small disabled={saved || saving}
              onPress={save} />
            <Text variant="t12" tone="muted" numeric>{`${note.length}/${FEEL_NOTE_MAX}`}</Text>
          </View>
        </>
      ) : null}
      {error ? <Text variant="t12" tone="warn" testID={`${testID}-error`}>{error}</Text> : null}
      {saved ? <Text variant="t12" tone="muted" testID={`${testID}-saved`}>The coach will take this into account.</Text> : null}
    </View>
  );
}
