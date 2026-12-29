// The coach note for a session (owner's list, item 13): one or two plain sentences on Today, and
// one short line on the Plan tab's week cards for today and the key sessions to come. Pure: the
// words come from the session's type, the plan around it (its phase, how near the race is) and,
// after the run, the server's own take on it (run_take.py). No model call, no network.
import { daysBetween } from '../../data/today';
import { planModel, phaseOfWeek } from '../plan/planModel';
import type { PlanSummary } from '../plan/summary';
import type { RunDetail } from '../run/model';
import type { SessionType } from './model';

export type NoteContext = {
  /** The current phase of the plan ("Base", "Taper"); null outside a plan or when the plan has none. */
  phase?: string | null;
  /** The goal race's name and how many days away it is (0 is race day); null with no dated race. */
  raceName?: string | null;
  daysToRace?: number | null;
};

export type CoachNote = { when: 'before' | 'after'; text: string };

/** What the session is for: the first sentence before the run, and the whole note when nothing else is known. */
const PURPOSE: Partial<Record<SessionType, string>> = {
  easy: 'Easy running builds your aerobic base without adding fatigue.',
  recovery: 'A gentle run to loosen up after harder days.',
  long: 'The long run builds the endurance you need on race day.',
  tempo: 'Threshold work raises the pace you can hold for a long time.',
  intervals: 'Short, quick reps keep your speed sharp while the volume builds.',
  race: 'Race day: the whole plan has built to this.',
};

/** How to run it: the second sentence before the run. */
const HOW: Partial<Record<SessionType, string>> = {
  easy: 'Keep it conversational; slower is fine.',
  recovery: 'Keep the effort very low from start to finish.',
  long: 'Start slower than feels necessary and keep the effort even.',
  tempo: 'Run the reps controlled, not flat out, and keep the recoveries easy.',
  intervals: 'Run the reps evenly and jog the recoveries.',
  race: 'Start controlled and settle into your pace before you push.',
};

/** The Plan card's one line: short enough for a phone's week row without being cut. */
const COMPACT: Partial<Record<SessionType, string>> = {
  easy: 'Conversational pace; slower is fine.',
  recovery: 'Very easy: just loosen up.',
  long: 'Start slow, keep the effort even.',
  tempo: 'Controlled threshold, not flat out.',
  intervals: 'Even reps, easy jogs between.',
  race: 'Start controlled, then settle in.',
};

/** The sessions a week card carries a note for when they are still to come (today's carries one whatever it is). */
export const KEY_SESSIONS: SessionType[] = ['tempo', 'intervals', 'long', 'race'];

/** The race is close enough that the note says so (two weeks). */
const RACE_NEAR_DAYS = 14;

const nearRace = (ctx: NoteContext): ctx is NoteContext & { daysToRace: number } =>
  ctx.daysToRace != null && ctx.daysToRace > 0 && ctx.daysToRace <= RACE_NEAR_DAYS;

const raceWords = (ctx: NoteContext & { daysToRace: number }): string =>
  `${ctx.raceName || 'Your race'} is ${ctx.daysToRace === 1 ? 'tomorrow' : `${ctx.daysToRace} days away`}`;

/** The plan around today: its phase and the race, from the one plan object (planModel), or nothing. */
export function noteContext(plan: PlanSummary | null | undefined, today: string): NoteContext {
  if (!plan) return {};
  const model = planModel(plan, today);
  const phase = model.currentWeek > 0 ? phaseOfWeek(model, model.currentWeek)?.name ?? null : null;
  const days = plan.raceDate ? daysBetween(today, plan.raceDate) : null;
  return { phase, raceName: plan.name, daysToRace: days != null && days >= 0 ? days : null };
}

/** Before the run: what it's for and how to run it, with the race's nearness or the taper when they change the advice. */
export function beforeText(type: SessionType, ctx: NoteContext = {}): string | null {
  const purpose = PURPOSE[type];
  if (!purpose) return null;
  if (type === 'race') return `${purpose} ${HOW.race}`;
  if (nearRace(ctx)) return `${purpose} ${raceWords(ctx)}, so keep it controlled and save your legs.`;
  if (ctx.phase === 'Taper') return `${purpose} In the taper, keep the effort honest but don't add anything extra.`;
  return `${purpose} ${HOW[type]}`;
}

/**
 * The coach's take on a run, in the server's words (garmin_mcp/run_take.py, Dec 28; the web app draws the same ones):
 * what it showed that its verdict and numbers don't already say, then what to do about it. Null when the server had
 * nothing worth saying: no line is better than a filler one. Drawn inside the Done today card and at the top of the
 * run's page.
 */
export const afterText = (d: RunDetail): string | null => d.take ?? null;

/**
 * Today's note. Before the run: its purpose and how to run it. Once it's done: the coach's take, or nothing while it
 * is read back or when there is nothing to say. Null for a session type with no words (strength, other).
 */
export function coachNote(type: SessionType | null | undefined, ctx: NoteContext = {}, run?: RunDetail | null, done = false): CoachNote | null {
  if (run || done) {
    const after = run ? afterText(run) : null;
    return after ? { when: 'after', text: after } : null;
  }
  const before = type ? beforeText(type, ctx) : null;
  return before ? { when: 'before', text: before } : null;
}

/**
 * The Plan card's one line, for today's session and the key sessions still to come (never one that
 * is done, a rest day, or an easy day after today). The race's nearness takes the line when it applies.
 */
export function compactNote(s: { type: SessionType; date: string; done: boolean }, today: string, ctx: NoteContext = {}): string | null {
  if (s.done || s.type === 'rest' || s.date < today) return null;
  if (s.date !== today && !KEY_SESSIONS.includes(s.type)) return null;
  const line = COMPACT[s.type];
  if (!line) return null;
  if (s.type !== 'race' && ctx.daysToRace != null) {
    const days = ctx.daysToRace - daysBetween(today, s.date);
    if (days > 0 && days <= RACE_NEAR_DAYS) return `Race in ${days} ${days === 1 ? 'day' : 'days'}: keep it controlled.`;
  }
  return line;
}
