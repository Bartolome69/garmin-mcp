// The plan with what was logged drawn over it: a planned strength session with a saved workout is done, and
// opens that workout. Both apps draw it from the same log. Garmin's calendar isn't told, so the server's own plan (Claude,
// the Coach) still has the session open until a watch records one.
import type { PlanSession, PlanVM } from '../plan/model';
import { doneCount, minutesOf, setsWords, type Workout } from './model';

/**
 * The saved workout for a planned session: the one started from it, or, when Garmin gave the session a new id since (a
 * move does), one of the same name on its day.
 */
export function loggedFor(s: Pick<PlanSession, 'id' | 'type' | 'date' | 'title'>, saved: Workout[]): Workout | null {
  if (s.type !== 'strength') return null;
  return saved.find((w) => w.sessionId === s.id) ?? saved.find((w) => w.sessionId != null && w.date === s.date && w.title === s.title) ?? null;
}

/** "36 min · 14 sets": the row's line, after Done. */
export const loggedLine = (w: Workout): string => `${minutesOf(w)} min · ${setsWords(doneCount(w))}`;

export function withLogged(vm: PlanVM, saved: Workout[]): PlanVM {
  if (!saved.some((w) => w.sessionId)) return vm;
  let changed = false;
  const weeks = vm.weeks.map((week) => ({ ...week, days: week.days.map((d) => ({ ...d, sessions: d.sessions.map((s) => {
    const w = loggedFor(s, saved);
    if (!w) return s;
    changed = true;
    return { ...s, done: true, loggedId: w.id, loggedLine: loggedLine(w), outcome: null };
  }) })) }));
  return changed ? { ...vm, weeks } : vm;
}
