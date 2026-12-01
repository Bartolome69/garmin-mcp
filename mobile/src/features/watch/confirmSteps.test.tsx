// The watch confirm lists exactly what Garmin receives (milestone 14): the steps of the workout
// an operation carries, in the received form (domain/workout.ts, held to the server's function by
// the shared fixtures), and a workout with a problem is never confirmed.
import { describe, expect, it } from '@jest/globals';
import { fireEvent, render, screen, within } from '@testing-library/react-native';
import { act, renderHook } from '@testing-library/react-native';
import type { ReactNode } from 'react';

import { defaultEfforts } from '../../domain/paces';
import { received, stepLines } from '../../domain/workout';
import { ThemeProvider } from '../../theme/ThemeProvider';
import { setReps, template, toWorkout } from '../builder/editor';
import { buildProposal, builtFrom } from '../builder/model';
import { confirmProblem, type Proposal } from './model';
import { sendProposal } from './proposals';
import { ConfirmSheet, stepsFor } from './Sheets';
import { memoryStore } from './store';
import { FakeGarmin } from './transport';
import { useWatch, WatchProvider } from './WatchProvider';
import { PERSONA_PLAN } from '../../testing/persona/plan';
import { findSession } from '../plan/model';

const found = defaultEfforts();
const conn = { provider: 'Garmin', device: 'Forerunner 965', syncedAt: null };
const intervals = received(toWorkout(setReps(template('intervals'), 6), found));
const built = (date = '2026-12-04') => buildProposal(builtFrom(intervals, { found, date, type: 'intervals' }), { id: 'built-1', date });

const draw = (p: Proposal, problem: string | null = null, onConfirm = () => {}) =>
  render(<ThemeProvider initial="dark"><ConfirmSheet p={p} connection={conn} onConfirm={onConfirm} onBack={() => {}} problem={problem} /></ThemeProvider>);

const lines = () => within(screen.getByTestId('confirm-steps')).getAllByText(/./).map((n) => n.props.children as string);

describe('what the sheet lists is what Garmin receives', () => {
  it('a built workout: every step, in the order the watch runs them, as the one function words them', async () => {
    await draw(built());
    expect(lines()).toEqual(stepLines(intervals).map((l) => l.text));
    expect(lines()).toEqual(['Warm-up · 10 min · 5:39–6:23 /km', '6 ×', 'Run · 1 km · 4:30–4:40 /km', 'Recover · 2 min · jog', 'Cool-down · 10 min · 5:39–6:23 /km']);
    expect(screen.getByText('This is exactly what Forerunner 965 gets')).toBeTruthy();
    // There is no separate "Targets" row to disagree with the list.
    expect(screen.queryByText('Targets')).toBeNull();
  });

  it('the range the runner saw (threshold 4:32–4:37) is the range the watch gets (4:30–4:40)', async () => {
    await draw(built());
    expect(screen.queryByText(/4:32–4:37/)).toBeNull();
    expect(screen.getByText('Run · 1 km · 4:30–4:40 /km')).toBeTruthy();
  });

  it('a send of a session that carries its steps lists them in place of one line of targets', async () => {
    const s = findSession(PERSONA_PLAN, '2026-11-27-tempo')!;
    const p = sendProposal(s);
    expect(p.ops[0].listed).toEqual(s.detail!.workout);
    await draw(p);
    expect(lines()).toEqual(stepLines(s.detail!.workout!).map((l) => l.text));
    expect(screen.queryByText('Targets')).toBeNull();
  });

  it('a send of a session with no steps from the server says its targets, as before', async () => {
    const s = findSession(PERSONA_PLAN, '2026-11-29-long')!;
    await draw(sendProposal(s, 0, 'pace /km'));
    expect(screen.queryByTestId('confirm-steps')).toBeNull();
    expect(screen.getByLabelText('Targets, pace /km')).toBeTruthy();
  });

  it('a batch folds each operation’s steps away until asked', async () => {
    const a = built('2026-12-04'), b = built('2026-12-05');
    const batch: Proposal = { ...a, id: 'onboarding:x', source: 'onboarding', ops: [{ ...a.ops[0] }, { ...b.ops[0], sessionId: 'two' }] };
    await draw(batch);
    expect(screen.queryByTestId('confirm-steps-0')).toBeNull();
    await fireEvent.press(screen.getByTestId('steps-toggle-1'));
    expect(within(screen.getByTestId('confirm-steps-1')).getAllByText(/./).map((n) => n.props.children)).toEqual(stepLines(intervals).map((l) => l.text));
    expect(screen.getByTestId('steps-toggle-1')).toHaveTextContent('Hide steps');
  });

  it('stepsFor lists nothing for an operation with no steps (a remove)', () => {
    expect(stepsFor({})).toEqual([]);
  });
});

describe('a workout with a problem is never confirmed', () => {
  const broken = (): Proposal => {
    const p = built();
    const w = JSON.parse(JSON.stringify(intervals));
    delete w.steps[1].steps[0].distance_meters;
    p.ops[0] = { ...p.ops[0], workout: w };
    return p;
  };

  it('confirmProblem says the first problem, strict for what the editor or the Coach made', () => {
    expect(confirmProblem(built())).toBeNull();
    expect(confirmProblem(broken())).toBe('Set a length for the reps.');
    // A server-issued workout is held to the structural rules only: a run with no target is fine there.
    const issued: Proposal = { ...built(), source: 'onboarding' };
    issued.ops[0] = { ...issued.ops[0], workout: { schema: 'daash.workout.v1', name: 'Easy 8 km', sport: 'running', steps: [{ type: 'interval', distance_meters: 8000 }] } };
    expect(confirmProblem(issued)).toBeNull();
    expect(confirmProblem({ ...issued, source: 'build' })).toBe('Set a pace for the run.');
  });

  it('a heart-rate range as wide as nothing (150 to 150) is refused at the last gate, as the server refuses it', () => {
    const p = built();
    const w = JSON.parse(JSON.stringify(intervals));
    w.steps[1].steps[0] = { ...w.steps[1].steps[0], pace: null, hr: [150, 150] };
    p.ops[0] = { ...p.ops[0], workout: w };
    expect(confirmProblem(p)).toBe('Make the heart rate range for the reps wider.');
    w.steps[1].steps[0].hr = [150, 151];
    expect(confirmProblem(p)).toBeNull();
  });

  it('the sheet says "Not sent." with the fix, and Confirm is off', async () => {
    let confirmed = 0;
    await draw(broken(), confirmProblem(broken()), () => { confirmed += 1; });
    expect(screen.getByTestId('confirm-problem')).toHaveTextContent(/Not sent\. Set a length for the reps\./);
    expect(screen.getByTestId('button-Confirm and send')).toBeDisabled();
    await fireEvent.press(screen.getByTestId('button-Confirm and send'));
    expect(confirmed).toBe(0);
  });

  it('WatchProvider.confirm creates no operation, and nothing is sent, whole or in part', async () => {
    const garmin = new FakeGarmin();
    const wrapper = ({ children }: { children: ReactNode }) => (
      <ThemeProvider initial="dark"><WatchProvider transport={garmin} store={memoryStore()} auto={false}>{children}</WatchProvider></ThemeProvider>
    );
    const { result } = await renderHook(() => useWatch(), { wrapper });
    const p = broken();
    await act(async () => { result.current.stage(p); });
    let batch: string | null = 'x';
    await act(async () => { batch = result.current.confirm(p.id); });
    expect(batch).toBeNull();
    await act(async () => { await result.current.pump(); });
    expect(result.current.ops).toHaveLength(0);
    expect(garmin.sent).toHaveLength(0);
    // The same proposal, fixed, goes through.
    const ok = built();
    await act(async () => { result.current.stage(ok); });
    await act(async () => { batch = result.current.confirm(ok.id); });
    expect(batch).not.toBeNull();
    await act(async () => { await result.current.pump(); });
    expect(garmin.sent).toHaveLength(1);
    expect(garmin.sent[0].workout).toEqual(intervals);
  });
});
