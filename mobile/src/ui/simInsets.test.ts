// The screenshot harness's Pixel insets: web with sample data and `?insets=pixel` only, never a native build.
import { describe, expect, it } from '@jest/globals';

import { insetsFor, PIXEL_INSETS, simulatedInsets } from './simInsets';

describe('simulated Pixel insets', () => {
  it('apply on the web with sample data and the switch', () => {
    expect(insetsFor('web', true, '?insets=pixel')).toEqual({ top: 48, bottom: 24, left: 0, right: 0 });
    expect(insetsFor('web', true, '?weeks=25&insets=pixel')).toBe(PIXEL_INSETS);
  });

  it('are inert without the switch, without sample data, or in a native build', () => {
    expect(insetsFor('web', true, '')).toBeNull();
    expect(insetsFor('web', true, '?insets=iphone')).toBeNull();
    expect(insetsFor('web', false, '?insets=pixel')).toBeNull();
    expect(insetsFor('android', true, '?insets=pixel')).toBeNull();
    expect(insetsFor('ios', true, '?insets=pixel')).toBeNull();
  });

  it('never read the launch URL on iOS or Android, even when one says pixel', () => {
    const g = globalThis as { location?: unknown };
    const had = g.location;
    g.location = { search: '?insets=pixel' };
    try {
      expect(simulatedInsets(true, 'android')).toBeNull();
      expect(simulatedInsets(true, 'ios')).toBeNull();
      expect(simulatedInsets(false, 'web')).toBeNull();
      expect(simulatedInsets(true, 'web')).toBe(PIXEL_INSETS);
    } finally {
      g.location = had;
    }
  });
});
