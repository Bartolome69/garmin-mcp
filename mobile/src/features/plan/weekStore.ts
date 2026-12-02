// The weeks of the plan fetched on demand (GET /app/api/v1/plan/week): the Plan tab's Week view
// holds one week at a time and swipes across the whole block, 26 weeks and more, while /plan itself
// sends a window of five. A week outside the window is asked for when it is near the one shown.
//
// This file is the pure part: one slot per Monday (never a single "current week" slot, so a late
// reply can only land in its own Monday), a reducer, and the plain functions the scheduler in
// PlanProvider asks ("what should be fetched now?", "what does this week's slot say?"). No React,
// no clock of its own, nothing that reaches the network.
//
//   epoch   bumps when everything held is in doubt (a refresh, a plan change, another variant of the
//           plan, a sign-out): replies that were on their way are dropped, held weeks stay on screen
//           as stale and are asked for again when they are near the one shown.
//   seq     each request has a number; a reply is kept only when it carries the slot's latest one, so
//           an older answer for week 8 can never overwrite a newer one, and a late reply for week 8
//           can never touch week 9.
//   planId  which plan the held weeks belong to: when the plan was replaced (another id, start or length) every
//           held week is dropped, not kept as stale, so no week of the old plan is drawn under the new one.
//   support whether this server has the route at all: a 404 means an older server, and then no more
//           requests are made and a week that is not held says so. A refresh of the plan forgets the answer
//           (a server that was upgraded, or one 404 from a proxy, is looked at again with the next request).
import { addDays } from '../../domain/format';
import type { PlanWeek, WeekStatus } from './model';

export type SlotStatus = 'idle' | 'loading' | 'ready' | 'error' | 'offline' | 'unsupported';
/** Why a request failed, as far as the screen says it: offline (never reached Daash), unsupported (an older server: 404) or error (everything else). */
export type WeekFailure = 'offline' | 'unsupported' | 'error';

export type Slot = {
  status: SlotStatus;
  /** The week held (fetched now, or read back from the phone), whatever its status; the sessions of an "ok" one. */
  week?: PlanWeek;
  apiStatus?: WeekStatus;
  fetchedAt?: number;
  /** Held from before an epoch bump, or read back from the phone: still drawn, asked for again. */
  stale: boolean;
  /** A request for it is on its way. */
  busy: boolean;
  /** When the last request for it failed: a held week that could not be refreshed is not asked for again at once. */
  failedAt?: number;
  seq: number;
  epoch: number;
};

export type WeekState = {
  /** The plan the slots belong to (planKey), null when there is none yet. */
  planId: string | null;
  epoch: number;
  support: 'unknown' | 'yes' | 'no';
  slots: Record<string, Slot>;
};

export type WeekAction =
  | { type: 'request'; start: string; seq: number; epoch: number }
  | { type: 'success'; start: string; seq: number; epoch: number; week: PlanWeek; apiStatus: WeekStatus; fetchedAt: number }
  | { type: 'failure'; start: string; seq: number; epoch: number; kind: WeekFailure; at: number }
  | { type: 'hydrate'; start: string; week: PlanWeek; apiStatus: WeekStatus; fetchedAt: number }
  | { type: 'retry'; start: string }
  | { type: 'reset'; planId?: string | null }
  | { type: 'support'; support: WeekState['support'] };

export const initialWeeks = (planId: string | null = null): WeekState => ({ planId, epoch: 0, support: 'unknown', slots: {} });

const blank = (epoch: number): Slot => ({ status: 'idle', stale: false, busy: false, seq: 0, epoch });

export function weekReducer(state: WeekState, a: WeekAction): WeekState {
  switch (a.type) {
    case 'request': {
      if (a.epoch !== state.epoch) return state;
      const slot = state.slots[a.start] ?? blank(state.epoch);
      return { ...state, slots: { ...state.slots, [a.start]: { ...slot, busy: true, seq: a.seq, epoch: a.epoch, status: slot.week ? slot.status : 'loading' } } };
    }
    case 'success': {
      const slot = state.slots[a.start];
      if (a.epoch !== state.epoch || !slot || slot.seq !== a.seq) return state;
      return { ...state, support: 'yes', slots: { ...state.slots, [a.start]: { ...slot, status: 'ready', week: a.week, apiStatus: a.apiStatus, fetchedAt: a.fetchedAt, stale: false, busy: false, failedAt: undefined } } };
    }
    case 'failure': {
      const slot = state.slots[a.start];
      if (a.epoch !== state.epoch || !slot || slot.seq !== a.seq) return state;
      // A week already held stays drawn (a failed refresh says nothing over content); one not held says what went wrong.
      const status: SlotStatus = slot.week ? 'ready' : a.kind === 'offline' ? 'offline' : a.kind === 'unsupported' ? 'unsupported' : 'error';
      return { ...state, support: a.kind === 'unsupported' ? 'no' : state.support, slots: { ...state.slots, [a.start]: { ...slot, status, busy: false, failedAt: a.at } } };
    }
    case 'hydrate': {
      const slot = state.slots[a.start] ?? blank(state.epoch);
      // What is held (fetched, or being fetched) wins over a copy read back from the phone.
      if (slot.week || slot.busy) return state;
      return { ...state, slots: { ...state.slots, [a.start]: { ...slot, status: 'ready', week: a.week, apiStatus: a.apiStatus, fetchedAt: a.fetchedAt, stale: true } } };
    }
    case 'retry': {
      const slot = state.slots[a.start];
      if (!slot || slot.busy) return state;
      return { ...state, slots: { ...state.slots, [a.start]: { ...slot, status: slot.week ? slot.status : 'idle', failedAt: undefined } } };
    }
    case 'reset': {
      // Everything in doubt: replies on their way are dropped (their epoch is old). Another plan: nothing held is its,
      // so every slot starts over. The same plan: held weeks stay drawn as stale and are asked for again, the rest start over.
      // Either way the server's answer about the route is forgotten, so an upgraded server is picked up without a restart.
      const planId = a.planId === undefined ? state.planId : a.planId;
      const replaced = planId !== state.planId;
      const slots: Record<string, Slot> = {};
      if (!replaced) {
        for (const [start, slot] of Object.entries(state.slots)) {
          slots[start] = { ...slot, busy: false, stale: !!slot.week, status: slot.week ? 'ready' : 'idle', epoch: state.epoch + 1, failedAt: undefined };
        }
      }
      return { planId, epoch: state.epoch + 1, support: 'unknown', slots };
    }
    case 'support':
      return { ...state, support: a.support };
    default:
      return state;
  }
}

// -- what to ask for ------------------------------------------------------------------------------

/** A copy this old is asked for again when its week is near the one shown (a plan changes slowly: five minutes). */
export const FRESH_MS = 5 * 60 * 1000;
/** A held week whose refresh failed is left alone this long. */
export const RETRY_MS = 30 * 1000;
/** Weeks fetched in one call, and calls on their way at once. */
export const MAX_RUN = 4;
export const MAX_IN_FLIGHT = 2;

/** Whether a slot should be asked for now: not held yet, or held stale or old. Never one on its way, one that failed (that is a Retry or a new look at it), or any once the server is known to lack the route. */
export function wantsFetch(state: WeekState, monday: string, now: number): boolean {
  if (state.support === 'no') return false;
  const slot = state.slots[monday];
  if (!slot) return true;
  if (slot.busy) return false;
  if (slot.status === 'idle') return true;
  if (slot.status === 'ready') return (slot.stale || now - (slot.fetchedAt ?? 0) > FRESH_MS) && !(slot.failedAt != null && now - slot.failedAt < RETRY_MS);
  return false;
}

/**
 * Group Mondays into contiguous runs of at most MAX_RUN, each one call: [{ start, count }]. A Monday in the list that
 * is not one more than the one before it starts a new run.
 */
export function runsOf(mondays: string[]): { start: string; count: number }[] {
  const sorted = [...new Set(mondays)].sort();
  const out: { start: string; count: number }[] = [];
  for (const m of sorted) {
    const last = out[out.length - 1];
    if (last && last.count < MAX_RUN && addDays(last.start, 7 * last.count) === m) last.count += 1;
    else out.push({ start: m, count: 1 });
  }
  return out;
}

/** The Mondays to look at for the week shown: it and both neighbours (the previous for the back-to-back check across a Sunday and a Monday). */
export const nearby = (shown: string): string[] => [addDays(shown, -7), shown, addDays(shown, 7)];

// -- what a week shows ----------------------------------------------------------------------------

export type SlotView =
  | { kind: 'week'; week: PlanWeek; apiStatus: WeekStatus; stale: boolean }
  | { kind: 'loading' }
  | { kind: 'error' }
  | { kind: 'offline' }
  | { kind: 'unsupported' }
  | { kind: 'outside' }
  | { kind: 'not_read' };

/**
 * What the page of a week outside the window draws: its sessions when they are held and the week has any, one of the
 * honest states otherwise. Nothing else's sessions, ever, and no sessions made up.
 */
export function slotView(state: WeekState, monday: string): SlotView {
  const slot = state.slots[monday];
  if (slot?.week) {
    if (slot.apiStatus === 'outside_plan') return { kind: 'outside' };
    if (slot.apiStatus === 'not_read') return { kind: 'not_read' };
    return { kind: 'week', week: slot.week, apiStatus: 'ok', stale: slot.stale };
  }
  if (state.support === 'no' || slot?.status === 'unsupported') return { kind: 'unsupported' };
  if (!slot || slot.status === 'idle' || slot.status === 'loading' || slot.status === 'ready') return { kind: 'loading' };
  return { kind: slot.status === 'offline' ? 'offline' : 'error' };
}

/** The held weeks that have sessions to merge into the plan's: "ok" ones, by Monday. Outside-plan and not-read weeks have none. */
export function heldWeeks(state: WeekState): PlanWeek[] {
  return Object.values(state.slots).flatMap((s) => (s.week && s.apiStatus === 'ok' && s.week.days.length ? [s.week] : []));
}

/** The reply of GET /plan/week, checked: each week asked for comes back under its own Monday or the call is a failure. */
export type WeekReply = { today?: string; currentWeek?: string; requested?: string[]; weeks: (PlanWeek & { status?: WeekStatus })[] };

export function checkReply(reply: unknown, asked: string[]): Map<string, { week: PlanWeek; apiStatus: WeekStatus }> | null {
  const r = reply as WeekReply | null;
  if (!r || !Array.isArray(r.weeks) || !Array.isArray(r.requested)) return null;
  const out = new Map<string, { week: PlanWeek; apiStatus: WeekStatus }>();
  for (const monday of asked) {
    const w = r.weeks.find((x) => x && x.start === monday);
    if (!w || !r.requested.includes(monday) || !Array.isArray(w.days)) return null;
    const apiStatus: WeekStatus = w.status === 'outside_plan' || w.status === 'not_read' ? w.status : 'ok';
    out.set(monday, { week: w, apiStatus });
  }
  return out;
}
