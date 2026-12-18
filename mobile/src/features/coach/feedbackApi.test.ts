// What a thumbs-down sends to POST /app/api/chat/feedback (Dec 5): the thumb as it always was, then,
// optionally, one of four reason words and the runner's own note. Only with "down", nothing else.
import { beforeEach, describe, expect, it, jest } from '@jest/globals';

const mockStore = new Map<string, string>();
jest.mock('expo-secure-store', () => ({
  getItemAsync: async (k: string) => mockStore.get(k) ?? null,
  setItemAsync: async (k: string, v: string) => { mockStore.set(k, v); },
  deleteItemAsync: async (k: string) => { mockStore.delete(k); },
}));

import { ACCESS_KEY } from '../../api/client';
import { forgetTokenCache } from '../../api/tokens';
import { REPLY_REASONS, serverCoachApi } from './api';

let calls: { url: string; body: Record<string, unknown> }[] = [];

beforeEach(() => {
  mockStore.clear();
  mockStore.set(ACCESS_KEY, 'tok');
  forgetTokenCache();
  calls = [];
  (globalThis as { fetch: unknown }).fetch = jest.fn(async (url: string, init: RequestInit) => {
    calls.push({ url, body: JSON.parse(String(init.body)) });
    return { status: 200, ok: true, json: async () => ({ ok: true }) } as Response;
  });
});

const sent = () => calls.map((c) => c.body);

describe('the feedback body', () => {
  it('the four reason words are exactly the ones the server keeps, each with its chip label', () => {
    expect(REPLY_REASONS.map((r) => [r.code, r.label])).toEqual([
      ['wrong', 'Wrong'], ['too_generic', 'Too generic'], ['too_long', 'Too long'], ['didnt_answer', 'Didn’t answer']]);
  });
  it('a thumb alone is {id, value}, as before', async () => {
    await serverCoachApi().feedback('7', 'up');
    await serverCoachApi().feedback('7', 'down');
    expect(sent()).toEqual([{ id: 7, value: 'up' }, { id: 7, value: 'down' }]);
    expect(calls[0].url).toMatch(/\/app\/api\/chat\/feedback$/);
  });
  it('a thumbs-down carries the reason and the note, as separate fields', async () => {
    await serverCoachApi().feedback('7', 'down', { reason: 'too_generic', note: '  It ignored my knee  ' });
    expect(sent()).toEqual([{ id: 7, value: 'down', reason: 'too_generic', note: 'It ignored my knee' }]);
  });
  it('either one alone is fine', async () => {
    await serverCoachApi().feedback('7', 'down', { reason: 'wrong' });
    await serverCoachApi().feedback('7', 'down', { note: 'Too much about sleep' });
    expect(sent()).toEqual([{ id: 7, value: 'down', reason: 'wrong' }, { id: 7, value: 'down', note: 'Too much about sleep' }]);
  });
  it('a blank note is left out, a note is cut at 1,000 characters', async () => {
    await serverCoachApi().feedback('7', 'down', { reason: 'wrong', note: '   ' });
    await serverCoachApi().feedback('7', 'down', { note: 'a'.repeat(1200) });
    expect(sent()[0]).toEqual({ id: 7, value: 'down', reason: 'wrong' });
    expect((sent()[1].note as string).length).toBe(1000);
  });
  it('a word that is not one of the four is never sent as a reason', async () => {
    await serverCoachApi().feedback('7', 'down', { reason: 'nonsense' as never });
    expect(sent()).toEqual([{ id: 7, value: 'down' }]);
  });
  it('a thumbs-up never carries a reason or a note', async () => {
    await serverCoachApi().feedback('7', 'up', { reason: 'wrong', note: 'x' });
    expect(sent()).toEqual([{ id: 7, value: 'up' }]);
  });
});

describe('how a run felt (Dec 18)', () => {
  it('POST /app/api/chat/feel: the run as a number, the level, where, and the note only when there is one', async () => {
    (globalThis as { fetch: unknown }).fetch = jest.fn(async (url: string, init: RequestInit) => {
      calls.push({ url, body: JSON.parse(String(init.body)) });
      return { status: 200, ok: true, json: async () => ({ ok: true, feel: { activity_id: 42, level: 'hard', note: null } }) } as Response;
    });
    const kept = await serverCoachApi().saveFeel!('42', 'hard', '   ', 'run');
    await serverCoachApi().saveFeel!('42', 'easy', ' Fresh legs ', 'coach');
    expect(calls[0].url).toMatch(/\/app\/api\/chat\/feel$/);
    expect(sent()).toEqual([{ activity_id: 42, level: 'hard', where: 'run' }, { activity_id: 42, level: 'easy', where: 'coach', note: 'Fresh legs' }]);
    expect(kept).toEqual({ activity_id: 42, level: 'hard', note: null });
  });
});
