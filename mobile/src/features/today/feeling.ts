// Not feeling 100% (restored, Dec 4): the PWA's button on Today's next session, lost in the restyle as a step.
// The card's "Not feeling 100%" opens how the runner feels (Tired, Sore, A bit sick, Stressed or poor sleep), then
// two or three ways to lighten things for that feeling. Each one is a change the server's engines already make
// (POST /app/api/v1/plan/propose: Make it easier, Rest and recover and Swap a day for today's session; Life
// happened's "unwell" and "niggle" rules for the days ahead, garmin_mcp/domain/adjust.py), and opens as the same
// before/after week and watch confirm as Life happened. Nothing here works out a number, and nothing is medical:
// the words say what changes, never why someone should rest. "A bit sick" leads with rest and no hard sessions,
// with the line Daash already shows for "unwell" (MEDICAL: check with a doctor or physio).
import type { ProposalRequest } from '../watch/proposals';
import type { TodayOption, TodaySession } from './model';

export type Feeling = 'tired' | 'sore' | 'sick' | 'stressed';

export const FEELINGS: { key: Feeling; title: string; sub: string }[] = [
  { key: 'tired', title: 'Tired', sub: 'Heavy legs, low on energy' },
  { key: 'sore', title: 'Sore', sub: 'Stiff or aching from training' },
  { key: 'sick', title: 'A bit sick', sub: 'A cold or run down' },
  { key: 'stressed', title: 'Stressed or poor sleep', sub: 'A long day or a short night' },
];

export const isFeeling = (v: unknown): v is Feeling => typeof v === 'string' && FEELINGS.some((f) => f.key === v);
export const feelingTitle = (f: Feeling) => FEELINGS.find((x) => x.key === f)!.title;

/** One way to lighten things: a change to propose (and see first), or the session as it is. */
export type FeelingChoice = {
  key: 'easier' | 'rest' | 'swap' | 'ease_off' | 'gentle' | 'as_planned';
  title: string;
  sub: string;
  /** What to ask the server for; null for Go as planned (it opens the session). */
  request: ProposalRequest | null;
};

const HARD = new Set(['tempo', 'intervals']);

/** The words under the sheet's title, for each feeling. */
export const FEELING_LINES: Record<Feeling, string> = {
  tired: 'Pick one to see the new week first. Nothing changes until you confirm.',
  sore: 'Easier running gives your legs time. Nothing changes until you confirm.',
  sick: 'Rest, and no hard sessions until it passes. Nothing changes until you confirm.',
  stressed: 'A lighter day can help the week hold. Nothing changes until you confirm.',
};

/**
 * Two or three choices for a feeling. Make it easier, Rest and Swap a day act on today's session (the server's rules are
 * today's), so they are offered only when the next session is today's and the server offered them; otherwise the choices
 * are the days-ahead ones. Races are never changed here (the engines leave them as they are).
 */
export function feelingChoices(feeling: Feeling, session: TodaySession | null, today: string, options: TodayOption[]): FeelingChoice[] {
  const isToday = !!session && session.date === today && session.type !== 'race';
  const offered = (k: TodayOption['kind']) => isToday && options.some((o) => o.kind === k);
  const hard = isToday && HARD.has(session!.type);
  const all: Record<FeelingChoice['key'], FeelingChoice> = {
    easier: { key: 'easier', title: 'Make it easier', sub: 'Today’s session becomes an easy run', request: { kind: 'easier' } },
    rest: { key: 'rest', title: 'Rest today', sub: 'Today’s session comes off. Rest counts toward your active week', request: { kind: 'rest' } },
    swap: { key: 'swap', title: 'Swap a day', sub: 'Today’s session moves to a later day this week', request: { kind: 'swap' } },
    ease_off: { key: 'ease_off', title: 'Ease off for a few days', sub: 'No hard sessions for a few days, and a lighter week', request: { kind: 'life', reason: 'unwell', since: today } },
    gentle: { key: 'gentle', title: 'Shorter, easier runs', sub: 'Easy running for a few days, and a shorter long run', request: { kind: 'life', reason: 'niggle', since: today } },
    as_planned: { key: 'as_planned', title: 'Go as planned', sub: session ? `${session.title}, as it is` : 'The session as it is', request: null },
  };
  const order: Record<Feeling, FeelingChoice['key'][]> = {
    tired: hard ? ['easier', 'rest', 'ease_off'] : ['rest', 'ease_off', 'as_planned'],
    sore: ['gentle', 'rest', 'swap', 'ease_off'],
    sick: ['rest', 'ease_off', 'gentle'],
    stressed: hard ? ['easier', 'swap', 'ease_off'] : ['swap', 'ease_off', 'as_planned'],
  };
  const fits = (k: FeelingChoice['key']) => (k === 'easier' ? hard : k === 'rest' || k === 'swap' ? offered(k) : k === 'as_planned' ? !!session : true);
  return order[feeling].filter(fits).slice(0, 3).map((k) => all[k]);
}

/** The new week's caps line, with the feeling first: "Tired · Make it easier · today", "Sore · since today". */
export function feelingKicker(feeling: Feeling, kicker: string): string {
  const rest = kicker.replace(/^(Not feeling 100%|Niggle or injury)( · )?/, '');
  return [feelingTitle(feeling), rest].filter(Boolean).join(' · ');
}

