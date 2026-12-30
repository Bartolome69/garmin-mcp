// The debug menu (milestone 14): "Try onboarding" and "Reset to new user" are in You →
// Debug, in development builds only. A release build (preview, production, or an update
// opened in the store Expo Go app) has no Debug row and no Debug screen, and "Try
// onboarding" is on You in no build.
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import { accessToken } from './api/client';
import { ACCESS_KEY, forgetTokenCache } from './api/tokens';
import { resolveSampleData, setChannelForTests, setDevBuildForTests, setExpoGoForTests, setSampleDataForTests } from './data/sample';
import { DbContext } from './db/DbContext';
import { kv } from './db/kv';
import { migratedNodeDb } from './db/testing/nodeDb';
import type { Db } from './db/types';
import { ONBOARDED_KEY } from './features/onboarding/OnboardingProvider';
import { app } from './testing/screens';

/** The whole app (every route on disk), over a real database when one is given. */
function routes(db: Db | null = null) {
  const map = app('dark', true);
  const Root = map._layout as React.ComponentType;
  return { ...map, _layout: () => <DbContext.Provider value={db}><Root /></DbContext.Provider> };
}

beforeEach(() => { mockStore.clear(); forgetTokenCache(); });
afterEach(() => { setDevBuildForTests(null); setChannelForTests(undefined); setExpoGoForTests(null); setSampleDataForTests(null); });

describe('a release build has no debug menu', () => {
  it.each([['a preview build', 'preview', false], ['a store build', 'production', false], ['an update in the store Expo Go app', null, true]] as const)(
    '%s: no Debug row in Settings and account, no Try onboarding, and a link to the screen goes back to You', async (_name, channel, expoGo) => {
      setDevBuildForTests(false);
      setChannelForTests(channel);
      setExpoGoForTests(expoGo);
      await renderRouter(routes(), { initialUrl: '/you/account' });
      const account = await screen.findByTestId('account');
      expect(within(account).queryByTestId('row-debug')).toBeNull();
      expect(screen.queryByTestId('button-Try onboarding')).toBeNull();
      expect(screen.queryByTestId('button-Reset to new user')).toBeNull();

      await renderRouter(routes(), { initialUrl: '/you/debug' });
      expect(await screen.findByTestId('you')).toBeTruthy();
      expect(screen.queryByTestId('debug')).toBeNull();
      expect(screen.queryByTestId('button-Reset to new user')).toBeNull();
    });
});

describe('a development build', () => {
  it('has a Debug row in Settings and account that opens the menu; Try onboarding is in it, not beside it', async () => {
    await renderRouter(routes(), { initialUrl: '/you/account' });
    const account = await screen.findByTestId('account');
    expect(within(account).queryByTestId('button-Try onboarding')).toBeNull();
    await fireEvent.press(within(account).getByTestId('row-debug'));
    const debug = await screen.findByTestId('debug');
    expect(within(debug).getByTestId('button-Try onboarding')).toBeTruthy();
    expect(within(debug).getByTestId('button-Reset to new user')).toBeTruthy();
  });

  it('Try onboarding opens the welcome and takes nothing away', async () => {
    const db = await migratedNodeDb();
    await kv(db).set(ONBOARDED_KEY, true);
    mockStore.set(ACCESS_KEY, 'a-token');
    await resolveSampleData(); // a token on the phone: not the sample, so the phone's database is its own
    await renderRouter(routes(db), { initialUrl: '/you/debug' });
    await fireEvent.press(await screen.findByTestId('button-Try onboarding'));
    expect(await screen.findByTestId('welcome')).toBeTruthy();
    expect(await kv(db).get(ONBOARDED_KEY)).toBe(true);
    expect(await accessToken()).toBe('a-token');
  });

  it('Reset to new user takes the token and everything kept on the phone, then starts at the welcome', async () => {
    const db = await migratedNodeDb();
    await kv(db).set(ONBOARDED_KEY, true);
    await kv(db).set('today', { data: { title: 'a cached day' }, fetchedAt: 1 });
    await kv(db).set('cache.schema', 1);
    mockStore.set(ACCESS_KEY, 'a-token');
    await resolveSampleData();
    await renderRouter(routes(db), { initialUrl: '/you/debug' });
    await fireEvent.press(await screen.findByTestId('button-Reset to new user'));
    expect(await screen.findByTestId('welcome', {}, { timeout: 5000 })).toBeTruthy();
    expect(await accessToken()).toBeNull();
    expect(mockStore.has(ACCESS_KEY)).toBe(false);
    expect(await kv(db).get(ONBOARDED_KEY)).toBeNull();
    expect(await kv(db).get('today')).toBeNull();
    // The device's own setting stays, as it does on Sign out.
    expect(await kv(db).get('cache.schema')).not.toBeNull();
  });
});
