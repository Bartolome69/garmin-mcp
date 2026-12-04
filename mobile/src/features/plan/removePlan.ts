// Remove this plan (the owner's answer 5, 3 Dec): what the server would take off, and taking it off.
//
//   GET  /app/api/v1/plan/remove                         what Remove would take off, read only (RemovalPreview)
//   POST /app/api/v1/plan/remove  {"confirm": "remove"}  remove it (RemovalResult)
//
// The server runs remove_plan for every plan Daash made, from today on, and forgets the plan the app keeps. Recorded
// runs, past sessions and sessions Daash didn't make (a Garmin Coach plan, a workout the runner added) always stay.
// An older server has no such route and answers 404: the app then keeps "Change this plan" and offers no Remove, so
// it never shows an action that can't work (docs/native-app/API_INVENTORY.md).
import { getJson, postJson } from '../../api/client';
import { ApiError, NotSignedIn, Offline, SERVER_TROUBLE } from '../../api/errors';
import { addDays, dayDate } from '../../domain/format';
import { sampleData } from '../../data/sample';
import { localToday, mondayOf } from '../../data/today';
import type { Db } from '../../db/types';
import { samplePlan } from '../sample/plan';
import { markSampleRemoved, sampleIsRemoved } from './sampleRemoval';

export type RemovalPreview = {
  /** Daash made the plan (or keeps it), so Remove can take it off. */
  removable: boolean;
  /** Why not: nothing at all (`none`), or only sessions Daash didn't make, such as a Garmin Coach plan (`not_daash`). */
  reason: 'none' | 'not_daash' | null;
  /** Sessions from today on that come off the Garmin calendar, their workouts deleted. */
  calendarSessions: number;
  from: string | null;
  to: string | null;
  /** Sessions of the plan the app keeps that aren't on Garmin yet. */
  plannedSessions: number;
  /** Sessions of the plan before today: they stay. */
  keptPast: number;
  /** Sessions from today on Daash didn't make: they stay. */
  notFromDaash: number;
};

export type RemovalResult = RemovalPreview & {
  removed: boolean;
  /** Garmin took only part of it: failedSessions are still on the calendar (worth trying again). */
  partial?: boolean;
  failedSessions?: number;
  failedWorkouts?: number;
  message: string;
};

/** Whether this server can remove the plan, and what it would take off. */
export type RemoveSupport =
  | { state: 'unknown' }                              // not asked yet, or the question failed: no Remove shown
  | { state: 'unsupported' }                          // an older server (404): "Change this plan" only
  | { state: 'ready'; preview: RemovalPreview };

export type RemovalFetchers = { preview: () => Promise<RemovalPreview | null>; remove: () => Promise<RemovalResult> };

const PATH = '/app/api/v1/plan/remove';

// -- the sample runner (fixture mode) -------------------------------------------------------------------

export { resetSampleRemoval, sampleIsRemoved } from './sampleRemoval';

// The page's switches as it opened: the sheet's own address no longer carries them, and the removal is asked from there.
let launchQuery: string | null = null;
function fixtureSwitch(name: string): boolean {
  const now = (globalThis as { location?: { search?: string } }).location?.search ?? '';
  if (launchQuery === null && now) launchQuery = now;
  return !!new URLSearchParams(now || launchQuery || '').get(name);
}

function samplePreview(today: string): RemovalPreview {
  if (sampleIsRemoved()) return { removable: false, reason: 'none', calendarSessions: 0, from: null, to: null, plannedSessions: 0, keptPast: 0, notFromDaash: 0 };
  const plan = samplePlan(today);
  const rows = plan.weeks.flatMap((w) => w.rows);
  const ahead = rows.filter((r) => r.date >= today);
  // The sample sends a week at a time: this week's sessions are on the watch, the later weeks only in the plan.
  const sent = ahead.filter((r) => r.date < addDays(mondayOf(today), 7));
  if (fixtureSwitch('removegarmin')) {
    return { removable: false, reason: 'not_daash', calendarSessions: 0, from: null, to: null, plannedSessions: 0, keptPast: 0, notFromDaash: ahead.length };
  }
  return {
    removable: true, reason: null, calendarSessions: sent.length,
    from: sent[0]?.date ?? null, to: sent[sent.length - 1]?.date ?? null,
    plannedSessions: ahead.length - sent.length, keptPast: rows.length - ahead.length, notFromDaash: 0,
  };
}

// -- the server -------------------------------------------------------------------------------------------

/**
 * GET /plan/remove: what Remove would take off, or null from an older server (404). Fixture switches for the browser
 * checks: `?removeold=1` (an older server), `?removegarmin=1` (a calendar Daash didn't make), `?removefail=1` (the
 * removal fails), `?removepartial=1` (Garmin takes only part of it). Real data never reads them.
 */
export async function fetchRemovalPreview(): Promise<RemovalPreview | null> {
  if (sampleData()) {
    if (fixtureSwitch('removeold')) return null;
    return samplePreview(localToday());
  }
  try {
    return await getJson<RemovalPreview>(PATH, { tries: 2 });
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) return null;
    throw err;
  }
}

/** POST /plan/remove, confirmed. Never retried here: the runner asks again from the error. */
export async function postRemovePlan(): Promise<RemovalResult> {
  if (sampleData()) {
    if (fixtureSwitch('removefail')) throw new ApiError(SERVER_TROUBLE, 502, true);
    if (fixtureSwitch('removeoffline')) throw new Offline();
    const p = samplePreview(localToday());
    if (!p.removable) return { ...p, removed: false, message: 'There’s no plan from Daash to remove.' };
    if (fixtureSwitch('removepartial')) {
      return { ...p, removed: true, partial: true, calendarSessions: p.calendarSessions - 1, plannedSessions: 0, failedSessions: 1, failedWorkouts: 0,
        message: `Garmin didn’t remove 1 session of ${p.calendarSessions}. Try again to remove the rest.` };
    }
    markSampleRemoved();
    return { ...p, removed: true, partial: false, failedSessions: 0, failedWorkouts: 0, message: 'Plan removed.' };
  }
  return postJson<RemovalResult>(PATH, { confirm: 'remove' }, { timeoutMs: 30000 });
}

export const removalFetchers: RemovalFetchers = { preview: fetchRemovalPreview, remove: postRemovePlan };

// -- words --------------------------------------------------------------------------------------------------

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`;

/** The Plan screen's link: "Change or remove this plan" only when this server can remove it. */
export const changeLinkLabel = (support: RemoveSupport): string =>
  support.state === 'ready' && support.preview.removable ? 'Change or remove this plan' : 'Change this plan';

/** The destructive confirm: exactly what goes and what stays. */
export function removeConfirmWords(p: RemovalPreview): { title: string; message: string; confirm: string; cancel: string } {
  const goes: string[] = [];
  if (p.calendarSessions) {
    const when = p.from && p.to ? (p.from === p.to ? ` on ${dayDate(p.from)}` : `, ${dayDate(p.from)} to ${dayDate(p.to)}`) : '';
    goes.push(`${plural(p.calendarSessions, 'session')} come${p.calendarSessions === 1 ? 's' : ''} off your Garmin calendar${when}, and their workouts are deleted.`);
  }
  if (p.plannedSessions) goes.push(`${plural(p.plannedSessions, 'planned session')} not on your watch yet ${p.plannedSessions === 1 ? 'goes' : 'go'} too.`);
  if (!goes.length) goes.push('The plan Daash keeps for you goes.');
  const stays = ['Your recorded runs'];
  if (p.keptPast) stays.push('past sessions');
  if (p.notFromDaash) stays.push(`${plural(p.notFromDaash, 'session')} Daash didn’t make`);
  const kept = stays.length > 1 ? `${stays.slice(0, -1).join(', ')} and ${stays[stays.length - 1]}` : stays[0];
  return {
    title: 'Remove this plan?',
    message: `${goes.join(' ')} ${kept} stay. This can’t be undone.`,
    confirm: 'Remove plan',
    cancel: 'Keep plan',
  };
}

/** The removal failed: what happened, in the app's words (an offline phone sent nothing, so nothing was removed). */
export function removeFailedWords(err: unknown): string {
  if (err instanceof Offline) return 'You’re offline, so nothing was removed. Try again when you’re back online.';
  if (err instanceof NotSignedIn) return 'You’re signed out. Sign in and try again.';
  return err instanceof Error && err.message ? err.message : SERVER_TROUBLE;
}

/** Said under the sheet's actions when Remove can't be offered for what is on the calendar. */
export function cannotRemoveWords(support: RemoveSupport): string | null {
  if (support.state !== 'ready' || support.preview.removable || support.preview.reason !== 'not_daash') return null;
  return 'This plan wasn’t made by Daash, so it can’t be removed here. Change it in Garmin Connect.';
}

// -- the phone's copies ---------------------------------------------------------------------------------------

/** Every copy of the plan on the phone: Plan's (and its weeks), Today's and Progress's, so none draws the old plan. */
export async function clearPlanCaches(db: Db | null): Promise<void> {
  if (!db) return;
  for (const prefix of ['plan:', 'today:', 'progress:']) {
    await db.run('DELETE FROM kv WHERE key LIKE ?', [`${prefix}%`]);
  }
}
