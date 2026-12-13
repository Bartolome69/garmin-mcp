// The launch splash's minimum time on screen (ui/splash.ts).
import { describe, expect, it } from '@jest/globals';

import { SPLASH_MIN_MS, splashWait } from './splash';

describe('splashWait', () => {
  it('waits out the rest of the minimum when the app is ready early', () => {
    expect(splashWait(1000, 1200)).toBe(SPLASH_MIN_MS - 200);
  });
  it('hides at once when the minimum has already passed', () => {
    expect(splashWait(1000, 1000 + SPLASH_MIN_MS)).toBe(0);
    expect(splashWait(1000, 5000)).toBe(0);
  });
  it('never waits longer than the minimum, even if the clock went backwards', () => {
    expect(splashWait(2000, 1000)).toBe(SPLASH_MIN_MS);
  });
});
