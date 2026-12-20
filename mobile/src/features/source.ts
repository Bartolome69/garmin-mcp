// Where this account's runs and sessions live (Dec 19): Garmin, or Intervals.icu for an account
// that signed up with it alone (or Suunto, Polar). The server sends it as sourceName on Today,
// Plan and a week; it is remembered here, so the watch words name the right place. Before any
// answer, and for every Garmin account, it is Garmin and every sentence reads as before.
let current = 'Garmin';

export function noteSource(vm: { sourceName?: string | null } | null | undefined): void {
  if (vm && typeof vm.sourceName === 'string' && vm.sourceName) current = vm.sourceName;
}

export const sourceName = (): string => current;
export const onGarmin = (): boolean => current === 'Garmin';

/** Where a session sits: "your watch", or "your Intervals.icu calendar". */
export const onWhat = (): string => (onGarmin() ? 'your watch' : current === 'Intervals.icu' ? 'your Intervals.icu calendar' : 'your device');

/** For tests: back to a Garmin account. */
export function resetSource(): void { current = 'Garmin'; }
