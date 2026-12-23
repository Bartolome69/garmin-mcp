// The Coach's thread (build prompt, sections 5.10 and 16): one continuous
// conversation, no "New chat". Messages from Today, a run or a session carry a
// context tag and land in the same thread; older days collapse; replies carry
// source chips. Plan changes are proposals that open the shared diff and the
// watch confirm. Pure: no React, no network, no clock of its own.
import { guardKinds, type GuardKind } from '../../domain/replyGuard';
import { DAYS, parseDate, weekday } from '../../domain/format';
import type { WorkoutV1 } from '../../domain/workout';
import type { Proposal } from '../watch/model';
import type { ProposalRequest } from '../watch/proposals';

export type Role = 'user' | 'assistant' | 'action' | 'memory' | 'handoff';
export type MessageStatus =
  | 'sending' | 'sent' | 'not_sent'                         // the runner's message
  | 'streaming' | 'done' | 'partial' | 'failed'             // a reply
  | 'pending' | 'running' | 'declined' | 'expired'          // a proposed change (done/failed too)
  | 'shown';                                                // a handoff's buttons

export type ContextKind = 'today' | 'readiness' | 'run' | 'session' | 'proposal';
/** Where a question was asked from: "About · Wed 25 · 6 × 800 m", "From Today · Back off". */
export type ContextTag = { kind: ContextKind; id: string | null; label: string };
/** A plain link under a reply ("See the run on Tue 1 Dec"): opens Run detail or Session detail. Never a card. */
export type CoachLink = { kind: 'run' | 'session'; id: string; label: string };

export type CoachMessage = {
  id: string;
  role: Role;
  text: string;
  status: MessageStatus;
  /**
   * When it was written (ms). null: not known. The pilot sends no time, so a message
   * this phone didn't write or see written has none; it collapses into "Earlier" and
   * never counts toward today's limit (never "now", which would put a whole web thread
   * under Today and use up the free messages on first open).
   */
  at: number | null;
  context?: ContextTag | null;
  sources?: string[];
  /** Links under a reply: what the server sent, else (withLinks) the run or session its question was asked about. */
  links?: CoachLink[];
  feedback?: 'up' | 'down' | null;
  /** A proposed change: the tool the server stored, and how to open the shared diff. */
  tool?: string | null;
  proposal?: Proposal | null;
  request?: ProposalRequest | null;
  /** A workout the Coach proposed (create_workout): daash.workout.v1 as Garmin would receive it, and the day. The editor opens it; the app never reads the words. */
  workout?: WorkoutV1 | null;
  date?: string | null;
  /** The proposal the card staged on the phone, followed through the watch queue by its id. */
  proposalId?: string | null;
  /** A reply that failed or was cut off: what the server said, in words. */
  error?: string | null;
  /** While a reply is being written: what the Coach is reading ("Checking readiness"). */
  working?: string | null;
  /** The phone's second-line check on a finished reply (domain/replyGuard). */
  flags?: GuardKind[];
  /** "Saved to memory": the memory item it made. */
  memoryId?: string | null;
  /** A proposed change's days, before and after (Dec 8): session names, [] for a rest day. */
  diff?: DiffDays | null;
  /** Some of a list of changes were made and some weren't (Dec 22): the card's words say which. */
  partial?: boolean;
  /**
   * A quick reschedule the Coach made straight away (Dec 22): never a proposal, so no Review. undo: the server still
   * offers the way back; undone: it was taken (the status then reads declined, as an older app knows it).
   */
  direct?: boolean;
  undo?: boolean;
  undone?: boolean;
  /** A plan Coach doesn't build (Dec 8, role handoff): its two buttons. */
  handoff?: Handoff | null;
  /**
   * Follow-up chips (Dec 18): up to three, chosen by the server by rule from what the reply was (a run review, a
   * plan question, readiness, a proposed change). Fixed words in the runner's language, never the reply's. Drawn
   * only under the latest reply (latestChips), sent as an ordinary message tagged starter.
   */
  followups?: Followup[];
  /** A run review's run (Dec 18): "How did that feel?" under it, with what the runner already said. */
  feelFor?: RunFeel | null;
};

/** A follow-up chip: its kind (counted, never the words) and its words. */
export type Followup = { kind: string; text: string };

/** How a run felt, in the runner's words (Dec 18; garmin_mcp/run_feel.py). level null: nothing said yet. */
export type FeelLevel = 'easy' | 'ok' | 'hard' | 'very_hard';
export type RunFeel = { activity_id: number | string; level: FeelLevel | null; note: string | null };
export const FEEL_LEVELS: readonly { level: FeelLevel; label: string }[] = [
  { level: 'easy', label: 'Easy' },
  { level: 'ok', label: 'OK' },
  { level: 'hard', label: 'Hard' },
  { level: 'very_hard', label: 'Very hard' },
];
export const FEEL_NOTE_MAX = 140;

/** The reply that asks "Did this help?": the last one, finished and not rated yet, until the runner writes again. */
export function askingReply(rows: ThreadRow[]): string | null {
  for (let i = rows.length - 1; i >= 0; i--) {
    const r = rows[i];
    if (r.kind !== 'message') continue;
    if (r.m.role === 'user') return null;
    if (r.m.role === 'assistant' && !/^local:/.test(r.m.id)) return r.m.status === 'done' && !r.m.feedback ? r.m.id : null;
  }
  return null;
}

/**
 * The latest reply's chips, and where: only when the last thing in the thread is that finished reply (or a card
 * it proposed), so tapping one, or anything written after, takes them away.
 */
export function latestChips(messages: CoachMessage[]): { id: string; followups: Followup[]; feelFor: RunFeel | null } | null {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i];
    if (m.role === 'action' || m.role === 'memory' || m.role === 'handoff') continue;
    if (m.role !== 'assistant' || m.status !== 'done') return null;
    const followups = m.followups ?? [];
    const feelFor = m.feelFor ?? null;
    return followups.length || feelFor ? { id: m.id, followups, feelFor } : null;
  }
  return null;
}

/** The days a change touches, as the server worked them out from the plan: what's there now, and after. */
export type DiffDays = { date: string; label: string; before: string[]; after: string[] }[];

/**
 * A whole plan, a race build or a block (garmin_mcp/coach_scope.py): Coach answers in a sentence and hands it
 * on. primary opens the plan builder (prefilled when the message named the race or its day); secondary opens
 * Claude or ChatGPT when the runner has connected one, else the connect guide.
 */
export type Handoff = {
  reason: 'race' | 'block' | 'new_goal';
  has_plan: boolean;
  prefill: { dist?: string; km?: number; name?: string; date?: string; month?: string };
  primary: { target: 'plan_builder'; label: string; replace: boolean };
  secondary: { target: 'llm'; label: string; connected: boolean; assistant: string | null; url: string; note: string | null };
};
export type HandoffTarget = 'plan_builder' | 'llm';

/** Where Build it in Plan goes: the plan builder's goal step, with the race filled in as far as the message said. */
export function handoffRoute(h: Handoff): { pathname: '/onboarding/goal'; params: Record<string, string> } {
  const p = h.prefill ?? {};
  const params: Record<string, string> = { from: 'plan', coach: '1' };
  if (p.name) params.race_name = p.name;
  if (p.km) params.race_km = String(p.dist === 'marathon' ? 42.195 : p.dist === 'half' ? 21.0975 : p.km);
  if (p.date) params.race_date = p.date;
  return { pathname: '/onboarding/goal', params };
}

/** A message as the server's GET /app/api/chat sends it (chat_pilot._view), plus what the v1 adds. */
export type ServerMessage = {
  id: number | string;
  role: string;
  text: string;
  status: string;
  feedback?: 'up' | 'down';
  tool?: string;
  // TODO(server): the v1 thread adds these; the pilot sends none of them yet.
  at?: number;                   // seconds
  context?: ContextTag | null;
  sources?: string[];
  /** TODO(server): typed optional; the run or session a reply talks about, with the words of its link. */
  links?: CoachLink[];
  proposal?: Proposal | null;
  request?: ProposalRequest | null;
  workout?: WorkoutV1 | null;
  date?: string | null;
  diff?: DiffDays | null;
  partial?: boolean;
  direct?: boolean;
  undo?: boolean;
  undone?: boolean;
  handoff?: Handoff | null;
  /** Dec 18: only on the latest reply, while nothing was written after it. */
  followups?: Followup[];
  feel_for?: RunFeel | null;
};

const ROLES: Role[] = ['user', 'assistant', 'action', 'memory', 'handoff'];

/** The server's thread over what the phone has: the server's words and statuses win, the phone keeps what only it knows. */
export function mergeThread(local: CoachMessage[], server: ServerMessage[]): CoachMessage[] {
  const byId = new Map(local.map((m) => [m.id, m]));
  const fromServer = server.filter((s) => ROLES.includes(s.role as Role)).map((s): CoachMessage => {
    const id = String(s.id);
    const mine = byId.get(id);
    const role = s.role as Role;
    const text = s.text ?? '';
    return {
      ...mine,
      id, role, text,
      status: (s.status as MessageStatus) ?? 'done',
      at: s.at != null ? s.at * 1000 : mine?.at ?? null,
      feedback: s.feedback ?? mine?.feedback ?? null,
      tool: s.tool ?? mine?.tool ?? null,
      context: s.context ?? mine?.context ?? null,
      sources: s.sources ?? mine?.sources ?? [],
      links: s.links ?? mine?.links,
      proposal: s.proposal ?? mine?.proposal ?? null,
      request: s.request ?? mine?.request ?? null,
      workout: s.workout ?? mine?.workout ?? null,
      date: s.date ?? mine?.date ?? null,
      diff: s.diff ?? (s.status === 'pending' ? mine?.diff : null) ?? null,
      partial: s.partial === true,
      ...(s.direct ? { direct: true, undo: s.undo === true, undone: s.undone === true } : {}),
      handoff: s.handoff ?? mine?.handoff ?? null,
      // The server sends chips and the feel only for its latest reply: what it says now stands.
      followups: Array.isArray(s.followups) ? s.followups : [],
      feelFor: s.feel_for ?? null,
      working: null,
      // The phone's second-line check, on every reply it shows.
      flags: role === 'assistant' ? guardKinds(text) : undefined,
    };
  });
  const seen = new Set(fromServer.map((m) => m.id));
  // Kept from the phone: memory notes, and messages that never reached the server.
  const onlyHere = local.filter((m) => !seen.has(m.id) && (m.role === 'memory' || m.status === 'not_sent'));
  // The server's order stands (its messages may have no time); each phone-only message goes
  // before the first message written after it, else at the end.
  const out = [...fromServer];
  for (const m of onlyHere) {
    const j = m.at == null ? -1 : out.findIndex((x) => x.at != null && x.at > (m.at as number));
    if (j < 0) out.push(m);
    else out.splice(j, 0, m);
  }
  return out;
}

// -- retention, days, the collapsed past ------------------------------------------------

export const RETAIN_DAYS = 14;
const DAY_MS = 86_400_000;

/**
 * The phone keeps the last 14 days of the thread (build prompt, section 16's default); memory carries the rest.
 * A message with no time can't be judged here: it stays while the server still sends it (TODO(server): `at`).
 */
export function retain(messages: CoachMessage[], now: number, days = RETAIN_DAYS): CoachMessage[] {
  return messages.filter((m) => m.at == null || m.at >= now - days * DAY_MS);
}

/** Written before today, or at a time the phone doesn't know. */
const isEarlier = (m: CoachMessage, today: string) => m.at == null || dayOf(m.at) < today;

/** Local calendar day, as YYYY-MM-DD. */
export function dayOf(ms: number): string {
  const d = new Date(ms);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export const hhmm = (ms: number) => {
  const d = new Date(ms);
  return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
};

const dayWords = (ms: number) => { const iso = dayOf(ms); return `${DAYS[weekday(iso)]} ${parseDate(iso).d}`; };

export type ThreadRow =
  | { kind: 'earlier'; count: number; label: string }
  | { kind: 'day'; label: string }
  | { kind: 'message'; m: CoachMessage };

/**
 * The thread as drawn: days before today collapse into "Earlier · 14 messages since
 * Mon · Show"; today's (or every day's, once shown) open with a separator.
 */
export function threadRows(messages: CoachMessage[], now: number, showEarlier: boolean): ThreadRow[] {
  const today = dayOf(now);
  const earlier = messages.filter((m) => isEarlier(m, today));
  const rows: ThreadRow[] = [];
  if (earlier.length && !showEarlier) {
    const first = earlier.find((m) => m.at != null);
    // "since Mon" only when every earlier message has a time: an undated one may be older.
    const since = first?.at != null && earlier.every((m) => m.at != null) ? ` since ${DAYS[weekday(dayOf(first.at))]}` : '';
    rows.push({ kind: 'earlier', count: earlier.length, label: `Earlier · ${earlier.length} message${earlier.length === 1 ? '' : 's'}${since}` });
  }
  let day: string | null = null;
  for (const m of messages) {
    if (!showEarlier && isEarlier(m, today)) continue;
    const d = m.at == null ? '' : dayOf(m.at);
    if (d !== day) {
      day = d;
      rows.push({ kind: 'day', label: m.at == null ? 'Earlier' : `${d === today ? 'Today' : dayWords(m.at)} · ${hhmm(m.at)}` });
    }
    rows.push({ kind: 'message', m });
  }
  return rows;
}

// -- links under a reply -------------------------------------------------------------------

/** The link a question's tag stands for: a run or a session it was asked about, else none. */
export function linkFor(tag: ContextTag | null | undefined): CoachLink | null {
  if (!tag?.id || (tag.kind !== 'run' && tag.kind !== 'session')) return null;
  return { kind: tag.kind, id: tag.id, label: tag.kind === 'run' ? 'See the run' : 'See the session' };
}

/**
 * Each finished reply with its links: the server's own (CoachMessage.links) when it sent any, else one
 * derived from the question it answers (that question's run or session tag). A streaming reply has none yet.
 */
export function withLinks(messages: CoachMessage[]): CoachMessage[] {
  let asked: ContextTag | null = null;
  return messages.map((m) => {
    if (m.role === 'user') { asked = m.context ?? null; return m; }
    if (m.role !== 'assistant' || m.status === 'streaming') return m;
    if (m.links?.length) return m;
    const link = linkFor(asked);
    if (!link) return m;
    // The same message and link give back the same object, so a memoised row doesn't redraw while another reply streams.
    const key = `${link.kind}:${link.id}`;
    const hit = LINKED.get(m);
    if (hit?.key === key) return hit.out;
    const out = { ...m, links: [link] };
    LINKED.set(m, { key, out });
    return out;
  });
}
const LINKED = new WeakMap<CoachMessage, { key: string; out: CoachMessage }>();

// -- search and filter ----------------------------------------------------------------------

/** Messages whose words contain the query (any case), in order. */
export function searchThread(messages: CoachMessage[], query: string): CoachMessage[] {
  const q = query.trim().toLowerCase();
  if (!q) return messages;
  return messages.filter((m) => m.text.toLowerCase().includes(q));
}

export const tagKey = (t: ContextTag) => `${t.kind}:${t.id ?? t.label}`;

/** The runs and sessions questions were asked about, newest first, each once. */
export function tagsOf(messages: CoachMessage[]): ContextTag[] {
  const out = new Map<string, ContextTag>();
  for (const m of [...messages].reverse()) {
    if (m.context && (m.context.kind === 'run' || m.context.kind === 'session') && !out.has(tagKey(m.context))) out.set(tagKey(m.context), m.context);
  }
  return [...out.values()];
}

/** The exchanges about one run or session: each tagged question and what followed it, up to the next question. */
export function filterByTag(messages: CoachMessage[], key: string): CoachMessage[] {
  const out: CoachMessage[] = [];
  let on = false;
  for (const m of messages) {
    if (m.role === 'user') on = !!m.context && tagKey(m.context) === key;
    if (on) out.push(m);
  }
  return out;
}

// -- sources -----------------------------------------------------------------------------

/** What each of the server's tools reads, as a source chip (the pilot streams the tool names). */
export const TOOL_SOURCES: Record<string, string> = {
  get_plan: 'Plan · Daash', get_session: 'Plan · Daash', get_activities: 'Runs · Garmin',
  get_activity_details: 'Run · Garmin', get_readiness: 'Readiness · Garmin', get_sleep_data: 'Sleep · Garmin',
  get_daily_summary: 'Days · Garmin', get_workout: 'Workouts · Garmin', list_workouts: 'Workouts · Garmin',
  find_exercises: 'Exercises · Daash', get_fitness: 'Fitness · Garmin',
};

export function addSource(sources: string[] | undefined, tool: string): string[] {
  const chip = TOOL_SOURCES[tool];
  const list = sources ?? [];
  return chip && !list.includes(chip) ? [...list, chip] : list;
}

// -- what the coach knows ------------------------------------------------------------------

/**
 * Proposals Daash keeps itself, never Garmin: a line of what the coach knows, or a race target.
 * Their card saves them straight away (Save, through /app/api/chat/memory/save): nothing reaches
 * the watch, so there is no diff or watch confirm to open.
 */
export const NOTE_TOOLS = ['update_coach_notes', 'set_race_target'] as const;
export const isNoteTool = (tool: string | null | undefined) => !!tool && (NOTE_TOOLS as readonly string[]).includes(tool);

// -- finishing a proposal in Plan ----------------------------------------------------------

/**
 * Where "Do it in Plan" goes for a proposal the phone can't stage (the pilot's `pending`
 * carries only the tool's name and a summary), and what to do there. TODO(server): the v1's
 * `pending` carries `request` or `proposal`, and the card opens the shared diff instead.
 */
export function inPlanFor(tool: string | null | undefined): { href: '/plan' | '/plan/builder'; label: string; hint: string } {
  if (tool === 'create_workout' || tool === 'create_strength_workout' || tool === 'update_workout') {
    return { href: '/plan/builder', label: 'Open the workout editor', hint: 'Open the workout editor in Plan. Whatever you make there goes through the same review.' };
  }
  if (tool === 'move_session' || tool === 'schedule_workout' || tool === 'unschedule_workout' || tool === 'delete_workout') {
    return { href: '/plan', label: 'Do it in Plan', hint: 'In Plan, open the session above and use Move, Swap or Skip. It goes through the same review there.' };
  }
  return { href: '/plan', label: 'Do it in Plan', hint: 'Finish this in Plan: it goes through the same review there.' };
}

// -- context tags from the entry points ----------------------------------------------------

/** The tag a question carries when the Coach opens from somewhere: /coach?run=…&label=…, ?about=readiness, ?session=…. */
export function contextFrom(params: { about?: string; run?: string; session?: string; label?: string }): ContextTag | null {
  const label = params.label?.trim();
  if (params.run) return { kind: 'run', id: params.run, label: `About · ${label || 'this run'}` };
  if (params.session) return { kind: 'session', id: params.session, label: `About · ${label || 'this session'}` };
  if (params.about === 'readiness') return { kind: 'readiness', id: null, label: `From Today${label ? ` · ${label}` : ''}` };
  if (params.about === 'today') return { kind: 'today', id: null, label: 'From Today' };
  if (params.about) return { kind: 'proposal', id: params.about, label: `About · ${label || 'this change'}` };
  return null;
}
