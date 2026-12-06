// The unit the server last said (X-Daash-Units), kept on the phone so the first screen drawn from a kept copy
// already speaks the runner's unit, and told to the app's one switch (domain/units.ts). Nothing here is secret:
// it is kept in the same store as the sign-in only because that store is already there.
import * as SecureStore from 'expo-secure-store';

import { setUnits } from '../domain/units';

export const UNITS_KEY = 'daash.units';

let hydrated = false;

/** Reads the remembered unit once, the first time the app asks the server for anything. Never throws. */
export async function hydrateUnits(): Promise<void> {
  if (hydrated) return;
  hydrated = true;
  try { setUnits(await SecureStore.getItemAsync(UNITS_KEY)); } catch { /* km until the server says */ }
}

/** The server's word on an answer (null when it said nothing: an older server): the switch, and remembered when it changed. */
export function noteUnits(header: string | null | undefined): void {
  if (!setUnits(header)) return;
  try { void Promise.resolve(SecureStore.setItemAsync(UNITS_KEY, String(header))).catch(() => {}); } catch { /* kept for this launch only */ }
}

/** Forgets the remembered unit (sign-out): the next runner starts in km until their own server says. */
export function forgetUnits(): void {
  hydrated = false;
  setUnits('km');
  try { void Promise.resolve(SecureStore.deleteItemAsync(UNITS_KEY)).catch(() => {}); } catch { /* nothing kept */ }
}
