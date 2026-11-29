// Sample data: the London persona's fixtures. Used:
//   - in development builds (__DEV__): a fallback when the server can't answer;
//   - when the bundle was made with EXPO_PUBLIC_DAASH_FIXTURE=1 (eas.json's "sample"
//     profile, on its own "sample" channel);
//   - in the store Expo Go app when nobody is signed in on this phone (the owner's test
//     setup: an EAS update opened in Expo Go, which is a production bundle).
// In the last two the app says so ("Sample data" on Today and You), so test numbers are
// never mistaken for real ones, and the onboarding's sign-in wall is skipped. A signed-in
// phone in Expo Go uses the real paths, as a store build does.
//
// Never in a preview or production build: a build on the "preview" or "production"
// channel ignores the flag, so neither an APK built with it by mistake nor an update
// published with it can open a fresh install on the persona. Those builds start the
// new-runner flow (welcome, then Daash's sign-in) against the live API, and a screen
// whose answer can't come says why, never with sample numbers.
import { isRunningInExpoGo } from 'expo';

import { accessToken } from '../api/client';

const FIXTURE_ENV = process.env.EXPO_PUBLIC_DAASH_FIXTURE === '1';

/** The channels store and preview builds follow (eas.json): never sample data there. */
export const REAL_CHANNELS = ['preview', 'production'];

/** The EAS Update channel this build was made for (null in Expo Go, development builds and tests). */
export function buildChannel(): string | null {
  if (channelForTests !== undefined) return channelForTests;
  if (process.env.JEST_WORKER_ID !== undefined) return null;
  try { return (require('expo-updates') as { channel?: string | null }).channel ?? null; } catch { return null; }
}
let channelForTests: string | null | undefined;
/** Tests only: pretend to be a build on this channel; undefined goes back to asking. */
export function setChannelForTests(channel: string | null | undefined): void { channelForTests = channel; }

/**
 * True in the store Expo Go app (Constants.executionEnvironment is 'storeClient' and no
 * development client), where only Expo Go's own native modules exist.
 */
export function inExpoGo(): boolean {
  if (expoGoForTests != null) return expoGoForTests;
  // jest-expo reports Expo Go; the tests are not Expo Go unless they say so.
  if (process.env.JEST_WORKER_ID !== undefined) return false;
  try { return isRunningInExpoGo(); } catch { return false; }
}
let expoGoForTests: boolean | null = null;
/** Tests only: pretend to be (or not be) in Expo Go; null goes back to asking. */
export function setExpoGoForTests(on: boolean | null): void { expoGoForTests = on; }

// Whether a token was on this phone at launch, once read. Unknown counts as not signed in.
let signedInAtLaunch: boolean | null = null;
// Tests set the mode directly.
let forced: boolean | null = null;

/** The app is showing sample data, and says so. */
export function sampleData(): boolean {
  if (forced != null) return forced;
  if (REAL_CHANNELS.includes(buildChannel() ?? '')) return false;
  return fixtureEnv() || (inExpoGo() && signedInAtLaunch !== true);
}

/** Whether this bundle was made with EXPO_PUBLIC_DAASH_FIXTURE=1. Tests can pretend. */
export function fixtureEnv(): boolean {
  return fixtureForTests ?? FIXTURE_ENV;
}
let fixtureForTests: boolean | null = null;
/** Tests only: pretend the bundle was (or wasn't) made with the flag; null goes back to the real one. */
export function setFixtureEnvForTests(on: boolean | null): void { fixtureForTests = on; }

/** Sources may fall back to the fixtures: development builds, and sample data. */
export function fixturesOn(): boolean {
  return devBuild() || sampleData();
}

/** __DEV__, which tests can turn off to be a release build. */
export function devBuild(): boolean {
  return devForTests ?? __DEV__;
}
let devForTests: boolean | null = null;
/** Tests only: pretend to be a release build (false) or a development one; null goes back to __DEV__. */
export function setDevBuildForTests(on: boolean | null): void { devForTests = on; }

/** Read once at launch, before the providers mount (the root layout waits for it). */
export async function resolveSampleData(read: () => Promise<string | null> = accessToken): Promise<boolean> {
  signedInAtLaunch = !!(await read().catch(() => null));
  return sampleData();
}

/** Tests only: force sample data on or off; null goes back to the real rule. */
export function setSampleDataForTests(on: boolean | null, signedIn: boolean | null = null): void {
  forced = on;
  signedInAtLaunch = signedIn;
}
