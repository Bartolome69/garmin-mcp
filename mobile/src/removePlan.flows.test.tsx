// Remove this plan (the owner's answer 5), over the real routes and screens: the Plan link says "Change or remove
// this plan" only when the server can remove it, Remove asks with the system's destructive confirm saying exactly
// what goes, a removal ends on Plan's no-plan state, and an older server, a failure, a partial removal and a plan
// Daash didn't make are each said honestly, never a broken action. Runs on iOS and Android (the suite's projects).
import { afterEach, beforeEach, describe, expect, it, jest } from '@jest/globals';
import { Stack } from 'expo-router';
import { act, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';
import { AccessibilityInfo, Alert, StyleSheet, type AlertButton } from 'react-native';

import { ApiError } from './api/errors';
import TabsLayout from './app/(tabs)/_layout';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import PlanLife from './app/(tabs)/plan/life';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import type { RemovalPreview, RemovalResult } from './features/plan/removePlan';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { colors } from './theme/calm';
import { ThemeProvider } from './theme/ThemeProvider';
import { usePersonaWeek } from './testing/persona/mocks';

jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
jest.mock('./features/sample/proposals', () => require('./testing/persona/mocks').proposalsModule());
// The server's two answers, scripted per test; by default the sample's own (fixture mode).
jest.mock('./features/plan/removePlan', () => {
  const real = jest.requireActual<typeof import('./features/plan/removePlan')>('./features/plan/removePlan');
  return { ...real, removalFetchers: { preview: jest.fn(), remove: jest.fn() } };
});
usePersonaWeek();
const mockRemoval = (require('./features/plan/removePlan') as { removalFetchers: {
  preview: jest.Mock<() => Promise<RemovalPreview | null>>; remove: jest.Mock<() => Promise<RemovalResult>> } }).removalFetchers;

const actual = jest.requireActual<typeof import('./features/plan/removePlan')>('./features/plan/removePlan');

const PREVIEW: RemovalPreview = {
  removable: true, reason: null, calendarSessions: 5, from: '2026-11-26', to: '2026-11-29', plannedSessions: 96,
  keptPast: 12, notFromDaash: 0,
};
const DONE: RemovalResult = { ...PREVIEW, removed: true, partial: false, failedSessions: 0, failedWorkouts: 0,
  message: 'Plan removed. 5 sessions came off your Garmin calendar from today on. Your runs and past sessions stay.' };

function app() {
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider>
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={new FakeGarmin([], 'ok', 2)} store={memoryStore()} auto={false} pollEveryMs={0}>
          {children ?? <Stack screenOptions={{ headerShown: false }} />}
        </WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout,
    '(tabs)/today/index': TodayIndex,
    '(tabs)/plan/_layout': PlanLayout,
    '(tabs)/plan/index': PlanIndex,
    '(tabs)/plan/life': PlanLife,
  };
}

let alert: jest.SpiedFunction<typeof Alert.alert>;
beforeEach(() => {
  alert = jest.spyOn(Alert, 'alert').mockImplementation(() => {});
  mockRemoval.preview.mockReset().mockImplementation(async () => PREVIEW);
  mockRemoval.remove.mockReset().mockImplementation(actual.postRemovePlan);
});
afterEach(() => { alert.mockRestore(); actual.resetSampleRemoval(); });

/** The last alert's buttons, by their words. */
const lastAlert = () => {
  const [title, message, buttons] = alert.mock.calls[alert.mock.calls.length - 1] as [string, string, AlertButton[]];
  return { title, message, buttons, press: async (text: string) => { await act(async () => { buttons.find((b) => b.text === text)!.onPress!(); }); } };
};

async function openPlan() {
  await renderRouter(app(), { initialUrl: '/plan' });
  await screen.findByTestId('week-title');
  await act(async () => {});
}

async function openSheet() {
  await fireEvent.press(await screen.findByTestId('plan-change'));
  return within(await screen.findByTestId('life-sheet'));
}

describe('Remove this plan', () => {
  it('the link reads "Change or remove this plan", the sheet holds Remove, the confirm says exactly what goes, and the plan goes', async () => {
    const said = jest.spyOn(AccessibilityInfo, 'announceForAccessibility');
    await openPlan();
    const link = await screen.findByTestId('plan-change');
    expect(link.props.accessibilityLabel).toBe('Change or remove this plan');
    expect(link).toHaveTextContent('Change or remove this plan');
    const sheet = await openSheet();
    const remove = sheet.getByTestId('plan-remove');
    expect(remove.props.accessibilityLabel).toBe('Remove this plan');
    expect(remove.props.accessibilityRole).toBe('button');
    expect(remove.props.accessibilityHint).toBe('Asks first. Your recorded runs stay.');
    expect(StyleSheet.flatten(remove.props.style).minHeight).toBeGreaterThanOrEqual(44);
    // Red words, and only here: the sheet's one fill is still its primary.
    expect(StyleSheet.flatten(within(remove).getByText('Remove this plan').props.style).color).toBe(colors.danger);

    await fireEvent.press(remove);
    const confirm = lastAlert();
    expect(confirm.title).toBe('Remove this plan?');
    expect(confirm.message).toBe('5 sessions come off your Garmin calendar, Thu 26 Nov to Sun 29 Nov, and their workouts are deleted. '
      + '96 planned sessions not on your watch yet go too. Your recorded runs and past sessions stay. This can’t be undone.');
    expect(confirm.buttons.map((b) => [b.text, b.style])).toEqual([['Keep plan', 'cancel'], ['Remove plan', 'destructive']]);
    expect(mockRemoval.remove).not.toHaveBeenCalled();

    await confirm.press('Remove plan');
    expect(mockRemoval.remove).toHaveBeenCalledTimes(1);
    // Back on Plan, fetched again: the no-plan state.
    expect(await screen.findByTestId('plan-empty')).toBeTruthy();
    expect(screen.getByText('No plan yet')).toBeTruthy();
    expect(said).toHaveBeenCalledWith('Plan removed. Your recorded runs stay.');
    said.mockRestore();
  });

  it('"Keep plan" removes nothing', async () => {
    await openPlan();
    const sheet = await openSheet();
    await fireEvent.press(sheet.getByTestId('plan-remove'));
    await lastAlert().press('Keep plan').catch(() => {});
    expect(mockRemoval.remove).not.toHaveBeenCalled();
    expect(screen.getByTestId('life-sheet')).toBeTruthy();
  });

  it('an older server (404): "Change this plan", and no Remove anywhere', async () => {
    mockRemoval.preview.mockImplementation(async () => null);
    await openPlan();
    expect((await screen.findByTestId('plan-change')).props.accessibilityLabel).toBe('Change this plan');
    const sheet = await openSheet();
    expect(sheet.queryByTestId('plan-remove')).toBeNull();
    expect(sheet.queryByText(/remove/i)).toBeNull();
  });

  it('a preview that fails (offline): no Remove offered rather than one that might not work', async () => {
    mockRemoval.preview.mockImplementation(async () => { throw new ApiError('Daash didn’t answer. Try again in a moment.', 502, true); });
    await openPlan();
    expect((await screen.findByTestId('plan-change')).props.accessibilityLabel).toBe('Change this plan');
    expect((await openSheet()).queryByTestId('plan-remove')).toBeNull();
  });

  it('a failure says so with Try again, and Try again removes it', async () => {
    mockRemoval.remove.mockImplementationOnce(async () => { throw new ApiError('Daash didn’t answer. Try again in a moment.', 502, true); });
    await openPlan();
    const sheet = await openSheet();
    await fireEvent.press(sheet.getByTestId('plan-remove'));
    await lastAlert().press('Remove plan');
    const failed = lastAlert();
    expect(failed.title).toBe('The plan wasn’t removed');
    expect(failed.message).toBe('Daash didn’t answer. Try again in a moment.');
    expect(failed.title + failed.message).not.toMatch(/!/);
    expect(failed.buttons.map((b) => b.text)).toEqual(['Not now', 'Try again']);
    expect(screen.queryByTestId('plan-empty')).toBeNull();
    await failed.press('Try again');
    expect(mockRemoval.remove).toHaveBeenCalledTimes(2);
    expect(await screen.findByTestId('plan-empty')).toBeTruthy();
  });

  it('offline: nothing was sent, so nothing was removed, said so', async () => {
    mockRemoval.remove.mockImplementationOnce(async () => { throw new (jest.requireActual<typeof import('./api/errors')>('./api/errors').Offline)(); });
    await openPlan();
    await fireEvent.press((await openSheet()).getByTestId('plan-remove'));
    await lastAlert().press('Remove plan');
    expect(lastAlert().message).toBe('You’re offline, so nothing was removed. Try again when you’re back online.');
  });

  it('Garmin takes only part of it: said, with Try again, and the plan stays drawn', async () => {
    mockRemoval.remove.mockImplementationOnce(async () => ({ ...DONE, partial: true, calendarSessions: 3, failedSessions: 2, plannedSessions: 0,
      message: 'Garmin didn’t remove 2 sessions of 5. Try again to remove the rest.' }));
    await openPlan();
    await fireEvent.press((await openSheet()).getByTestId('plan-remove'));
    await lastAlert().press('Remove plan');
    const partial = lastAlert();
    expect(partial.title).toBe('Not all of the plan was removed');
    expect(partial.message).toBe('Garmin didn’t remove 2 sessions of 5. Try again to remove the rest.');
    expect(partial.buttons.map((b) => b.text)).toEqual(['Not now', 'Try again']);
    expect(screen.queryByTestId('plan-empty')).toBeNull();
  });

  it('a plan Daash didn\'t make (Garmin Coach): no Remove, and the sheet says why', async () => {
    mockRemoval.preview.mockImplementation(async () => ({ ...PREVIEW, removable: false, reason: 'not_daash', calendarSessions: 0, from: null, to: null,
      plannedSessions: 0, keptPast: 0, notFromDaash: 30 }));
    await openPlan();
    expect((await screen.findByTestId('plan-change')).props.accessibilityLabel).toBe('Change this plan');
    const sheet = await openSheet();
    expect(sheet.queryByTestId('plan-remove')).toBeNull();
    expect(sheet.getByTestId('remove-note')).toHaveTextContent('This plan wasn’t made by Daash, so it can’t be removed here. Change it in Garmin Connect.');
  });

  it('the server finds nothing of Daash\'s to remove at the last moment: said, and nothing changes', async () => {
    mockRemoval.remove.mockImplementationOnce(async () => ({ ...PREVIEW, removable: false, reason: 'not_daash', removed: false,
      message: 'The sessions on your Garmin calendar weren’t made by Daash, so Daash can’t remove them. Change them in Garmin Connect.' }));
    await openPlan();
    await fireEvent.press((await openSheet()).getByTestId('plan-remove'));
    await lastAlert().press('Remove plan');
    expect(lastAlert().title).toBe('Nothing was removed');
    expect(lastAlert().message).toMatch(/^The sessions on your Garmin calendar weren’t made by Daash/);
    expect(screen.queryByTestId('plan-empty')).toBeNull();
  });

  it('the route gone at the POST (404): said, and Remove is no longer offered', async () => {
    mockRemoval.remove.mockImplementationOnce(async () => { throw new ApiError('Not available yet.', 404, false); });
    await openPlan();
    await fireEvent.press((await openSheet()).getByTestId('plan-remove'));
    await lastAlert().press('Remove plan');
    expect(lastAlert().message).toBe('This server can’t remove plans yet.');
    expect(screen.queryByTestId('plan-remove')).toBeNull();
  });
});
