// The strength log kept the same on every device a runner uses: what has changed here and not been sent, what to send, and
// what to do with the answer (garmin_mcp/strength_log.py has the other half). Pure, and the web app runs this same file, so
// the two can't disagree. Only saved workouts are sent; the one in progress stays on the device it was started on.
import type { Workout } from './model';

export const SYNC_PATH = '/app/api/strength/sync';
/** As many as the server takes in one call. */
export const SEND_MAX = 50;

export type SyncState = {
  /** The account these workouts belong to, in the server's own word for it; null before the first answer. */
  owner: string | null;
  /** The last of the server's numbers seen here. */
  rev: number;
  /** Workouts changed here and not yet taken by the server, by id: when (ms). One that isn't saved any more was deleted. */
  pending: Record<string, number>;
  /** When each was last changed as the server has it (ms). */
  known: Record<string, number>;
};
export const newSync = (owner: string | null = null): SyncState => ({ owner, rev: 0, pending: {}, known: {} });

export type SyncChange = { id: string; at: number; workout: Workout | null };
export type SyncRequest = { since: number; owner: string | null; changes: SyncChange[] };
export type SyncReply = {
  owner: string;
  /** What is here is another account's: nothing was written. */
  other?: boolean;
  rev?: number; more?: boolean;
  workouts?: { id: string; at: number; workout: Workout }[];
  deleted?: string[];
  /** Not kept, and never will be as they are: they stay here only. */
  refused?: string[];
};

const without = <T>(of: Record<string, T>, id: string): Record<string, T> => { const { [id]: _gone, ...rest } = of; return rest; };

/** A workout saved, edited or deleted here. Always later than the server's own time for it, however slow this clock is. */
export const markChanged = (s: SyncState, id: string, now: number): SyncState =>
  ({ ...s, pending: { ...s.pending, [id]: Math.max(now, (s.known[id] ?? 0) + 1) } });

/** Saved workouts the state has never heard of (saved before there was a sync, or its last write was lost): they are to be sent. */
export function adopt(s: SyncState, saved: Workout[]): SyncState {
  const lost = saved.filter((w) => s.known[w.id] == null && s.pending[w.id] == null);
  return lost.length ? { ...s, pending: { ...s.pending, ...Object.fromEntries(lost.map((w) => [w.id, w.endedAt ?? w.startedAt])) } } : s;
}

export const pendingCount = (s: SyncState): number => Object.keys(s.pending).length;
export const isPending = (s: SyncState, id: string): boolean => s.pending[id] != null;

export function requestFor(s: SyncState, saved: Workout[]): SyncRequest {
  const have = new Map(saved.map((w) => [w.id, w]));
  return { since: s.rev, owner: s.owner,
    changes: Object.entries(s.pending).slice(0, SEND_MAX).map(([id, at]) => ({ id, at, workout: have.get(id) ?? null })) };
}

export type Applied = {
  state: SyncState;
  /** Workouts to write here, and ids to take out. */
  put: Workout[]; drop: string[];
  /** Ask again now: there is more to send or to read. */
  again: boolean;
};

/** The answer, on what is here now, which may have changed since the question was sent. */
export function applyReply(s: SyncState, saved: Workout[], sent: SyncRequest, reply: SyncReply): Applied {
  // Signed out by an expired session and in again as someone else: theirs is fetched, and the other runner's goes.
  if (reply.other) return { state: newSync(reply.owner), put: [], drop: saved.map((w) => w.id), again: true };
  let pending = s.pending, known = s.known;
  // Taken, unless it was changed again while the question was on its way.
  for (const c of sent.changes) if (pending[c.id] === c.at) { pending = without(pending, c.id); known = c.workout ? { ...known, [c.id]: Math.max(c.at, known[c.id] ?? 0) } : without(known, c.id); }
  const put: Workout[] = [], drop: string[] = [];
  for (const id of reply.deleted ?? []) {
    // A deleted workout stays deleted, whatever was changed here since.
    pending = without(pending, id);
    known = without(known, id);
    if (saved.some((w) => w.id === id)) drop.push(id);
  }
  for (const { id, at, workout } of reply.workouts ?? []) {
    known = { ...known, [id]: at };
    if (pending[id] == null) { put.push(workout); continue; }
    pending = { ...pending, [id]: Math.max(pending[id], at + 1) };
  }
  const state = { owner: reply.owner, rev: reply.rev ?? s.rev, pending, known };
  return { state, put, drop, again: !!reply.more || Object.keys(pending).length > 0 };
}
