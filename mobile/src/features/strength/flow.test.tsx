// The strength workout through the app's own screens: started, logged, left and picked up again, finished and saved, or
// thrown away. What the taps do to a workout is strength.test.ts; this is that every way out leads where it says.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { act, fireEvent, screen, waitFor, within } from 'expo-router/testing-library';
import { router } from 'expo-router';
import { Platform } from 'react-native';

import { openScreen, type ScreenCase } from '../../testing/screens';
import * as runs from '../sample/runs';
import { SAMPLE_A, setStrengthSceneForTests } from './sample';

const open = (c: Pick<ScreenCase, 'url' | 'id' | 'scene'>) => openScreen({ name: 'flow', route: '', ...c });
const press = async (id: string) => { await fireEvent.press(screen.getByTestId(id)); };
const button = async (root: string, label: string) => { await fireEvent.press(within(screen.getByTestId(root)).getByTestId(`button-${label}`)); };
/** The ticks on the workout, first to last. */
const ticks = () => within(screen.getByTestId('workout')).getAllByRole('checkbox');
const ticked = () => ticks().filter((t) => t.props.accessibilityState?.checked).length;
const gone = (id: string) => waitFor(() => expect(screen.queryByTestId(id)).toBeNull());

describe(`a strength workout on ${Platform.OS}`, () => {
  afterEach(() => setStrengthSceneForTests(null));

  it('starts from the session, ticks and unticks, and is still there after it is minimised', async () => {
    await open({ url: `/plan/session/${SAMPLE_A}`, id: 'planned-exercises', scene: 'planned' });
    await button('session', 'Start workout');
    await screen.findByTestId('workout');
    expect(ticks()).toHaveLength(15);
    await fireEvent.press(ticks()[0]);
    await fireEvent.press(ticks()[1]);
    expect(ticked()).toBe(2);
    expect(screen.getByTestId('rest-bar')).toBeTruthy();
    await fireEvent.press(ticks()[1]);
    expect(ticked()).toBe(1);
    await press('workout-minimise');
    await gone('workout');
    await press('return-bar');
    await screen.findByTestId('workout');
    expect(ticked()).toBe(1);
  });

  it('asks for a weight never given before it logs the set', async () => {
    await open({ url: `/plan/session/${SAMPLE_A}`, id: 'planned-exercises', scene: 'first' });
    await button('session', 'Start workout');
    await screen.findByTestId('workout-first');
    await fireEvent.press(ticks()[0]);
    await screen.findByTestId('keypad');
    expect(screen.queryByTestId('rest-bar')).toBeNull();
    await press('key-2');
    await press('key-0');
    await button('keypad', 'Next: reps');
    await button('keypad', 'Log set');
    await gone('keypad');
    expect(ticked()).toBe(1);
    expect(ticks()[0].props.accessibilityLabel).toContain('20 kg');
  });

  it('asks about open sets, then saves, shows the saved workout and marks the plan', async () => {
    await open({ url: '/today', id: 'today', scene: 'late' });
    await press('return-bar');
    await screen.findByTestId('workout');
    await button('workout', 'Finish');
    await screen.findByTestId('unticked');
    await button('unticked', 'Discard and finish');
    await screen.findByTestId('finish');
    await press('feel-right');
    await button('finish', 'Save workout');
    await screen.findByTestId('saved-workout');
    await gone('workout');
    expect(screen.queryByTestId('return-bar')).toBeNull();
    expect(within(screen.getByTestId('saved-workout')).getByText('Felt about right.')).toBeTruthy();
    // Back is the tab the workout was opened over, with the session done; not the workout again.
    await act(async () => { router.back(); });
    await gone('saved-workout');
    expect(screen.queryByTestId('workout')).toBeNull();
    expect(screen.getByTestId('strength-done')).toBeTruthy();
  });

  it('a free activity on the watch: its time and heart rate, and its sets added and saved as that workout', async () => {
    const start = Date.now() - 26 * 3600000;
    const spy = jest.spyOn(runs, 'sampleRunDetail').mockReturnValue({ activity_id: 9001, name: 'Strength', date: new Date(start).toISOString().slice(0, 10), when: 'Mon 28 Dec · 17:25', credit: 'Garmin Forerunner 965',
      strength: { started_at: start, seconds: 2673, hr: 93, max_hr: 145, calories: 262, exercises: [], plan: null } } as never);
    try {
      await open({ url: '/plan/run/9001', id: 'watch-workout', scene: 'planned' });
      expect(within(screen.getByTestId('watch-figures')).getByText('93')).toBeTruthy();
      expect(screen.getByTestId('watch-no-sets')).toBeTruthy();
      await button('watch-workout', 'Add your sets');
      await screen.findByTestId('workout-empty');
      expect(screen.getByTestId('workout-clock').props.children).toBe('44:33 · 0 of 0 sets');
      await press('button-Add exercise');
      await screen.findByTestId('add-exercise');
      await fireEvent.changeText(screen.getByTestId('exercise-search'), 'plank');
      await press('pick-plank|bodyweight');
      await waitFor(() => expect(ticks()).toHaveLength(3));
      for (let i = 0; i < 3; i += 1) await fireEvent.press(ticks()[i]);
      expect(screen.queryByTestId('rest-bar')).toBeNull();
      await button('workout', 'Finish');
      await screen.findByTestId('finish');
      await button('finish', 'Save workout');
      await screen.findByTestId('saved-workout');
      expect(within(screen.getByTestId('saved-figures')).getByText('44:33')).toBeTruthy();
      // Back is the tab, not the recording with its sets still to add; opened again, the recording is the saved workout.
      await act(async () => { router.back(); });
      await gone('saved-workout');
      expect(screen.queryByTestId('watch-workout')).toBeNull();
      await act(async () => { router.push('/plan/run/9001'); });
      await screen.findByTestId('saved-workout');
    } finally { spy.mockRestore(); }
  });

  it('is put in order by dragging a handle, or by the row\'s own actions', async () => {
    await open({ url: '/strength', id: 'workout', scene: 'mid' });
    const names = () => within(screen.getByTestId('exercise-order')).getAllByTestId(/^order-/).map((r) => String(r.props.accessibilityLabel).split(',')[0]);
    await fireEvent.press(screen.getAllByLabelText(/ options$/)[1]);
    await fireEvent.press(within(await screen.findByTestId('exercise-menu')).getByText('Reorder'));
    await screen.findByTestId('exercise-order');
    const was = names();
    const id = String(screen.getAllByTestId(/^grip-/)[0].props.testID).slice(5);
    for (const r of screen.getAllByTestId(/^order-/)) await fireEvent(r, 'layout', { nativeEvent: { layout: { x: 0, y: 0, width: 300, height: 50 } } });
    const at = (y: number, from = 0) => ({ nativeEvent: { touches: [{}], changedTouches: [] }, touchHistory: { numberActiveTouches: 1, indexOfSingleActiveTouch: 0, mostRecentTimeStamp: y + 1,
      touchBank: [{ touchActive: true, startPageX: 0, startPageY: 0, startTimeStamp: 0, currentPageX: 0, currentPageY: y, currentTimeStamp: y + 1, previousPageX: 0, previousPageY: from, previousTimeStamp: y }] } });
    const grip = () => screen.getByTestId(`grip-${id}`);
    await act(async () => { grip().props.onResponderGrant(at(0)); });
    await act(async () => { grip().props.onResponderMove(at(80)); });
    expect(names()).toEqual(was);
    await act(async () => { grip().props.onResponderRelease(at(80, 80)); });
    expect(names()).toEqual([was[1], was[2], was[0], ...was.slice(3)]);
    await fireEvent(screen.getByTestId(`order-${id}`), 'accessibilityAction', { nativeEvent: { actionName: 'increment' } });
    expect(names()).toEqual([was[1], was[0], ...was.slice(2)]);
  });

  it('gives a bodyweight exercise a weight from its BW', async () => {
    await open({ url: '/strength', id: 'workout', scene: 'mid' });
    const bw = screen.getAllByTestId(/^kit-/)[0], id = String(bw.props.testID).split('-').slice(1, -1).join('-');
    expect(screen.queryByTestId(`weight-${id}-0`)).toBeNull();
    await fireEvent.press(bw);
    await press('exercise-kit-dumbbell');
    await gone('exercise-menu');
    expect(screen.getByTestId(`weight-${id}-0`)).toBeTruthy();
  });

  it('is offered again on Today, and discarded only once confirmed', async () => {
    await open({ url: '/today', id: 'strength-in-progress', scene: 'paused' });
    await fireEvent.press(within(screen.getByTestId('strength-in-progress')).getByText('Discard workout'));
    await screen.findByTestId('discard-workout');
    expect(screen.queryByTestId('return-bar')).toBeNull();
    await button('discard-workout', 'Keep going');
    await gone('discard-workout');
    await button('strength-in-progress', 'Resume workout');
    await screen.findByTestId('workout');
    expect(ticked()).toBe(7);
    await press('workout-options');
    await screen.findByTestId('workout-menu');
    await fireEvent.press(within(screen.getByTestId('workout-menu')).getByLabelText('Discard workout'));
    await screen.findByTestId('discard-workout');
    await button('discard-workout', 'Discard workout');
    await gone('workout');
    expect(screen.queryByTestId('strength-in-progress')).toBeNull();
    expect(screen.queryByTestId('return-bar')).toBeNull();
  });

  it('adds an exercise at the end, not started', async () => {
    await open({ url: '/strength', id: 'workout', scene: 'started' });
    const before = ticks().length;
    await button('workout', 'Add exercise');
    await screen.findByTestId('add-exercise');
    await fireEvent.press(screen.getAllByTestId(/^pick-/)[0]);
    await gone('add-exercise');
    expect(ticks().length).toBeGreaterThan(before);
  });

  it('takes a set out with a swipe to the left, and leaves up and down to the list', async () => {
    await open({ url: '/strength', id: 'workout', scene: 'started' });
    const before = ticks().length, id = screen.getAllByTestId(/^swipe-/)[0].props.testID as string;
    const row = () => screen.getByTestId(id);
    // A finger's touch history, as React Native's responder system keeps it.
    const touch = (x: number, y: number, t: number) => ({ nativeEvent: {}, touchHistory: { numberActiveTouches: 1, indexOfSingleActiveTouch: 0, mostRecentTimeStamp: t,
      touchBank: [{ touchActive: true, startPageX: 0, startPageY: 0, startTimeStamp: 0, currentPageX: x, currentPageY: y, currentTimeStamp: t, previousPageX: 0, previousPageY: 0, previousTimeStamp: 0 }] } });
    const swipe = async (dx: number, t: number) => {
      expect(row().props.onMoveShouldSetResponderCapture(touch(dx, 0, t))).toBe(true);
      await act(async () => { row().props.onResponderGrant(touch(0, 0, t + 1)); });
      await act(async () => { row().props.onResponderMove(touch(dx, 0, t + 2)); });
      await act(async () => { row().props.onResponderRelease(touch(dx, 0, t + 3)); });
    };
    const laid = () => act(async () => { row().props.onLayout({ nativeEvent: { layout: { x: 0, y: 0, width: 330, height: 54 } } }); });
    await laid();
    expect(row().props.onMoveShouldSetResponderCapture(touch(-12, 60, 5))).toBe(false);
    await swipe(-90, 10);
    expect(ticks()).toHaveLength(before);
    await press(id.replace('swipe-', 'delete-'));
    expect(ticks()).toHaveLength(before - 1);
    await laid();
    await swipe(-250, 30);
    expect(ticks()).toHaveLength(before - 2);
    // The only one left stays.
    expect(row().props.onMoveShouldSetResponderCapture(touch(-90, 0, 50))).toBe(false);
  });

  it('gives a screen reader the same, as an action on the tick', async () => {
    await open({ url: '/strength', id: 'workout', scene: 'started' });
    const before = ticks().length;
    await fireEvent(ticks()[0], 'accessibilityAction', { nativeEvent: { actionName: 'delete' } });
    expect(ticks()).toHaveLength(before - 1);
  });
});
