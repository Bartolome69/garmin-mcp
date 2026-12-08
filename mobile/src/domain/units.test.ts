// The runner's unit (domain/units.ts): the conversions at the edge, the same words as the server's miles_text.
import { afterEach, describe, expect, it } from '@jest/globals';

import { mmss } from './format';
import { distance, distanceText, KM_PER_MI, milesText, paceSeconds, perUnit, setUnits, stepDistance, unitName, unitText, unitWord, paceUnit } from './units';

afterEach(() => { setUnits('km'); });

describe('milesText', () => {
  it.each([
    ['6.9 km easy', '4.3 mi easy'],
    ['Long run 24 km', 'Long run 14.9 mi'],
    ['10.7 of 11.2 km', '6.6 of 7 mi'],
    ['3 × 2 km at threshold', '3 × 1.2 mi at threshold'],
    ['20 to 32 km a week', '12.4 to 19.9 mi a week'],
    ['20 to 32 km/week', '12.4 to 19.9 mi/week'],
    ['8–10 km', '5–6.2 mi'],
    ['4:05–4:15 /km', '6:34–6:50 /mi'],
    ['5:04 /km', '8:09 /mi'],
    ['5:04 per km', '8:09 per mile'],
    ['24 s/km', '39 s/mi'],
    ['12 kilometres', '7.5 miles'],
    ['Rep pace /km', 'Rep pace /mi'],
    ['reached 80% of their planned km.', 'reached 80% of their planned miles.'],
    // Block glues the number to its unit. The space is non-breaking; the miles figure stays glued too.
    ['19 of\u00a060\u00a0km', '11.8 of\u00a037.3\u00a0mi'],
    ['Week 22 · 77\u00a0km', 'Week 22 · 47.8\u00a0mi'],
    ['80 to 100\u00a0km/week', '49.7 to 62.1\u00a0mi/week'],
    ['12\u00a0km/h', '12\u00a0km/h'],
  ])('%s is %s', (km, mi) => { expect(milesText(km)).toBe(mi); });

  it('leaves what is not a km figure alone', () => {
    for (const t of ['Easy 30 min', '12 km/h', 'Skm',  '5 kmh', 'bpm 140', 'Tuesday']) expect(milesText(t)).toBe(t);
  });

  it('never touches miles already written (a server answer that was converted)', () => {
    for (const t of ['8.7 mi', '6:34 /mi', '5 of 6 miles']) expect(milesText(t)).toBe(t);
  });
});

describe('the switch', () => {
  it('is km until told, ignores what it does not know, and says whether it changed', () => {
    expect(unitName()).toBe('km');
    expect(setUnits(null)).toBe(false);
    expect(setUnits('furlongs')).toBe(false);
    expect(setUnits('km')).toBe(false);
    expect(setUnits('mi')).toBe(true);
    expect(unitName()).toBe('mi');
    expect(setUnits('mi')).toBe(false);
  });

  it('leaves km exactly as it was', () => {
    expect(distance(24)).toBe(24);
    expect(distanceText(24)).toBe('24 km');
    expect(distanceText(6.5)).toBe('6.5 km');
    expect(unitText('6.9 km easy 5:04 /km')).toBe('6.9 km easy 5:04 /km');
    expect(perUnit()).toBe(1);
    expect(paceSeconds(300)).toBe(300);
    expect([unitWord(), paceUnit()]).toEqual(['km', '/km']);
  });

  it('shows a half-mile cool-down as 0.5 mi, and 10:30 /mi survives the conversion', () => {
    expect(stepDistance(804.672, '0.805 km', '805 m')).toBe('805 m');
    setUnits('mi');
    expect(stepDistance(804.672, '0.805 km', '805 m')).toBe('0.5 mi');
    expect(stepDistance(805, '0.805 km', '805 m')).toBe('0.5 mi');
    expect(stepDistance(1609.344, '1.61 km', '1609 m')).toBe('1 mi');
    expect(stepDistance(4.5 * 1609.344, '7.24 km', '7242 m')).toBe('4.5 mi');
    expect(stepDistance(400, '0.4 km', '400 m')).toBe('0.25 mi');
    expect(stepDistance(12000, '12 km', '12000 m')).toBe('7.5 mi');
    expect(mmss(paceSeconds(630 / KM_PER_MI))).toBe('10:30');
    expect(mmss(paceSeconds(675 / KM_PER_MI))).toBe('11:15');
  });

  it('turns every figure for miles', () => {
    setUnits('mi');
    expect(distance(24)).toBe(14.9);
    expect(distanceText(10)).toBe('6.2 mi');
    expect(distanceText(KM_PER_MI * 5)).toBe('5 mi');
    expect(unitText('6.9 km easy')).toBe('4.3 mi easy');
    expect(perUnit()).toBe(KM_PER_MI);
    expect(Math.round(paceSeconds(300))).toBe(483);
    expect([unitWord(), paceUnit()]).toEqual(['miles', '/mi']);
  });
});
