// The sample's stand-in for the server's Not feeling 100% (synthetic only): the server's shape and words, by the session's
// kind, on the persona's week (Fri 27 Nov: a tempo today, a long run on Sunday).
import { describe, expect, it, jest } from '@jest/globals';

import { usePersonaWeek } from '../../testing/persona/mocks';
import { sampleNot100, sampleNot100Apply } from './not100';
jest.mock('./planVM', () => require('../../testing/persona/mocks').planModule());
usePersonaWeek();

const labels = (day: string, coach = false) => sampleNot100(day, coach).options.map((o) => o.label);

describe('the sample’s Not feeling 100%', () => {
  it('a hard session: Make it easy, Lighter run, Swap, Skip, then the days off and the ask', () => {
    expect(labels('2026-11-27')).toEqual(['Make it easy', 'Lighter run', expect.stringMatching(/^Swap with/), 'Skip this run', 'A few days off', 'Talk it through with Claude']);
  });

  it('a long run: Lighter run, Swap, Skip, each naming its own day', () => {
    const n = sampleNot100('2026-11-29', false);
    expect(n.day).toBe('Sunday');
    expect(n.options.slice(0, 3).map((o) => o.label)).toEqual(['Lighter run', expect.stringMatching(/^Swap with/), 'Skip this run']);
    expect(n.options[0].said).toMatch(/^Sunday's \d+(\.\d)? km becomes \d+(\.\d)? km, at the same pace\.$/);
    expect(n.options[2].said).toMatch(/^Sunday's .* comes off\./);
  });

  it('2, 3 or 5 days off, each saying what comes off and the week’s new total; the ask points to Coach for its people', () => {
    const off = sampleNot100('2026-11-27', true).options.find((o) => o.choice === 'days_off')!;
    expect(off.spans!.map((s) => s.label)).toEqual(['2 days', '3 days', '5 days']);
    for (const s of off.spans!) expect(s.totals?.[0]?.label).toBe('This week');
    expect(sampleNot100('2026-11-27', true).options.find((o) => o.choice === 'ask')!.coach?.text).toBe("I'm not feeling 100% today. Can you help me adjust my week?");
    expect(sampleNot100('2026-11-29', true).options.find((o) => o.choice === 'ask')!.coach?.text).toBe("I'm not feeling 100% for Sunday's session. Can you help me adjust my week?");
    expect(sampleNot100('2026-11-27', false).options.find((o) => o.choice === 'ask')!.coach).toBeNull();
  });

  it('the change answers with the watch’s words and the steps that put it back', () => {
    const r = sampleNot100Apply('2026-11-27', { choice: 'skip', schedule_id: null });
    expect(r.watch_said).toBe('Removed from your watch.');
    expect(r.undo.length).toBe(1);
    expect(sampleNot100Apply('2026-11-27', { choice: 'easy', schedule_id: null }).watch_said).toBe('Updated on your watch. Arrives at next sync.');
  });
});
