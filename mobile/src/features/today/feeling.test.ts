// The choices for each feeling (feeling.ts): two or three, today's-session changes only when the next session is today's,
// "A bit sick" never offers a hard swap or Go as planned, and the new week's caps line starts with the feeling.
import { describe, expect, it } from '@jest/globals';

import { sampleProposal } from '../sample/proposals';
import { samplePlanVM } from '../sample/planVM';
import { feelingChoices, feelingKicker, FEELINGS, isFeeling, type Feeling } from './feeling';
import type { TodayOption, TodaySession } from './model';

const TODAY = '2026-12-04';
const session = (type: TodaySession['type'], date = TODAY): TodaySession => ({
  id: `${date}-${type}`, date, type, typeLabel: type, title: 'A session', meta: '', structure: [], legend: [], watch: { state: 'on_watch', at: null },
});
const OPTIONS: TodayOption[] = [
  { kind: 'as_planned', title: 'Go as planned', sub: '' }, { kind: 'swap', title: 'Swap a day', sub: '' }, { kind: 'rest', title: 'Rest and recover', sub: '' },
];
const keys = (f: Feeling, s: TodaySession | null) => feelingChoices(f, s, TODAY, OPTIONS).map((c) => c.key);

describe('feelingChoices', () => {
  it('a hard session today', () => {
    const s = session('intervals');
    expect(keys('tired', s)).toEqual(['easier', 'rest', 'ease_off']);
    expect(keys('sore', s)).toEqual(['gentle', 'rest', 'swap']);
    expect(keys('sick', s)).toEqual(['rest', 'ease_off', 'gentle']);
    expect(keys('stressed', s)).toEqual(['easier', 'swap', 'ease_off']);
  });
  it('an easy session today: no Make it easier', () => {
    const s = session('easy');
    expect(keys('tired', s)).toEqual(['rest', 'ease_off', 'as_planned']);
    expect(keys('stressed', s)).toEqual(['swap', 'ease_off', 'as_planned']);
  });
  it('the next session is another day: only the days-ahead changes (the server’s easier, rest and swap are today’s)', () => {
    const s = session('long', '2026-12-06');
    expect(keys('tired', s)).toEqual(['ease_off', 'as_planned']);
    expect(keys('sore', s)).toEqual(['gentle', 'ease_off']);
    expect(keys('sick', s)).toEqual(['ease_off', 'gentle']);
    expect(keys('stressed', s)).toEqual(['ease_off', 'as_planned']);
  });
  it('always two or three, and the requests are the engines’ own kinds', () => {
    for (const f of FEELINGS) {
      for (const s of [session('tempo'), session('easy'), session('long', '2026-12-06'), session('race')]) {
        const c = feelingChoices(f.key, s, TODAY, OPTIONS);
        expect(c.length).toBeGreaterThanOrEqual(2);
        expect(c.length).toBeLessThanOrEqual(3);
        for (const x of c) {
          if (x.request?.kind === 'life') expect([x.request.reason, x.request.since]).toEqual([x.key === 'gentle' ? 'niggle' : 'unwell', TODAY]);
        }
      }
    }
    // "A bit sick" never offers Go as planned or a swap.
    for (const s of [session('tempo'), session('easy'), session('long', '2026-12-06')]) {
      expect(keys('sick', s)).not.toContain('as_planned');
      expect(keys('sick', s)).not.toContain('swap');
    }
  });
  it('a race day is never changed from here', () => {
    expect(keys('tired', session('race'))).toEqual(['ease_off', 'as_planned']);
  });
});

describe('feelingKicker and isFeeling', () => {
  it('starts the caps line with the feeling', () => {
    expect(feelingKicker('tired', 'Not feeling 100% · since today')).toBe('Tired · since today');
    expect(feelingKicker('sore', 'Niggle or injury · since today')).toBe('Sore · since today');
    expect(feelingKicker('stressed', 'Make it easier · today')).toBe('Stressed or poor sleep · Make it easier · today');
  });
  it('knows the four words and nothing else', () => {
    expect(['tired', 'sore', 'sick', 'stressed'].every(isFeeling)).toBe(true);
    expect([undefined, '', 'happy', 'Tired'].some(isFeeling)).toBe(false);
  });
});

describe('the sample plan, eased off for a feeling', () => {
  const days = samplePlanVM(TODAY, false).weeks.flatMap((w) => w.days);
  const first = (t: string[]) => days.find((d) => d.date >= TODAY && d.sessions.some((x) => t.includes(x.type) && !x.done))!;

  it('a long run in the window gets shorter, so a few days with nothing hard left still change', () => {
    const day = first(['long']);
    const before = day.sessions.find((x) => x.type === 'long')!.distanceKm!;
    const p = sampleProposal({ kind: 'life', reason: 'unwell', since: day.date }, false, day.date);
    const long = p.days.find((d) => d.date === day.date)!;
    expect(long.changed).toBe(true);
    expect(long.after?.distanceKm).toBe(Math.round(before * 0.7 * 2) / 2);
    expect(p.rule).toBe('Not feeling 100%: no hard sessions for 3 days, this week at most 70% of planned');
    expect(p.ops.every((o) => o.kind === 'replace')).toBe(true);
  });

  it('a hard day in the window becomes an easy one', () => {
    const day = first(['intervals', 'tempo']);
    const p = sampleProposal({ kind: 'life', reason: 'unwell', since: day.date }, false, day.date);
    expect(p.days.find((d) => d.date === day.date)?.after?.type).toBe('easy');
  });
});
