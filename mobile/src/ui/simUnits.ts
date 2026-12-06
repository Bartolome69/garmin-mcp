// Screenshot harness only (like simInsets.ts): a web export showing sample data, opened with `?units=mi`, draws in
// miles, because the sample runner's Garmin is set to km and a browser has no Garmin to ask. Inert everywhere else:
// a native build (iOS or Android) never reads it, and nor does a web page without the switch or without sample
// data. Read once, at launch: the router drops the query on the first navigation.
import { Platform } from 'react-native';

import type { Unit } from '../domain/units';

/** The unit the switch asks for, or null: only on the web, only with sample data, only with `?units=mi`. */
export function unitsFor(os: string, sample: boolean, search: string): Unit | null {
  if (os !== 'web' || !sample) return null;
  return new URLSearchParams(search).get('units') === 'mi' ? 'mi' : null;
}

let launchSearch: string | undefined;
function webSearch(): string {
  if (launchSearch === undefined) {
    const loc = (globalThis as { location?: { search?: string } }).location;
    launchSearch = typeof loc?.search === 'string' ? loc.search : '';
  }
  return launchSearch;
}

/** This launch's simulated unit (see unitsFor), or null. */
export function simulatedUnits(sample: boolean, os: string = Platform.OS): Unit | null {
  if (os !== 'web') return null;
  return unitsFor(os, sample, webSearch());
}
