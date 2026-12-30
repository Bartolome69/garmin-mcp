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
import fs from 'fs';
import path from 'path';
import { ICONS, iconSize } from './ui/Icon';
import { ThemeProvider } from './theme/ThemeProvider';
import { colors } from './theme/calm';
import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import ProgressLayout from './app/(tabs)/progress/_layout';
import ProgressIndex from './app/(tabs)/progress/index';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayIndex from './app/(tabs)/today/index';
import YouLayout from './app/(tabs)/you/_layout';
import YouIndex from './app/(tabs)/you/index';

function routes(coach: boolean) {
  const Wrap = ({ children }: { children: ReactNode }) => (
    <ThemeProvider>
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
    '(tabs)/progress/_layout': ProgressLayout,
    '(tabs)/progress/index': ProgressIndex,
    '(tabs)/coach/index': CoachIndex,
    '(tabs)/you/_layout': YouLayout,
    '(tabs)/you/index': YouIndex,
  };
}

describe(`shell on ${Platform.OS}`, () => {
  it('opens on Today with the token background', async () => {
    await renderRouter(routes(false), { initialUrl: '/today' });
    const today = await screen.findByTestId('today');
    expect(StyleSheet.flatten(today.props.style).backgroundColor).toBe(colors.bg);
  });

  it('opens Plan on this week (the sample, in a development build)', async () => {
    await renderRouter(routes(false), { initialUrl: '/plan' });
    expect(await screen.findByTestId('week-title')).toHaveTextContent('Week 7 of 20 · Build');
    expect(StyleSheet.flatten(screen.getByTestId('plan').props.style).backgroundColor).toBe(colors.bg);
  });

  it('keeps the Coach out of reach with coach_enabled off', async () => {
    await renderRouter(routes(false), { initialUrl: '/coach' });
    expect(screen.queryByTestId('coach')).toBeNull();
  });

  it('opens the Coach with coach_enabled on', async () => {
    await renderRouter(routes(true), { initialUrl: '/coach' });
    expect(await screen.findByTestId('coach')).toBeTruthy();
  });

  it('opens Progress, with the sample’s goal confidence and weekly volume', async () => {
    await renderRouter(routes(false), { initialUrl: '/progress' });
    expect(await screen.findByTestId('progress-screen')).toBeTruthy();
    expect(await screen.findByTestId('goal-confidence')).toBeTruthy();
    expect(screen.getByTestId('volume')).toBeTruthy();
  });

  // Five tabs (four with the Coach off), each with its label showing whether it's selected or not.
  // Android's Material 3 bar hides unselected labels from four tabs up unless it's told 'labeled'; iOS always shows them.
  it.each([[true, ['Today', 'Plan', 'Progress', 'Coach', 'You']], [false, ['Today', 'Plan', 'Progress', 'You']]] as const)(
    'has a labelled tab for each of its tabs (Coach %s)', async (coach, labels) => {
      await renderRouter(routes(coach), { initialUrl: '/today' });
      await screen.findByTestId('today');
      const tabs = all(screen.toJSON()).filter((n) => /^RNSTabsScreen/.test(n.type) && n.props.hidden !== true);
      expect(tabs.map((t) => t.props.title)).toEqual([...labels]);
      for (const t of tabs) {
        expect(t.props.labelVisibilityMode).toBe('labeled');
        if (Platform.OS === 'android') expect(t.props.standardAppearance.tabBarItemLabelVisibilityMode).toBe('labeled');
      }
    });
});

describe('the tab bar is drawn to the design brief', () => {
  // The native bar can't be measured here, so the layout's own settings are read: 12 pt labels, the selected tab in the text colour
  // and the others muted, the Android pill and ripple in `line`, a 24 pt outline icon, five tabs.
  const layout = fs.readFileSync(path.join(__dirname, 'app', '(tabs)', '_layout.tsx'), 'utf8');
  it('sets 12 pt labels, text when selected and muted otherwise, and the pill in the button grey', () => {
    expect(layout).toMatch(/fontSize: 12/);
    expect(layout).toMatch(/default: \{ color: colors\.muted[^}]*\}, selected: \{ color: colors\.text/);
    expect(layout).toMatch(/indicatorColor=\{colors\.button\}/);
    expect(layout).toMatch(/rippleColor=\{colors\.line\}/);
    expect(layout).toMatch(/backgroundColor=\{colors\.bg\}/);
    expect(layout).not.toMatch(/iosSelected|selected: icon/);
  });
  it('tab icons are 24 pt on both platforms and the five icons exist', () => {
    expect(iconSize('tab', 'ios')).toBe(24);
    expect(iconSize('tab', 'android')).toBe(24);
    for (const n of ['today', 'plan', 'progress', 'coach', 'you'] as const) expect(ICONS[n].ios && ICONS[n].android).toBeTruthy();
  });
});

describe('there is no Crew anywhere in the app', () => {
  it('has no route on disk', () => {
    expect(routeFiles().filter((r) => /crew/i.test(r))).toEqual([]);
  });
  it('opens nothing at /crew', async () => {
    await renderRouter(routes(true), { initialUrl: '/crew' });
    expect(screen.queryByTestId('crew')).toBeNull();
    expect(all(screen.toJSON()).filter((n) => /^RNSTabsScreen/.test(n.type)).map((t) => t.props.title)).not.toContain('Crew');
  });
});
