// The Send feedback form (You → Send feedback): a kind (App, Coach, Bug, Idea), the runner's words, an
// optional "OK to contact me", and Send. A thank-you once it is sent, and a plain message if it wasn't
// (the note stays, so nothing typed is lost). A pure view: the route holds the state and does the sending.
import { ScrollView, TextInput, View } from 'react-native';

import { layout } from '../../theme/calm';
import { useTheme } from '../../theme/ThemeProvider';
import { Button, MIN_TOUCH } from '../../ui/Button';
import { ListGroup, SwitchRow } from '../../ui/List';
import { Segmented } from '../../ui/Segmented';
import { Text } from '../../ui/Text';
import { FEEDBACK_MAX, FEEDBACK_TYPES, THANKS, type FeedbackType } from './feedback';
import { BODY_FONT } from '../../theme/typography';

export type FeedbackStatus = 'editing' | 'sending' | 'sent' | 'error';

export function FeedbackSheet({ type, onType, text, onText, contactOk, onContactOk, status, error, onSend, onDone, coach = true }: {
  /** With the Coach off for this runner, "Coach" isn't a kind to pick (nothing of it is shown anywhere else). */
  coach?: boolean;
  type: FeedbackType; onType: (t: FeedbackType) => void;
  text: string; onText: (t: string) => void;
  contactOk: boolean; onContactOk: (on: boolean) => void;
  status: FeedbackStatus; error: string | null;
  onSend: () => void; onDone: () => void;
}) {
  const { colors } = useTheme();
  if (status === 'sent') {
    return (
      <View testID="feedback-sent-sheet" style={{ padding: 20, gap: 12 }}>
        <Text variant="t20" accessibilityRole="header">Feedback sent</Text>
        <Text testID="feedback-thanks" variant="t15">{THANKS}</Text>
        <Button label="Done" kind="primary" onPress={onDone} />
      </View>
    );
  }
  const sending = status === 'sending';
  return (
    <ScrollView testID="feedback-sheet" keyboardShouldPersistTaps="handled"
      contentContainerStyle={{ padding: 20, gap: 12, paddingHorizontal: layout.screenMargin }}>
      <Text variant="t20" accessibilityRole="header">Send feedback</Text>
      <Segmented testID="feedback-type" options={FEEDBACK_TYPES.filter((t) => coach || t.key !== 'coach').map((t) => ({ key: t.key, label: t.label, testID: `feedback-type-${t.key}` }))}
        value={type} onChange={onType} />
      <TextInput testID="feedback-text" accessibilityLabel="Your feedback" value={text} onChangeText={onText} multiline maxLength={FEEDBACK_MAX}
        placeholder={type === 'bug' ? 'What happened, and what did you expect?' : 'What would you like to tell us?'} placeholderTextColor={colors.muted}
        editable={!sending}
        style={{ color: colors.text, fontSize: 15, fontFamily: BODY_FONT, paddingHorizontal: 14, paddingTop: 12, paddingBottom: 12, minHeight: 120, maxHeight: 240,
          textAlignVertical: 'top', borderRadius: 16, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.line }} />
      <ListGroup>
        <SwitchRow testID="feedback-contact" title="OK to contact me" sub="Only if we have a question about this note" value={contactOk} onChange={onContactOk} disabled={sending} minHeight={MIN_TOUCH + 8} />
      </ListGroup>
      {error ? <Text testID="feedback-error" variant="t12" tone="warn" accessibilityLiveRegion="polite">{error}</Text> : null}
      <Button label={sending ? 'Sending' : 'Send'} kind="primary" disabled={sending || !text.trim()} testID="feedback-send" onPress={onSend} />
      <Text variant="t12" tone="muted">
        Sends your note with the app version and the screen you’re on. No Garmin data.
      </Text>
    </ScrollView>
  );
}
