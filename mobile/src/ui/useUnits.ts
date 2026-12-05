// The hook that redraws a screen when the runner's unit changes (domain/units.ts holds the switch).
import { useSyncExternalStore } from 'react';

import { subscribeUnits, unitName, type Unit } from '../domain/units';

/** The unit now, redrawing the component when it changes. */
export function useUnits(): Unit {
  return useSyncExternalStore(subscribeUnits, unitName, unitName);
}
