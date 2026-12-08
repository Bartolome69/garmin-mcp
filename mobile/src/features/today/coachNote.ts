// The coach note for a session (owner's list, item 13): one or two plain sentences on Today, and
// one short line on the Plan tab's week cards for today and the key sessions to come. Pure: the
// words come from the session's type, the plan around it (its phase, how near the race is) and,
// after the run, the server's own analysis of it (features/run/model.ts). Nothing is worked out
// that the data doesn't hold: every number in a note is one the server sent, as it sent it, and
// with no analysis to read the note is the session's purpose alone. No model call, no network.
import { daysBetween } from '../../data/today';
import { planModel, phaseOfWeek } from '../plan/planModel';
import type { PlanSummary } from '../plan/summary';
import { runStatus, type RunDetail } from '../run/model';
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

/** "3:45–3:55" from "3:45–3:55 planned" or "120–145 easy range": the range the server wrote, without its word. */
const rangeOf = (plan?: string): { text: string; lo: number; hi: number } | null => {
  const m = /(\d+(?::\d\d)?)\s*[–—-]\s*(\d+(?::\d\d)?)/.exec(plan ?? '');
  if (!m) return null;
  const n = (s: string) => (s.includes(':') ? Number(s.split(':')[0]) * 60 + Number(s.split(':')[1]) : Number(s));
  return { text: `${m[1]}–${m[2]}`, lo: n(m[1]), hi: n(m[2]) };
};

const statOf = (d: RunDetail, test: (label: string) => boolean) => d.stats.find((s) => test(s.l));

/** The run against its target, from the server's analysis: one sentence, or null when it doesn't hold enough to say. */
function howItWent(d: RunDetail): string | null {
  const unit = d.pace_unit ?? '/km';
  const reps = (d.planned_and_run ?? []).filter((r) => !r.compact && r.target && (r.kind === 'interval' || r.kind === 'strides'));
  if (reps.length >= 2 && d.view !== 'plain') {
    const run = reps.filter((r) => r.pace);
    if (d.completion?.status === 'partial') return `You ran ${d.completion.reps_done} of ${d.completion.reps_planned} reps.`;
    const off = run.filter((r) => r.soft);
    const avg = statOf(d, (l) => /reps/.test(l) && l.includes('/'));
    const band = rangeOf(avg?.plan);
    if (!off.length && run.length === reps.length) {
      return `All ${reps.length} reps on target${avg ? `, averaging ${avg.v} ${unit}${band ? ` against ${band.text}` : ''}` : ''}.`;
    }
    const first = off[0];
    return `${run.length - off.length} of ${reps.length} reps on target${first?.miss_text ? `; ${first.label.toLowerCase()} was ${first.miss_text}` : ''}.`;
  }
  // The distance as the server wrote it ("8.0"), else its number.
  const dist = d.unit ?? 'km';  // already in the runner's unit
  const kmStat = statOf(d, (l) => l === dist)?.v;
  const km = kmStat ? `${kmStat} ${dist}` : d.km != null ? `${d.km} ${dist}` : null;
  const pace = statOf(d, (l) => l.startsWith('/') && /avg/.test(l));
  const hr = statOf(d, (l) => l.startsWith('bpm') && /avg/.test(l));
  if (km && pace) {
    const range = rangeOf(hr?.plan);
    const bpm = hr ? Number(hr.v) : NaN;
    let hrWords = '';
    if (hr && Number.isFinite(bpm)) {
      hrWords = `, heart rate ${hr.v} on average`;
      if (range && /easy/.test(hr.plan ?? '')) {
        hrWords += bpm > range.hi ? `, a little above your easy range of ${range.text}` : bpm >= range.lo ? ', inside your easy range' : '';
      }
    }
    return `${km} at ${pace.v} ${unit}${hrWords}.`;
  }
  const time = statOf(d, (l) => l === 'time');
  return km && time ? `${km} in ${time.v}.` : null;
}

/**
 * After the run: how it went, and with a rep off its target a word that the plan stands. Null when the
 * analysis holds nothing to say. (What's next is Today's own session card, right under the note.)
 */
export function afterText(d: RunDetail): string | null {
  const went = howItWent(d);
  if (!went) return null;
  return runStatus(d)?.tone === 'warn' ? `${went} One session doesn’t change the plan.` : went;
}

/**
 * Today's note. With today's run read back (matched to the session): how it went. Before it, or when
 * the analysis says too little: the purpose and how to run it, and with the run done but unread, the
 * purpose alone. Null for a session type with no words (strength, other).
 */
export function coachNote(type: SessionType | null | undefined, ctx: NoteContext = {}, run?: RunDetail | null, done = false): CoachNote | null {
  if (run) {
    const after = afterText(run);
    if (after) return { when: 'after', text: after };
  }
  if (!type) return null;
  if (done) {
    const purpose = PURPOSE[type];
    return purpose ? { when: 'after', text: purpose } : null;
  }
  const before = beforeText(type, ctx);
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
