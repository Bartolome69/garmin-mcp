// Today's race card over the real routes: a race on the calendar with no plan for it, and what each button does.
import { afterEach, beforeEach, describe, expect, it } from '@jest/globals';
import { cleanup, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { sampleSource, builderSource, type AskBody } from './features/planBuilder/source';
import { raceSource, type RaceAction, type RacePrompt } from './features/today/racePrompt';
import { app } from './testing/screens';

const RACE: RacePrompt = { key: 'aaaabbbbccccdddd', case: 'no_plan', name: 'City Half', when: 'Sun 11 Apr', title: 'City Half is in 20 weeks',
  sub: 'Enough time for a full plan, built from what you’re running now.',
  facts: [{ v: '20 weeks', l: 'to race day' }, { v: '4 days', l: 'a week, like now' }, { v: '~51 km', l: 'peak week' }], cta: 'Build a plan', row_sub: '20 weeks away', mode: 'card' };
const realRace = raceSource.current, realBuild = builderSource.current;
let now: RacePrompt | null;
let acts: RaceAction[];

beforeEach(() => {
  now = RACE; acts = [];
  raceSource.current = {
    read: async () => now,
    act: async (_r, action) => {
      acts.push(action);
      if (action === 'snooze') { now = { ...RACE, mode: 'row' }; return 'Moved out of the way. We’ll ask again in a week.'; }
      if (action === 'not_goal') { now = null; return 'Got it.'; }
      return null;
    },
  };
});
afterEach(async () => { await cleanup(); raceSource.current = realRace; builderSource.current = realBuild; });
const open = async () => { await renderRouter(app(), { initialUrl: '/today' }); };

describe('the race card on Today', () => {
  it('names the race and what a plan for it would be; nothing is there without one', async () => {
    await open();
    expect(await screen.findByTestId('race-card')).toBeTruthy();
    expect(screen.getByText('New on your Garmin calendar')).toBeTruthy();
    expect(screen.getByText('City Half is in 20 weeks')).toBeTruthy();
    expect(screen.getByText('~51 km')).toBeTruthy();
    await cleanup();
    now = null;
    await open();
    await screen.findByTestId('today-header');
    expect(screen.queryByTestId('race-slot')).toBeNull();
  });

  it('Not now folds it to one line and says so', async () => {
    await open();
    await screen.findByTestId('race-card');
    await fireEvent.press(screen.getByTestId('race-not-now'));
    expect(await screen.findByTestId('race-row')).toBeTruthy();
    expect(screen.getByTestId('race-said')).toHaveTextContent('Moved out of the way. We’ll ask again in a week.');
    expect(screen.queryByTestId('race-card')).toBeNull();
    expect(acts).toEqual(['snooze']);
  });

  it('It’s not a goal race takes it away', async () => {
    await open();
    await screen.findByTestId('race-card');
    await fireEvent.press(screen.getByTestId('race-not-goal'));
    await waitFor(() => expect(screen.queryByTestId('race-card')).toBeNull());
    expect(acts).toEqual(['not_goal']);
  });

  it('a change that didn’t save keeps the card and says why', async () => {
    raceSource.current = { ...raceSource.current, act: async () => { throw new Error('Daash didn’t answer.'); } };
    await open();
    await screen.findByTestId('race-card');
    await fireEvent.press(screen.getByTestId('race-not-now'));
    expect(await screen.findByText('Daash didn’t answer.')).toBeTruthy();
    expect(screen.getByTestId('race-card')).toBeTruthy();
  });

  it('Build a plan opens the builder with that race as the goal', async () => {
    const inputs = await sampleSource.inputs(false);
    const other = inputs.races!.find((r) => r.tier !== 'A')!;
    const keyed = { ...inputs, races: inputs.races!.map((r) => (r === other ? { ...r, key: RACE.key } : r)) };
    const asked: AskBody[] = [];
    builderSource.current = () => ({ ...sampleSource, inputs: async () => keyed, plan: async (b) => { asked.push(b); return sampleSource.plan(b); } });
    await open();
    await screen.findByTestId('race-card');
    await fireEvent.press(screen.getByTestId('button-Build a plan'));
    await screen.findByTestId('build-1');
    expect(screen).toHavePathname('/build');
    await fireEvent.press(await screen.findByTestId('button-Looks right'));
    await waitFor(() => expect(asked.length).toBeGreaterThan(0));
    const goals = asked[asked.length - 1].answers.races.filter((r) => r.tier === 'A');
    expect(goals.map((r) => r.name)).toEqual([other.name]);
    expect(acts).toEqual(['cta']);
  });
});
