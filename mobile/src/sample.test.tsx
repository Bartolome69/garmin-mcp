// Sample data (data/sample.ts): one switch for the whole app. In Expo Go with nobody signed in,
// with EXPO_PUBLIC_DAASH_FIXTURE=1, or in a development build, the app runs on the persona,
// skips the sign-in wall and says "Sample data" on every screen. A token on the phone turns
// it off: every screen asks the server (src/dataMode.flows.test.tsx walks every screen).
import { afterEach, describe, expect, it } from '@jest/globals';
import { renderRouter, screen } from 'expo-router/testing-library';

import Index from './app/index';
import {
  inExpoGo, resolveSampleData, sampleData, setDevBuildForTests, setExpoGoForTests, setSampleDataForTests, setSignedIn, subscribeMode,
} from './data/sample';
import { localToday } from './data/today';
import { pushToken } from './features/settings/push';
import { todaySource } from './features/today/source';
import { accentButtons, brandFills } from './testing/a11y';
import { app, openScreen, SCREENS } from './testing/screens';

afterEach(() => { setSampleDataForTests(null); setExpoGoForTests(null); setDevBuildForTests(null); });

describe('when the app shows sample data', () => {
  it('a release build outside Expo Go with no fixture switch: never', () => {
    setDevBuildForTests(false);
    expect(inExpoGo()).toBe(false);
    expect(sampleData()).toBe(false);
  });

  it('a development build with nobody signed in: sample data, and real data once a token is on the phone', () => {
    expect(sampleData()).toBe(true); // __DEV__ in Jest
    setSignedIn(true);
    expect(sampleData()).toBe(false);
    setSignedIn(false);
    expect(sampleData()).toBe(true);
  });

  it('in Expo Go: sample data unless a token is on the phone, and it is decided again at each sign-in change', async () => {
    setDevBuildForTests(false);
    setExpoGoForTests(true);
    expect(inExpoGo()).toBe(true);
    expect(await resolveSampleData(async () => null)).toBe(true);
    expect(await resolveSampleData(async () => 'token')).toBe(false);
    expect(await resolveSampleData(async () => { throw new Error('no keychain'); })).toBe(true);
    const seen: boolean[] = [];
    const stop = subscribeMode(() => seen.push(sampleData()));
    setSignedIn(true);
    setSignedIn(true);
    setSignedIn(false);
    stop();
    expect(seen).toEqual([false, true]);
  });

  it('Today answers with the sample runner\'s day, dated from the device, without a token', async () => {
    setSampleDataForTests(true);
    const vm = await todaySource(false)();
    expect(vm.date).toBe(localToday());
    expect(vm.plan).toBeTruthy();
  });

  it('never asks Expo Go for a push token', async () => {
    expect(await pushToken(true)).toBeNull();
  });
});

describe('the "Sample data" label', () => {
  const today = SCREENS.find((c) => c.name === 'Today')!;
  const you = SCREENS.find((c) => c.name === 'You')!;
  const block = SCREENS.find((c) => c.name === 'Plan · Block')!;

  it('shows at the top of every screen while the sample shows, with words a screen reader says', async () => {
    setSampleDataForTests(true);
    for (const c of [today, you, block]) {
      await openScreen(c);
      expect(screen.getByTestId('sample-banner')).toBeTruthy();
      expect(screen.getByTestId('sample-data').props.accessibilityLabel).toBe('Sample data. These numbers are from a sample runner, not yours.');
    }
    // "Try onboarding" lives in the debug menu (development builds), not on You.
    expect(screen.queryByTestId('button-Try onboarding')).toBeNull();
  });

  it('You has no reconnect card for a provider the sample never lost, and so no primary fill', async () => {
    setSampleDataForTests(true);
    await openScreen(you);
    expect(screen.queryAllByTestId(/^trust-/)).toEqual([]);
    expect(brandFills(screen.toJSON(), 'dark') + accentButtons(screen.toJSON(), 'dark')).toBe(0);
  });

  it('isn’t there with real data', async () => {
    // With a token and no server in reach the screen says so, with no sample number and no label.
    setSampleDataForTests(false);
    await openScreen({ ...today, id: 'today-error' });
    expect(screen.queryAllByTestId('sample-data')).toEqual([]);
    expect(screen.queryByTestId('sample-banner')).toBeNull();
    await openScreen(you);
    expect(screen.queryAllByTestId('sample-data')).toEqual([]);
    expect(screen.queryByTestId('button-Try onboarding')).toBeNull();
  });
});

describe('the first screen', () => {
  it('skips the sign-in wall with sample data: straight to Today', async () => {
    setSampleDataForTests(true);
    await renderRouter({ ...app('dark', false), index: Index }, { initialUrl: '/' });
    expect(await screen.findByTestId('today')).toBeTruthy();
  });

  it('a new phone with real data starts at the welcome', async () => {
    setSampleDataForTests(false);
    await renderRouter({ ...app('dark', false), index: Index }, { initialUrl: '/' });
    expect(await screen.findByTestId('welcome')).toBeTruthy();
  });
});
