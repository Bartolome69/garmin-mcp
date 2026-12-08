import { describe, expect, it } from '@jest/globals';

import { opens, openTarget } from './open';

const base = { id: 'g812345', type: 'intervals' as const, done: true, detail: null };

describe('where a Week row opens', () => {
  it('a done session opens its recorded run by the activity id, never by the session id', () => {
    expect(openTarget({ ...base, runId: '19876543210' })).toEqual({ pathname: '/plan/run/[id]', params: { id: '19876543210' } });
  });
  it('a past session with a matched run opens it even when the server did not mark it done', () => {
    expect(openTarget({ ...base, id: 'p3-2026-12-01', done: false, runId: '1234' })).toEqual({ pathname: '/plan/run/[id]', params: { id: '1234' } });
  });
  it('a done session with no run named opens its session screen, so the press still lands somewhere', () => {
    expect(openTarget(base)).toEqual({ pathname: '/plan/session/[id]', params: { id: 'g812345' } });
    expect(opens(base)).toBe(true);
  });
  it('a done row whose own id is an activity id (an older answer) opens that run', () => {
    expect(openTarget({ ...base, id: '5002' })).toEqual({ pathname: '/plan/run/[id]', params: { id: '5002' } });
  });
  it('a planned session opens its steps; one with no steps and a rest day open nothing', () => {
    const detail = { meta: '', structure: [], legend: [], steps: [], adjustable: false };
    expect(openTarget({ ...base, done: false, detail })).toEqual({ pathname: '/plan/session/[id]', params: { id: 'g812345' } });
    expect(openTarget({ ...base, done: false })).toBeNull();
    expect(openTarget({ ...base, type: 'rest', runId: '1' })).toBeNull();
    expect(opens({ ...base, done: false })).toBe(false);
  });
});
