import { describe, expect, it } from '@jest/globals';
import { render, screen } from '@testing-library/react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { TrainingRows } from './YouView';

describe('Training on You, by where it comes from (Dec 19)', () => {
  it('a Garmin account reads "From Garmin", as before', async () => {
    await render(<ThemeProvider><TrainingRows training={{ zones: [98, 128, 145, 160, 172], thresholdPace: 252 }} today="2026-12-19" /></ThemeProvider>);
    expect(screen.getAllByText('From Garmin').length).toBeGreaterThan(0);
    expect(screen.getByText('Z1 98, Z2 128, Z3 145, Z4 160, Z5 172 bpm')).toBeTruthy();
    expect(screen.getByText('Change your zones and threshold pace in Garmin Connect.')).toBeTruthy();
  });

  it('an Intervals.icu account shows its own zones and threshold, from Intervals.icu', async () => {
    await render(<ThemeProvider><TrainingRows training={{ source: 'Intervals.icu', zonesText: 'Z1 to 138, Z2 to 153 bpm', thresholdPace: 270 }} today="2026-12-19" /></ThemeProvider>);
    expect(screen.queryByText('From Garmin')).toBeNull();
    expect(screen.getByText('Z1 to 138, Z2 to 153 bpm')).toBeTruthy();
    expect(screen.getByText('4:30 /km')).toBeTruthy();
    expect(screen.getAllByText('From Intervals.icu').length).toBe(2);
    expect(screen.getByText('Change your zones and threshold pace in Intervals.icu.')).toBeTruthy();
  });

  it('a source with no zones to change says nothing about changing them', async () => {
    await render(<ThemeProvider><TrainingRows training={{ source: 'Polar' }} today="2026-12-19" /></ThemeProvider>);
    expect(screen.queryByTestId('training-where')).toBeNull();
  });
});
