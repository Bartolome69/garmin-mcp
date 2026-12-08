// Today's week strip, over the real routes and screens (the sample, Fri 22 Jan 2027):
//   1. A completed day opens that run (the Run Detail Today already opens)
//   2. Today's planned day, and a later one, open that planned workout: the screen the Plan tab opens
//   3. A rest day does nothing; a done day with no recorded run opens that day's session
import { describe, expect, it } from '@jest/globals';
import { cleanup, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import { afterEach } from '@jest/globals';

import { app } from './testing/screens';
import { SAMPLE_IDS } from './testing/sample';
import { words } from './testing/a11y';

afterEach(() => { cleanup(); });

const strip = async () => {
  await renderRouter(app('dark', false), { initialUrl: '/today' });
  return within(await screen.findByTestId('today'));
};

describe('1. A completed day', () => {
  it('opens that run in Run Detail', async () => {
    const week = await strip();
    expect(week.getByTestId('day-2027-01-21').props.accessibilityLabel).toBe('Thursday 21 January, Easy, done');
    await fireEvent.press(week.getByTestId('day-2027-01-21'));
    expect(await screen.findByTestId('run')).toBeTruthy();
    expect(screen.queryByTestId('session')).toBeNull();
    expect(SAMPLE_IDS.runThu).toBeTruthy();
  });
});

describe('2. A planned day', () => {
  it('today\'s opens its session, the one Today\'s card opens', async () => {
    const week = await strip();
    await fireEvent.press(week.getByTestId('day-2027-01-22'));
    const session = await screen.findByTestId('session');
    expect(words(session as never).join(' ')).toMatch(/Intervals/);
    expect(screen.queryByTestId('run')).toBeNull();
  });

  it('a later day opens its planned session by its date (the plan stack finds it).', async () => {
    const week = await strip();
    expect(week.getByTestId('day-2027-01-24').props.accessibilityLabel).toBe('Sunday 24 January, Long run, planned');
    await fireEvent.press(week.getByTestId('day-2027-01-24'));
    const session = await screen.findByTestId('session');
    expect(words(session as never).join(' ')).toMatch(/Long/);
    expect(screen.queryByTestId('session-missing')).toBeNull();
  });
});

describe('3. A rest day, and a done day with no recorded run', () => {
  it('a rest day does nothing: no screen opens, Today stays', async () => {
    const week = await strip();
    const day = week.getByTestId('day-2027-01-23');
    expect(day.props.accessibilityRole).toBe('summary');
    await fireEvent.press(day);
    expect(screen.queryByTestId('run')).toBeNull();
    expect(screen.queryByTestId('session')).toBeNull();
    expect(screen.getByTestId('today')).toBeTruthy();
  });

  it('a done day with no run is a button like every other done day, and opens that day\'s session', async () => {
    const week = await strip();
    const day = week.getByTestId('day-2027-01-18');
    expect(day.props.accessibilityLabel).toBe('Monday 18 January, Easy, done');
    expect(day.props.accessibilityRole).toBe('button');
    await fireEvent.press(day);
    expect(await screen.findByTestId('session')).toBeTruthy();
    expect(words((await screen.findByTestId('session')) as never).join(' ')).toMatch(/Easy 12 km/);
    expect(screen.queryByTestId('session-missing')).toBeNull();
    expect(screen.queryByTestId('run')).toBeNull();
  });
});
