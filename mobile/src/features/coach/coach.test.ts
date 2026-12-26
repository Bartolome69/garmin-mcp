// The Coach's pure parts: the thread model, the stream parser and its events, and the
// API client against the live pilot's real shapes (chat_pilot.py on main), with a
// stand-in fetch whose body streams in pieces.
import { beforeEach, describe, expect, it, jest } from '@jest/globals';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import { ACCESS_KEY, ApiError, NotSignedIn, Offline } from '../../api/client';
import { forgetTokenCache } from '../../api/tokens';
import { localToday } from '../../data/today';
import { addDays } from '../../domain/format';
import { sampleToday } from '../sample/today';
import { CoachUnavailable, readStream, serverCoachApi, type StreamResponse, type KnownLine } from './api';
import { coachWorkout as coachWorkoutOf, devThread, FakeCoach, readinessChoice, scriptFor, starters, travelWords } from './fake';
import REPLIES from '../../domain/replies.fixture.json';
import { opensWithVerdict } from './lines';
import { COACH_MESSAGES } from '../../testing/screens';
import { PERSONA_PLAN_COACH } from '../../testing/persona/plan';
import { PERSONA_TODAY_COACH } from '../../testing/persona/today';
import { coachGoal } from '../onboarding/model';
import { contextFrom, dayOf, filterByTag, handoffRoute, linkFor, mergeThread, retain, searchThread, tagKey, tagsOf, threadRows, withLinks,
  type CoachMessage, type ServerMessage } from './model';
import { applyEvent, createSseParser, toEvent, type CoachEvent, type Turn } from './sse';
import { groupLines, kindLabel, kindsFor, memoryItemsStore, moveToServer, personaKnown, savedWords, shownCount, type MemoryItem, type MemoryKind } from './memory';
import { defaultCoachApi } from './source';
import { setSampleDataForTests } from '../../data/sample';
import { usePersonaWeek } from '../../testing/persona/mocks';

// The persona's day, the one the engines' fixtures (runs, connections) are dated from.
usePersonaWeek();

const NOW = new Date(2026, 10, 27, 9, 0).getTime();   // Fri 27 Nov, 09:00 local
const H = 3_600_000;
const msg = (id: string, role: CoachMessage['role'], text: string, at: number, extra: Partial<CoachMessage> = {}): CoachMessage =>
  ({ id, role, text, status: role === 'user' ? 'sent' : 'done', at, ...extra });

describe('the thread', () => {
  const run = { kind: 'run' as const, id: '2026-11-25-intervals', label: 'About · Wed 25 · 6 × 800 m' };
  const thread = [
    msg('1', 'user', 'Why did rep 6 feel harder?', NOW - 48 * H, { context: run }),
    msg('2', 'assistant', 'Rep 6 peaked at 172 bpm.', NOW - 48 * H + 1000),
    msg('3', 'user', 'How is my week?', NOW - 24 * H),
    msg('4', 'assistant', '28 of 54 km.', NOW - 24 * H + 1000),
    msg('5', 'user', 'Should I still do the tempo?', NOW - 2 * H),
    msg('6', 'assistant', 'HRV is below your range.', NOW - 2 * H + 1000),
  ];

  it('older days collapse into "Earlier · N messages since <day>"; today opens with its separator', () => {
    const rows = threadRows(thread, NOW, false);
    expect(rows[0]).toEqual({ kind: 'earlier', count: 4, label: 'Earlier · 4 messages since Wed' });
    expect(rows[1]).toEqual({ kind: 'day', label: 'Today · 07:00' });
    expect(rows.filter((r) => r.kind === 'message').map((r) => r.kind === 'message' && r.m.id)).toEqual(['5', '6']);
  });
  it('shown, every day has its own separator', () => {
    const days = threadRows(thread, NOW, true).filter((r) => r.kind === 'day').map((r) => r.kind === 'day' && r.label);
    expect(days).toEqual(['Wed 25 · 09:00', 'Thu 26 · 09:00', 'Today · 07:00']);
  });
  it('keeps the last 14 days (section 16’s default); memory carries the rest', () => {
    const old = msg('0', 'user', 'old', NOW - 15 * 24 * H);
    expect(retain([old, ...thread], NOW).map((m) => m.id)).toEqual(thread.map((m) => m.id));
  });
  it('search finds words in any case; filter keeps the exchanges about one run', () => {
    expect(searchThread(thread, 'TEMPO').map((m) => m.id)).toEqual(['5']);
    expect(searchThread(thread, '  ')).toBe(thread);
    expect(tagsOf(thread)).toEqual([run]);
    expect(filterByTag(thread, tagKey(run)).map((m) => m.id)).toEqual(['1', '2']);
  });
  it('the server’s words and statuses win; the phone keeps tags and sources it saw, and unsent messages', () => {
    const local = [msg('2', 'assistant', 'old words', NOW - H, { sources: ['HRV · Garmin'] }),
      msg('local:1', 'user', 'never sent', NOW, { status: 'not_sent' })];
    const merged = mergeThread(local, [{ id: 2, role: 'assistant', text: 'Because your HRV dropped, you are tired.', status: 'done', feedback: 'up' },
      { id: 9, role: 'action', text: 'Move it', status: 'expired', tool: 'move_session' }, { id: 10, role: 'system', text: 'x', status: 'done' }]);
    expect(merged.map((m) => [m.id, m.status])).toEqual([['2', 'done'], ['9', 'expired'], ['local:1', 'not_sent']]);
    expect(merged[0]).toMatchObject({ text: 'Because your HRV dropped, you are tired.', sources: ['HRV · Garmin'], feedback: 'up', flags: ['cause'] });
  });
});

describe('the thread by day', () => {
  it('local days', () => { expect(dayOf(NOW)).toBe('2026-11-27'); });

  // The pilot's GET /app/api/chat sends no time. A runner with a web thread opening the
  // phone for the first time hasn't used today's messages, and their thread isn't "Today".
  const pilot: ServerMessage[] = Array.from({ length: 12 }, (_, i) => [
    { id: 2 * i + 1, role: 'user', text: `q${i}`, status: 'sent' },
    { id: 2 * i + 2, role: 'assistant', text: `a${i}`, status: 'done' },
  ]).flat();
  it('a pilot thread with no times: nothing counts toward today, it all collapses into Earlier, and retention keeps it', () => {
    const merged = mergeThread([], pilot);
    expect(merged.every((m) => m.at == null)).toBe(true);
    expect(merged.map((m) => m.id)).toEqual(pilot.map((m) => String(m.id)));
    expect(threadRows(merged, NOW, false)).toEqual([{ kind: 'earlier', count: 24, label: 'Earlier · 24 messages' }]);
    expect(threadRows(merged, NOW, true)[0]).toEqual({ kind: 'day', label: 'Earlier' });
    expect(retain(merged, NOW)).toHaveLength(24);
  });
  it('messages this phone sent keep their time through a merge; undated ones come first', () => {
    const local = [msg('25', 'user', 'today’s', NOW - H)];
    const merged = mergeThread(local, [...pilot, { id: 25, role: 'user', text: 'today’s', status: 'sent' }]);
    expect(merged[merged.length - 1]).toMatchObject({ id: '25', at: NOW - H });
    const rows = threadRows(merged, NOW, false);
    expect(rows.map((r) => r.kind)).toEqual(['earlier', 'day', 'message']);
  });
});

describe('context tags from the entry points', () => {
  it('a run, a session, Today, a proposal', () => {
    expect(contextFrom({ run: 'r1', label: 'Wed 25 · 6 × 800 m' })).toEqual({ kind: 'run', id: 'r1', label: 'About · Wed 25 · 6 × 800 m' });
    expect(contextFrom({ session: 's1', label: 'Fri 27 · 3 × 2 km at threshold' })?.label).toBe('About · Fri 27 · 3 × 2 km at threshold');
    expect(contextFrom({ about: 'readiness', label: 'Back off' })).toEqual({ kind: 'readiness', id: null, label: 'From Today · Back off' });
    expect(contextFrom({ about: 'easier', label: 'Make it easier · today' })?.label).toBe('About · Make it easier · today');
    expect(contextFrom({})).toBeNull();
  });
});

describe('the stream', () => {
  const STREAM = 'event: start\ndata: {"user_id":41,"id":42}\n\n'
    + ': a comment\n'
    + 'event: tool\ndata: {"name":"get_readiness","label":"Checking readiness"}\n\n'
    + 'event: delta\ndata: {"text":"HRV is 49 ms, "}\n\n'
    + 'event: delta\ndata: {"text":"below your range."}\n\n'
    + 'event: pending\ndata: {"id":43,"tool":"easier","text":"Make today easier","status":"pending","request":{"kind":"easier"}}\n\n'
    + 'event: done\ndata: {"id":42,"status":"done","usage":{"model":"x"}}\n\n';

  it('frames come out the same however the bytes are cut, CRLF or LF', () => {
    const whole = createSseParser().feed(STREAM);
    for (const size of [1, 3, 7, 50]) {
      const p = createSseParser();
      const out = [];
      for (let i = 0; i < STREAM.length; i += size) out.push(...p.feed(STREAM.slice(i, i + size)));
      out.push(...p.end());
      expect(out).toEqual(whole);
    }
    const crlf = createSseParser();
    expect([...crlf.feed(STREAM.replace(/\n/g, '\r\n')), ...crlf.end()]).toEqual(whole);
    expect(whole.map((f) => f.event)).toEqual(['start', 'tool', 'delta', 'delta', 'pending', 'done']);
  });
  it('a last frame without its blank line still counts; multi-line data joins; junk is skipped', () => {
    const p = createSseParser();
    expect(p.feed('event: delta\ndata: {"text":\ndata: "a"}')).toEqual([]);
    expect(p.end()).toEqual([{ event: 'delta', data: '{"text":\n"a"}' }]);
    expect(toEvent({ event: 'delta', data: 'not json' })).toBeNull();
    expect(toEvent({ event: 'mystery', data: '{}' })).toBeNull();
    // The pilot's own error words say "AI service"; the app uses its own, by code.
    expect(toEvent({ event: 'error', data: '{"code":"provider","message":"The AI service isn\u2019t answering right now."}' }))
      .toEqual({ type: 'error', code: 'provider', message: 'The coach isn’t answering right now. Try again in a minute.' });
    expect(toEvent({ event: 'error', data: '{"code":"new_thing","message":"x"}' })).toMatchObject({ message: 'Something went wrong on our side. Try again.' });
  });

  it('events build the reply: the question gets the server’s id, words stream in, sources and the proposal land, the guard checks the end', () => {
    let thread: CoachMessage[] = [msg('local:0', 'user', 'Should I?', NOW, { status: 'sending' }),
      msg('local:0:reply', 'assistant', '', NOW, { status: 'streaming', sources: [] })];
    let turn: Turn = { userId: 'local:0', replyId: 'local:0:reply' };
    const p = createSseParser();
    for (const f of [...p.feed(STREAM), ...p.end()]) {
      const e = toEvent(f)!;
      ({ thread, turn } = applyEvent(thread, turn, e, NOW));
      if (e.type === 'tool') expect(thread[1].working).toBe('Checking readiness');
    }
    expect(thread.map((m) => [m.id, m.role, m.status])).toEqual([['41', 'user', 'sent'], ['42', 'assistant', 'done'], ['43', 'action', 'pending']]);
    expect(thread[1]).toMatchObject({ text: 'HRV is 49 ms, below your range.', sources: ['Readiness · Garmin'], working: null, flags: [] });
    expect(thread[2]).toMatchObject({ request: { kind: 'easier' }, text: 'Make today easier' });
  });
  it('a handoff lands after the reply it belongs to, and a pending change carries its days before and after (Dec 8)', () => {
    let thread: CoachMessage[] = [msg('local:1', 'user', 'make me a marathon plan for April', NOW, { status: 'sending' }),
      msg('local:1:reply', 'assistant', '', NOW, { status: 'streaming', sources: [] })];
    let turn: Turn = { userId: 'local:1', replyId: 'local:1:reply' };
    const handoff = { reason: 'race', has_plan: true, prefill: { dist: 'marathon', km: 42.2, name: 'Marathon', date: '2027-04-25' },
      primary: { target: 'plan_builder', label: 'Start a new plan in Plan', replace: true },
      secondary: { target: 'llm', label: 'Ask Claude or ChatGPT', connected: true, assistant: 'Claude', url: 'https://claude.ai/new?q=x', note: 'Ask there.' } };
    const frames = [{ event: 'start', data: '{"user_id":51,"id":52}' }, { event: 'handoff', data: JSON.stringify({ id: 53, ...handoff }) },
      { event: 'delta', data: '{"text":"You have a plan running."}' }, { event: 'done', data: '{"id":52,"status":"done"}' }];
    for (const f of frames) ({ thread, turn } = applyEvent(thread, turn, toEvent(f)!, NOW));
    expect(thread.map((m) => [m.id, m.role])).toEqual([['51', 'user'], ['52', 'assistant'], ['53', 'handoff']]);
    expect(thread[2].handoff).toEqual(handoff);
    expect(toEvent({ event: 'handoff', data: '{"id":1}' })).toBeNull();
    const diff = [{ date: '2026-12-10', label: 'Thursday 10 Dec', before: [], after: ['6 × 800 m'] }];
    const pending = toEvent({ event: 'pending', data: JSON.stringify({ id: 60, tool: 'create_workout', text: 'Create…', status: 'pending', diff }) });
    expect(pending).toMatchObject({ type: 'pending', diff });
    // The server's thread keeps both; the handoff's role survives a merge (an older build drops it as unknown).
    const merged = mergeThread([], [{ id: 53, role: 'handoff', text: '', status: 'shown', handoff } as unknown as ServerMessage,
      { id: 60, role: 'action', text: 'Create…', status: 'pending', tool: 'create_workout', diff } as ServerMessage]);
    expect(merged.map((m) => [m.role, !!m.handoff, m.diff ?? null])).toEqual([['handoff', true, null], ['action', false, diff]]);
  });
  it('Build it in Plan opens the plan builder with the race as far as the message said, in place of the plan only when that was chosen (Dec 26)', () => {
    const base = { reason: 'race' as const, has_plan: false, primary: { target: 'plan_builder' as const, label: 'Build it in Plan', replace: false },
      secondary: { target: 'llm' as const, label: 'Ask Claude or ChatGPT', connected: false, assistant: null, url: 'https://daash.run/', note: null } };
    expect(handoffRoute({ ...base, prefill: { dist: 'half', km: 21.1, name: 'Half marathon', date: '2027-04-26' } })).toEqual({
      pathname: '/build', params: { from: 'coach', coach: '1', dist: 'half', name: 'Half marathon', date: '2027-04-26' } });
    expect(handoffRoute({ ...base, reason: 'block', prefill: {} }).params).toEqual({ from: 'coach', coach: '1' });
    expect(handoffRoute({ ...base, primary: { ...base.primary, replace: true }, prefill: {} }).params).toMatchObject({ replace: '1' });
    expect(coachGoal('Half marathon', '21.0975', '2027-04-26')).toEqual({ kind: 'race', name: 'Half marathon', km: 21.0975, date: '2027-04-26', target: null });
    expect(coachGoal('Marathon', '42.195', 'April')).toMatchObject({ date: '' });
    expect(coachGoal(undefined, undefined, undefined)).toBeNull();
  });
  it('an error keeps what was written, marks it, and says what happened; a cause in it is flagged, never rewritten', () => {
    const start: CoachMessage[] = [msg('r', 'assistant', 'Because your sleep was short', NOW, { status: 'streaming' })];
    const { thread } = applyEvent(start, { userId: 'u', replyId: 'r' }, toEvent({ event: 'error', data: '{"code":"timeout"}' })!, NOW);
    expect(thread[0]).toMatchObject({ status: 'partial', error: 'That took too long. Try again?', text: 'Because your sleep was short', flags: ['cause'] });
  });
});

// -- the API client --------------------------------------------------------------------------

type Call = { url: string; init: { method: string; headers: Record<string, string>; body: string } };
function streamOf(chunks: string[], status = 200, body: unknown = {}): StreamResponse {
  const enc = new TextEncoder();
  let i = 0;
  return {
    status, ok: status < 400, json: async () => body, text: async () => chunks.join(''),
    body: { getReader: () => ({ read: async () => (i < chunks.length ? { done: false, value: enc.encode(chunks[i++]) } : { done: true }) }) },
  };
}

describe('serverCoachApi against the pilot’s shapes', () => {
  let calls: Call[];
  beforeEach(() => { mockStore.clear(); mockStore.set(ACCESS_KEY, 'tok'); forgetTokenCache(); calls = []; });
  const api = (res: StreamResponse | 'network') => serverCoachApi({ base: 'https://d', fetch: async (url, init) => {
    calls.push({ url, init });
    if (res === 'network') throw new TypeError('Network request failed');
    return res;
  } });

  it('sends {text, starter, context, direct} once, signed in, and streams the events as they arrive', async () => {
    const events: CoachEvent[] = [];
    await api(streamOf(['event: start\ndata: {"user_id":1,"id":2}\n\nevent: del', 'ta\ndata: {"text":"Hi"}\n\n', 'event: done\ndata: {"id":2,"status":"done"}\n\n']))
      .send({ text: 'Hello', starter: false, context: null }, (e) => events.push(e));
    expect(calls).toHaveLength(1);
    expect(calls[0].url).toBe('https://d/app/api/chat/send');
    expect(calls[0].init.headers.Authorization).toBe('Bearer tok');
    expect(JSON.parse(calls[0].init.body)).toEqual({ text: 'Hello', starter: false, context: null, direct: true });
    expect(events.map((e) => e.type)).toEqual(['start', 'delta', 'done']);
  });
  it('no retry on send: offline once is one call and an Offline error', async () => {
    await expect(api('network').send({ text: 'Hi' }, () => {})).rejects.toBeInstanceOf(Offline);
    expect(calls).toHaveLength(1);
  });
  it('maps the pilot’s answers: 401 signed out, 429 an ordinary error with the server’s words (there is no limit state), 404 no Coach, 400 its words', async () => {
    await expect(api(streamOf([], 401)).send({ text: 'Hi' }, () => {})).rejects.toBeInstanceOf(NotSignedIn);
    await expect(api(streamOf([], 429, { error: 'x', code: 'cap' })).send({ text: 'Hi' }, () => {})).rejects.toEqual(new ApiError('x', 429, false));
    // Daash Pro (Dec 21): the server's 402 pro_required is the same ordinary error, its words shown as they are.
    const used = 'You’ve used your free Coach messages. Your earlier conversations are still here, and Daash in Claude and ChatGPT stays free.';
    await expect(api(streamOf([], 402, { error: used, code: 'pro_required' })).send({ text: 'Hi' }, () => {})).rejects.toEqual(new ApiError(used, 402, false));
    await expect(api(streamOf([], 404, { error: 'Not found' })).send({ text: 'Hi' }, () => {})).rejects.toBeInstanceOf(CoachUnavailable);
    const empty = api(streamOf([], 400, { error: 'Type a message first.', code: 'empty' })).send({ text: '' }, () => {});
    await expect(empty).rejects.toEqual(new ApiError('Type a message first.', 400, false));
    mockStore.clear();
    forgetTokenCache();
    await expect(api(streamOf([])).send({ text: 'Hi' }, () => {})).rejects.toBeInstanceOf(NotSignedIn);
  });
  it('what the coach knows: listed, a line forgotten, added and saved, and memory cleared', async () => {
    const realFetch = global.fetch;
    const bodies: { url: string; method?: string; body: unknown }[] = [];
    global.fetch = (async (url: unknown, init?: RequestInit) => {
      bodies.push({ url: String(url), method: init?.method, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const answer = String(url).includes('/memory') ? { lines: [{ id: 4, text: 'Half pace 1:21 to 1:22', updated_at: 1765000000, check: true }], rows: [{ key: 'goal', label: 'Goal', text: 'Spring half' }], max_lines: 12 } : { ok: true };
      return { status: 200, ok: true, json: async () => answer } as unknown as Response;
    }) as unknown as typeof fetch;
    try {
      const coach = serverCoachApi({ base: 'https://d' });
      // What the coach knows: listed, one line forgotten, a proposed line saved.
      await expect(coach.knows!()).resolves.toEqual({ lines: [{ id: '4', text: 'Half pace 1:21 to 1:22', kind: null, savedAt: 1765000000, check: true }], maxLines: 12 });
      await coach.forgetLine!('4');
      await coach.keep!('31');
      await coach.addLine!('Left achilles', 'injury');
      await coach.addLine!('Parkrun Saturdays', null, true);
      await coach.changeLine!('4', 'Half pace 1:20', null);
      await expect(coach.planKnows!()).resolves.toEqual({ rows: [{ key: 'goal', label: 'Goal', text: 'Spring half' }], failed: false });
      await coach.clearLines!();
      expect(bodies.map((b) => [b.method ?? 'GET', b.url.replace(/^.*\/app\/api/, ''), b.body])).toEqual([
        ['GET', '/chat/memory', undefined], ['DELETE', '/chat/memory/4', undefined], ['POST', '/chat/memory/save', { id: 31 }],
        ['POST', '/chat/memory/add', { text: 'Left achilles', kind: 'injury' }], ['POST', '/chat/memory/add', { text: 'Parkrun Saturdays', moved: true }],
        ['POST', '/chat/memory/4', { text: 'Half pace 1:20' }], ['GET', '/chat/memory/plan', undefined], ['DELETE', '/chat/memory', undefined],
      ]);
    } finally {
      global.fetch = realFetch;
    }
  });
  it('reads a body that can’t stream as one piece', async () => {
    const events: CoachEvent[] = [];
    await readStream({ ...streamOf(['event: delta\ndata: {"text":"a"}\n\n']), body: null }, (e) => events.push(e));
    expect(events).toEqual([{ type: 'delta', text: 'a' }]);
  });
});

describe('a quick reschedule made straight away (Dec 22)', () => {
  const turn: Turn = { userId: 'u', replyId: 'r' };
  const event = (more: object) => toEvent({ event: 'made', data: JSON.stringify({ id: 9, tool: 'move_session', text: 'Moved “Tempo” from Tuesday to Thursday', direct: true, ...more }) })!;
  it('starting and ended are one card, and Undo comes with the end', () => {
    const started = applyEvent([], turn, event({ status: 'running' }), 1000).thread;
    expect(started).toHaveLength(1);
    expect(started[0]).toMatchObject({ id: '9', role: 'action', status: 'running', direct: true, undo: false });
    const ended = applyEvent(started, turn, event({ status: 'done', undo: true }), 2000).thread;
    expect(ended).toHaveLength(1);
    expect(ended[0]).toMatchObject({ status: 'done', direct: true, undo: true, at: 1000 });
  });
  it('the thread from the server says it was made, undone, or can still be undone', () => {
    const [made, undone, plain] = mergeThread([], [
      { id: 1, role: 'action', text: 'Moved', status: 'done', tool: 'move_session', direct: true, undo: true },
      { id: 2, role: 'action', text: 'Moved', status: 'declined', tool: 'move_session', direct: true, undone: true },
      { id: 3, role: 'action', text: 'Move', status: 'pending', tool: 'move_session' },
    ]);
    expect(made).toMatchObject({ direct: true, undo: true, undone: false });
    expect(undone).toMatchObject({ direct: true, undo: false, undone: true });
    expect(plain.direct).toBeUndefined();
  });
});

describe('several changes on one card (change_several)', () => {
  it('the thread’s card says when only some were made', () => {
    const [m] = mergeThread([], [{ id: 31, role: 'action', text: '1 of 2 changes made:', status: 'done', tool: 'change_several', partial: true }]);
    expect([m.status, m.partial, m.text]).toEqual(['done', true, '1 of 2 changes made:']);
  });
});

describe('a workout the Coach proposes (create_workout)', () => {
  const workout = coachWorkoutOf();
  it('the pending event carries the workout and the day as the server sends them, and the card keeps them', () => {
    const e = toEvent({ event: 'pending', data: JSON.stringify({ id: 9, tool: 'create_workout', text: 'Add 3 × 2 km at threshold.', status: 'pending', workout, date: '2026-12-02' }) });
    expect(e).toMatchObject({ type: 'pending', id: '9', tool: 'create_workout', workout, date: '2026-12-02' });
    const turn: Turn = { userId: 'u', replyId: 'r' };
    const next = applyEvent([], turn, e!, 1000);
    expect(next.thread[0]).toMatchObject({ role: 'action', tool: 'create_workout', status: 'pending', workout, date: '2026-12-02' });
  });
  it('an older server sends neither: the card has none, and the editor opens without one', () => {
    const e = toEvent({ event: 'pending', data: JSON.stringify({ id: 9, tool: 'create_workout', text: 'Add it.', status: 'pending' }) });
    expect(e).toMatchObject({ workout: null, date: null });
  });
  it('the thread from GET /app/api/chat keeps the workout of a card, and the phone’s own link to its proposal', () => {
    const server: ServerMessage[] = [{ id: 5, role: 'action', text: 'Add it.', status: 'pending', tool: 'create_workout', workout, date: '2026-12-02' }];
    const first = mergeThread([], server);
    expect(first[0]).toMatchObject({ workout, date: '2026-12-02' });
    const linked = [{ ...first[0], proposalId: 'built-1' }];
    expect(mergeThread(linked, server)[0]).toMatchObject({ workout, proposalId: 'built-1' });
  });
  it('the stand-in answers "applied" by settling the card, not by declining it', async () => {
    const fake = new FakeCoach({ messages: [{ id: 3, role: 'action', text: 'Add it.', status: 'pending', tool: 'create_workout' }] });
    await expect(fake.decide('3', 'applied')).resolves.toMatchObject({ status: 'done' });
    expect(fake.messages[0].status).toBe('done');
  });
  it('its workout is the stand-in’s reply to a request for one, and it is daash.workout.v1', () => {
    const s = scriptFor({ text: 'Make me a workout: threshold' });
    expect(s.pending).toMatchObject({ tool: 'create_workout', workout: { schema: 'daash.workout.v1', name: '3 × 2 km at threshold' } });
    expect(s.text).not.toMatch(/^Your call/);
  });
});

describe('the stand-in Coach', () => {
  it('its numbers are the persona fixtures’: HRV from Today, peak heart rate per rep from Wednesday’s run', () => {
    expect(scriptFor({ text: 'How’s my HRV?' }).text).toMatch(/^HRV has been under your range of \d+–\d+ ms for two nights: 52 and 49 ms\./);
    expect(scriptFor({ text: 'why?', context: { kind: 'run', id: 'r', label: 'x' } }).text).toBe('Rep pace averaged 4:01. Your peak heart rate on rep 6 was 172, 4 bpm above rep 5.');
  });
  // Milestone 14: a reply leads with the reason and ends with the choice; none opens "Your call".
  const ASKS = ['Why did rep 6 feel harder?', 'Make it easier', 'I’m travelling next week', 'Why back off?', 'Should I still do the tempo?', 'Should I still do the intervals?', 'How’s my HRV?',
    'How did I sleep?', 'How’s my week?', 'Anything else?', ...starters()];
  it('no reply it can give opens with "Your call"', () => {
    const replies = [
      ...ASKS.map((text) => scriptFor({ text }).text),
      scriptFor({ text: 'Why?', context: { kind: 'readiness', id: null, label: 'From Today · Back off' } }).text,
      scriptFor({ text: 'And this?', context: { kind: 'run', id: '2026-11-25-intervals', label: 'About · Wed 25' } }).text,
      ...devThread(NOW).map((m) => m.text),
      ...COACH_MESSAGES().map((m) => m.text),
      PERSONA_TODAY_COACH.readiness.coachLine ?? '',
      ...PERSONA_PLAN_COACH.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions.map((s) => s.detail?.coachNote ?? ''))),
    ].filter(Boolean);
    expect(replies.length).toBeGreaterThan(15);
    expect(replies.filter((t) => opensWithVerdict(t) || /your call/i.test(t))).toEqual([]);
  });
  it('no reply in the server\'s reply fixtures opens with "Your call" either (the rule is in its prompts)', () => {
    const replies = (REPLIES as unknown as { cases: { replies: { text: string; label: string[] }[] } }).cases.replies;
    expect(replies.length).toBeGreaterThan(30);
    expect(replies.filter((r) => r.label.length === 0 && opensWithVerdict(r.text)).map((r) => r.text)).toEqual([]);
  });
  it('the starter chips say the decision in lower case and name the session that is planned today', () => {
    const seen = new Set<string>();
    for (let i = 0; i < 28; i++) {
      const day = addDays('2027-01-18', i);
      const chips = starters(day);
      expect(chips[0]).toBe('Why back off?');
      expect(chips).toContain('Make it easier');
      const session = sampleToday(day, false).session;
      const named = chips.filter((c) => c.startsWith('Should I still do the'));
      expect(named).toHaveLength(session ? 1 : 0);
      if (session) {
        const word = { tempo: 'tempo', intervals: 'intervals', long: 'long run', easy: 'easy run' }[session.type as 'tempo'];
        expect(named[0]).toBe(`Should I still do the ${word}?`);
        seen.add(session.type);
      }
      // Whatever session it names, the reply to the chip is the readiness reply, ending in that day's choice.
      for (const c of chips.filter((x) => /^(Why|Should)/.test(x))) expect(scriptFor({ text: c }).text).toContain('HRV has been under');
    }
    expect(seen.size).toBeGreaterThanOrEqual(3);
    expect(starters('2026-11-30').some((c) => c.startsWith('Should I still do the'))).toBe(false);   // nothing planned that Monday
  });
  it('the travel dates are the three days from tomorrow on the device\'s calendar', () => {
    expect(travelWords('2026-11-30')).toBe('1 to 3 Dec');
    expect(travelWords('2027-01-22')).toBe('23 to 25 Jan');
    expect(travelWords('2026-12-29')).toBe('30 Dec to 1 Jan');
    expect(scriptFor({ text: 'I’m travelling' }).memory?.text).toBe(`Travelling ${travelWords(localToday())}`);
  });
  it('the readiness reply gives the reasons first (HRV, then sleep) and ends with the choice', () => {
    for (const text of ['Why back off?', 'Should I still do the tempo?', 'Should I still do the intervals?']) {
      const reply = scriptFor({ text }).text;
      expect(reply).toBe(`HRV has been under your range of 54–66 ms for two nights: 52 and 49 ms. Sleep was 4:45, 2h under your usual. ${readinessChoice()}`);
      expect(reply.endsWith(readinessChoice())).toBe(true);
      expect(reply.indexOf('HRV')).toBe(0);
    }
  });
  it('fails as told, in order', async () => {
    const fake = new FakeCoach({ failures: ['offline', 'error'] });
    await expect(fake.send({ text: 'a' }, () => {})).rejects.toBeInstanceOf(Offline);
    const events: CoachEvent[] = [];
    await fake.send({ text: 'a' }, (e) => events.push(e));
    expect(events.at(-1)).toMatchObject({ type: 'error', code: 'provider' });
    const again: CoachEvent[] = [];
    await fake.send({ text: 'a' }, (e) => again.push(e));
    expect(again.at(-1)).toEqual({ type: 'done', id: expect.any(String), status: 'done' });
  });
});

describe('what the coach knows: one list, the server’s', () => {
  const lines = [...personaKnown(), { id: 'k9', text: 'Strides on Tuesdays', kind: null }];
  it('the same lines both ways, under their kind; injuries are "niggles to plan around" with the Coach off, tone only with it on', () => {
    expect(kindLabel('injury', true)).toBe('Injuries you mentioned');
    expect(kindLabel('injury', false)).toBe('Niggles to plan around');
    // Goal and tone aren't offered for a new line (Dec 22); lines kept under them still show.
    expect(kindsFor(true)).toEqual(['days', 'injury', 'preferences', 'travel', 'note']);
    const old: KnownLine[] = [...lines, { id: 'g', text: 'Sub 3:15', kind: 'goal' }, { id: 't', text: 'Short answers', kind: 'tone' }];
    expect(groupLines(old, true).map((g) => g.label)).toEqual(['Goal', 'Day limits', 'Injuries you mentioned', 'Preferences', 'Travel', 'Tone', 'Added by you', 'From your conversations']);
    expect(groupLines(old, false).map((g) => g.label)).toEqual(['Goal', 'Day limits', 'Niggles to plan around', 'Preferences', 'Travel', 'Note', 'From your conversations']);
    expect([shownCount(old, true), shownCount(old, false)]).toEqual([8, 7]);
    expect(savedWords(new Date(2025, 11, 8, 12).getTime() / 1000)).toBe('Saved 8 Dec 2025');
  });
});

describe('the one-time move of the phone’s older memory to the server', () => {
  const item = (id: string, kind: MemoryKind, text: string, at: number): MemoryItem => ({ id, kind, text, source: 'you', createdAt: at, updatedAt: at });
  const phone = () => [item('a', 'goal', 'London · 3:15', 1), item('b', 'tone', 'Short   answers', 2), item('c', 'travel', 'Away 1 to 3 Dec', 3)];

  it('copies each up with its kind, oldest first, then removes it from the phone; a second run moves nothing', async () => {
    const local = memoryItemsStore(phone());
    const server = new FakeCoach();
    const first = await moveToServer(local, (t, k, m) => server.addLine(t, k, m));
    expect(server.added).toEqual([['London · 3:15', 'goal', true], ['Short answers', 'tone', true], ['Away 1 to 3 Dec', 'travel', true]]);
    expect(first).toMatchObject({ moved: 3, left: [], stopped: false });
    expect(await local.list()).toEqual([]);
    const again = await moveToServer(local, (t, k, m) => server.addLine(t, k, m));
    expect(again.moved).toBe(0);
    expect(server.known).toHaveLength(3);
  });

  it('skips a line the server already has (any case), and drops it from the phone', async () => {
    const local = memoryItemsStore(phone());
    const server = new FakeCoach({ known: [{ id: 's1', text: 'london · 3:15', kind: null }] });
    const r = await moveToServer(local, (t, k, m) => server.addLine(t, k, m));
    expect(server.known.map((l) => l.text)).toEqual(['london · 3:15', 'Short answers', 'Away 1 to 3 Dec']);
    expect(r).toMatchObject({ moved: 3, left: [] });
    expect(await local.list()).toEqual([]);
  });

  it('what doesn’t fit the 12 lines, or is over 140 characters, stays on the phone, with why', async () => {
    const long = item('d', 'note', 'x'.repeat(141), 4);
    const local = memoryItemsStore([...phone(), long]);
    const server = new FakeCoach({ known: Array.from({ length: 11 }, (_, i) => ({ id: `s${i}`, text: `Line ${i}`, kind: null })) });
    const r = await moveToServer(local, (t, k, m) => server.addLine(t, k, m));
    expect(server.known).toHaveLength(12);
    expect(r.left.map((l) => [l.item.id, l.reason])).toEqual([['b', 'full'], ['c', 'full'], ['d', 'too_long']]);
    expect((await local.list()).map((i) => i.id)).toEqual(['b', 'c', 'd']);
    // Room made on the server: the next launch moves the next one up.
    await server.forgetLine('s0');
    const next = await moveToServer(local, (t, k, m) => server.addLine(t, k, m));
    expect(next.moved).toBe(1);
    expect((await local.list()).map((i) => i.id)).toEqual(['c', 'd']);
  });

  it('offline it stops and keeps everything not yet moved for the next launch, listing none as left over', async () => {
    const local = memoryItemsStore(phone());
    const server = new FakeCoach();
    let calls = 0;
    const r = await moveToServer(local, async (t, k, m) => {
      calls += 1;
      if (calls === 2) throw new Offline();
      return server.addLine(t, k, m);
    });
    expect(r).toMatchObject({ moved: 1, left: [], stopped: true });
    expect((await local.list()).map((i) => i.id)).toEqual(['b', 'c']);
    const later = await moveToServer(local, (t, k, m) => server.addLine(t, k, m));
    expect(later).toMatchObject({ moved: 2, stopped: false });
    expect(server.known.map((l) => l.kind)).toEqual(['goal', 'tone', 'travel']);
  });
});

describe('which Coach the app talks to', () => {
  it('with sample data showing, only the stand-in, never the real account', async () => {
    mockStore.set(ACCESS_KEY, 'token');
    forgetTokenCache();
    const realFetch = global.fetch;
    const fetchSpy = jest.fn(async () => { throw new Error('the server must not be asked'); });
    global.fetch = fetchSpy as unknown as typeof fetch;
    try {
      setSampleDataForTests(true);
      const api = defaultCoachApi();
      expect(api).toBeInstanceOf(FakeCoach);
      expect((await api.thread()).messages.length).toBeGreaterThan(0);
      expect(fetchSpy).not.toHaveBeenCalled();
      // Real data: the server, and a failure is the Coach's own error (there is no stand-in to fall back to).
      setSampleDataForTests(false);
      expect(defaultCoachApi()).not.toBeInstanceOf(FakeCoach);
    } finally {
      global.fetch = realFetch;
      setSampleDataForTests(null);
      mockStore.delete(ACCESS_KEY);
    }
  });
});

describe('links under a reply (design N08: plain links to Run detail or Session detail)', () => {
  const q = (id: string, context: CoachMessage['context'] = null): CoachMessage => ({ id, role: 'user', text: 'q', status: 'sent', at: null, context });
  const a = (id: string, extra: Partial<CoachMessage> = {}): CoachMessage => ({ id, role: 'assistant', text: 'a', status: 'done', at: null, ...extra });

  it('a run or session tag stands for a link; other tags do not', () => {
    expect(linkFor({ kind: 'run', id: 'r1', label: 'About · x' })).toEqual({ kind: 'run', id: 'r1', label: 'See the run' });
    expect(linkFor({ kind: 'session', id: 's1', label: 'About · y' })).toEqual({ kind: 'session', id: 's1', label: 'See the session' });
    expect(linkFor({ kind: 'readiness', id: null, label: 'From Today' })).toBeNull();
    expect(linkFor({ kind: 'run', id: null, label: 'About · this run' })).toBeNull();
    expect(linkFor(null)).toBeNull();
  });
  it('each reply takes the link of the question it answers; the server’s own links win; a streaming reply has none', () => {
    const out = withLinks([
      q('1', { kind: 'run', id: 'r1', label: 'About · Wed' }), a('2'),
      q('3'), a('4'),
      q('5', { kind: 'session', id: 's1', label: 'About · Thu' }), a('6', { links: [{ kind: 'run', id: 'r9', label: 'See the run on Tue 1 Dec' }] }),
      q('7', { kind: 'run', id: 'r2', label: 'About · Fri' }), a('8', { status: 'streaming' }),
    ]);
    expect(out.map((m) => m.links ?? null)).toEqual([
      null, [{ kind: 'run', id: 'r1', label: 'See the run' }], null, null, null, [{ kind: 'run', id: 'r9', label: 'See the run on Tue 1 Dec' }], null, null,
    ]);
  });
  it('the server’s links come through the merge', () => {
    const links = [{ kind: 'session' as const, id: 's2', label: 'See tomorrow’s session' }];
    expect(mergeThread([], [{ id: 1, role: 'assistant', text: 'x', status: 'done', links }])[0].links).toEqual(links);
  });
});

// Dec 4: a thumbs-down's sheet sends its one chip as reason and its note as note, with the reply's id (the body itself is
// covered by feedbackApi.test.ts).
describe('the thumbs on a reply', () => {
  it('the stand-in keeps the chip and the note with the reply, and the thumb on the message', async () => {
    const fake = new FakeCoach({ messages: [{ id: 3, role: 'assistant', text: 'Fine.', status: 'done' }] });
    await fake.feedback('3', 'down', { reason: 'too_generic', note: 'Too vague' });
    expect([fake.feedbacks, fake.reasons]).toEqual([[['3', 'down']], [['3', { reason: 'too_generic', note: 'Too vague' }]]]);
    expect((await fake.thread()).messages[0].feedback).toBe('down');
  });
  it('after a reload the server’s rating lights the thumb; without one, the phone’s own stays', () => {
    const local = [{ id: '2', role: 'assistant' as const, text: 'x', status: 'done' as const, at: null, feedback: 'down' as const }];
    expect(mergeThread(local, [{ id: 2, role: 'assistant', text: 'x', status: 'done' }])[0].feedback).toBe('down');
    expect(mergeThread(local, [{ id: 2, role: 'assistant', text: 'x', status: 'done', feedback: 'up' }])[0].feedback).toBe('up');
  });
});

describe('the screenshot switch for a full list (?memory=full)', () => {
  it('only on the web, only with sample data, only when asked; its lines are exactly the limit', () => {
    const { memoryFullFor, fullKnown, phoneLeftovers } = require('./simMemory') as typeof import('./simMemory');
    expect(memoryFullFor('web', true, '?memory=full')).toBe(true);
    expect(memoryFullFor('android', true, '?memory=full')).toBe(false);
    expect(memoryFullFor('ios', true, '?memory=full')).toBe(false);
    expect(memoryFullFor('web', false, '?memory=full')).toBe(false);
    expect(memoryFullFor('web', true, '?insets=pixel')).toBe(false);
    expect(fullKnown()).toHaveLength(12);
    expect(phoneLeftovers(1).every((i) => i.text.length <= 140)).toBe(true);
  });
});
