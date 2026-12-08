// "Hold a session, then drag it to another day." on Plan · Week: shown until the runner has dragged a session once, or
// has seen it on DRAG_HINT_LAUNCHES launches of the app, whichever comes first. Kept on the phone (the kv table), so it
// stays gone. With no database (sample data, a unit test) nothing is kept: the hint shows until a drag on this screen.
import { useCallback, useEffect, useRef, useState } from 'react';

import { useDb } from '../../db/DbContext';
import { kv } from '../../db/kv';

export const DRAG_HINT_KEY = 'plan:drag-hint';
/** Launches the hint is shown on, at most. */
export const DRAG_HINT_LAUNCHES = 3;

export type DragHintSeen = { launches: number; dragged: boolean };

/** Whether the hint shows, given what the phone kept from earlier launches (null: never seen). */
export function hintShows(seen: DragHintSeen | null): boolean {
  return !seen || (!seen.dragged && seen.launches < DRAG_HINT_LAUNCHES);
}

/** What to keep once this launch has shown the week: one more launch, counted once however often Week is opened. */
export function afterLaunch(seen: DragHintSeen | null): DragHintSeen {
  return { launches: (seen?.launches ?? 0) + 1, dragged: !!seen?.dragged };
}

// Read once per launch: switching Week and Block, or leaving Plan and coming back, is the same launch.
let thisLaunch: Promise<DragHintSeen | null> | null = null;
let draggedThisLaunch = false;

/** Tests only: start a new launch. */
export function resetDragHintForTests(): void { thisLaunch = null; draggedThisLaunch = false; }

export function useDragHint(): { shown: boolean; dragged: () => void } {
  const db = useDb();
  // With a database the hint waits for what it kept (a frame), so it never shows and then vanishes.
  const [shown, setShown] = useState<boolean>(() => !db);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    if (!db) return () => { alive.current = false; };
    if (!thisLaunch) {
      const store = kv(db);
      thisLaunch = store.get<DragHintSeen>(DRAG_HINT_KEY).catch(() => null).then((seen) => {
        store.set(DRAG_HINT_KEY, afterLaunch(seen)).catch(() => {});
        return seen;
      });
    }
    thisLaunch.then((seen) => { if (alive.current) setShown(hintShows(seen) && !draggedThisLaunch); });
    return () => { alive.current = false; };
  }, [db]);
  const dragged = useCallback(() => {
    setShown(false);
    if (!db || draggedThisLaunch) return;
    draggedThisLaunch = true;
    kv(db).get<DragHintSeen>(DRAG_HINT_KEY).catch(() => null)
      .then((seen) => kv(db).set(DRAG_HINT_KEY, { launches: seen?.launches ?? 1, dragged: true }))
      .catch(() => {});
  }, [db]);
  return { shown, dragged };
}
