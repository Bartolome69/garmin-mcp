// A stand-in Coach for development builds and tests: the pilot's API shape, scripted.
// Its replies are the design's persona, and every number in them is one the persona's
// fixtures already hold (Today's readiness, Wednesday's run, the plan), so the dev
// build shows what the server's Coach would: numbers from the data, observations only.
// Replies are words only (no charts). A reply leads with the reason (what the data shows)
// and, where there is a decision, ends with the choice; none opens with "Your call"
// (milestone 14; the server's prompts say the same).
import { ApiError, Offline } from '../../api/client';
import { localToday } from '../../data/today';
import { addDays, dayDate, DAYS, parseDate, shortDate, weekday } from '../../domain/format';
import { defaultEfforts, type Efforts } from '../../domain/paces';
import { received, type WorkoutV1 } from '../../domain/workout';
import { setLength, setReps, template, toWorkout } from '../builder/editor';
import { planModel, spoken, weekLabel } from '../plan/planModel';
import { SAMPLE_READINESS } from '../sample/readiness';
import { sampleProposal } from '../sample/proposals';
import { sampleRace } from '../sample/race';
import { rawRuns, sampleRunOf } from '../sample/runs';
import { sampleToday } from '../sample/today';
import type { SessionType } from '../today/model';
import { outWords, spent, type Allowance } from './allowance';
import { CoachDayUsed, type CoachApi, type KnownAnswer, type KnownLine, type PlanKnown, type ReplyFeedback, type SendBody, type ThreadAnswer } from './api';
import { MAX_CHARS, MAX_LINES, oneLine, personaKnown, type MemoryKind } from './memory';
import type { FeelLevel, Followup, RunFeel, ServerMessage } from './model';
import { ERROR_WORDS, type CoachEvent } from './sse';

const SESSION_WORDS: Partial<Record<SessionType, string>> = { tempo: 'tempo', intervals: 'intervals', long: 'long run', easy: 'easy run', recovery: 'recovery run', race: 'race' };

/**
 * The chips the stand-in Coach starts a thread with, for the day it is: the decision in lower case
 * ("Why back off?"), and a chip that names today's session, if there is one.
 */
export function starters(today = localToday()): string[] {
  const type = sampleToday(today, false).session?.type;
  const word = type ? SESSION_WORDS[type] : undefined;
  return [`Why ${(SAMPLE_READINESS.word ?? 'back off').toLowerCase()}?`, 'How’s my week?', ...(word ? [`Should I still do the ${word}?`] : []), 'Make it easier'];
}

const hrv = SAMPLE_READINESS.signals.find((s) => s.key === 'hrv')!.sheet;
const last7 = hrv.series.slice(-7) as number[];
const band = hrv.band!;

// The intervals run's laps and series hold no dates, so the engine's own copy serves for the reply's numbers.
const run = Object.values(rawRuns()).find((r) => r.type === 'intervals')!;
const reps = run.laps.filter((l) => l.kind === 'work');
const peaks = reps.map((l) => Math.max(...run.series.km.map((k, i) => (k >= l.fromKm && k <= l.toKm ? run.series.hr[i] ?? 0 : 0))));

/** The three days from tomorrow, as a runner says them: "1 to 3 Dec", or "30 Nov to 2 Dec" across a month end. */
export function travelWords(today: string): string {
  const from = addDays(today, 1), to = addDays(today, 3);
  return parseDate(from).m === parseDate(to).m ? `${parseDate(from).d} to ${shortDate(to)}` : `${shortDate(from)} to ${shortDate(to)}`;
}

/** How the readiness reply ends: the choice, after the reasons, naming the session that is actually planned today. */
export function readinessChoice(today = localToday()): string {
  const type = sampleToday(today, false).session?.type;
  const word = type ? SESSION_WORDS[type] : undefined;
  if (!type || !word) return 'Nothing is planned today, so rest is the plan.';
  return type === 'tempo' || type === 'intervals' || type === 'race' ? `Keep the ${word} or make today easier.` : `Keep the ${word} or rest today.`;
}

type Pending = { tool: string; text: string; request?: { kind: 'easier' }; workout?: WorkoutV1; date?: string };
/** kind: what kind of reply it is, for its follow-up chips (garmin_mcp/coach_followups.py's reply kinds). */
type Script = { tools: [string, string][]; text: string; pending?: Pending; memory?: { kind: string; text: string }; kind?: ReplyKind;
  /** A quick reschedule made straight away (Dec 22): what moved. */
  made?: string };
type ReplyKind = 'run_review' | 'weekly_review' | 'proposed_change' | 'readiness' | 'plan' | 'other';

/** The chips' fixed words, as the server sends them in English (coach_followups.TEXTS). */
export const FOLLOWUP_WORDS: Record<string, string> = {
  tomorrow: 'What should I do tomorrow?',
  compare_week: 'Compare with last week',
  adjust_week: 'Adjust this week',
  next_key: 'What’s my next key session?',
  why_change: 'Why this change?',
  ready_today: 'Am I ready for a hard session?',
  review_week: 'Review my week',
};
const BY_REPLY: Record<ReplyKind, string[]> = {
  run_review: ['tomorrow', 'next_key', 'compare_week'],
  weekly_review: ['next_key', 'adjust_week', 'tomorrow'],
  proposed_change: ['why_change', 'tomorrow'],
  readiness: ['tomorrow', 'adjust_week', 'next_key'],
  plan: ['tomorrow', 'next_key', 'adjust_week'],
  other: ['tomorrow', 'compare_week'],
};
/** The server's rule (coach_followups.choose + for_day): at most 3, never the chip just tapped; Review my week last on a Sunday or Monday. */
export function followupsFor(kind: ReplyKind, tapped: string | undefined, today = localToday()): Followup[] {
  let kinds = BY_REPLY[kind].filter((k) => k !== tapped);
  if ([6, 0].includes(weekday(today)) && kind !== 'weekly_review') kinds = [...kinds.slice(0, 2), 'review_week'];
  return kinds.slice(0, 3).map((k) => ({ kind: k, text: FOLLOWUP_WORDS[k] }));
}

/** The workout the stand-in Coach builds: daash.workout.v1 as Garmin would receive it, 3 × 2 km at threshold. */
export function coachWorkout(found: Efforts = defaultEfforts()): WorkoutV1 {
  const state = setLength(setReps(template('intervals'), 3), 'rep', { by: 'distance', metres: 2000 });
  return received(toWorkout(state, found));
}

const last = peaks.length - 1;
/** The persona's replies, chosen by what's asked. */
export function scriptFor(body: SendBody, found: Efforts = defaultEfforts()): Script {
  const t = body.text.toLowerCase();
  if (body.followup === 'review_week' || /^review my week$/.test(t.trim())) {
    const day = sampleToday(localToday(), false);
    return { tools: [], kind: 'weekly_review',
      text: `You ran ${day.week.doneKm} of ${day.week.plannedKm} km planned. The key sessions went as planned, and your HRV sat under its usual range on two nights, so the easy days were the right call. Next week keeps the same shape. The plan stands.` };
  }
  // Asked to keep something, or about a target: that, whatever the question was opened from.
  if (/\b(remember|keep in mind|save that)\b/.test(t)) {
    const line = 'Half marathon pace agreed: 4:00 to 4:05 per km';
    return { tools: [],
      text: 'That’s worth keeping for every answer. I’ve proposed saving it to what I know about you; it waits for your Save.',
      pending: { tool: 'update_coach_notes', text: `Save to what the coach knows: “${line}”` } };
  }
  if (/\btarget\b/.test(t)) {
    const race = sampleRace(localToday());
    return { tools: [['get_plan', 'Reading your plan']],
      text: `Your recent tempo runs back a faster finish than the plan’s ${race.target}. I’ve proposed 3:10 to 3:15 as your target; it waits for your Save.`,
      pending: { tool: 'set_race_target', text: `Set your target for ${race.name} (${shortDate(race.date)}) to 3:10 to 3:15. It replaces ${race.target}.` } };
  }
  if (body.context?.kind === 'run' || /\brep\b|wednesday|run club/.test(t)) {
    return { tools: [['get_activity_details', 'Looking at the run']],
      kind: 'run_review',
      text: `Rep pace averaged 4:01. Your peak heart rate on ${reps[last].label.toLowerCase()} was ${peaks[last]}, ${peaks[last] - peaks[last - 1]} bpm above ${reps[last - 1].label.toLowerCase()}.` };
  }
  if (/\bswap\b/.test(t)) {
    return { tools: [['get_plan', 'Reading your plan']], text: 'Swapped. Two easy days still sit before the long run.',
      made: 'Moved “Tempo” from Tuesday to Thursday\nMoved “Easy 8 km” from Thursday to Tuesday' };
  }
  if (/easier|make it/.test(t)) {
    // The change the sample plan would make today, so the reply says what the confirm will list.
    const change = (() => { try { return sampleProposal({ kind: 'easier' }, false, localToday()); } catch { return null; } })();
    const op = change?.ops[0];
    if (!op?.after) {
      return { tools: [['get_plan', 'Reading your plan']], text: 'Nothing hard is planned today, so there is nothing to make easier.' };
    }
    return { tools: [['get_plan', 'Reading your plan']],
      text: `I’ve proposed making today easier: ${op.what} becomes ${op.after.title}. It’s waiting for your confirm.`,
      pending: { tool: 'easier', text: `Make today easier: ${op.what} becomes ${op.after.title}.`, request: { kind: 'easier' } } };
  }
  if (/\b(make|build|create)\b.*\b(workout|session)\b|\bworkout\b/.test(t)) {
    const workout = coachWorkout(found);
    return { tools: [['get_plan', 'Reading your plan']],
      text: 'Threshold is the next step in your block, so I’ve built 3 × 2 km at threshold with 2 min jog between. Review the steps, change anything, then send it or leave it.',
      pending: { tool: 'create_workout', text: `Add ${workout.name} to your plan.`, workout, date: addDays(localToday(), 1) } };
  }
  if (/travel/.test(t)) {
    const days = travelWords(localToday());
    return { tools: [], memory: { kind: 'travel', text: `Travelling ${days}` },
      text: `Saved to memory: travelling ${days}. The plan for those days stays as it is until you ask to change it.` };
  }
  if (/back off|tempo|why|hrv|sleep|still do/.test(t) || body.context?.kind === 'readiness') {
    return { tools: [['get_readiness', 'Checking readiness'], ['get_sleep_data', 'Checking sleep']], kind: 'readiness',
      text: `HRV has been under your range of ${band[0]}–${band[1]} ms for two nights: ${last7.slice(-2).join(' and ')} ms. Sleep was 4:45, 2h under your usual. ${readinessChoice()}` };
  }
  const day = sampleToday(localToday(), false);
  // Where in the plan this is, said from the plan model (the same words as the Week tab, Block and Today).
  const model = day.plan ? planModel(day.plan) : null;
  const where = model && model.currentWeek > 0 ? `${spoken(weekLabel(model, model.currentWeek))}. ` : '';
  return { tools: [['get_plan', 'Reading your plan']], kind: 'plan',
    text: `${where}This week you’ve run ${day.week.doneKm} of ${day.week.plannedKm} km planned. ${day.session ? `Today is ${day.session.title}.` : 'Today is a rest day.'}` };
}

export type FakeCoachOptions = {
  /** The thread the server starts with. */
  messages?: ServerMessage[];
  starters?: string[];
  /**
   * What the next sends do, in order: 'offline' (never reached Daash), 'error' (the stream's
   * error event), 'drop' (the server stored the question and began the reply, then the connection dropped).
   */
  failures?: Failure[];
  /** Hold every reply after its first words until release(): to see a reply streaming. */
  hold?: boolean;
  /** No answer at all for the thread (offline on open). */
  offlineThread?: boolean;
  /** The paces the Coach builds workouts with: the runner's, as the server would. Default: a 10K of 45:00. */
  efforts?: Efforts;
  /** What the coach knows at the start (You's list). */
  known?: KnownLine[];
  /** The memory routes don't answer (offline): You's list shows its failure, and nothing moves up. */
  memoryOffline?: boolean;
  /** Follow-up chips under each reply, and "How did that feel?" under a run's, as the server sends them (Dec 18). Off: none. */
  followups?: boolean;
  /** Today's messages, counted down as they're sent; with none left a send is refused. Absent: no count. */
  allowance?: Allowance | null;
};

/** Midday of a calendar day on the device's own clock, in seconds. */
const noonOf = (iso: string) => { const { y, m, d } = parseDate(iso); return Math.floor(new Date(y, m - 1, d, 12).getTime() / 1000); };

/** What the sample's coach knows: the persona's lines by kind, and one the coach saved (no kind). Synthetic. */
export const sampleKnown = (): KnownLine[] => [
  ...personaKnown(),
  { id: 'k2', text: 'Left calf gets tight after back-to-back hard days', kind: null,
    // Five weeks old on the device's own calendar: asked about on the list.
    savedAt: noonOf(addDays(localToday(), -35)), check: true },
];

type Failure = 'offline' | 'error' | 'drop';

export class FakeCoach implements CoachApi {
  messages: ServerMessage[];
  starters: string[];
  sent: SendBody[] = [];
  decisions: [string, string][] = [];
  /** The next undos are refused, as when Garmin doesn't answer. */
  undoFails = false;
  feedbacks: [string, string][] = [];
  /** What a runner gave for a thumbs-down: [reply id, the chip and/or the words]. Empty when they gave none. */
  reasons: [string, ReplyFeedback][] = [];
  /** What the coach knows (You), and the proposals saved from their card. */
  known: KnownLine[];
  kept: string[] = [];
  memoryOffline: boolean;
  /** Every line sent to /memory/add: [text, kind, moved]. */
  added: [string, MemoryKind | null, boolean][] = [];
  /** How runs felt (Dec 18), by run, and every save: [run, level, note, where]. */
  feels = new Map<string, RunFeel>();
  feelSaves: [string, FeelLevel, string, 'run' | 'coach'][] = [];
  allowance: Allowance | null;
  private followups: boolean;
  private failures: Failure[];
  private nextId: number;
  private hold: boolean;
  private releases: (() => void)[] = [];
  offlineThread: boolean;
  private found: Efforts;

  constructor(o: FakeCoachOptions = {}) {
    this.messages = [...(o.messages ?? [])];
    this.starters = o.starters ?? starters();
    this.failures = [...(o.failures ?? [])];
    this.hold = !!o.hold;
    this.offlineThread = !!o.offlineThread;
    this.found = o.efforts ?? defaultEfforts();
    this.known = [...(o.known ?? [])];
    this.memoryOffline = !!o.memoryOffline;
    this.followups = !!o.followups;
    this.allowance = o.allowance ?? null;
    this.nextId = 100 + this.messages.length;
  }

  /** Lets held replies finish. */
  release(): void { const r = this.releases; this.releases = []; r.forEach((f) => f()); }

  async thread(): Promise<ThreadAnswer> {
    if (this.offlineThread) throw new Offline();
    return { messages: this.messages.map((m) => ({ ...m })), starters: this.starters, allowance: this.allowance };
  }

  async send(body: SendBody, onEvent: (e: CoachEvent) => void): Promise<void> {
    this.sent.push(body);
    const failure = this.failures.shift();
    if (failure === 'offline') throw new Offline();
    if (this.allowance && !this.allowance.left) throw new CoachDayUsed(outWords(this.allowance), this.allowance);
    this.allowance = spent(this.allowance);
    const s = scriptFor(body, this.found);
    const userId = String(this.nextId++);
    const id = String(this.nextId++);
    this.messages.push({ id: userId, role: 'user', text: body.text, status: 'sent' });
    onEvent({ type: 'start', userId, id });
    for (const [name, label] of s.tools) onEvent({ type: 'tool', name, label });
    if (failure === 'error') {
      onEvent({ type: 'delta', text: s.text.split('. ')[0] + '.' });
      this.messages.push({ id, role: 'assistant', text: s.text.split('. ')[0] + '.', status: 'partial' });
      onEvent({ type: 'error', code: 'provider', message: ERROR_WORDS.provider });
      return;
    }
    // The card sits under its reply in the thread, as on the server (the reply's row is made first).
    let made: ServerMessage | null = null;
    if (s.made) {
      const mid = String(this.nextId++);
      made = { id: mid, role: 'action', text: s.made, status: 'done', tool: 'change_several', direct: true, undo: true };
      onEvent({ type: 'made', id: mid, tool: 'change_several', text: s.made, status: 'running', undo: false, partial: false });
      onEvent({ type: 'made', id: mid, tool: 'change_several', text: s.made, status: 'done', undo: true, partial: false });
    }
    const words = s.text.split(' ');
    const half = Math.max(1, Math.floor(words.length / 2));
    onEvent({ type: 'delta', text: `${words.slice(0, half).join(' ')} ` });
    if (failure === 'drop') {
      this.messages.push({ id, role: 'assistant', text: words.slice(0, half).join(' '), status: 'partial' });
      throw new Offline();
    }
    if (this.hold) await new Promise<void>((r) => this.releases.push(r));
    onEvent({ type: 'delta', text: words.slice(half).join(' ') });
    if (s.memory) onEvent({ type: 'memory', id: `m${this.nextId++}`, ...s.memory });
    this.messages.push({ id, role: 'assistant', text: s.text, status: 'done' });
    if (made) this.messages.push(made);
    if (s.pending) {
      const pid = String(this.nextId++);
      const { workout = null, date = null, request = null } = s.pending;
      this.messages.push({ id: pid, role: 'action', text: s.pending.text, status: 'pending', tool: s.pending.tool, ...(workout ? { workout, date } : {}) });
      onEvent({ type: 'pending', id: pid, tool: s.pending.tool, text: s.pending.text, status: 'pending', proposal: null, request, workout, date });
    }
    if (!this.followups) { onEvent({ type: 'done', id, status: 'done' }); return; }
    const kind: ReplyKind = s.pending && s.pending.tool !== 'update_coach_notes' && s.pending.tool !== 'set_race_target' ? 'proposed_change' : s.kind ?? 'other';
    const runId = body.context?.kind === 'run' && body.context.id ? body.context.id : null;
    const feelFor = kind === 'run_review' && runId ? await this.getFeel(runId) : null;
    onEvent({ type: 'done', id, status: 'done', followups: followupsFor(kind, body.followup), feelFor });
  }

  async getFeel(activityId: string): Promise<RunFeel> {
    return this.feels.get(activityId) ?? { activity_id: activityId, level: null, note: null };
  }

  /** The server's checks (run_feel.py): one of the four levels, a note of at most 140 characters. */
  async saveFeel(activityId: string, level: FeelLevel, note: string, where: 'run' | 'coach'): Promise<RunFeel> {
    const words = note.trim().replace(/\s+/g, ' ');
    if (words.length > 140) throw new ApiError('Keep the note to 140 characters.', 400, false, 'too_long');
    this.feelSaves.push([activityId, level, words, where]);
    const kept = { activity_id: activityId, level, note: words || null };
    this.feels.set(activityId, kept);
    return kept;
  }

  async decide(id: string, decision: string) {
    this.decisions.push([id, decision]);
    const m = this.messages.find((x) => String(x.id) === id);
    if (decision === 'undo') {
      if (this.undoFails) throw new ApiError('Garmin didn’t take that. Try Undo again.', 502, false);
      if (m) Object.assign(m, { status: 'declined', undone: true, undo: false });
      return { status: 'declined', undone: true, undo: false, partial: false, message: 'Undone.' };
    }
    if (m) m.status = decision === 'applied' ? 'done' : 'declined';
    return decision === 'applied' ? { status: 'done', message: 'Sent from the app.' } : { status: 'declined', message: 'Cancelled. Nothing changed.' };
  }

  async feedback(id: string, value: 'up' | 'down', detail?: ReplyFeedback) {
    this.feedbacks.push([id, value]);
    if (detail && (detail.reason || detail.note)) this.reasons.push([id, detail]);
    const m = this.messages.find((x) => String(x.id) === id);
    if (m) m.feedback = value;
  }

  async knows(): Promise<KnownAnswer> {
    if (this.memoryOffline) throw new Offline();
    return { lines: this.known.map((l) => ({ ...l, kind: l.kind ?? null })), maxLines: MAX_LINES };
  }

  async forgetLine(id: string): Promise<KnownAnswer> {
    if (this.memoryOffline) throw new Offline();
    this.known = this.known.filter((l) => l.id !== id);
    return this.knows();
  }

  /** The server's checks (coach_memory.py): one line, at most 140 characters, no duplicate, at most 12. */
  async addLine(text: string, kind: MemoryKind | null, moved = false): Promise<KnownAnswer> {
    if (this.memoryOffline) throw new Offline();
    const said = oneLine(text);
    const refuse = (code: string, words: string, status = 400) => { throw new ApiError(words, status, false, code); };
    if (!said) refuse('empty', 'Say what to remember, in one short line.');
    if (said.length > MAX_CHARS) refuse('too_long', `Keep it to one line of at most ${MAX_CHARS} characters (this is ${said.length}). Shorten it and try again.`);
    if (this.known.some((l) => l.text.toLowerCase() === said.toLowerCase())) refuse('duplicate', 'That line is already kept.', 409);
    if (this.known.length >= MAX_LINES) refuse('full', `The coach already keeps ${MAX_LINES} lines, the most it keeps. Forget or change one first.`, 409);
    this.added.push([said, kind, moved]);
    this.known.push({ id: `k${this.nextId++}`, text: said, kind });
    return this.knows();
  }

  async changeLine(id: string, text: string, kind: MemoryKind | null): Promise<KnownAnswer> {
    if (this.memoryOffline) throw new Offline();
    const said = oneLine(text);
    const refuse = (code: string, words: string, status = 400) => { throw new ApiError(words, status, false, code); };
    if (!said) refuse('empty', 'Say what to remember, in one short line.');
    if (!this.known.some((l) => l.id === id)) refuse('missing', 'That line isn’t there any more.', 404);
    if (this.known.some((l) => l.id !== id && l.text.toLowerCase() === said.toLowerCase())) refuse('duplicate', 'That line is already kept.', 409);
    this.known = this.known.map((l) => (l.id === id ? { ...l, text: said, kind: kind ?? l.kind, savedAt: noonOf(localToday()), check: undefined } : l));
    return this.knows();
  }

  /** The sample plan's own facts, or what a test gives. */
  planFacts: PlanKnown | null = null;
  async planKnows(): Promise<PlanKnown> {
    if (this.memoryOffline) throw new Offline();
    const race = sampleRace(localToday());
    return this.planFacts ?? { failed: false, rows: [
      { key: 'goal', label: 'Goal', text: `${race.name}, ${dayDate(race.date)}, target ${race.target}` },
      { key: 'days', label: 'Running days', text: 'Tue, Wed, Thu, Sat and Sun' }] };
  }

  async clearLines(): Promise<KnownAnswer> {
    if (this.memoryOffline) throw new Offline();
    this.known = [];
    return this.knows();
  }

  async keep(id: string) {
    const m = this.messages.find((x) => String(x.id) === id);
    if (!m || m.status !== 'pending') return { status: 'failed', message: 'That change isn’t there.' };
    this.kept.push(id);
    m.status = 'done';
    const said = /“(.+)”/.exec(m.text)?.[1];
    if (m.tool === 'update_coach_notes' && said) this.known.push({ id: `k${this.nextId++}`, text: said, kind: null });
    return { status: 'done', message: 'Done, and I checked it.' };
  }
}

/** The persona's thread in a development build: one exchange about Wednesday's run, two days ago. */
export function devThread(now: number): ServerMessage[] {
  const at = Math.floor(now / 1000) - 2 * 86_400;
  const ran = sampleRunOf(localToday(), 'intervals');
  const q: SendBody = { text: 'Why did rep 6 feel so much harder?',
    context: { kind: 'run', id: ran?.id ?? '', label: ran ? `About · ${DAYS[weekday(ran.date)]} ${parseDate(ran.date).d} · 6 × 800 m` : 'About · 6 × 800 m' } };
  const s = scriptFor(q);
  return [
    { id: 1, role: 'user', text: q.text, status: 'sent', at, context: q.context },
    { id: 2, role: 'assistant', text: s.text, status: 'done', at: at + 20, sources: ['Run · Garmin'] },
  ];
}
