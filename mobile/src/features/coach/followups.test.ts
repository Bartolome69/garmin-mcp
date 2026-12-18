// Follow-up chips and the run's feel (Dec 18): the done event's extras, the thread merge, and the API client's
// feel calls against the server's shapes (garmin_mcp/chat_pilot.py /feel).
import { describe, expect, it } from '@jest/globals';

import { followupsFor } from './fake';
import { latestChips, mergeThread, type CoachMessage } from './model';
import { applyEvent, toEvent } from './sse';

describe('the done event', () => {
  it('carries at most three chips and the run to ask about; anything malformed is dropped', () => {
    const e = toEvent({ event: 'done', data: JSON.stringify({ id: 7, status: 'done',
      followups: [{ kind: 'tomorrow', text: 'What should I do tomorrow?' }, { kind: 1 }, { kind: 'a', text: 'A' }, { kind: 'b', text: 'B' }, { kind: 'c', text: 'C' }],
      feel_for: { activity_id: 42, level: 'hard', note: null } }) });
    expect(e).toEqual({ type: 'done', id: '7', status: 'done', followups: [{ kind: 'tomorrow', text: 'What should I do tomorrow?' }, { kind: 'a', text: 'A' }, { kind: 'b', text: 'B' }],
      feelFor: { activity_id: 42, level: 'hard', note: null } });
    const old = toEvent({ event: 'done', data: '{"id":7,"status":"done"}' });
    expect(old).toMatchObject({ followups: [], feelFor: null });
  });
  it('puts them on the finished reply', () => {
    const thread: CoachMessage[] = [{ id: 'r', role: 'assistant', text: 'Done.', status: 'streaming', at: 0 }];
    const e = toEvent({ event: 'done', data: JSON.stringify({ id: 'r', status: 'done', followups: [{ kind: 'tomorrow', text: 'T' }] }) })!;
    const out = applyEvent(thread, { userId: 'u', replyId: 'r' }, e, 0).thread;
    expect(latestChips(out)).toEqual({ id: 'r', followups: [{ kind: 'tomorrow', text: 'T' }], feelFor: null });
  });
});

describe('the thread from the server', () => {
  it('the server decides which reply has chips: a reply it no longer sends them for loses them', () => {
    const local: CoachMessage[] = [{ id: '2', role: 'assistant', text: 'x', status: 'done', at: null, followups: [{ kind: 'tomorrow', text: 'T' }] }];
    expect(mergeThread(local, [{ id: 2, role: 'assistant', text: 'x', status: 'done' }])[0].followups).toEqual([]);
    const kept = mergeThread([], [{ id: 2, role: 'assistant', text: 'x', status: 'done', followups: [{ kind: 'next_key', text: 'N' }], feel_for: { activity_id: 5, level: null, note: null } }]);
    expect(latestChips(kept)).toEqual({ id: '2', followups: [{ kind: 'next_key', text: 'N' }], feelFor: { activity_id: 5, level: null, note: null } });
  });
  it('a failed or cut-off reply has none', () => {
    expect(latestChips([{ id: '1', role: 'assistant', text: 'x', status: 'partial', at: 0, followups: [{ kind: 'tomorrow', text: 'T' }] }])).toBeNull();
  });
});

describe('the stand-in Coach follows the server’s rule', () => {
  it('at most three, never the chip just tapped, Review my week last on a Sunday or Monday only', () => {
    expect(followupsFor('run_review', undefined, '2026-12-16').map((f) => f.kind)).toEqual(['tomorrow', 'next_key', 'compare_week']); // Wednesday
    expect(followupsFor('run_review', 'tomorrow', '2026-12-16').map((f) => f.kind)).toEqual(['next_key', 'compare_week']);
    expect(followupsFor('plan', undefined, '2026-12-20').map((f) => f.kind)).toEqual(['tomorrow', 'next_key', 'review_week']); // Sunday
    expect(followupsFor('plan', undefined, '2026-12-21').at(-1)?.kind).toBe('review_week'); // Monday
    expect(followupsFor('weekly_review', undefined, '2026-12-21').map((f) => f.kind)).not.toContain('review_week');
  });
});
