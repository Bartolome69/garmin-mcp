// The screenshot harness's miles: web with sample data and `?units=mi` only, never a native build.
import { describe, expect, it } from '@jest/globals';

import { simulatedUnits, unitsFor } from './simUnits';

describe('simulated miles', () => {
  it('apply on the web with sample data and the switch', () => {
    expect(unitsFor('web', true, '?units=mi')).toBe('mi');
    expect(unitsFor('web', true, '?weeks=25&units=mi&insets=pixel')).toBe('mi');
  });

  it('are inert without the switch, without sample data, or in a native build', () => {
    expect(unitsFor('web', true, '')).toBeNull();
    expect(unitsFor('web', true, '?units=km')).toBeNull();
    expect(unitsFor('web', false, '?units=mi')).toBeNull();
    expect(unitsFor('android', true, '?units=mi')).toBeNull();
    expect(unitsFor('ios', true, '?units=mi')).toBeNull();
  });

  it('never read the launch URL on iOS or Android, even when one says mi', () => {
    const g = globalThis as { location?: unknown };
    const had = g.location;
    g.location = { search: '?units=mi' };
    try {
      expect(simulatedUnits(true, 'android')).toBeNull();
      expect(simulatedUnits(true, 'ios')).toBeNull();
      expect(simulatedUnits(false, 'web')).toBeNull();
    } finally {
      g.location = had;
    }
  });
});
