// The words beside the builder's last button (the web app's sendLine), and for someone who doesn't need this setup.
import type { PlanAnswer } from './model';

/** What the last button does, said beside it: what goes on (or comes off), how long, and from when. `where`: "your Garmin". */
export function sendLine(p: PlanAnswer, { replacing, existing, where }: { replacing: boolean; existing: 'replace' | 'keep' | null; where: string }): string | null {
  const n = p.preview?.weeks.length;
  if (!n) return null;
  const plan = `${[8, 11, 18].includes(n) ? 'an' : 'a'} ${n}-week plan`;
  const e = p.elsewhere;
  const off = e && existing === 'replace' ? ` It also takes off the ${e.count === 1 ? 'run' : `${e.count} runs`} already on those days.` : '';
  const does = replacing && p.replacing ? `This replaces your upcoming plan workouts from ${p.replacing.from} with ${plan}.`
    : `This adds ${plan} to ${where}${p.start ? ` from ${p.start.said}` : ''}.`;
  return does + off;
}

/** For someone whose plan comes from a chat app: Daash reads it off the calendar, so this setup isn't needed. */
export const assistantNote = (calendar: string): string =>
  `Do you build your plan with an AI assistant, like Claude, ChatGPT or Gemini? You don’t need to finish this setup. Daash follows the workouts it puts on ${calendar}.`;
