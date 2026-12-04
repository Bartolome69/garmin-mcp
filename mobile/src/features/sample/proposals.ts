// Changes to the sample plan, made on the device from the sample plan itself: Make it easier,
// Rest and recover, Swap a day, and (Dec 4, for Not feeling 100%) Life happened's "unwell" and "niggle":
// the engine's rule for the days ahead (garmin_mcp/domain/adjust.py _rule_unwell, its config's numbers),
// without the week's volume cap. The engine's own proposals (proposals.fixture.json) are made
// for the persona's frozen week, so they don't fit a plan dated from the device's day; the other
// Life happened reasons and Trim need the engine, which the sample has no account to ask. Each says so
// rather than showing a change that isn't one.
import { diffSession, MEDICAL, skipProposal, swapProposal, type ProposalRequest } from '../watch/proposals';
import type { Proposal } from '../watch/model';
import type { PlanSession } from '../plan/model';
import { addDays, DAYS, parseDate, weekday } from '../../domain/format';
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

// The engine's numbers (garmin_mcp/domain/config.py AdjustConfig): days without hard sessions, the long run's share for a niggle,
// and the share of its time a hard session keeps when it becomes easy.
// Unwell's long run: the server caps the week at 70% of planned (garmin_mcp/domain/adjust.py), which on the sample's weeks
// lands on the long run; the sample shortens a long run in the window to 70% instead of working the cap out.
const LIFE = { unwell: { days: 3, long: 0.7 }, niggle: { days: 5, long: 0.6 } } as const;
const EASY_SHARE = 0.6;
const halfKm = (km: number) => Math.max(0, Math.round(km * 2) / 2);

/** Not feeling 100% / Niggle on the sample plan, from today: hard sessions in the window become easy, and a long run in it gets shorter. */
function lifeProposal(reason: 'unwell' | 'niggle', today: string): Proposal {
  const rule = LIFE[reason];
  const end = addDays(today, rule.days);
  const vm = samplePlanVM(today, false);
  const ahead = vm.weeks.flatMap((w) => w.days).filter((d) => d.date >= today && d.date < end);
  const days = ahead.map((d) => {
    const s = d.sessions.find((x) => x.type !== 'rest' && !x.done) ?? null;
    let after = s ? diffSession(s) : null;
    if (s && HARD.includes(s.type) && s.type !== 'race') {
      const km = halfKm((s.distanceKm ?? 6) * EASY_SHARE) || 3;
      after = { ...diffSession(s), type: 'easy', typeLabel: 'Easy', title: `Easy ${km} km`, sub: `Easy · ${km} km`, distanceKm: km };
    } else if (s && rule.long && s.type === 'long' && s.distanceKm) {
      const km = halfKm(s.distanceKm * rule.long);
      after = { ...diffSession(s), title: s.title.replace(`${s.distanceKm} km`, `${km} km`), sub: `Long · ${km} km`, distanceKm: km };
    }
    const before = s ? diffSession(s) : null;
    return { date: d.date, label: dayLabel(d.date).toUpperCase(), before, after, changed: !!s && after!.title !== s.title };
  });
  const changed = days.filter((d) => d.changed);
  if (!changed.length) throw new Error('Nothing in the next few days needs to change.');
  const less = Math.round(changed.reduce((n, d) => n + (d.before!.distanceKm ?? 0) - (d.after!.distanceKm ?? 0), 0) * 10) / 10;
  return {
    id: `${reason}:${today}`, source: reason, kicker: `${reason === 'unwell' ? 'Not feeling 100%' : 'Niggle or injury'} · since today`,
    title: `${changed.length} session${changed.length === 1 ? '' : 's'} change${changed.length === 1 ? 's' : ''}`,
    subtitle: less > 0 ? `${less} km less over the next ${rule.days} days.` : 'The rest of the week stays.',
    days, load: null,
    rule: reason === 'unwell' ? `Not feeling 100%: no hard sessions for ${rule.days} days, this week at most ${Math.round(rule.long * 100)}% of planned`
      : `Niggle: no hard sessions for ${rule.days} days, long runs cut to ${Math.round((rule.long ?? 0) * 100)}%`,
    disclaimer: MEDICAL,
    ops: changed.map((d) => ({ kind: 'replace' as const, sessionId: d.before!.id, date: d.date, dayLabel: dayLabel(d.date), what: d.before!.title,
      withWhat: d.after!.title, before: d.before, after: d.after })),
  };
}

/** A proposal for the sample plan, or an Error saying why not. */
export function sampleProposal(req: ProposalRequest, coach: boolean, today: string): Proposal {
  if (req.kind === 'life' && (req.reason === 'unwell' || req.reason === 'niggle') && req.since === today) return lifeProposal(req.reason, today);
  if (req.kind === 'life' || req.kind === 'trim') throw new Error(NEEDS_GARMIN);
  const vm = samplePlanVM(today, false);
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
