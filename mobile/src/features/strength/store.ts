// Where strength workouts are kept on this phone: its database, or nowhere (sample data, a test). The one in progress and
// the saved ones are rows of the same table; the settings, and what the account has of them (sync.ts), are one kv value each.
import { kv } from '../../db/kv';
import type { Db } from '../../db/types';
import { DEFAULT_REST, type Workout } from './model';
import { newSync, type SyncState } from './sync';
import { DEFAULT_STEP, type WeightUnit } from './weight';

export type StrengthSettings = {
  defaultRest: number;           // seconds
  step: Record<WeightUnit, number>;
  alert: 'vibrate' | 'off';
  keepAwake: boolean;
};
export const DEFAULT_SETTINGS: StrengthSettings = { defaultRest: DEFAULT_REST, step: DEFAULT_STEP, alert: 'vibrate', keepAwake: true };

export type StrengthData = {
  active: Workout | null;
  /** When the one in progress was last written (ms): when the app was last known to be there. */
  activeSeen: number | null;
  /** Newest first. */
  saved: Workout[];
  settings: StrengthSettings;
  sync: SyncState;
};

export interface StrengthStore {
  load(): Promise<StrengthData>;
  put(w: Workout, now: number): Promise<void>;
  remove(id: string): Promise<void>;
  saveSettings(s: StrengthSettings): Promise<void>;
  saveSync(s: SyncState): Promise<void>;
}

const SETTINGS_KEY = 'strength:settings', SYNC_KEY = 'strength:sync';
export const newestFirst = (a: Workout, b: Workout): number => b.date.localeCompare(a.date) || b.startedAt - a.startedAt;

export function dbStore(db: Db): StrengthStore {
  return {
    async load() {
      const rows = await db.all<{ status: string; data: string; updated_at: number }>('SELECT status, data, updated_at FROM strength_workouts ORDER BY updated_at DESC');
      const read = rows.flatMap((r) => {
        try { return [{ ...r, workout: JSON.parse(r.data) as Workout }]; } catch { return []; }
      });
      const active = read.find((r) => r.status === 'active');
      return {
        active: active?.workout ?? null, activeSeen: active?.updated_at ?? null,
        saved: read.filter((r) => r.status === 'saved').map((r) => r.workout).sort(newestFirst),
        settings: { ...DEFAULT_SETTINGS, ...(await kv(db).get<Partial<StrengthSettings>>(SETTINGS_KEY)) },
        sync: { ...newSync(), ...(await kv(db).get<Partial<SyncState>>(SYNC_KEY)) },
      };
    },
    async put(w, now) {
      await db.run('INSERT INTO strength_workouts (id, status, date, session_id, started_at, data, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?) '
        + 'ON CONFLICT(id) DO UPDATE SET status = excluded.status, date = excluded.date, session_id = excluded.session_id, data = excluded.data, '
        + 'updated_at = excluded.updated_at',
      [w.id, w.endedAt == null ? 'active' : 'saved', w.date, w.sessionId, w.startedAt, JSON.stringify(w), now]);
    },
    async remove(id) { await db.run('DELETE FROM strength_workouts WHERE id = ?', [id]); },
    async saveSettings(s) { await kv(db).set(SETTINGS_KEY, s); },
    async saveSync(s) { await kv(db).set(SYNC_KEY, s); },
  };
}

/** Sample data and tests: kept while the app is open. */
export function memoryStrengthStore(start: Partial<StrengthData> = {}): StrengthStore {
  const rows = new Map((start.saved ?? []).concat(start.active ?? []).map((w) => [w.id, w]));
  let seen = start.activeSeen ?? null, settings = start.settings ?? DEFAULT_SETTINGS, sync = start.sync ?? newSync();
  return {
    async load() {
      const all = [...rows.values()];
      return { active: all.find((w) => w.endedAt == null) ?? null, activeSeen: seen, saved: all.filter((w) => w.endedAt != null).sort(newestFirst), settings, sync };
    },
    async put(w, now) { rows.set(w.id, w); if (w.endedAt == null) seen = now; },
    async remove(id) { rows.delete(id); },
    async saveSettings(s) { settings = s; },
    async saveSync(s) { sync = s; },
  };
}
