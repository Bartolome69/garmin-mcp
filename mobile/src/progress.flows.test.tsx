// What is counted when Progress is opened, over the real routes: nothing while another tab is in front (the tabs' screens
// are made before anyone opens them), once when it opens, and a Fitness tab by its word.
import { afterEach, describe, expect, it } from '@jest/globals';
import { fireEvent, renderRouter, screen } from 'expo-router/testing-library';

import { setAnalyticsSink, type EventProps } from './analytics/analytics';
import { app } from './testing/screens';

const events: [string, EventProps][] = [];
setAnalyticsSink((e, p) => { events.push([e, p]); });
afterEach(() => { events.length = 0; });
const seen = () => events.filter(([e]) => e === 'progress_seen').map(([, p]) => p);

describe('progress_seen', () => {
  it('is not counted from Today', async () => {
    await renderRouter(app('dark', true, {}), { initialUrl: '/today' });
    await screen.findAllByText('Progress');
    expect(seen()).toEqual([]);
  });
  it('is counted once when Progress opens, then each Fitness tab by its word', async () => {
    await renderRouter(app('dark', true, {}), { initialUrl: '/progress' });
    await screen.findByTestId('fitness');
    expect(seen()).toHaveLength(1);
    expect(seen()[0]).toMatchObject({ action: 'shown', has_volume: true, has_fitness: true });
    await fireEvent.press(screen.getByRole('tab', { name: 'Quality' }));
    expect(seen().slice(1)).toEqual([{ action: 'fitness_tab', tab: 'quality' }]);
  });
});
