// The Coach's API client (build prompt, section 5.10), against the live chat pilot's
// real shapes (garmin_mcp/chat_pilot.py on main):
//
//   GET  /app/api/chat            {messages: [{id, role, text, status, feedback?, tool?}], starters, allowance?} (allowance.ts)
//   POST /app/api/chat/send       {text, starter?, context?}: a server-sent event stream (sse.ts);
//                                 400 {code: "empty"}, 402 {code: "pro_required", allowance}: today's free messages are
//                                 used, 404 off
//   POST /app/api/chat/action     {id, decision: "decline" | "applied" | "undo"} (see below)
//   POST /app/api/chat/feedback   {id, value: "up" | "down", reason?, note?}  (only with "down": reason is one of wrong,
//                                 too_generic, too_long, didnt_answer; note is the runner's own words, at most 1000 characters)
//   POST /app/api/chat/handoff    {id, target: "plan_builder" | "llm"}: a handoff button was tapped (counted, nothing else)
//   GET  /app/api/chat/feel?activity_id=  how a run felt (Dec 18): {feel: {activity_id, level, note}}, level null when unsaid
//   POST /app/api/chat/feel       {activity_id, level: easy | ok | hard | very_hard, note?, where: run | coach}: kept per
//                                 run, replacing what was said before; refused 400 {code: level | too_long | activity}
//   GET  /app/api/chat/memory     what the coach knows: {lines: [{id, text, kind, source, updated_at}], max_lines, max_chars}
//                                 (kind: goal, days, injury, preferences, travel, tone, note, or null). The list,
//                                 Add, Forget and Clear answer with the Coach off too (Training preferences).
//   GET  /app/api/chat/memory/plan  what the coach takes from the plan (Dec 22): {rows: [{key, label, text}], failed}
//   POST /app/api/chat/memory/add {text, kind?, moved?}: a line the runner typed (or the phone's older memory
//                                 moved up); refused 400/409 with {code: empty | too_long | duplicate | full | kind}
//   POST /app/api/chat/memory/{id}  {text, kind?}: a line's new words (Dec 22), no kind keeps the line's own; refused
//                                 like add, or 404 {code: missing} when it has gone
//   DELETE /app/api/chat/memory/{id}   forget one line (You); answers the lines left
//   DELETE /app/api/chat/memory   Clear memory: every line goes
//   POST /app/api/chat/memory/save     {id}: Save a proposed line or race target (tool update_coach_notes or
//                                 set_race_target). Daash keeps these itself, nothing goes to Garmin, so their card
//                                 saves them here rather than opening the watch confirm; the server refuses any other.
//
// The conventions are api/client.ts's: the same token, the same typed errors. Reads retry
// with backoff; nothing here that writes retries, and a send is never retried by the
// app: a second try could ask the model twice.
//
// The phone never confirms a proposed change through /action: the pilot's Confirm runs
// the stored call on Garmin directly, which would skip the watch confirm sheet and the
// watch queue. A Coach proposal opens the shared diff and the watch confirm instead
// (CoachScreen), and only "Not now" reaches /action, as a decline. The type below has
// no "confirm" on purpose; src/states.test.tsx checks the source for it. Once the app has
// sent a workout the Coach proposed, it says so with {decision: "applied"}: the server settles
// the proposal as done without running it and the thread records "Sent from the app" (an older
// server answers 404, which the app ignores).
//
// One kind of change needs no confirm (Dec 22, garmin_mcp/coach_direct.py): a move or swap inside one week that the
// runner asked for. A send says `direct: true`, so the server knows this app can show it; the server makes the change
// itself, sends a `made` event, and {decision: "undo"} puts it back. Like a drag in Plan, it goes at once with an Undo.
import { ApiError, API_BASE, deleteJson, getJson, NotSignedIn, Offline, postJson, TimedOut, zoneHeader } from '../../api/client';
import { identityHeaders } from '../../api/identity';
import { getFreshToken, recoverFrom401 } from '../../api/tokens';
import { localToday } from '../../data/today';
import type { MemoryKind } from './memory';
import { MEMORY_KINDS } from './memory';
import { allowanceOf, type Allowance } from './allowance';
import type { ContextTag, FeelLevel, HandoffTarget, RunFeel, ServerMessage } from './model';
import { createSseParser, toEvent, type CoachEvent } from './sse';

export const CHAT = '/app/api/chat';

export type ThreadAnswer = { messages: ServerMessage[]; starters: string[]; allowance?: Allowance | null };
/** followup: the kind of the chip tapped (Dec 18), sent with starter true; the server checks it against the words. */
export type SendBody = { text: string; starter?: boolean; followup?: string; context?: ContextTag | null };
export type Decision = 'decline' | 'applied' | 'undo';
/** One line of what the coach knows, with what it's about when it says (the coach's own lines have no kind). */
export type KnownLine = {
  id: string; text: string; kind?: MemoryKind | null;
  /** When it was last saved, in seconds. */
  savedAt?: number;
  /** An injury line over four weeks old: asked about until it's kept again or forgotten (Dec 22). */
  check?: boolean;
};
/** What the coach takes from the plan (Dec 22): the goal, the next race, the running days, in the server's words. No rows and not failed is no plan. */
export type PlanKnown = { rows: { key: string; label: string; text: string }[]; failed: boolean };
export type KnownAnswer = { lines: KnownLine[]; maxLines: number };
/** Why the server refused a line (POST /memory/add). */
export type LineRefusal = 'empty' | 'too_long' | 'duplicate' | 'full' | 'kind' | 'missing';

/** Why a reply was marked down: the four words the server keeps, and what the runner reads on each chip. */
export type ReplyReason = 'wrong' | 'too_generic' | 'too_long' | 'didnt_answer';
export const REPLY_REASONS: readonly { code: ReplyReason; label: string }[] = [
  { code: 'wrong', label: 'Wrong' },
  { code: 'too_generic', label: 'Too generic' },
  { code: 'too_long', label: 'Too long' },
  { code: 'didnt_answer', label: 'Didn’t answer' },
];
/** What can go with a thumbs-down: a chip, some words, or both. Each is optional. */
export type ReplyFeedback = { reason?: ReplyReason; note?: string };

export interface CoachApi {
  thread(): Promise<ThreadAnswer>;
  /** One try. Events arrive as the reply is written; resolves when the stream ends. */
  send(body: SendBody, onEvent: (e: CoachEvent) => void, signal?: AbortSignal): Promise<void>;
  decide(id: string, decision: Decision): Promise<{ status: string; message?: string; undone?: boolean; undo?: boolean; partial?: boolean }>;
  /** A thumb; a thumbs-down may carry a reason chip and the runner's own words (the server stores them with the reply's id). */
  feedback(id: string, value: 'up' | 'down', detail?: ReplyFeedback): Promise<void>;
  /** What the coach knows (You). Optional: a stand-in without it shows nothing. */
  knows?(): Promise<KnownAnswer>;
  /** Forget one line (You); answers what is left. */
  forgetLine?(id: string): Promise<KnownAnswer>;
  /**
   * Keep a line the runner typed (`moved`: the phone's older memory moved up). Answers the lines with the new one;
   * a refusal throws an ApiError whose `code` is a LineRefusal.
   */
  addLine?(text: string, kind: MemoryKind | null, moved?: boolean): Promise<KnownAnswer>;
  /** Change a line's words, and what it's about when `kind` is given (Dec 22). Refused like addLine. */
  changeLine?(id: string, text: string, kind: MemoryKind | null): Promise<KnownAnswer>;
  /** What the coach takes from the plan (Dec 22), read apart from the lines: it reads the plan. */
  planKnows?(): Promise<PlanKnown>;
  /** Clear memory: every line goes. */
  clearLines?(): Promise<KnownAnswer>;
  /** Save a proposed line or race target (isNoteTool): Daash keeps it, nothing goes to the watch. */
  keep?(id: string): Promise<{ status: string; message?: string }>;
  /** A handoff's button was tapped (coach_handoff_clicked). Optional: a stand-in without it counts nothing. */
  handoff?(id: string, target: HandoffTarget): Promise<void>;
  /** How a run felt (Dec 18). Optional: a stand-in without it draws no feel input. */
  getFeel?(activityId: string): Promise<RunFeel>;
  saveFeel?(activityId: string, level: FeelLevel, note: string, where: 'run' | 'coach'): Promise<RunFeel>;
}

type ServerLines = { lines?: { id: number | string; text: string; kind?: string | null; updated_at?: number; check?: boolean }[]; max_lines?: number };
const kindOf = (k: unknown): MemoryKind | null => (MEMORY_KINDS as string[]).includes(k as string) ? k as MemoryKind : null;
const known = (a: ServerLines): KnownAnswer => ({
  lines: (a.lines ?? []).filter((l) => typeof l.text === 'string').map((l) => ({ id: String(l.id), text: l.text, kind: kindOf(l.kind),
    ...(l.updated_at ? { savedAt: l.updated_at } : {}), ...(l.check ? { check: true } : {}) })),
  maxLines: a.max_lines ?? 12,
});

/** The server says this person has no Coach (the same 404 as an unknown route). */
export class CoachUnavailable extends ApiError {
  constructor() { super('The coach isn’t available on this account.', 404, false); }
}

/** Today's free messages are used, so the message wasn't taken. `allowance` is null when the server didn't say the count. */
export class CoachDayUsed extends ApiError {
  constructor(message: string, public allowance: Allowance | null) { super(message, 402, false, 'pro_required'); }
}

type StreamBody = { getReader(): { read(): Promise<{ done: boolean; value?: Uint8Array | string }> } };
export type StreamResponse = { status: number; ok: boolean; body?: StreamBody | null; json(): Promise<unknown>; text(): Promise<string> };
export type StreamFetch = (url: string, init: { method: string; headers: Record<string, string>; body: string; signal?: AbortSignal }) => Promise<StreamResponse>;

// expo/fetch streams a response body on iOS and Android; React Native's own fetch doesn't.
// Loaded when a message is first sent, so nothing native loads in tests that don't send.
const expoFetch: StreamFetch = (url, init) => {
  const { fetch } = require('expo/fetch') as { fetch: StreamFetch };
  return fetch(url, init);
};

export const SEND_TIMEOUT_MS = 120_000;

/** The stream's events, from a response, as they arrive. Exported for the tests. */
export async function readStream(res: StreamResponse, onEvent: (e: CoachEvent) => void): Promise<void> {
  const parser = createSseParser();
  const emit = (frames: ReturnType<typeof parser.feed>) => frames.forEach((f) => { const e = toEvent(f); if (e) onEvent(e); });
  const reader = res.body?.getReader?.();
  if (!reader) { emit(parser.feed(await res.text())); emit(parser.end()); return; }
  const decoder = typeof TextDecoder !== 'undefined' ? new TextDecoder() : null;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (value == null) continue;
    emit(parser.feed(typeof value === 'string' ? value : decoder ? decoder.decode(value, { stream: true }) : String.fromCharCode(...value)));
  }
  emit(parser.end());
}

export function serverCoachApi({ fetch = expoFetch, base = API_BASE }: { fetch?: StreamFetch; base?: string } = {}): CoachApi {
  return {
    thread: async () => { const a = await getJson<ThreadAnswer>(CHAT); return { ...a, allowance: allowanceOf(a.allowance) }; },
    async send(body, onEvent, signal) {
      // The same token as every other call, refreshed the same way. A 401 means the server
      // never read the message, so one more try after a refresh can't ask the model twice.
      const post = async (token: string, controller: AbortController) => fetch(`${base}${CHAT}/send`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday(), ...zoneHeader(), ...identityHeaders() },
        body: JSON.stringify({ ...body, direct: true }),
        signal: controller.signal,
      }).catch(() => { throw controller.signal.aborted ? new TimedOut() : new Offline(); });
      let token = await getFreshToken();
      if (!token) throw new NotSignedIn();
      const controller = new AbortController();
      const abort = () => controller.abort();
      signal?.addEventListener?.('abort', abort);
      const timer = setTimeout(abort, SEND_TIMEOUT_MS);
      try {
        let res = await post(token, controller);
        if (res.status === 401 && await recoverFrom401(token)) {
          token = await getFreshToken();
          if (!token) throw new NotSignedIn();
          res = await post(token, controller);
        }
        if (res.status === 401) throw new NotSignedIn();
        if (!res.ok) {
          const answer = await res.json().catch(() => ({})) as { error?: string; code?: string; allowance?: unknown };
          if (res.status === 404) throw new CoachUnavailable();
          if (res.status === 402) throw new CoachDayUsed(answer.error ?? 'You’ve used today’s Coach messages. They reset tomorrow.', allowanceOf(answer.allowance));
          throw new ApiError(answer.error ?? 'Daash didn’t answer. Try again in a moment.', res.status, false);
        }
        await readStream(res, onEvent).catch((err) => { throw controller.signal.aborted ? new TimedOut() : err instanceof Error ? err : new Offline(); });
      } finally {
        clearTimeout(timer);
        signal?.removeEventListener?.('abort', abort);
      }
    },
    decide: (id, decision) => postJson(`${CHAT}/action`, { id: Number(id), decision }),
    feedback: async (id, value, detail) => {
      const down = value === 'down';
      const reason = down && detail?.reason && REPLY_REASONS.some((r) => r.code === detail.reason) ? detail.reason : '';
      const note = down && detail?.note ? detail.note.trim().slice(0, 1000) : '';
      await postJson(`${CHAT}/feedback`, { id: Number(id), value, ...(reason ? { reason } : {}), ...(note ? { note } : {}) });
    },
    knows: async () => known(await getJson<ServerLines>(`${CHAT}/memory`)),
    forgetLine: async (id) => known(await deleteJson<ServerLines>(`${CHAT}/memory/${encodeURIComponent(id)}`)),
    addLine: async (text, kind, moved) => known(await postJson<ServerLines>(`${CHAT}/memory/add`, { text, ...(kind ? { kind } : {}), ...(moved ? { moved: true } : {}) })),
    changeLine: async (id, text, kind) => known(await postJson<ServerLines>(`${CHAT}/memory/${encodeURIComponent(id)}`, { text, ...(kind ? { kind } : {}) })),
    planKnows: async () => {
      const a = await getJson<Partial<PlanKnown>>(`${CHAT}/memory/plan`);
      return { rows: a.rows ?? [], failed: !!a.failed };
    },
    clearLines: async () => known(await deleteJson<ServerLines>(`${CHAT}/memory`)),
    keep: (id) => postJson(`${CHAT}/memory/save`, { id: Number(id) }),
    handoff: async (id, target) => { await postJson(`${CHAT}/handoff`, { id: Number(id), target }); },
    getFeel: async (activityId) => (await getJson<{ feel: RunFeel }>(`${CHAT}/feel?activity_id=${encodeURIComponent(activityId)}`)).feel,
    saveFeel: async (activityId, level, note, where) => {
      const words = note.trim();
      const body = { activity_id: Number(activityId), level, where, ...(words ? { note: words } : {}) };
      return (await postJson<{ feel: RunFeel }>(`${CHAT}/feel`, body)).feel;
    },
  };
}
