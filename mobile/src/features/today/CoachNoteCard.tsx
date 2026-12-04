// Today's coach note (owner's list, items 13 and 14): a caps label ("Coach · before your run" or
// "Coach · how it went"), the note in one or two plain sentences (coachNote.ts), and the way into
// the Coach, a text link, never a primary (Today's one primary is "See the session"). With no note
// to say (a strength day, say) the card is the link alone. Drawn only with the Coach on.
import { Card } from '../../ui/Card';
import { SectionLabel } from '../../ui/SectionLabel';
import { Text } from '../../ui/Text';
import { TextLink } from '../../ui/TextLink';
import type { CoachNote } from './coachNote';

export const ASK_RUN = 'Ask the coach about this run';
export const ASK_SESSION = 'Ask the coach about this session';
export const ASK_TODAY = 'Ask the coach';

export function CoachNoteCard({ note, onAsk, ask }: { note: CoachNote | null; onAsk?: () => void; ask?: string }) {
  if (!note && !onAsk) return null;
  const label = note?.when === 'after' ? 'Coach · how it went' : note ? 'Coach · before your run' : 'Coach';
  return (
    <Card testID="today-coach">
      <SectionLabel>{label}</SectionLabel>
      {note ? <Text testID="coach-note-text" variant="t15">{note.text}</Text> : null}
      {onAsk ? <TextLink testID="today-ask-coach" label={ask ?? (note?.when === 'after' ? ASK_RUN : note ? ASK_SESSION : ASK_TODAY)} onPress={onAsk} style={{ marginVertical: -8 }} /> : null}
    </Card>
  );
}
