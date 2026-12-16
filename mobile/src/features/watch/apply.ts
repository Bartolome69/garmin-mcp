// Confirmed changes, drawn on Plan and Today before the server's next answer has
// them, and each session's watch status as the queue last left it. Pure.
import type { PlanSession, PlanVM } from '../plan/model';
import type { TodayVM } from '../today/model';
import { changesPlan, type DiffSession, type Proposal } from './model';
import { rolledBack, settledAt, watchFor, type WatchOp } from './queue';

function toSession(d: DiffSession, was: PlanSession | undefined): PlanSession {
  const same = was && was.type === d.type && was.title === d.title;
  return {
    id: d.id, date: d.date, type: d.type, typeLabel: d.typeLabel, title: d.title, sub: d.sub, distanceKm: d.distanceKm,
    done: false, watch: was?.watch ?? { state: 'not_sent', at: null },
    // The builder's sessions bring their steps; otherwise the steps changed and come back with the server's plan.
    detail: d.detail ?? (same ? was!.detail : null),
  };
}

/**
 * The confirmed changes still to draw over the server's answer. One goes once the server has it: all its
 * operations went through and the plan was fetched after (`fetchedAt`). Until 15 Dec they were drawn for
 * good, so a moved session showed twice after the next fetch: the server's, under the new id Garmin gave it,
 * and this copy under the old one. One that was refused before anything changed is dropped at once: the
 * session snaps back to its day (`rolledBack`).
 */
export function liveApplied(applied: Proposal[], ops: WatchOp[], fetchedAt: number | null = null): Proposal[] {
  return applied.filter((p) => {
    if (!p.batch) return true;
    if (rolledBack(ops, p.batch)) return false;
    const done = settledAt(ops, p.batch);
    return !(done != null && fetchedAt != null && fetchedAt >= done);
  });
}

/** The queue without the batches that changed nothing: a session's status is what it was before them. */
export function liveOps(ops: WatchOp[]): WatchOp[] {
  const back = new Set([...new Set(ops.map((o) => o.batch))].filter((b) => rolledBack(ops, b)));
  return back.size ? ops.filter((o) => !back.has(o.batch)) : ops;
}

/** The plan with confirmed changes applied, and every planned session's watch status from the queue. */
export function applyToPlan(vm: PlanVM, appliedAll: Proposal[], opsAll: WatchOp[], fetchedAt: number | null = null): PlanVM {
  const ops = liveOps(opsAll);
  const applied = liveApplied(appliedAll, opsAll, fetchedAt);
  const all = new Map(vm.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions)).map((s) => [s.id, s]));
  let days = new Map(vm.weeks.flatMap((w) => w.days).map((d) => [d.date, [...d.sessions]]));
  for (const p of applied.filter(changesPlan)) {
    for (const o of p.ops) {
      const list = days.get(o.date);
      if (!list) continue;
      if (o.kind === 'remove') days.set(o.date, list.filter((s) => s.id !== o.sessionId));
      else if (o.kind === 'replace' && o.after) days.set(o.date, list.map((s) => (s.id === o.sessionId ? toSession(o.after!, s) : s)));
      else if (o.kind === 'add' && o.after) {
        const added = toSession(o.after, all.get(o.sessionId));
        days.set(o.date, [...list.filter((s) => s.id !== o.sessionId && !(s.type === 'rest' && !s.done)), added]);
      }
    }
  }
  const watched = (s: PlanSession): PlanSession => (s.done || s.type === 'rest' ? s : { ...s, watch: watchFor(ops, s.id, s.watch) });
  return {
    ...vm,
    weeks: vm.weeks.map((w) => ({ ...w, days: w.days.map((d) => ({ ...d, sessions: (days.get(d.date) ?? []).map(watched) })) })),
  };
}

/**
 * The session a replace the server took put in place of `id`. Easier / Harder (and the
 * builder's Edit) make a new version on Garmin with its own id, so once the plan is
 * fetched again the old id is gone: this finds the new one on the same day, by the
 * title the change gave it, or the one session of that type that day. Null when
 * nothing replaced `id`, or the plan doesn't have the new version yet.
 */
export function replacedBy(vm: PlanVM, ops: WatchOp[], id: string): PlanSession | null {
  let op: WatchOp | null = null;
  for (const o of ops) {
    if (o.sessionId === id && o.kind === 'replace' && o.after && (o.state === 'changed_pending_sync' || o.state === 'on_watch')
      && (!op || o.updatedAt >= op.updatedAt)) op = o;
  }
  if (!op?.after) return null;
  const after = op.after;
  const day = vm.weeks.flatMap((w) => w.days).find((d) => d.date === op!.date);
  const there = (day?.sessions ?? []).filter((s) => s.id !== id && s.type !== 'rest');
  const sameType = there.filter((s) => s.type === after.type);
  return there.find((s) => s.title === after.title) ?? (sameType.length === 1 ? sameType[0] : null);
}

/** Today with confirmed changes to today's session, and its watch status from the queue. */
export function applyToToday(vm: TodayVM, appliedAll: Proposal[], opsAll: WatchOp[], fetchedAt: number | null = null): TodayVM {
  const ops = liveOps(opsAll);
  const applied = liveApplied(appliedAll, opsAll, fetchedAt);
  let session = vm.session;
  for (const p of applied.filter(changesPlan)) {
    for (const o of p.ops.filter((x) => x.date === vm.date)) {
      if (o.kind === 'remove' && session?.id === o.sessionId) session = null;
      else if ((o.kind === 'replace' || o.kind === 'add') && o.after && (o.kind === 'add' || session?.id === o.sessionId)) {
        session = {
          id: o.after.id, date: vm.date, type: o.after.type, typeLabel: o.after.typeLabel, title: o.after.title,
          meta: `Today · ${o.after.sub.split(' · ').slice(1).join(' · ') || o.after.typeLabel}`,
          structure: [{ part: o.after.type === 'easy' || o.after.type === 'recovery' ? 'easy' : 'work', weight: 1 }],
          legend: [o.after.sub],
          watch: { state: 'not_sent', at: null },
        };
      }
    }
  }
  if (!session) return { ...vm, session: null };
  const w = watchFor(ops, session.id, session.watch);
  return { ...vm, session: { ...session, watch: w ?? session.watch } };
}
