// The empty shell (milestone 1): the real tab layout and screens, on iOS and
// Android (this suite runs once per platform), in dark and light, with the
// Coach flag off and on.
import { describe, expect, it } from '@jest/globals';
import { Slot } from 'expo-router';
import { renderRouter, screen } from 'expo-router/testing-library';
import { Platform, StyleSheet } from 'react-native';
import type { ReactNode } from 'react';

import { all } from './testing/a11y';
import { routeFiles } from './testing/screens';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider, type Appearance } from './theme/ThemeProvider';
import { colors } from './theme/tokens';
import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import YouLayout from './app/(tabs)/you/_layout';
import YouIndex from './app/(tabs)/you/index';

function routes(appearance: Appearance, coach: boolean) {
  const Wrap = ({ children }: { children: ReactNode }) => (
    <ThemeProvider initial={appearance}>
      <FlagsProvider initial={{ ...DEFAULT_FLAGS, coach_enabled: coach }}>
        <WatchProvider transport={new FakeGarmin()} store={memoryStore()} auto={false}>{children}</WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Wrap><Slot /></Wrap>,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout,
    '(tabs)/today/index': TodayIndex,
    '(tabs)/plan/_layout': PlanLayout,
    '(tabs)/plan/index': PlanIndex,
    '(tabs)/coach/index': CoachIndex,
    '(tabs)/you/_layout': YouLayout,
    '(tabs)/you/index': YouIndex,
  };
}

describe.each(['dark', 'light'] as const)(`shell on ${Platform.OS}, %s`, (appearance) => {
  it('opens on Today with the token background', async () => {
    await renderRouter(routes(appearance, false), { initialUrl: '/today' });
    const today = await screen.findByTestId('today');
    expect(StyleSheet.flatten(today.props.style).backgroundColor).toBe(colors[appearance].bg);
  });

  it('opens Plan on this week (the sample, in a development build)', async () => {
    await renderRouter(routes(appearance, false), { initialUrl: '/plan' });
    expect(await screen.findByTestId('week-title')).toHaveTextContent('Week 7 of 20 · Build');
    expect(StyleSheet.flatten(screen.getByTestId('plan').props.style).backgroundColor).toBe(colors[appearance].bg);
  });

  it('keeps the Coach out of reach with coach_enabled off', async () => {
    await renderRouter(routes(appearance, false), { initialUrl: '/coach' });
    expect(screen.queryByTestId('coach')).toBeNull();
  });

  it('opens the Coach with coach_enabled on', async () => {
    await renderRouter(routes(appearance, true), { initialUrl: '/coach' });
    expect(await screen.findByTestId('coach')).toBeTruthy();
  });

  // Milestone 14: four tabs (three with the Coach off), each with its label showing whether
  // it's selected or not. Android's Material 3 bar hides unselected labels from four tabs up
  // unless it's told 'labeled'; iOS always shows them.
  it.each([[true, ['Today', 'Plan', 'Coach', 'You']], [false, ['Today', 'Plan', 'You']]] as const)(
    'has a labelled tab for each of its tabs (Coach %s)', async (coach, labels) => {
      await renderRouter(routes(appearance, coach), { initialUrl: '/today' });
      await screen.findByTestId('today');
      const tabs = all(screen.toJSON()).filter((n) => /^RNSTabsScreen/.test(n.type) && n.props.hidden !== true);
      expect(tabs.map((t) => t.props.title)).toEqual([...labels]);
      for (const t of tabs) {
        expect(t.props.labelVisibilityMode).toBe('labeled');
        if (Platform.OS === 'android') expect(t.props.standardAppearance.tabBarItemLabelVisibilityMode).toBe('labeled');
      }
    });
});

describe('Crew is parked until the app can read crew data', () => {
  it('has no route on disk', () => {
    expect(routeFiles().filter((r) => /crew/i.test(r))).toEqual([]);
  });
  it('opens nothing at /crew', async () => {
    await renderRouter(routes('dark', true), { initialUrl: '/crew' });
    expect(screen.queryByTestId('crew')).toBeNull();
    expect(all(screen.toJSON()).filter((n) => /^RNSTabsScreen/.test(n.type)).map((t) => t.props.title)).not.toContain('Crew');
  });
});
