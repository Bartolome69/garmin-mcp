// app_opened (Dec 4): the app was opened, counted once per session and not once per render.
// A session is a cold start, or a return to the foreground after 30 minutes or more in the background:
// coming back from a quick look at a message doesn't count again. Nothing runs in the background;
// this only listens for the app changing state while it is open.
import { useEffect } from 'react';
import { AppState, type AppStateStatus } from 'react-native';

import { track } from './analytics';
import { newAppSession } from './screens';

export const AWAY_MS = 30 * 60 * 1000;

type Listen = (onChange: (state: AppStateStatus) => void) => () => void;
const listenToAppState: Listen = (onChange) => {
  const sub = AppState.addEventListener('change', onChange);
  return () => sub.remove();
};

/** Counts opens until stopped. Returns the stop function. `fire` and `clock` are swapped in tests. */
/** `renew` starts a new session for screen views (screens.ts): on a return, not the cold start, whose module state is new anyway. */
export function watchAppOpens({ fire = () => track('app_opened', { source: 'native' }), clock = Date.now, listen = listenToAppState, renew = newAppSession }: {
  fire?: () => void; clock?: () => number; listen?: Listen; renew?: () => void;
} = {}): () => void {
  let leftAt: number | null = null;
  fire(); // this cold start
  return listen((state) => {
    if (state === 'background' || state === 'inactive') {
      if (leftAt === null) leftAt = clock();
      return;
    }
    if (state === 'active') {
      if (leftAt !== null && clock() - leftAt >= AWAY_MS) { fire(); renew(); }
      leftAt = null;
    }
  });
}

/** In the app's root, while the real app (not sample data) is showing. */
export function useAppOpened(enabled: boolean): void {
  useEffect(() => (enabled ? watchAppOpens() : undefined), [enabled]);
}
