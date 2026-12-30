// Plan · Week's numbers (design N05) and the Next week card: every number from what the app holds, nothing parsed, nothing invented.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import type { PlanDay, PlanSession, PlanWeek } from './model';
import { NEXT_WEEK_STATE, NextWeekCard } from './NextWeekCard';
import { planModel } from './planModel';
import { setUnits } from '../../domain/units';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import {
  hardWords, headingWords, isHard, nextSessionId, nextWeekFigure, progressKmWords, progressShare, targetsLine, weekProgress,
} from './weekProgress';

const session = (over: Partial<PlanSession>): PlanSession => ({
  id: 'x', date: '2026-11-30', type: 'easy', typeLabel: 'Easy', title: '8 km easy', sub: 'Easy · 8 km', distanceKm: 8,
  done: false, watch: null, detail: null, ...over,
});
const day = (date: string, sessions: PlanSession[], today = false): PlanDay => ({ date, dow: 'MON', day: Number(date.slice(8)), today, sessions });
const week = (days: PlanDay[], over: Partial<PlanWeek> = {}): PlanWeek => ({ start: days[0].date, number: 5, title: '', summary: '', days, ...over });

describe('weekProgress', () => {
  const w = week([
    day('2026-11-30', [session({ id: 'a', type: 'rest', distanceKm: null, done: true })]),
    day('2026-12-01', [session({ id: 'b', date: '2026-12-01', type: 'intervals', distanceKm: 11.2, doneKm: 10.7, done: true })]),
    day('2026-12-02', [session({ id: 'c', date: '2026-12-02', distanceKm: 8, done: true })], true),
    day('2026-12-03', [session({ id: 'd', date: '2026-12-03', distanceKm: 6 })]),
    day('2026-12-05', [session({ id: 'e', date: '2026-12-05', type: 'race', distanceKm: 21.1 })]),
  ]);

  it('sums the done sessions (their recorded km when sent) and counts the hard ones', () => {
    const p = weekProgress(w, null, '2026-11-30');
    expect(p.doneKm).toBe(18.7);
    expect(p.plannedKm).toBeNull();
    expect(p.hard).toEqual({ done: 1, planned: 2 });
    expect(progressKmWords(p)).toBe('18.7 km done');
    expect(hardWords(p)).toBe('1 of 2 hard');
    expect(progressShare(p)).toBeNull();
  });

  it('takes the typed totals when the server sends them', () => {
    const p = weekProgress({ ...w, doneKm: 19, plannedKm: 60 }, null, '2026-11-30');
    expect(progressKmWords(p)).toBe('19 of 60 km');
    expect(progressShare(p)).toBeCloseTo(19 / 60);
  });

  it('before the week is held: the plan model\'s planned km only, never a done count', () => {
    const model = planModel(PERSONA_PLAN.plan!, PERSONA_PLAN.today);
    const monday = model.weekList[4].start;
    const p = weekProgress(null, model, monday);
    expect(p.doneKm).toBeNull();
    expect(p.hard).toBeNull();
    expect(progressKmWords(p)).toBe(`${model.weekList[4].km} km planned`);
  });

  it('nothing known: no words at all', () => {
    expect(progressKmWords(weekProgress(null, null, '2026-11-30'))).toBeNull();
    expect(hardWords(weekProgress(null, null, '2026-11-30'))).toBeNull();
  });

  it('the ring: the first session not done, not rest, from today, and only in the week that holds today', () => {
    expect(nextSessionId(w, '2026-12-02')).toBe('d');
    expect(nextSessionId(w, '2026-12-10')).toBeNull();
    expect(nextSessionId(null, '2026-12-02')).toBeNull();
  });

  it('says where the week is heading when the server does, in the runner\'s unit', () => {
    const at = (over: Partial<PlanWeek>) => headingWords(weekProgress({ ...w, doneKm: 53, plannedKm: 79, ...over }, null, '2026-11-30'));
    expect(at({ headingKm: 76 })).toBe('on course for 76');
    expect(at({})).toBeNull();
    expect(at({ headingKm: 79 })).toBeNull();
    expect(at({ headingKm: 76, plannedKm: null })).toBeNull();
    setUnits('mi');
    try { expect(at({ headingKm: 76 })).toBe('on course for 47.2'); } finally { setUnits('km'); }
  });

  it('takes the server\'s hard count, none included, over its own', () => {
    expect(hardWords(weekProgress({ ...w, hard: { done: 1, planned: 1 } }, null, '2026-11-30'))).toBe('1 of 1 hard');
    expect(hardWords(weekProgress({ ...w, hard: null }, null, '2026-11-30'))).toBeNull();
  });

  it('hard means quality and race, not the long run, as on the web', () => {
    expect(['tempo', 'intervals', 'race'].every((t) => isHard(t as never))).toBe(true);
    expect(['easy', 'long', 'recovery', 'strength', 'rest', 'other'].some((t) => isHard(t as never))).toBe(false);
  });
});

describe('targetsLine', () => {
  it('the server\'s own line when no typed target is sent (never parsed)', () => {
    expect(targetsLine(session({ sub: 'Tempo · 10 km · 4:23–4:28 /km' }))).toBe('Tempo · 10 km · 4:23–4:28 /km');
  });
  it('the typed targets in the design\'s order', () => {
    expect(targetsLine(session({ distanceKm: 6, minutes: 30, hrText: '115–140 bpm' }))).toBe('6 km · ~30 min · 115–140 bpm');
    expect(targetsLine(session({ distanceKm: 8, doneKm: 7.9, paceText: '5:11/km' }))).toBe('7.9 of 8 km · 5:11/km');
  });
  it('a Next week row\'s figure: km, else minutes, else nothing', () => {
    expect(nextWeekFigure(session({ distanceKm: 10 }))).toBe('10 km');
    expect(nextWeekFigure(session({ distanceKm: null, minutes: 27 }))).toBe('~27 min');
    expect(nextWeekFigure(session({ distanceKm: null }))).toBeNull();
  });
});

describe('NextWeekCard', () => {
  const next = week([
    day('2026-12-07', [session({ id: 's', date: '2026-12-07', type: 'strength', title: 'Full body', distanceKm: null, minutes: 27 })]),
    day('2026-12-08', [session({ id: 'r', date: '2026-12-08', type: 'rest', title: 'Rest day', distanceKm: null })]),
    day('2026-12-09', [session({ id: 't', date: '2026-12-09', type: 'tempo', title: 'Threshold 3 × 3 km', distanceKm: 15.4 })]),
  ]);

  it('says the week, its planned km and one row a day, and See next week goes there', async () => {
    const onSee = jest.fn();
    await render(<ThemeProvider><NextWeekCard title="Week 6 of 25 · Base" range="7 to 13 Dec" plannedKm={70} week={next} state={null} onSee={onSee} /></ThemeProvider>);
    expect(screen.getByTestId('next-week-km')).toHaveTextContent('70 km planned');
    expect(screen.getByTestId('next-week-sub')).toHaveTextContent('Week 6 of 25 · Base · 7 to 13 Dec');
    expect(screen.getByTestId('next-week-sub').props.accessibilityLabel).toBe('Week 6 of 25, Base, 7 to 13 Dec');
    expect(screen.getByLabelText('Mon, Full body, ~27 min')).toBeTruthy();
    expect(screen.getByLabelText('Mon, rest day')).toBeTruthy();
    expect(screen.getByLabelText('Mon, Threshold 3 × 3 km, 15.4 km')).toBeTruthy();
    await fireEvent.press(screen.getByTestId('next-week-see'));
    expect(onSee).toHaveBeenCalled();
  });

  it('leaves out the km it does not know, and says the state while the week is not here', async () => {
    await render(<ThemeProvider><NextWeekCard title="Week 6 of 25 · Base" range="7 to 13 Dec" plannedKm={null} week={null} state="offline" onSee={jest.fn()} /></ThemeProvider>);
    expect(screen.queryByTestId('next-week-km')).toBeNull();
    expect(screen.getByTestId('next-week-state')).toHaveTextContent(NEXT_WEEK_STATE.offline);
    expect(screen.queryByTestId('next-2026-12-07')).toBeNull();
  });
});
