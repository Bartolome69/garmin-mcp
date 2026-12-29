// What is counted when Progress is opened, over the real routes: nothing while another tab is in front (the tabs' screens
// are made before anyone opens them), once when it opens, and a Fitness tab by its word.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { setAnalyticsSink, type EventProps } from './analytics/analytics';
import { askAgainIn } from './features/progress/model';
import * as source from './features/progress/source';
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

describe('past sessions still being read', () => {
  it('asks again a few times while the server reads, then leaves it', () => {
    const plan = { progress: { reading: 3 } } as Parameters<typeof askAgainIn>[0];
    expect([0, 1, 2, 3, 4].map((n) => askAgainIn(plan, n))).toEqual([5000, 8000, 15000, 30000, null]);
    expect(askAgainIn({ progress: {} } as Parameters<typeof askAgainIn>[0], 0)).toBeNull();
  });
  it('draws what they add without a pull', async () => {
    const whole = await source.progressSource(false)();
    const { quality: _, ...fitness } = whole.plan!.progress!.fitness!;
    const early = { ...whole, plan: { ...whole.plan!, progress: { ...whole.plan!.progress!, fitness, reading: 4, coming: [{ key: 'quality', have: 0, need: 3, why: 'reading' }] } } };
    let asked = 0;
    const spy = jest.spyOn(source, 'progressSource').mockReturnValue(async () => { asked += 1; return asked === 1 ? early : whole; });
    await renderRouter(app('dark', true, {}), { initialUrl: '/progress' });
    expect((await screen.findByTestId('coming-quality')).props.accessibilityLabel).toMatch(/Reading your recent sessions now/);
    await waitFor(() => expect(screen.queryByTestId('coming')).toBeNull(), { timeout: 8000 });
    expect(asked).toBe(2);
    spy.mockRestore();
  }, 20000);
});
