// The Coach's lines on the other screens (garmin_mcp/coach_lines.py): Today's
// readiness.coachLine, a session's, a proposal's and the reveal's coachNote, and a
// run's coach.debrief. The server adds each to a payload whose numbers are already
// final: absent with the Coach off, and with it on a string or null (timed out,
// dropped by its guard, or the day's cap). Filled in the background, so a later load
// or pull to refresh can bring a line the first one didn't have.
import { guardKinds } from '../../domain/replyGuard';

/**
 * A line that opens with a verdict before its reason ("Your call. …"). The server's lines
 * lead with what the data shows (coach_lines.py regenerates one that doesn't, then drops
 * it); a server from before that rule can still send one, and the phone doesn't draw it.
 */
export const opensWithVerdict = (text: string): boolean => /^\s*your call\b/i.test(text.replace(/[‘’]/g, "'"));

/**
 * A line as a screen draws it: the text when it passes the same reply guard the
 * Coach's chat answers get (a second line, on the phone) and doesn't open with a
 * verdict, or null. Null draws nothing
 * extra, so the screen shows its rule line and the way into the Coach exactly as it
 * does with no line: no gap and no spinner. It only ever hides words: every number on
 * the screen comes from the rest of the payload.
 */
export function coachText(text: unknown): string | null {
  if (typeof text !== 'string') return null;
  const t = text.trim();
  return t && guardKinds(t).length === 0 && !opensWithVerdict(t) ? t : null;
}
