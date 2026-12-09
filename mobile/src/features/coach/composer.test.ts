import { describe, expect, it } from '@jest/globals';

import { COMPOSER_MAX, composerHeight, composerMaxHeight } from './composer';

describe('composer height', () => {
  it('starts at one line and grows with each wrapped line', () => {
    expect(composerHeight(0, 48, 140)).toBe(48);
    expect(composerHeight(44, 48, 140)).toBe(48);
    expect(composerHeight(84.4, 48, 140)).toBe(85);
  });
  it('stops at the cap and scrolls inside from there', () => {
    expect(composerHeight(400, 48, 140)).toBe(140);
  });
  it('caps at 140 or 30% of what the keyboard leaves visible, never below one line', () => {
    expect(composerMaxHeight(800, 48)).toBe(COMPOSER_MAX);
    expect(composerMaxHeight(300, 48)).toBe(90);
    expect(composerMaxHeight(100, 48)).toBe(48);
  });
});
