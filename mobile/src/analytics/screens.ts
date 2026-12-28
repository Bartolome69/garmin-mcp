// Screen views and onboarding steps (Dec 15, BAR-75), from the router's path, once per app session.
//
// One small component in the root reads the path; a re-render with the same path says nothing, and
// coming back to a screen in the same session says nothing either. A session is what app_opened
// counts (appOpened.ts): a cold start, or a return after 30 minutes or more away, which starts the
// count again for the screen that is showing. Only fixed screen names go, never an id from the path.
import { usePathname } from 'expo-router';
import { useEffect } from 'react';

import { track } from './analytics';

export type ScreenName = 'today' | 'plan' | 'progress' | 'coach' | 'you' | 'session' | 'run' | 'confidence';
export type OnboardingStep = 'welcome' | 'goal' | 'questions' | 'paces' | 'result' | 'landed';
export type SendPlace = 'session' | 'plan' | 'today';

const STEPS: Record<string, OnboardingStep> = {
  '/onboarding': 'welcome', '/onboarding/goal': 'goal', '/onboarding/questions': 'questions',
  '/onboarding/paces': 'paces', '/onboarding/result': 'result', '/onboarding/landed': 'landed',
};
const TABS: ScreenName[] = ['today', 'plan', 'progress', 'coach', 'you'];

/** What a path counts as: a screen, an onboarding step, or nothing (a sheet, a setting, a sub-screen). */
export function viewFor(path: string): { screen: ScreenName } | { step: OnboardingStep } | null {
  const clean = path.replace(/\/+$/, '') || '/';
  if (STEPS[clean]) return { step: STEPS[clean] };
  const parts = clean.split('/').filter(Boolean);
  if (parts.length === 1 && (TABS as string[]).includes(parts[0])) return { screen: parts[0] as ScreenName };
  if (parts.length === 3 && parts[0] === 'plan' && parts[1] === 'session') return { screen: 'session' };
  if (parts.length === 3 && parts[1] === 'run' && ['today', 'plan', 'you'].includes(parts[0])) return { screen: 'run' };
  if (parts.length === 2 && parts[0] === 'progress' && parts[1] === 'confidence') return { screen: 'confidence' };
  return null;
}

/** Where a watch send starts: Today, a session, or Plan (and the rest of the app: Coach, Progress, onboarding). */
export function placeFor(path: string): SendPlace {
  if (path === '/today' || path.startsWith('/today/')) return 'today';
  if (path.startsWith('/plan/session/')) return 'session';
  return 'plan';
}

let seen = new Set<string>();
let lastPath: string | null = null;
let place: SendPlace = 'plan';

/** The path changed (or the same one was drawn again): say it if this session hasn't. */
export function notePath(path: string): void {
  lastPath = path;
  if (!path.startsWith('/watch')) place = placeFor(path);
  const view = viewFor(path);
  if (!view) return;
  const key = 'screen' in view ? `screen:${view.screen}` : `step:${view.step}`;
  if (seen.has(key)) return;
  seen.add(key);
  if ('screen' in view) track('native_screen_viewed', { screen: view.screen });
  else track('native_onboarding_step', { step: view.step });
}

/** A new app session (appOpened.ts): every screen counts once more, starting with the one showing. */
export function newAppSession(): void {
  seen = new Set();
  if (lastPath) notePath(lastPath);
}

/** Where the screen showing now would send from (WatchProvider asks when a change is staged). */
export function sendPlace(): SendPlace {
  return place;
}

/** Tests only: forget everything. */
export function resetScreensForTests(): void {
  seen = new Set();
  lastPath = null;
  place = 'plan';
}

/** In the root: counts screens while `enabled` (the real app, once its sink is in place). Draws nothing. */
export function ScreenViews({ enabled }: { enabled: boolean }): null {
  const path = usePathname();
  useEffect(() => { if (enabled) notePath(path); }, [enabled, path]);
  return null;
}
