// The sample runner's readiness: a Back off morning with two short signals. No dates in it:
// the series are the last 14 nights, oldest first, whichever day that is. The words and the
// numbers are the engine's own for these inputs (the design's persona, build prompt section 16).
import type { Readiness } from '../today/model';

export const SAMPLE_READINESS: Readiness = {
  decision: 'back_off',
  word: 'Back off',
  garminScore: 26,
  summary: '2 of 3 below usual',
  recommended: { kind: 'easier', label: 'Make it easier' },
  signals: [
    { key: 'sleep', label: 'Sleep', value: '4:45', note: '2h under', status: 'low', score: 61,
      sheet: { headline: 'Sleep · 4:45', badge: '2h under your usual', series: [7.3, 7.6, 7.1, 7.8, 6.9, 7.4, 7.5, 7.2, 6.8, 7.6, 7.0, 6.1, 5.4, 4.75],
        band: null, line: 7.25, rangeLabel: 'Your usual 7:15', lastLabel: 'Last night 4:45 · 2h under',
        explanation: 'From your watch overnight. Daash compares last night with your own last 28 nights, not a population average.' } },
    { key: 'hrv', label: 'HRV', value: '49 ms', note: 'below range', status: 'low',
      sheet: { headline: 'HRV · 49 ms', badge: 'Below your range', series: [60, 61, 59, 63, 60, 61, 59, 64, 61, 60, 58, 56, 52, 49],
        band: [54, 66], line: null, rangeLabel: 'Your range 54–66 ms', lastLabel: 'Last night 49 · below',
        explanation: 'Measured overnight by your watch. Daash compares it with your own last 60 days, not a population average.' } },
    { key: 'load', label: 'Load', value: '1.12', note: 'in range', status: 'usual',
      sheet: { headline: 'Load ratio · 1.12', badge: 'In range', series: [1.02, 1.04, 1.05, 1.03, 1.06, 1.08, 1.07, 1.1, 1.09, 1.11, 1.12, 1.1, 1.11, 1.12],
        band: [0.8, 1.3], line: null, rangeLabel: 'In range 0.8–1.3', lastLabel: 'Now 1.12 · in range',
        explanation: 'Your last 7 days of training against your last 28. Above 1.3 counts as a low signal.' } },
  ],
};

/** With the Coach on, one observation about the signals. Every number in it is on the screen already. */
export const SAMPLE_COACH_LINE = 'Sleep was 2h under your usual and HRV is below your range.';
