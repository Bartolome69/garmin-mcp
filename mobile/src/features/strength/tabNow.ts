// The tab a workout was opened over: the full-screen workout has no tab of its own, and what opens after it (the saved
// workout) opens where the runner was. Coach and You have no strength screens, so those go to Today.
const HAS = ['today', 'plan', 'progress'] as const;
export type StrengthTab = (typeof HAS)[number];

let now: StrengthTab = 'today';
export function noteTab(segments: readonly string[]): void {
  if (segments[0] !== '(tabs)') return;
  now = HAS.find((t) => t === segments[1]) ?? 'today';
}
export const tabNow = (): StrengthTab => now;
