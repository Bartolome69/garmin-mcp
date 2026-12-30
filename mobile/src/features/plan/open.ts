// Where a Week row opens (Plan tab). A recorded run opens Run detail by its Garmin activity id,
// never by the plan session's own id: a session's id is the plan's ("g<schedule id>" for a session
// on Garmin's calendar, "ob-<date>" / "p<label>-<date>" for the plan made in the app), and the run
// screen asks GET /app/api/v1/runs/{activity id}, which refuses anything else. Before this the Plan
// tab pushed the session id, so a done row opened "That run isn't in Garmin Connect", and a past
// session with a run but no steps (a stored session the server never marks done) did nothing.
import type { PlanSession } from './model';

export type OpenTarget =
  | { pathname: '/plan/run/[id]'; params: { id: string } }
  | { pathname: '/plan/strength/[id]'; params: { id: string } }
  | { pathname: '/plan/session/[id]'; params: { id: string } };

type Row = Pick<PlanSession, 'id' | 'type' | 'done' | 'detail'> & { runId?: string | null; loggedId?: string | null };

/** An id the run screen can ask for: Garmin's activity ids are digits (the sample's runs are its own ids). */
const RUN_ID = /^\d{1,20}$/;

/**
 * The screen a row opens, or null when it opens nothing (a rest day, a session to come with no steps).
 *  - A strength workout logged on this phone for it: that workout.
 *  - The run that was recorded for it (runId, the server's match): Run detail.
 *  - Done with no run named: an id that is itself an activity id still opens the run; otherwise the
 *    session as planned, so the press always lands somewhere true.
 *  - A planned session with steps: its session screen.
 */
export function openTarget(s: Row): OpenTarget | null {
  if (s.type === 'rest') return null;
  if (s.loggedId) return { pathname: '/plan/strength/[id]', params: { id: s.loggedId } };
  const run = s.runId ? String(s.runId) : null;
  if (run) return { pathname: '/plan/run/[id]', params: { id: run } };
  if (s.done) return RUN_ID.test(s.id) ? { pathname: '/plan/run/[id]', params: { id: s.id } } : { pathname: '/plan/session/[id]', params: { id: s.id } };
  return s.detail ? { pathname: '/plan/session/[id]', params: { id: s.id } } : null;
}

/** Whether a row opens anything (DayRow's tap and its button role). */
export const opens = (s: Row): boolean => openTarget(s) != null;
