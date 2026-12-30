// Plan · Week's matching, as the PWA's week has it (Dec 10): a session counted by a run on another day shows on the day
// it was run, under that day's own session and without the day's name again, saying "Moved from Wed 9 · Change"; its
// own day reads as a rest day (the server sends it so, native._week_view). Change opens the Change sheet, whose choices
// go to the web app's own routes (matchApi). An older server sends no line, and the week draws as before.
import { describe, expect, it, jest } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';

import { ThemeProvider } from '../../theme/ThemeProvider';
import { planAt, planVM } from '../../testing/plans';
import { matchPrompt } from './matchLine';
import type { ExtraRun, PlanSession, PlanVM } from './model';
import { PlanView, type PlanActions } from './PlanView';
import ChangeSheet from '../../app/(tabs)/plan/change';

let mockShown: PlanVM | null = null;
jest.mock('./PlanProvider', () => ({ usePlan: () => ({ shown: mockShown }) }));
jest.mock('expo-router', () => ({ useLocalSearchParams: () => ({ id: 'g12' }), useRouter: () => ({ back: jest.fn() }) }));

jest.mock('../../api/client', () => ({ postJson: jest.fn(async () => ({ message: 'ok' })) }));
// eslint-disable-next-line @typescript-eslint/no-require-imports
const client = require('../../api/client') as { postJson: jest.Mock };
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { applyMatch } = require('./matchApi') as typeof import('./matchApi');

const session = (over: Partial<PlanSession>): PlanSession => ({
  id: 'x', date: '2026-11-30', type: 'easy', typeLabel: 'Easy', title: '8km easy', sub: 'Easy · 8 km', distanceKm: 8,
  done: true, watch: null, detail: null, ...over,
});

const base: PlanVM = planVM(planAt(26, 13));
const actions = (): PlanActions => ({
  open: jest.fn(), openRun: jest.fn(), move: jest.fn(), moveAnyway: jest.fn(), keep: jest.fn(),
  life: jest.fn(), newWorkout: jest.fn(), refresh: jest.fn(), change: jest.fn(), changeMatch: jest.fn(),
});

/** This week's third day holds its own run and the second day's session, moved onto it. */
function moved(): { vm: PlanVM; own: PlanSession; move: PlanSession; day: string } {
  const vm: PlanVM = JSON.parse(JSON.stringify(base));
  const week = vm.weeks.find((w) => w.start === vm.currentWeek)!;
  const [, wed, thu] = week.days;
  const own = session({ id: 'g13', date: thu.date, outcome: 'short', distanceKm: 7.2, plannedKm: 8 });
  const move = session({ id: 'g12', date: wed.date, title: '6km easy', outcome: 'short', distanceKm: 5.4, plannedKm: 6,
    matchLine: 'Moved from Wed 9', matchAid: '913', scheduleId: 12 });
  wed.sessions = [{ id: `rest-${wed.date}`, date: wed.date, type: 'rest', typeLabel: 'Rest', title: 'Rest', sub: 'Rest day',
    distanceKm: null, done: true, watch: null, detail: null }];
  thu.sessions = [own, move];
  week.pick = [{ scheduleId: 12, label: 'Wed · 6km easy' }, { scheduleId: 13, label: 'Thu · 8km easy' }];
  return { vm, own, move, day: thu.date };
}

async function draw(vm: PlanVM, a: PlanActions) {
  return await render(
    <ThemeProvider>
      <PlanView vm={vm} tab="Week" onTab={jest.fn()} shown={vm.currentWeek} onShown={jest.fn()} pending={null} brand
        fresh={null} width={390} actions={a} />
    </ThemeProvider>,
  );
}

describe('a run counted on another day', () => {
  it('shows under the day it was run, without the day named twice, saying where it moved from', async () => {
    const { vm, move, day } = moved();
    await draw(vm, actions());
    const rows = within(screen.getByTestId(`day-${day}`));
    expect(rows.getByText('8km easy')).toBeTruthy();
    expect(rows.getByText('6km easy')).toBeTruthy();
    const second = within(screen.getByTestId(`row-${move.id}`));
    const n = String(Number(day.slice(8)));
    expect(second.queryByText(n)).toBeNull();
    expect(screen.getByTestId(`match-${move.id}`)).toBeTruthy();
    expect(screen.getByText(/Moved from Wed 9/)).toBeTruthy();
  });

  it('opens the Change sheet from its line, and from the row as a screen-reader action', async () => {
    const { vm, move } = moved();
    const a = actions();
    await draw(vm, a);
    await fireEvent.press(screen.getByTestId(`change-${move.id}`));
    expect(a.changeMatch).toHaveBeenCalledWith(move.id);
    const row = screen.getByTestId(`open-${move.id}`);
    expect(row.props.accessibilityActions.map((x: { name: string }) => x.name)).toContain('change');
    expect(row.props.accessibilityLabel).toContain('Moved from Wed 9');
  });

  it('has no Change on a session without a line, or from an older server', async () => {
    const { vm, own } = moved();
    await draw(vm, actions());
    expect(screen.queryByTestId(`change-${own.id}`)).toBeNull();
  });
});

describe('a session saved as several recordings', () => {
  it('can have any but its longest taken out, from the Change sheet', async () => {
    const { vm, move } = moved();
    Object.assign(vm.weeks.flatMap((w) => w.days.flatMap((d) => d.sessions)).find((s) => s.id === move.id)!, {
      matchLine: '2 runs counted together', matchParts: [{ aid: '914', label: 'Take out the 1.7 km run at 07:31' }],
    });
    mockShown = vm;
    await render(<ThemeProvider><ChangeSheet /></ThemeProvider>);
    await fireEvent.press(screen.getByText('Take out the 1.7 km run at 07:31'));
    expect(client.postJson).toHaveBeenLastCalledWith('/app/api/match', { action: 'extra', activity_id: '914' });
  });
});

describe('matchPrompt', () => {
  it('asks a question first, then the line; nothing without the run it acts on', () => {
    expect(matchPrompt({ matchLine: 'Rest left as is', matchAid: '911' })).toEqual({ line: 'Rest left as is', link: 'Change' });
    expect(matchPrompt({ matchLine: 'Rest left as is', matchAid: null })).toEqual({ line: null, link: 'Change' });
    expect(matchPrompt({ matchAid: '9', followup: { text: 'You did 7.3 of 10 km.', add: 'Add', scheduleId: 11 } }))
      .toEqual({ line: 'You did 7.3 of 10 km.', link: 'Choose' });
    const q: Pick<ExtraRun, 'matchLine' | 'matchAid' | 'question'> = { matchAid: '905', question: { text: 'Was this Wed or Thu?', options: [] } };
    expect(matchPrompt(q)).toEqual({ line: 'Was this Wed or Thu?', link: 'Choose' });
  });
});

describe('applyMatch', () => {
  it("posts to the web app's own routes, with ids as the server reads them", async () => {
    await applyMatch({ kind: 'session', aid: '913', scheduleId: 13 });
    expect(client.postJson).toHaveBeenLastCalledWith('/app/api/match', { action: 'session', activity_id: '913', schedule_id: '13' });
    await applyMatch({ kind: 'undo', aid: '913' });
    expect(client.postJson).toHaveBeenLastCalledWith('/app/api/match', { action: 'undo', activity_id: '913' });
    await applyMatch({ kind: 'partial', choice: 'reopen', scheduleId: 11 });
    expect(client.postJson).toHaveBeenLastCalledWith('/app/api/partial', { choice: 'reopen', schedule_id: '11' });
  });
});
