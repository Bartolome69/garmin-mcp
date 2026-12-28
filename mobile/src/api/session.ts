// Signing out: the token goes, and so does everything Daash keeps on the phone for
// this runner (cached screens, the watch queue, runs, plans), so the next person to
// sign in on this phone sees nothing of theirs. The device's own settings stay. The
// server is asked to forget the refresh token first (best effort: signing out on the
// phone never waits on the network).
import type { Db } from '../db/types';
import { revoke } from './auth';
import { postJson } from './client';
import { clearTokens, readTokens } from './tokens';
import { forgetUnits } from './unitsMemory';

/** kv keys that belong to the device, not the runner. */
export const DEVICE_KEYS = ['cache.schema'];

// `entitlements` is no longer read or written (Plus is gone, 3 Dec 2026). The table stays in the first
// migration (no destructive migration on phones) and is still wiped here, so an older build's rows go at sign-out.
const RUNNER_TABLES = ['sync_state', 'users', 'goals', 'plans', 'weeks', 'sessions', 'steps', 'watch_operations', 'activities',
  'splits', 'streams', 'sleep_nights', 'hrv_nights', 'connections', 'merge_records', 'coach_messages', 'memory_items', 'entitlements', 'strength_workouts'];

export async function clearRunnerData(db: Db): Promise<void> {
  await db.run(`DELETE FROM kv WHERE key NOT IN (${DEVICE_KEYS.map(() => '?').join(', ')})`, DEVICE_KEYS);
  for (const table of RUNNER_TABLES) await db.run(`DELETE FROM ${table}`);
}

export async function signOut(db: Db | null): Promise<void> {
  const refresh = (await readTokens().catch(() => null))?.refresh;
  if (refresh) await revoke(refresh);
  await clearTokens();
  forgetUnits();
  if (db) await clearRunnerData(db);
}

/**
 * Delete the account on the server (the same as the web app's: POST /app/api/you/delete with
 * the word typed, which disconnects Garmin and deletes everything Daash keeps), then sign out
 * here. Throws when the server didn't do it, so the phone keeps the account it still has.
 */
export async function deleteAccount(db: Db | null): Promise<string> {
  const r = await postJson<{ message?: string }>('/app/api/you/delete', { confirm: 'delete' });
  await signOut(db);
  return r.message ?? 'Deleted.';
}
