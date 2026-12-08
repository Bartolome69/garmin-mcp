// "Send week 1 to my watch": one Add per session, each carrying its workout
// (daash.workout.v1), through the same watch confirm as every other write.
import { DAYS, parseDate, weekday } from '../../domain/format';
import type { Proposal } from '../watch/model';
import { opWatch, type WatchOp } from '../watch/queue';
import type { SentRow } from '../watch/SentList';
import type { Landing, Reveal, RevealSession } from './model';

/**
 * Sessions the app puts on the watch from a plan the server made: one Add per session, each
 * carrying its workout (daash.workout.v1). Nothing is sent from here: the proposal goes
 * through the watch confirm like every other write.
 */
export function sessionsProposal(head: { id: string; source: string; kicker: string; title: string; subtitle?: string; days?: boolean; changesPlan?: boolean }, sessions: RevealSession[]): Proposal {
  const diff = (s: RevealSession) => ({ id: s.id, date: s.date, type: s.type, typeLabel: s.typeLabel, title: s.title, sub: s.sub, distanceKm: s.distanceKm });
  return {
    id: head.id, source: head.source, kicker: head.kicker, title: head.title, subtitle: head.subtitle ?? '',
    // The days it adds, for a screen before the confirm that lists them (a plan's week 1 is listed by the reveal itself).
    days: head.days ? sessions.map((s) => ({ date: s.date, label: `${s.dow} ${s.day}`, before: null, after: diff(s), changed: true })) : [],
    load: null, rule: null, disclaimer: null,
    // A plan's week 1 is saved with it on the server (the watch only gets the week); a fill is sessions on the calendar, drawn on Today and Plan at once.
    changesPlan: head.changesPlan ?? false,
    ops: sessions.map((s) => {
      const dayLabel = `${DAYS[weekday(s.date)]} ${parseDate(s.date).d}`;
      return { kind: 'add' as const, sessionId: s.id, date: s.date, dayLabel, what: s.title, withWhat: null, before: null, after: diff(s), workout: s.workout };
    }),
  };
}

/** "Send week 1 to my watch": the plan's first week, through the confirm. */
export function weekOneProposal(r: Reveal): Proposal {
  return sessionsProposal({ id: `onboarding:${r.starts}`, source: 'onboarding', kicker: r.kicker, title: 'Week 1' }, r.week1);
}

/**
 * "Fill this week": the sessions the server offers for the days before the plan starts,
 * through the same confirm. The id starts `fill:`, which the server doesn't count as one of
 * the runner's own edits (no "Trim week" follows from it).
 */
export function fillProposal(start: { date: string; label: string; fill: RevealSession[] }): Proposal {
  const n = start.fill.length;
  return sessionsProposal({
    id: `fill:${start.date}`, source: 'fill', kicker: `Your plan starts ${start.label}`,
    title: n === 1 ? '1 session for this week' : `${n} sessions for this week`,
    subtitle: 'Until your plan starts. Nothing is sent until you confirm.', days: true, changesPlan: true,
  }, start.fill);
}

/**
 * Week 1 as the landing screen lists it: every session with its own date and where it is
 * on the way to the watch (the queue's state for it; "Not on your watch" for one that
 * was never sent). The week's own order.
 */
export function sentRows(week: RevealSession[], opFor: (sessionId: string) => WatchOp | null): SentRow[] {
  return week.map((s) => {
    const op = opFor(s.id);
    return { id: s.id, date: s.date, type: s.type, title: s.title, sub: s.sub, ...(op ? opWatch(op) : { state: 'not_sent' as const, at: null }) };
  });
}

const hhmm = (t: number) => { const d = new Date(t); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };

/**
 * Where week 1 is, for the landing screen: its first session's watch state, and once
 * that's on the watch, how many of the others are still on their way and how many
 * weren't sent. Null: not sent at all.
 */
export function landingFor(week: RevealSession[], opFor: (sessionId: string) => WatchOp | null, device: string | null): Landing | null {
  const first = week[0];
  const op = first ? opFor(first.id) : null;
  if (!op) return null;
  if (op.state === 'on_watch') {
    const others = week.slice(1).map((s) => opFor(s.id)?.state);
    const failed = others.filter((st) => st === 'failed').length;
    const rest = others.filter((st) => st !== 'on_watch' && st !== 'failed').length;
    return { state: 'landed', at: hhmm(op.onWatchAt ?? op.updatedAt), device, rest, failed, total: week.length };
  }
  if (op.state === 'failed') {
    return { state: 'failed', error: op.error ?? 'Not sent.', at: hhmm(op.updatedAt), retrying: op.nextAttemptAt != null };
  }
  return op.state === 'changed_pending_sync' ? { state: 'pending' } : { state: 'sending' };
}
