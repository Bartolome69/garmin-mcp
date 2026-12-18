// Today's coach note (owner's list, items 13 and 14): a caps label ("Coach · before your run" or
// "Coach · how it went"), the note in one or two plain sentences (coachNote.ts), and the way into
// the Coach, a text link, never a primary (Today's one primary is "See the session"). With no note
// to say (a strength day, say) the card is the link alone. Drawn only with the Coach on.
//
// After the run (Dec 18) the note is the coach's take and lives inside the Done today card (CoachTake below,
// DoneTodayCard.tsx), with "How did that feel?" and the link; this card stays for before the run, and for an
// after note with no Done today card to sit in.
import { View } from 'react-native';

import { Card } from '../../ui/Card';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import { FeelInput } from '../coach/FeelInput';
import type { FeelProps } from '../run/RunView';
import type { CoachNote } from './coachNote';

export const ASK_RUN = 'Ask the coach about this run';
export const ASK_SESSION = 'Ask the coach about this session';
export const ASK_TODAY = 'Ask the coach';
export const TAKE_LABEL = 'Coach · how it went';

/**
 * The coach's take on one run: its label, the take, "How did that feel?" and the way into the Coach. The same
 * part inside Today's Done today card and at the top of the run's page. `ask` is drawn by the caller when it is
 * the screen's primary (Run detail); here it is the text link.
 */
export function CoachTake({ text, onAsk, feel, ask }: { text: string | null; onAsk?: () => void; feel: FeelProps | null; ask?: React.ReactNode }) {
  return (
    <View testID="today-coach" style={{ gap: 12 }}>
      <SectionLabel>{TAKE_LABEL}</SectionLabel>
      {text ? <Text testID="coach-note-text" variant="t15">{text}</Text> : null}
      {feel ? <FeelInput testID="feel" feel={feel.value} onSave={feel.save} /> : null}
      {ask ?? (onAsk ? <TextLink testID="today-ask-coach" label={ASK_RUN} onPress={onAsk} style={{ marginVertical: -8 }} /> : null)}
    </View>
  );
}

export function CoachNoteCard({ note, onAsk, ask }: { note: CoachNote | null; onAsk?: () => void; ask?: string }) {
  if (!note && !onAsk) return null;
  const label = note?.when === 'after' ? TAKE_LABEL : note ? 'Coach · before your run' : 'Coach';
  return (
    <Card testID="today-coach">
      <SectionLabel>{label}</SectionLabel>
      {note ? <Text testID="coach-note-text" variant="t15">{note.text}</Text> : null}
      {onAsk ? <TextLink testID="today-ask-coach" label={ask ?? (note?.when === 'after' ? ASK_RUN : note ? ASK_SESSION : ASK_TODAY)} onPress={onAsk} style={{ marginVertical: -8 }} /> : null}
    </Card>
  );
}
