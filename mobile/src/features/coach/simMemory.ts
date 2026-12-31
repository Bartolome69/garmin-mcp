// Screenshot harness only, like ui/simInsets.ts: a web export showing sample data, opened with `?memory=full`,
// starts with the sample's server already keeping 12 lines and two older items still on the phone, so the move
// (memory.ts, moveToServer) leaves them as "Not saved yet". Inert everywhere else: a native build never reads it,
// nor does a web page without the switch or without sample data. Synthetic lines only.
// `?coach=empty` starts the sample's Coach with no conversation (the starter chips), as a new runner sees it.
import { Platform } from 'react-native';

import { webSearch } from '../../ui/simInsets';
import type { Allowance } from './allowance';
import type { KnownLine } from './api';
import { personaKnown, type MemoryItem } from './memory';

/** Whether this launch asks for a full list: only on the web, only with sample data, only with `?memory=full`. */
export function memoryFullFor(os: string, sample: boolean, search: string): boolean {
  return os === 'web' && sample && new URLSearchParams(search).get('memory') === 'full';
}

export const simulatedMemoryFull = (sample: boolean, os: string = Platform.OS): boolean =>
  os === 'web' && memoryFullFor(os, sample, webSearch());

/** Whether this launch asks for a Coach with nothing said yet: the same limits, with `?coach=empty`. */
export const simulatedCoachEmpty = (sample: boolean, os: string = Platform.OS): boolean =>
  os === 'web' && sample && new URLSearchParams(webSearch()).get('coach') === 'empty';

/** The day's messages to show: the same limits, with `?coach=left` (two of three), `out` (none) or `near` (28 of 30). */
export function simulatedAllowance(sample: boolean, os: string = Platform.OS): Allowance | null {
  const asked = os === 'web' && sample ? new URLSearchParams(webSearch()).get('coach') : null;
  return asked === 'left' ? { cap: 3, used: 1, left: 2, free: true } : asked === 'out' ? { cap: 3, used: 3, left: 0, free: true }
    : asked === 'near' ? { cap: 30, used: 28, left: 2, free: false } : null;
}

/** Twelve lines: the persona's, then a few the coach saved. */
export function fullKnown(): KnownLine[] {
  const extra = ['Half marathon pace agreed: 4:00 to 4:05 per km', 'Strides after easy runs on Tuesdays',
    'Prefers the track for intervals', 'Gels every 40 minutes on long runs', 'Sleeps badly before early starts',
    'Rests the day after a race', 'Cross-trains on a bike on Fridays'];
  return [...personaKnown(), ...extra.map((text, i) => ({ id: `full-${i}`, text, kind: null }))];
}

/** The older items still on the phone that won't fit. */
export function phoneLeftovers(now: number): MemoryItem[] {
  return [
    { id: 'phone-travel', kind: 'travel', text: 'Away 18 to 21 Jan · hotel treadmill only', source: 'you', createdAt: now - 2, updatedAt: now - 2 },
    { id: 'phone-note', kind: 'note', text: 'Parkrun most Saturdays', source: 'you', createdAt: now - 1, updatedAt: now - 1 },
  ];
}
