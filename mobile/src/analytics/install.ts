// The app's install id and its first open (Dec 15, BAR-75).
//
// A random id made on the first launch after install and kept in the app's own database, which
// goes with the app when it is deleted. It says nothing about the person: it only lets the few
// events that happen before sign-in (first open, sign-in started and its answer, the onboarding
// steps) go without a token (serverSink.ts), and the server joins them to the person once a
// sign-in works. A phone that was already in use before this build (onboarded, or signed in)
// gets an id without a first open: an update is not an install.
import * as Crypto from 'expo-crypto';

import { platformName } from '../api/identity';
import { track } from './analytics';

export const INSTALL_KEY = 'analytics:install';

type Store = { get<T>(key: string): Promise<T | null>; set(key: string, value: unknown): Promise<void> };

let current: string | null = null;

/** This install's id, once known (null before, with no database, and in tests that don't set one). */
export function installId(): string | null {
  return current;
}

/** Tests only. */
export function setInstallIdForTests(id: string | null): void { current = id; }

/** 32 hex characters: letters and digits only, as the server's install check wants. */
export function newInstallId(bytes: Uint8Array = Crypto.getRandomBytes(16)): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
}

/**
 * Read (or make) this install's id. A new one on a phone that wasn't in use already is the first
 * open, said once. `inUse` answers whether this phone was onboarded or signed in before.
 */
export async function startInstall(store: Store, inUse: () => Promise<boolean>, make: () => string = newInstallId): Promise<void> {
  try {
    const kept = await store.get<string>(INSTALL_KEY);
    if (typeof kept === 'string' && kept) { current = kept; return; }
    const id = make();
    const used = await inUse().catch(() => true);
    await store.set(INSTALL_KEY, id);
    current = id;
    const platform = platformName();
    if (!used && platform) track('native_first_open', { platform });
  } catch {
    // No database: no id, so nothing goes before sign-in. Never in the way of the app.
  }
}
