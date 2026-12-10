// What a matched row says under its stats, and the word that opens the Change sheet (the web week's matchInline and
// matchBox, said as one line): a question still open comes first, then the line the server sent.
import type { ExtraRun, PlanSession } from './model';

export function matchPrompt(r: Pick<PlanSession, 'matchLine' | 'matchAid' | 'followup'> | Pick<ExtraRun, 'matchLine' | 'matchAid' | 'question'>):
  { line: string | null; link: string } {
  if ('question' in r && r.question && r.matchAid) return { line: r.question.text, link: 'Choose' };
  if ('followup' in r && r.followup && r.followup.scheduleId != null) return { line: r.followup.text, link: 'Choose' };
  if (r.matchLine && r.matchAid) return { line: r.matchLine, link: 'Change' };
  return { line: null, link: 'Change' };
}
