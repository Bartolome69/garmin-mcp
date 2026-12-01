// Sample data: the London persona, dated from the device's own day (features/sample/).
//
// ONE switch for the whole app, decided again whenever the sign-in state changes, never per
// screen and never only at launch:
//   sample data  =  no token on this phone, and the build may show a sample:
//                   a development build, the "sample" profile (EXPO_PUBLIC_DAASH_FIXTURE=1),
//                   or the store Expo Go app (an EAS update opened in it).
// Never in a preview or production build (channels in eas.json): those start the new-runner
// flow against the live API, and a screen whose answer can't come says why.
//
// While it is on the app says so ("Sample data", on every screen, from the root), nothing the
// sample shows is written to the phone (db/DbContext.tsx answers no database), and the watch
// is a stand-in. The moment a token is on the phone (sign-in) it is off: every screen asks the
// server, a failure shows that screen's own error or empty state and never a sample number,
// and the badge is gone. Signing out (or a refused token) turns it on again where the build
// allows. The root layout remounts everything under it on each change (ui/SessionGate.tsx), so
// no provider keeps the other mode's state.
import { isRunningInExpoGo } from 'expo';
import { useSyncExternalStore } from 'react';

import { accessToken } from '../api/client';
import { onAuthChange } from '../api/tokens';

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

// Whether a token is on this phone: read once at launch, then kept by api/tokens.ts. Unknown counts as not signed in.
let signedIn = false;
// Tests set the mode directly.
let forced: boolean | null = null;
const listeners = new Set<() => void>();
let last: boolean | null = null;

/** The app is showing sample data, and says so. */
export function sampleData(): boolean {
  if (forced != null) return forced;
  if (REAL_CHANNELS.includes(buildChannel() ?? '')) return false;
  return !signedIn && (fixtureEnv() || inExpoGo() || devBuild());
}

/** Tell whoever listens when the answer changed (a sign-in, a sign-out, a test's switch). */
function emit() {
  const now = sampleData();
  if (now === last) return;
  last = now;
  for (const cb of [...listeners]) cb();
}

/** For useSyncExternalStore and the root layout: told when sample data turns on or off. */
export function subscribeMode(cb: () => void): () => void {
  last ??= sampleData();
  listeners.add(cb);
  return () => { listeners.delete(cb); };
}

/** The mode, as a hook: a component that draws or reads differently in sample mode redraws when it changes. */
export function useSampleData(): boolean {
  return useSyncExternalStore(subscribeMode, sampleData, sampleData);
}

/** A token arrived or went (api/tokens.ts calls this on every change). */
export function setSignedIn(on: boolean): void {
  if (signedIn === on) return;
  signedIn = on;
  emit();
}
onAuthChange(setSignedIn);

/** Whether this bundle was made with EXPO_PUBLIC_DAASH_FIXTURE=1. Tests can pretend. */
export function fixtureEnv(): boolean {
  return fixtureForTests ?? FIXTURE_ENV;
}
let fixtureForTests: boolean | null = null;
/** Tests only: pretend the bundle was (or wasn't) made with the flag; null goes back to the real one. */
export function setFixtureEnvForTests(on: boolean | null): void { fixtureForTests = on; }

/** __DEV__, which tests can turn off to be a release build. */
export function devBuild(): boolean {
  return devForTests ?? __DEV__;
}
let devForTests: boolean | null = null;
/** Tests only: pretend to be a release build (false) or a development one; null goes back to __DEV__. */
export function setDevBuildForTests(on: boolean | null): void { devForTests = on; }

/** Read once at launch, before the providers mount (the root layout waits for it). */
export async function resolveSampleData(read: () => Promise<string | null> = accessToken): Promise<boolean> {
  setSignedIn(!!(await read().catch(() => null)));
  return sampleData();
}

/** Tests only: force sample data on or off; null goes back to the real rule. `signedIn` sets whether a token is on the phone. */
export function setSampleDataForTests(on: boolean | null, token: boolean | null = null): void {
  forced = on;
  signedIn = token ?? false;
  emit();
}
