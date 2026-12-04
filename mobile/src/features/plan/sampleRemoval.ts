// The sample plan removed with Remove this plan (fixture mode only): Plan then shows its no-plan state until a reload.
// On its own, with no imports, so the tests' after-each (testing/after.ts) can put it back without loading the API client.
let removed = false;

export const sampleIsRemoved = (): boolean => removed;
export function markSampleRemoved(): void { removed = true; }
/** Tests only (and testing/after.ts): the sample plan back. */
export function resetSampleRemoval(): void { removed = false; }
