// The Coach's API client (build prompt, section 5.10), against the live chat pilot's
// real shapes (garmin_mcp/chat_pilot.py on main):
//
//   GET  /app/api/chat            {messages: [{id, role, text, status, feedback?, tool?}], starters}
//   POST /app/api/chat/send       {text, starter?, context?}: a server-sent event stream (sse.ts);
//                                 400 {code: "empty"}, 404 off
//   POST /app/api/chat/action     {id, decision: "decline" | "applied"} (see below)
//   POST /app/api/chat/feedback   {id, value: "up" | "down", reason?, note?}  (only with "down": reason is one of wrong,
//                                 too_generic, too_long, didnt_answer; note is the runner's own words, at most 1000 characters)
//   POST /app/api/chat/new        the pilot's fresh thread: the app's "Clear conversation"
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
import { ApiError, API_BASE, getJson, NotSignedIn, Offline, postJson, TimedOut } from '../../api/client';
import { identityHeaders } from '../../api/identity';
import { getFreshToken, recoverFrom401 } from '../../api/tokens';
import { localToday } from '../../data/today';
import type { ContextTag, ServerMessage } from './model';
import { createSseParser, toEvent, type CoachEvent } from './sse';

export const CHAT = '/app/api/chat';

export type ThreadAnswer = { messages: ServerMessage[]; starters: string[] };
export type SendBody = { text: string; starter?: boolean; context?: ContextTag | null };
export type Decision = 'decline' | 'applied';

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
  decide(id: string, decision: Decision): Promise<{ status: string; message?: string }>;
  /** A thumb; a thumbs-down may carry a reason chip and the runner's own words (the server stores them with the reply's id). */
  feedback(id: string, value: 'up' | 'down', detail?: ReplyFeedback): Promise<void>;
  clear(): Promise<void>;
}

/** The server says this person has no Coach (the same 404 as an unknown route). */
export class CoachUnavailable extends ApiError {
  constructor() { super('The coach isn’t available on this account.', 404, false); }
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
    thread: () => getJson<ThreadAnswer>(CHAT),
    async send(body, onEvent, signal) {
      // The same token as every other call, refreshed the same way. A 401 means the server
      // never read the message, so one more try after a refresh can't ask the model twice.
      const post = async (token: string, controller: AbortController) => fetch(`${base}${CHAT}/send`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', Accept: 'text/event-stream', 'X-Daash-Layout': 'native', 'X-Daash-Today': localToday(), ...identityHeaders() },
        body: JSON.stringify(body),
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
          const answer = await res.json().catch(() => ({})) as { error?: string; code?: string };
          if (res.status === 404) throw new CoachUnavailable();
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
    clear: async () => { await postJson(`${CHAT}/new`, {}); },
  };
}
