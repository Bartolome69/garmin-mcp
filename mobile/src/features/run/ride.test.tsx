// A ride on Run Detail, from the screens the server's own code wrote for four made-up rides (tests/ride_screens.py).
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';

import RIDES from '../../../../tests/fixtures/ride_screens.json';
import { a11yElements, smallTargets, unnamed } from '../../testing/a11y';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { runQuestion, type RunDetail } from './model';
import { stretches } from './RideCards';
import { RunView } from './RunView';

const rides = RIDES as unknown as Record<'indoor_power' | 'indoor_hr' | 'intervals' | 'outdoor', RunDetail>;
const draw = (d: RunDetail) => render(<ThemeProvider><RunView res={{ id: 'r', detail: d }} coach={false} onAsk={jest.fn()} /></ThemeProvider>);
const hidden = { includeHiddenElements: true } as const;

describe('a ride', () => {
  it('indoors with power: power and heart rate over time, then the power zones, and no laps', async () => {
    const { toJSON } = await draw(rides.indoor_power);
    expect(screen.getByTestId('run-header')).toHaveTextContent(/Ride/);
    expect(screen.getByTestId('ride-chart')).toHaveTextContent(/Power and heart rate/);
    expect(screen.getByTestId('ride-time-chart').props.accessibilityLabel).toMatch(/^Power over 48:00, 142 W on average\. Heart rate from/);
    expect(screen.getAllByTestId('ride-power', hidden).length).toBeGreaterThan(0);
    expect(screen.getAllByTestId('ride-hr', hidden).length).toBeGreaterThan(0);
    expect(screen.getByTestId('zone-2').props.accessibilityLabel).toBe('Zone 2, Endurance, 138–187 W, 22:10, 46%');
    expect(screen.getByTestId('zones-note')).toHaveTextContent('Zone 1 includes 6:00 without pedalling.');
    for (const gone of ['ride-splits', 'splits', 'km-chart', 'ride-laps-chart']) expect(screen.queryByTestId(gone)).toBeNull();
    expect(unnamed(a11yElements(toJSON()))).toEqual([]);
    expect(smallTargets(toJSON())).toEqual([]);
  });

  it('indoors without power: heart rate alone, and its zones', async () => {
    await draw(rides.indoor_hr);
    expect(screen.queryAllByTestId('ride-power', hidden)).toEqual([]);
    expect(screen.getByTestId('ride-key')).toHaveTextContent('Heart rate');
    expect(screen.getByTestId('ride-zones')).toHaveTextContent(/Time in heart rate zones.*133–151 bpm/);
  });

  it('with intervals: a bar for each lap, the watts on them, and the laps in a table that opens', async () => {
    await draw(rides.intervals);
    expect(screen.getAllByTestId(/^ride-interval-/, hidden)).toHaveLength(5);
    expect(screen.getByTestId('ride-laps-chart').props.accessibilityLabel).toBe('Watts for each interval: 245, 245, 245, 245, 245.');
    expect(screen.queryByTestId('ride-splits-table')).toBeNull();
    await fireEvent.press(screen.getByTestId('ride-splits-toggle'));
    expect(screen.getByTestId('ride-split-1')).toHaveTextContent('Interval 1 · 4:00245 W140');
  });

  it('outdoors: speed every 5 km, called speed and never pace', async () => {
    await draw(rides.outdoor);
    expect(screen.getByTestId('km-by-km')).toHaveTextContent(/Speed every 5 km/);
    expect(screen.getByTestId('km-key')).toHaveTextContent(/^Speed/);
    expect(screen.getByTestId('km-chart').props.accessibilityLabel).toMatch(/^Speed: 27\.5, /);
    expect(screen.queryByTestId('ride-zones')).toBeNull();
    await fireEvent.press(screen.getByTestId('ride-splits-toggle'));
    expect(screen.getByTestId('ride-split-8')).toHaveTextContent('41.429.0 km/h137');
    expect(screen.queryByText(/pace/i)).toBeNull();
  });

  it('a chart this app doesn’t know is left out, never an error', async () => {
    await draw({ ...rides.indoor_power, chart: { mode: 'later' as never }, zones: undefined });
    expect(screen.queryByTestId('ride-chart')).toBeNull();
    expect(screen.getByTestId('verdict')).toBeTruthy();
  });

  it('a gap in the recording stays a gap, and its question calls it a ride', () => {
    expect(stretches([0.1, 0.2, null, null, 0.3, 0.4], 60)).toHaveLength(2);
    expect(runQuestion({ name: 'Spin', when: 'Tue 24 Nov · 18:30', ride: true })).toBe('How did my ride on Tue 24 Nov (Spin) go?');
  });
});
