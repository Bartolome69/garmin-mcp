// Not feeling 100% on Today (the web app's, ported 4 Dec 2026: fe01b96, 31685cd, e65c161, 164c56d, 32d9215), end to end
// over the real routes, on the persona's day (Fri 27 Nov, a tempo planned today, readiness back off). The server's
// answers come from the sample's stand-in (features/sample/not100.ts), shaped and worded as the server's: the choices
// for a hard session, each naming the session's day; days off behind a quiet link; nothing changes until "Change my
// week"; the answer's words and the watch's in the toast with Undo; a refusal on the card with Retry and Dismiss.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { Stack } from 'expo-router';
import { fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

import TabsLayout from './app/(tabs)/_layout';
import TodayIndex from './app/(tabs)/today/index';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayNot100 from './app/(tabs)/today/not100';
import { onPlanChanged } from './data/planChanged';
import { setSampleNot100RefusalsForTests } from './features/sample/not100';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { usePersonaWeek } from './testing/persona/mocks';
jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
usePersonaWeek();

function app(g = new FakeGarmin()) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider>
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={g} store={memoryStore()} auto={false} pollEveryMs={0}>
          {children ?? <Stack screenOptions={{ headerShown: false }} />}
        </WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout, '(tabs)/today/index': TodayIndex, '(tabs)/today/not100': TodayNot100,
  };
}

const press = async (id: string) => { await fireEvent.press(await screen.findByTestId(id)); };
afterEach(() => { setSampleNot100RefusalsForTests(0); });

async function openSheet(g = new FakeGarmin()) {
  await renderRouter(app(g), { initialUrl: '/today' });
  // The card keeps its layout: See the session, then Not feeling 100% and Move.
  const card = within(await screen.findByTestId('session-card'));
  expect(card.getByTestId('button-See the session')).toBeTruthy();
  expect(card.getByTestId('button-Move')).toBeTruthy();
  await fireEvent.press(card.getByTestId('button-Not feeling 100%'));
  await screen.findByTestId('not100-choices');
  return within(screen.getByTestId('not100-sheet'));
}

describe('Not feeling 100% → the server’s choices → Change my week → the toast with Undo', () => {
  it('a hard session: Make it easy, Lighter run, Swap, Skip, each saying what changes on the session’s own day', async () => {
    const g = new FakeGarmin();
    const sheet = await openSheet(g);
    expect(sheet.getByTestId('not100-title')).toHaveTextContent('Not feeling 100%?');
    expect(sheet.getByText('3 × 2 km at threshold · Busy, tired or a bit flat? Pick what fits. Nothing changes until you confirm.')).toBeTruthy();
    const rows = sheet.getAllByRole('radio').map((r) => r.props.accessibilityLabel as string);
    expect(rows.map((l) => l.split('. ')[0])).toEqual(['Make it easy', 'Lighter run', expect.stringMatching(/^Swap with /), 'Skip this run']);
    for (const l of rows.filter((x) => !x.startsWith('Swap'))) expect(l).toMatch(/Today's /);
    expect(sheet.getByTestId('not100-lighter').props.accessibilityLabel).toBe('Lighter run. Today\'s 10 km becomes 8 km, at the same pace.');
    // Picking says nothing to the watch; the change waits for "Change my week".
    expect(sheet.getByTestId('button-Change my week').props.accessibilityState).toMatchObject({ disabled: true });
    await press('not100-lighter');
    expect(screen.getByTestId('not100-lighter').props.accessibilityState).toMatchObject({ checked: true });
    expect(g.sent).toHaveLength(0);
    // Days off sit apart, behind the quiet link, and open with nothing picked.
    expect(sheet.queryByTestId('not100-days-off')).toBeNull();
    await press('not100-more');
    await press('not100-days-3');
    const span = within(screen.getByTestId('not100-span'));
    expect(span.getByText(/^This week: \d+ km → /)).toBeTruthy();
  });

  it('Change my week: the answer’s words and the watch’s in the toast, Undo puts it back, Today and Plan fetch again', async () => {
    let fetched = 0;
    const stop = onPlanChanged(() => { fetched += 1; });
    try {
      await openSheet();
      await press('not100-lighter');
      await press('button-Change my week');
      const toast = within(await screen.findByTestId('not100-toast'));
      expect(toast.getByTestId('not100-toast-text')).toHaveTextContent('Today\'s 10 km is now 8 km. Updated on your watch. Arrives at next sync.');
      expect(screen.queryByTestId('not100-sheet')).toBeNull();
      expect(fetched).toBe(1);
      await fireEvent.press(toast.getByTestId('toast-undo'));
      expect(await screen.findByText('Back as it was. Updated on your watch. Arrives at next sync.')).toBeTruthy();
      expect(screen.queryByTestId('toast-undo')).toBeNull();
      expect(fetched).toBe(2);
    } finally { stop(); }
  });

  it('a few days off: 3 days, its own label sent with the days', async () => {
    await openSheet();
    await press('not100-more');
    await press('not100-days-3');
    await press('button-Change my week');
    const text = await screen.findByTestId('not100-toast-text');
    expect(text.props.children).toMatch(/off for 3 days\..* (Removed from your watch|Updated on your watch)/);
  });

  it('Garmin refuses: nothing changed, the card says so with Retry and Dismiss; Retry goes through', async () => {
    setSampleNot100RefusalsForTests(1);
    await openSheet();
    await press('not100-skip');
    await press('button-Change my week');
    expect(await screen.findByText('Couldn’t update your watch. Nothing changed. Try again in a moment.')).toBeTruthy();
    const failed = within(await screen.findByTestId('not100-failed'));
    expect(failed.getByText('Skip this run didn’t reach Garmin, so nothing changed yet.')).toBeTruthy();
    await fireEvent.press(failed.getByTestId('button-Retry'));
    expect(await screen.findByText(/^Today's 10 km is off\..* Removed from your watch\.$/)).toBeTruthy();
    expect(screen.queryByTestId('not100-failed')).toBeNull();
  });

  it('Dismiss stops saying so', async () => {
    setSampleNot100RefusalsForTests(1);
    await openSheet();
    await press('not100-lighter');
    await press('button-Change my week');
    await press('button-Dismiss');
    expect(screen.queryByTestId('not100-failed')).toBeNull();
  });
});
