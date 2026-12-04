// Not feeling 100% on Today, restored (4 Dec 2026), end to end over the real routes and watch queue, on the persona's day
// (Fri 27 Nov, a tempo planned today): the next session's "Not feeling 100%" asks how the runner feels, counts the
// feeling as one known word, offers two or three choices for it, and each opens the same new week and watch confirm as
// Life happened, its caps line starting with the feeling. Nothing reaches the watch before the confirm.
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { Stack } from 'expo-router';
import { fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

import TabsLayout from './app/(tabs)/_layout';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import PlanSession from './app/(tabs)/plan/session/[id]';
import TodayFeeling from './app/(tabs)/today/feeling';
import TodayIndex from './app/(tabs)/today/index';
import TodayLayout from './app/(tabs)/today/_layout';
import TodayNewWeek from './app/(tabs)/today/new-week';
import TodayOptions from './app/(tabs)/today/options';
import WatchConfirm from './app/watch/confirm';
import { setAnalyticsSink, type EventProps } from './analytics/analytics';
import { serverPayload } from './analytics/serverSink';
import { MEDICAL } from './features/watch/proposals';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { usePersonaWeek } from './testing/persona/mocks';
jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
jest.mock('./features/sample/planVM', () => require('./testing/persona/mocks').planModule());
jest.mock('./features/sample/proposals', () => require('./testing/persona/mocks').proposalsModule());
usePersonaWeek();

function app(garmin: FakeGarmin) {
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider>
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={garmin} store={memoryStore()} auto={false} pollEveryMs={0}>
          {children ?? <Stack screenOptions={{ headerShown: false }} />}
        </WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout, '(tabs)/today/index': TodayIndex, '(tabs)/today/feeling': TodayFeeling,
    '(tabs)/today/options': TodayOptions, '(tabs)/today/new-week': TodayNewWeek,
    '(tabs)/plan/_layout': PlanLayout, '(tabs)/plan/index': PlanIndex, '(tabs)/plan/session/[id]': PlanSession,
    'watch/confirm': WatchConfirm,
  };
}

const press = async (id: string) => { await fireEvent.press(await screen.findByTestId(id)); };
const seen: [string, EventProps][] = [];
afterEach(() => { setAnalyticsSink(null); seen.length = 0; });

async function openFeeling(g = new FakeGarmin()) {
  setAnalyticsSink((e, p) => { seen.push([e, p]); });
  await renderRouter(app(g), { initialUrl: '/today' });
  // The next session's card keeps its three buttons: See the session, then Not feeling 100% and Move.
  const card = within(await screen.findByTestId('session-card'));
  expect(card.getByTestId('button-See the session')).toBeTruthy();
  expect(card.getByTestId('button-Move')).toBeTruthy();
  await fireEvent.press(card.getByTestId('button-Not feeling 100%'));
  return within(await screen.findByTestId('feeling-sheet'));
}

describe('Not feeling 100% → a feeling → its choices → the new week → the watch confirm', () => {
  it('asks how the runner feels, with the four feelings', async () => {
    const sheet = await openFeeling();
    expect(sheet.getByText('Not feeling 100%?')).toBeTruthy();
    expect(['tired', 'sore', 'sick', 'stressed'].map((k) => sheet.getByTestId(`feeling-${k}`).props.accessibilityLabel)).toEqual([
      'Tired. Heavy legs, low on energy', 'Sore. Stiff or aching from training', 'A bit sick. A cold or run down',
      'Stressed or poor sleep. A long day or a short night',
    ]);
    expect(seen.filter(([e]) => e === 'not_feeling_100_used')).toEqual([]); // nothing counted until a feeling is picked
  });

  it('tired: counted as reason tired, three choices, Ease off opens the new week pre-filled with the feeling, then the confirm', async () => {
    const g = new FakeGarmin();
    await openFeeling(g);
    await press('feeling-tired');
    // Counted once, as one known word, and the server sink would send exactly that.
    expect(seen.filter(([e]) => e === 'not_feeling_100_used')).toEqual([['not_feeling_100_used', { reason: 'tired' }]]);
    expect(serverPayload('not_feeling_100_used', seen[seen.length - 1][1])).toEqual({ name: 'not_feeling_100_used', properties: { reason: 'tired' } });
    const options = within(await screen.findByTestId('feeling-options'));
    expect(options.getByTestId('feeling-title')).toHaveTextContent('Tired');
    // Today's tempo is hard: Make it easier is the primary, then Rest today, then Ease off for a few days.
    const ids = ['feeling-choice-easier', 'feeling-choice-rest', 'feeling-choice-ease_off'];
    for (const id of ids) expect(options.getByTestId(id)).toBeTruthy();
    expect(options.queryByTestId('feeling-choice-as_planned')).toBeNull();
    await press('feeling-choice-ease_off');
    // The Life happened week for "unwell" since today, its caps line starting with the feeling.
    expect(await screen.findByTestId('diff-kicker')).toHaveTextContent('Tired · since today');
    expect(screen.getByTestId('diff-title')).toHaveTextContent('2 sessions change');
    expect(g.sent).toHaveLength(0);
    await press('button-Review watch changes');
    const confirm = within(await screen.findByTestId('confirm-sheet'));
    expect(confirm.getByText('2 changes on your watch')).toBeTruthy();
    expect(g.sent).toHaveLength(0); // nothing until confirmed
  });

  it('a bit sick: rest first, then no hard sessions, with the check-with-a-doctor line Daash already shows', async () => {
    await openFeeling();
    await press('feeling-sick');
    expect(seen.filter(([e]) => e === 'not_feeling_100_used')).toEqual([['not_feeling_100_used', { reason: 'sick' }]]);
    const options = within(await screen.findByTestId('feeling-options'));
    expect(options.getByText('Rest, and no hard sessions until it passes. Nothing changes until you confirm.')).toBeTruthy();
    expect(options.getByTestId('feeling-choice-rest')).toHaveTextContent('Rest today');
    expect(options.getByTestId('feeling-choice-ease_off')).toBeTruthy();
    expect(options.queryByTestId('feeling-choice-easier')).toBeNull();
    expect(options.queryByTestId('feeling-choice-swap')).toBeNull();
    expect(options.getByTestId('feeling-medical')).toHaveTextContent(MEDICAL);
    await press('feeling-choice-rest');
    expect(await screen.findByTestId('diff-kicker')).toHaveTextContent('A bit sick · Rest and recover · today');
  });

  it('sore and stressed are counted with their own words; Back returns to the feelings', async () => {
    await openFeeling();
    await press('feeling-sore');
    const sore = within(await screen.findByTestId('feeling-options'));
    expect(sore.getByTestId('feeling-choice-gentle')).toHaveTextContent('Shorter, easier runs');
    await fireEvent.press(sore.getByTestId('button-Back'));
    await press('feeling-stressed');
    expect(seen.filter(([e]) => e === 'not_feeling_100_used').map(([, p]) => p.reason)).toEqual(['sore', 'stressed']);
    const stressed = within(await screen.findByTestId('feeling-options'));
    expect(stressed.getByTestId('feeling-choice-easier')).toBeTruthy();
    expect(stressed.getByTestId('feeling-choice-swap')).toBeTruthy();
  });
});
