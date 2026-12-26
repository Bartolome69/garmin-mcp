// Plan · Week's runs not on the plan and each session's outcome, as the web week says them: an "Extra" row on its
// day that opens its run and is never moved, and "Over · 12.4 of 10 km", "Short", "Missed" on the sessions. All of it
// from the server's typed fields (native._week_view); an older server sends none of it and the week draws as before.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen } from '@testing-library/react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { planAt, planVM } from '../../testing/plans';
import type { ExtraRun, PlanSession, PlanVM } from './model';
import { PlanView, type PlanActions } from './PlanView';
import { doneLine, extraLine, outcomeLine, weekProgress } from './weekProgress';

const session = (over: Partial<PlanSession>): PlanSession => ({
  id: 'x', date: '2026-11-30', type: 'easy', typeLabel: 'Easy', title: '8 km easy', sub: 'Easy · 8 km', distanceKm: 8,
  done: true, watch: null, detail: null, ...over,
});
const extra = (over: Partial<ExtraRun> = {}): ExtraRun => ({
  id: 'x905', date: '2026-12-03', title: 'Lunch run', typeLabel: 'Extra', sport: 'run', km: 5.3, minutes: 29,
  sub: 'Not on the plan · 28:40', runId: '905', ...over,
});

describe('outcomeLine', () => {
  it('says Over and Short with what was run of what was planned, off beyond 15%', () => {
    expect(outcomeLine(session({ outcome: 'over', distanceKm: 12.4, plannedKm: 10 }))).toEqual({ word: 'Over', detail: '12.4 of 10 km', off: true });
    expect(outcomeLine(session({ outcome: 'short', distanceKm: 4.8, plannedKm: 6 }))).toEqual({ word: 'Short', detail: '4.8 of 6 km', off: true });
    expect(outcomeLine(session({ outcome: 'over', distanceKm: 11.2, plannedKm: 10 }))?.off).toBe(false);
  });
  it('says Missed with the km it planned, and nothing for on target, a session to come or an older server', () => {
    expect(outcomeLine(session({ outcome: 'missed', done: false, distanceKm: 6, plannedKm: 6 }))).toEqual({ word: 'Missed', detail: '6 km planned', off: true });
    expect(outcomeLine(session({ outcome: 'on', plannedKm: 8 }))).toBeNull();
    expect(outcomeLine(session({ done: false }))).toBeNull();
    expect(outcomeLine(session({}))).toBeNull();
  });
});

describe('doneLine', () => {
  it('says what was run of what was planned with the pace, or a strength session\'s time against its minutes', () => {
    expect(doneLine(session({ distanceKm: 10.1, plannedKm: 10, donePace: '5:15/km', doneTime: '53m 02s' }))).toBe('10.1 of 10 km · 5:15/km');
    expect(doneLine(session({ type: 'strength', distanceKm: null, plannedMinutes: 27, doneTime: '44m 42s' }))).toBe('~27 min · 44m 42s done');
    expect(doneLine(session({ plannedKm: 8 }))).toBeNull();
    expect(doneLine(session({ done: false, donePace: '5:15/km' }))).toBeNull();
  });
  it('is part of Over and Short, once', () => {
    expect(outcomeLine(session({ outcome: 'short', distanceKm: 4.8, plannedKm: 6, donePace: '5:26/km' }))?.detail).toBe('4.8 of 6 km · 5:26/km');
  });
});

describe('extraLine', () => {
  it('puts the distance before the server\'s words, or the minutes when there is no distance', () => {
    expect(extraLine(extra())).toBe('5.3 km · Not on the plan · 28:40');
    expect(extraLine(extra({ km: null }))).toBe('29 min · Not on the plan · 28:40');
  });
});

const plan = planAt(26, 13);
const base: PlanVM = planVM(plan);
const actions = (): PlanActions => ({
  open: jest.fn(), openRun: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), change: jest.fn(),
});

/** This week with an extra run on its first day and an Over on its first running session. */
function withExtras(): { vm: PlanVM; run: ExtraRun; over: PlanSession } {
  const vm: PlanVM = JSON.parse(JSON.stringify(base));
  const week = vm.weeks.find((w) => w.start === vm.currentWeek)!;
  const first = week.days[0];
  const run = extra({ date: first.date });
  first.extras = [run];
  const over = session({ id: 'g42', date: week.days[1].date, type: 'tempo', typeLabel: 'Tempo', title: 'Tempo', sub: 'Tempo · 12.4 km',
    outcome: 'over', distanceKm: 12.4, plannedKm: 10 });
  week.days[1].sessions = [over];
  return { vm, run, over };
}

async function draw(vm: PlanVM, a: PlanActions) {
  return await render(
    <ThemeProvider>
      <PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={vm.currentWeek} onShown={jest.fn()} pending={null} brand
        fresh={null} width={390} actions={a} />
    </ThemeProvider>,
  );
}

describe('the Week tab', () => {
  it('draws an extra run under its day, says what it is, and opens its run', async () => {
    const { vm, run } = withExtras();
    const a = actions();
    await draw(vm, a);
    const row = screen.getByTestId(`extra-${run.id}`);
    expect(screen.getByText('Lunch run')).toBeTruthy();
    expect(screen.getByText('5.3 km · Not on the plan · 28:40')).toBeTruthy();
    expect(row.props.accessibilityLabel).toContain('Extra, Lunch run');
    await fireEvent.press(row);
    expect(a.openRun).toHaveBeenCalledWith('905');
    expect(a.open).not.toHaveBeenCalled();
  });

  it('tags a session run long as Over, with what was run of what was planned', async () => {
    const { vm, over } = withExtras();
    await draw(vm, actions());
    expect(screen.getByTestId(`outcome-${over.id}`)).toBeTruthy();
    expect(screen.getByText('Over · 12.4 of 10 km')).toBeTruthy();
  });

  it('a done session says its pace, an optional one says so, and a doubled workout names its other day', async () => {
    const { vm } = withExtras();
    const week = vm.weeks.find((w) => w.start === vm.currentWeek)!;
    week.days[1].sessions = [session({ id: 'g1', date: week.days[1].date, distanceKm: 10.1, plannedKm: 10, outcome: 'on', donePace: '5:15/km' })];
    week.days[5].sessions = [session({ id: 'g2', date: week.days[5].date, done: false, optional: true, alsoOn: 'Wed 16' })];
    await draw(vm, actions());
    expect(screen.getByText('10.1 of 10 km · 5:15/km')).toBeTruthy();
    expect(screen.getByTestId('optional-g2')).toBeTruthy();
    expect(screen.getByTestId('also-g2')).toHaveTextContent('Also on Wed 16. Open one to skip it.');
    expect(screen.queryByTestId('optional-g1')).toBeNull();
  });

  it('draws as before when the server sends neither (an older server)', async () => {
    await draw(base, actions());
    expect(screen.queryByTestId(/^extra-/)).toBeNull();
    expect(screen.queryByTestId(/^outcome-/)).toBeNull();
  });

  it('counts the week\'s done km from the server when it sends it (the extra runs in it)', () => {
    const { vm } = withExtras();
    const week = { ...vm.weeks.find((w) => w.start === vm.currentWeek)!, doneKm: 30.6 };
    expect(weekProgress(week, null, week.start).doneKm).toBe(30.6);
  });
});
