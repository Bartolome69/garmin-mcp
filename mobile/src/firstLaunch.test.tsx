// A fresh install of a preview or store build (the APK the owner installed): no token on the
// phone, a release bundle (no __DEV__), on the "preview" or "production" channel. It must
// start the new-runner flow (the welcome, then Daash's sign-in) against the live API, never
// on sample data, even if the bundle was made with the sample data flag by mistake. Sample
// data stays for Expo Go with nobody signed in and the explicit "sample" profile.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { renderRouter, screen } from 'expo-router/testing-library';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import Index from './app/index';
import { NotSignedIn } from './api/client';
import { forgetTokenCache } from './api/tokens';
import {
  resolveSampleData, sampleData, setChannelForTests, setDevBuildForTests, setExpoGoForTests, setFixtureEnvForTests,
  setSampleDataForTests,
} from './data/sample';
import { fetchConnections } from './features/connections/source';
import { importRuns, makePlan, CASES as ONBOARDING } from './features/onboarding/source';
import { planSource } from './features/plan/source';
import { runListSource, runSource } from './features/run/source';
import { todaySource } from './features/today/source';
import { proposalSource } from './features/watch/proposals';
import { FakeGarmin } from './features/watch/transport';
import { defaultTransport } from './features/watch/WatchProvider';
import { app } from './testing/screens';

/** A release build on this channel, nobody signed in, as on a phone that just installed it. */
async function freshBuild(channel: string | null, { flag = false, expoGo = false } = {}) {
  setDevBuildForTests(false);
  setChannelForTests(channel);
  setFixtureEnvForTests(flag);
  setExpoGoForTests(expoGo);
  return resolveSampleData();
}

beforeEach(() => { mockStore.clear(); forgetTokenCache(); setSampleDataForTests(null); });
afterEach(() => {
  setDevBuildForTests(null); setChannelForTests(undefined); setFixtureEnvForTests(null); setExpoGoForTests(null); setSampleDataForTests(null);
});

describe('which builds show sample data', () => {
  it('a fresh preview APK: no sample data, no fixture fallback', async () => {
    expect(await freshBuild('preview')).toBe(false);
    expect(sampleData()).toBe(false);
  });
  it('a preview or production build made with the flag (or an update published with it): still none', async () => {
    expect(await freshBuild('preview', { flag: true })).toBe(false);
    expect(await freshBuild('production', { flag: true })).toBe(false);
  });
  it('the explicit sample profile (its own channel, the flag): sample data, labelled', async () => {
    expect(await freshBuild('sample', { flag: true })).toBe(true);
  });
  it('Expo Go with nobody signed in: sample data (the owner\'s test path); signed in: the real paths', async () => {
    expect(await freshBuild(null, { expoGo: true })).toBe(true);
    mockStore.set('daash.access', 'token');
    forgetTokenCache();
    expect(await freshBuild(null, { expoGo: true })).toBe(false);
  });
  it('a development build with nobody signed in shows the sample, labelled; with a token it is real, with no fixture fallback', async () => {
    setChannelForTests(null);
    setDevBuildForTests(true);
    expect(await resolveSampleData()).toBe(true);
    mockStore.set('daash.access', 'token');
    forgetTokenCache();
    expect(await resolveSampleData()).toBe(false);
  });
});

describe('a fresh preview build, first launch', () => {
  it('opens on the welcome, not on Today', async () => {
    await freshBuild('preview', { flag: true });
    await renderRouter({ ...app('dark', false), index: Index }, { initialUrl: '/' });
    expect(await screen.findByTestId('welcome')).toBeTruthy();
    expect(screen.getByTestId('sign-in')).toBeTruthy();
    expect(screen.getByTestId('button-Set up my plan')).toBeTruthy();
    expect(screen.queryByTestId('sample-data')).toBeNull();
    expect(screen.queryByTestId('today')).toBeNull();
  });

  it('every source asks the server and says why it can\'t answer: never the persona\'s numbers', async () => {
    await freshBuild('preview');
    const fetchSpy = jest.fn(async () => { throw new Error('nothing is sent without a token'); });
    const realFetch = global.fetch;
    global.fetch = fetchSpy as unknown as typeof fetch;
    try {
      const signedOut = [
        todaySource(false)(), planSource(false, false)(), runSource('2026-11-25-intervals', false)(), runListSource()(),
        fetchConnections(), importRuns(), makePlan(ONBOARDING.import, { kind: 'fit' }, false), proposalSource(false)({ kind: 'easier' }),
      ];
      for (const p of signedOut) await expect(p).rejects.toBeInstanceOf(NotSignedIn);
      expect(fetchSpy).not.toHaveBeenCalled();
    } finally {
      global.fetch = realFetch;
    }
  });

  it('sends to the watch through the server (the confirm sheet\'s queue), not the stand-in Garmin', async () => {
    await freshBuild('preview');
    expect(defaultTransport()).not.toBeInstanceOf(FakeGarmin);
    // A development build with nobody signed in is the sample: its watch is the stand-in.
    setChannelForTests(null);
    setDevBuildForTests(true);
    expect(defaultTransport()).toBeInstanceOf(FakeGarmin);
  });
});
