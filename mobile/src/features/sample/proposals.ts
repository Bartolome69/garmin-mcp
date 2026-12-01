// Changes to the sample plan, made on the device from the sample plan itself: Make it easier,
// Rest and recover, Swap a day. The engine's own proposals (proposals.fixture.json) are made
// for the persona's frozen week, so they don't fit a plan dated from the device's day;
// Life happened and Trim need the engine, which the sample has no account to ask. Each says so
// rather than showing a change that isn't one.
import { diffSession, skipProposal, swapProposal, type ProposalRequest } from '../watch/proposals';
import type { Proposal } from '../watch/model';
import type { PlanSession } from '../plan/model';
import { DAYS, parseDate, weekday } from '../../domain/format';
import { samplePlanVM } from './planVM';

const dayLabel = (iso: string) => `${DAYS[weekday(iso)]} ${parseDate(iso).d}`;
const HARD = ['tempo', 'intervals', 'race'];

// What the server's Coach would add, one observation per kind. Never a number of its own.
const COACH_NOTES: Record<string, string> = {
  easier: 'An easy run today keeps the week’s rhythm. Tomorrow and Sunday stay as planned.',
  rest: 'A rest day counts toward your active week. The weekend stays as planned.',
  swap: 'Swapping keeps both sessions in the week, with no two hard days in a row.',
};

export const NEEDS_GARMIN = 'Changing your own plan needs a connected Garmin account. The sample plan stays as it is.';

function easierProposal(s: PlanSession): Proposal {
  const km = Math.max(3, Math.round((s.distanceKm ?? 6) * 0.6));
  const after = { ...diffSession(s), type: 'easy' as const, typeLabel: 'Easy', title: `Easy ${km} km`, sub: `Easy · ${km} km`, distanceKm: km };
  return {
    id: `easier:${s.id}`, source: 'easier', kicker: `Easier · ${dayLabel(s.date)}`, title: '1 session changes',
    subtitle: `${s.title} becomes Easy ${km} km. The rest of the week stays.`,
    days: [{ date: s.date, label: dayLabel(s.date).toUpperCase(), before: diffSession(s), after, changed: true }],
    load: null, rule: 'Make it easier: today’s hard session becomes an easy run; the rest of the week stays.', disclaimer: null,
    ops: [{ kind: 'replace', sessionId: s.id, date: s.date, dayLabel: dayLabel(s.date), what: s.title, withWhat: after.title, before: diffSession(s), after }],
  };
}

/** A proposal for the sample plan, or an Error saying why not. */
export function sampleProposal(req: ProposalRequest, coach: boolean, today: string): Proposal {
  if (req.kind === 'life' || req.kind === 'trim') throw new Error(NEEDS_GARMIN);
  const vm = samplePlanVM(today, false, false);
  const day = vm.weeks.flatMap((w) => w.days).find((d) => d.date === today);
  const s = day?.sessions.find((x) => x.type !== 'rest' && !x.done) ?? null;
  if (!s) throw new Error('Nothing is planned today.');
  let p: Proposal;
  if (req.kind === 'easier') {
    if (!HARD.includes(s.type)) throw new Error('Nothing hard is planned today.');
    p = easierProposal(s);
  } else if (req.kind === 'rest') {
    p = { ...skipProposal(s), id: `rest:${s.id}`, source: 'rest', kicker: `Rest · ${dayLabel(s.date)}`, title: '1 session comes off' };
  } else {
    const later = vm.weeks[1].days.filter((d) => d.date > today).flatMap((d) => d.sessions)
      .filter((x) => ['easy', 'recovery'].includes(x.type) && !x.done);
    if (!later.length) throw new Error('No easier day left this week to swap with.');
    p = swapProposal(vm, s, later[0]);
  }
  return coach ? { ...p, coachNote: COACH_NOTES[p.source] ?? null } : p;
}
