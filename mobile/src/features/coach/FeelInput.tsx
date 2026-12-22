// "How did that feel?" (Dec 18): four choices and an optional one-line note, kept per run on the server
// (garmin_mcp/run_feel.py) and read by the Coach's run review as the runner's own words. Drawn on Run detail and under
// the Coach's latest run review. Saving is the only thing it does: no change to the plan, nothing sent to the watch.
// One tap (Dec 22): a pill saves and the question folds to "Felt OK · Change · Add a note"; the note's box opens only when
// asked for. The web app does the same (garmin_mcp/app/app.js, feelHtml).
import { useState } from 'react';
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
  const [open, setOpen] = useState<'level' | 'note' | null>(null);
  /** The pill just tapped, lit while it is being saved. */
  const [tapped, setTapped] = useState<FeelLevel | null>(null);
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const said = feel?.level ?? null;
  const kept = feel?.note ?? '';
  const show = (next: 'level' | 'note' | null) => { setError(null); setOpen(next); };
  const save = async (level: FeelLevel, words: string) => {
    if (saving) return;
    setSaving(true);
    setError(null);
    try { await onSave(level, words); setOpen(null); } catch (err) {
      setError(err instanceof Error && err.message ? err.message : 'Couldn’t save that. Try again.');
    } finally { setSaving(false); setTapped(null); }
  };
  const tap = (level: FeelLevel) => {
    if (saving) return;
    if (level === said) { show(null); return; }
    setTapped(level);
    void save(level, kept); // the note already saved goes with the new level: the server keeps the pair
  };
  const saveNote = () => {
    if (!said) return;
    if (note.trim() === kept) show(null);
    else void save(said, note.trim());
  };
  const problem = error ? <Text variant="t12" tone="warn" testID={`${testID}-error`} accessibilityLiveRegion="polite">{error}</Text> : null;

  if (said && open !== 'level') {
    const word = FEEL_LEVELS.find((l) => l.level === said)?.label ?? '';
    return (
      <View testID={testID} style={{ alignSelf: 'stretch', gap: 8 }}>
        <View style={{ flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', columnGap: 16, marginVertical: -8 }}>
          <Text variant="t15" weight="semibold" testID={`${testID}-saved`} accessibilityLiveRegion="polite">{`Felt ${said === 'ok' ? word : word.toLowerCase()}`}</Text>
          <Quiet testID={`${testID}-change`} label="Change" spoken="Change how it felt" disabled={saving} onPress={() => show('level')} />
          {open === 'note' ? null : (
            <Quiet testID={`${testID}-add-note`} label={kept ? 'Edit note' : 'Add a note'} onPress={() => { setNote(kept); show('note'); }} />
          )}
        </View>
        {open === 'note' ? (
          <>
            <TextInput testID={`${testID}-note`} value={note} onChangeText={(t) => setNote(t.replace(/\n/g, ' '))} maxLength={FEEL_NOTE_MAX}
              autoFocus returnKeyType="done" onSubmitEditing={saveNote}
              placeholder="Anything to add?" placeholderTextColor={colors.muted} accessibilityLabel="A note about how it felt, optional"
              style={{ color: colors.text, fontSize: 15, fontFamily: BODY_FONT, minHeight: MIN_TOUCH, paddingHorizontal: 14, paddingVertical: 10,
                borderRadius: 16, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line }} />
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
              <Button label={saving ? 'Saving' : 'Save note'} testID={`${testID}-save`} small disabled={saving} onPress={saveNote} />
              <Text variant="t12" tone="muted" numeric>{`${note.length}/${FEEL_NOTE_MAX}`}</Text>
            </View>
          </>
        ) : kept ? <Text variant="t12" tone="muted" testID={`${testID}-words`}>{kept}</Text> : null}
        {problem}
      </View>
    );
  }

  return (
    <View testID={testID} style={{ alignSelf: 'stretch', gap: 8 }}>
      {quiet
        ? <Text variant="t12" tone="muted" accessibilityRole="header">How did that feel?</Text>
        : <Text variant="label" accessibilityRole="header">How did that feel?</Text>}
      <View accessibilityRole="radiogroup" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
        {FEEL_LEVELS.map((l) => {
          const on = (tapped ?? said) === l.level;
          return (
            <Pressable key={l.level} testID={`${testID}-${l.level}`} accessibilityRole="radio" accessibilityLabel={l.label}
              accessibilityState={{ selected: on, checked: on }} onPress={() => tap(l.level)}
              style={{ minHeight: MIN_TOUCH, justifyContent: 'center' }}>
              <View style={{ minHeight: 36, paddingHorizontal: 14, paddingVertical: 6, justifyContent: 'center', borderRadius: 999, borderWidth: 1,
                borderColor: on ? colors.text : colors.muted, backgroundColor: on ? derived.band : 'transparent' }}>
                <Text variant="t15" weight={on ? 'semibold' : undefined}>{l.label}</Text>
              </View>
            </Pressable>
          );
        })}
      </View>
      {problem}
    </View>
  );
}

/** A quiet underlined link on the folded line, a full target tall. */
function Quiet({ label, spoken, onPress, testID, disabled }: { label: string; spoken?: string; onPress: () => void; testID: string; disabled?: boolean }) {
  return (
    <Pressable testID={testID} accessibilityRole="button" accessibilityLabel={spoken ?? label} onPress={onPress} disabled={disabled}
      style={({ pressed }) => ({ minHeight: MIN_TOUCH, justifyContent: 'center', opacity: pressed ? 0.6 : 1 })}>
      <Text variant="t15" tone="muted" style={{ textDecorationLine: 'underline' }}>{label}</Text>
    </Pressable>
  );
}
