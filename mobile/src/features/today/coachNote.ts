// The coach note for a session (owner's list, item 13): one or two plain sentences on Today, and
// one short line on the Plan tab's week cards for today and the key sessions to come. Pure: the
// words come from the session's type, the plan around it (its phase, how near the race is) and,
// after the run, the server's own analysis of it (features/run/model.ts). Nothing is worked out
// that the data doesn't hold: every number in a note is one the server sent, as it sent it, and
// with no analysis to read the note is the session's purpose alone. No model call, no network.
import { daysBetween } from '../../data/today';
import { planModel, phaseOfWeek } from '../plan/planModel';
import type { PlanSummary } from '../plan/summary';
import { chipType, runStatus, type RunDetail } from '../run/model';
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

/** What a run like this does, after it: the take's second sentence (said differently from PURPOSE, which a
 * trend headline like "Easy running is getting quicker." would otherwise repeat). */
const AFTER: Partial<Record<SessionType, string>> = {
  easy: 'Runs like this build your aerobic base without adding fatigue.',
  recovery: 'Runs like this help you absorb the harder days.',
  long: 'Long runs like this build the endurance you need on race day.',
  tempo: 'Threshold work like this raises the pace you can hold for a long time.',
  intervals: 'Reps like these keep your speed sharp while the volume builds.',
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

/** "Keep the next few days easy: a day off, then short relaxed runs." from the server's recovery note (or a race story's first sentence). */
const firstSentence = (text?: string): string | null => /^.*?[.?](?=\s|$)/.exec(text ?? '')?.[0] ?? null;

/** What the run showed beyond its distance and pace (which the Done today card and the run's own stats already
 * show): one sentence from the server's own analysis, or null when it holds nothing more. */
function whatItShowed(d: RunDetail): string | null {
  const reps = (d.planned_and_run ?? []).filter((r) => !r.compact && r.target && (r.kind === 'interval' || r.kind === 'strides'));
  // A race: how it unfolded, in the server's words (its headline is already the run's verdict).
  if (d.race) return firstSentence(d.race.story?.text) || d.verdict || null;
  const stepped = reps.length >= 2 && d.view !== 'plain';
  if (stepped && d.completion?.status === 'partial') return `You ran ${d.completion.reps_done} of ${d.completion.reps_planned} reps.`;
  // A rep off its target: how many held, and the first that didn't, in the server's words.
  const run = reps.filter((r) => r.pace);
  const off = run.filter((r) => r.soft);
  if (stepped && off.length) {
    return `${run.length - off.length} of ${reps.length} reps on target${off[0].miss_text ? `; ${off[0].label.toLowerCase()} was ${off[0].miss_text}` : ''}.`;
  }
  // An easy run against the runner's recent easy runs: the server's own headline for it.
  if (d.view === 'easy' && d.easy_trend?.head) return d.easy_trend.head;
  // Against the last session of the same kind, when the server added no caveat: its own words after the numbers.
  if (d.compare?.text && !d.compare.note && d.compare.day_text) {
    const said = d.compare.text.split(': ').pop()?.trim();
    if (said && said !== d.compare.text) return `${said[0].toUpperCase()}${said.slice(1)} than on ${d.compare.day_text}.`;
  }
  if (stepped) {
    const told = d.insights?.find((i) => i.tone === 'note') ?? d.insights?.[0];
    if (told?.text) return told.text;
    return d.verdict || null;
  }
  const hr = statOf(d, (l) => l.startsWith('bpm') && /avg/.test(l));
  const bpm = hr ? Number(hr.v) : NaN;
  if (!hr || !Number.isFinite(bpm)) return null;
  const range = rangeOf(hr.plan);
  if (range && /easy/.test(hr.plan ?? '')) {
    if (bpm > range.hi) return `Heart rate averaged ${hr.v}, a little above your easy range of ${range.text}.`;
    if (bpm >= range.lo) return `Heart rate stayed inside your easy range of ${range.text}.`;
  }
  return `Heart rate averaged ${hr.v}.`;
}

/**
 * The coach's take on a run (Dec 18): what it showed that the run's own numbers don't already say, then what it
 * means for the plan (a rep off its target or a session cut short doesn't change it), else what the session is
 * for. Drawn inside the Done today card and at the top of the run's page, the same words in both. Null when the
 * analysis holds nothing to say. Every number in it is one the server sent, as it sent it.
 */
export function afterText(d: RunDetail): string | null {
  const showed = whatItShowed(d);
  const type = chipType(d);
  const meaning = d.race ? firstSentence(d.race.recovery?.text)
    : runStatus(d)?.tone === 'warn' || d.completion?.status === 'partial' ? 'One session doesn’t change the plan.'
    : AFTER[type] ?? null;
  const text = [showed, meaning].filter(Boolean).join(' ');
  return showed ? text : null;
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
