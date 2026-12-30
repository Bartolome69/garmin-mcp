// Not feeling 100% on a Plan session's screen (the web app's session screen has it between Move and Ask), end to end over
// the real routes on the persona's week (Fri 27 Nov: a tempo planned today, on the watch). It is the same sheet, provider and
// toast as Today's card (notFeeling.flows.test.tsx), with the same server rules: the button is there only when the server
// offers it for that session, so never for a session already run or past, or one not on Garmin's calendar. The sample's
// answers stand in for the server's (features/sample/not100.ts).
import { afterEach, describe, expect, it, jest } from '@jest/globals';
import { Stack } from 'expo-router';
import { act, fireEvent, renderRouter, screen, within } from 'expo-router/testing-library';
import type { ReactNode } from 'react';

import TabsLayout from './app/(tabs)/_layout';
import CoachIndex from './app/(tabs)/coach/index';
import { setAnalyticsSink } from './analytics/analytics';
import PlanLayout from './app/(tabs)/plan/_layout';
import PlanIndex from './app/(tabs)/plan/index';
import PlanNot100 from './app/(tabs)/plan/not100';
import PlanSession from './app/(tabs)/plan/session/[id]';
import TodayIndex from './app/(tabs)/today/index';
import TodayLayout from './app/(tabs)/today/_layout';
import { onPlanChanged } from './data/planChanged';
import { SessionDetailView } from './features/plan/SessionDetailView';
import { setSampleNot100RefusalsForTests } from './features/sample/not100';
import { Not100Provider, Not100Toast } from './features/today/Not100Provider';
import { memoryStore } from './features/watch/store';
import { FakeGarmin } from './features/watch/transport';
import { WatchProvider } from './features/watch/WatchProvider';
import { DEFAULT_FLAGS } from './flags/flags';
import { FlagsProvider } from './flags/FlagsProvider';
import { ThemeProvider } from './theme/ThemeProvider';
import { PERSONA_PLAN } from './testing/persona/plan';
import { usePersonaWeek } from './testing/persona/mocks';
jest.mock('./features/sample/today', () => require('./testing/persona/mocks').todayModule());
// The persona's week, with what the server adds to a session on Garmin's calendar that is today's or later and not a race:
// its schedule id and the offer (Today's card carries the same, features/sample/today.ts).
jest.mock('./features/sample/planVM', () => {
  const m = require('./testing/persona/mocks').planModule();
  return {
    ...m,
    samplePlanVM: (today: string, coach: boolean) => {
      const vm = m.samplePlanVM(today, coach);
      return { ...vm, weeks: vm.weeks.map((w: any) => ({ ...w, days: w.days.map((d: any) => ({ ...d, sessions: d.sessions.map((s: any) =>
        !s.done && s.date >= vm.today && s.type !== 'race' && s.watch?.state === 'on_watch'
          ? { ...s, scheduleId: Number(s.date.replace(/-/g, '')), not100: { prominent: false }, detail: s.detail && { ...s.detail, purposeLabel: s.type === 'tempo' ? 'threshold' : 'none' } } : s) })) })) };
    },
  };
});
usePersonaWeek();

function app(g = new FakeGarmin()) {
  // As the app's root: one Not feeling 100% provider and toast over Today and Plan alike.
  const Root = ({ children }: { children?: ReactNode }) => (
    <ThemeProvider>
      <FlagsProvider initial={DEFAULT_FLAGS}>
        <WatchProvider transport={g} store={memoryStore()} auto={false} pollEveryMs={0}>
          <Not100Provider>
            {children ?? <Stack screenOptions={{ headerShown: false }} />}
            <Not100Toast />
          </Not100Provider>
        </WatchProvider>
      </FlagsProvider>
    </ThemeProvider>
  );
  return {
    _layout: () => <Root />,
    '(tabs)/_layout': TabsLayout,
    '(tabs)/today/_layout': TodayLayout, '(tabs)/today/index': TodayIndex,
    '(tabs)/plan/_layout': PlanLayout, '(tabs)/plan/index': PlanIndex, '(tabs)/plan/session/[id]': PlanSession,
    '(tabs)/plan/not100': PlanNot100,
    '(tabs)/coach/index': CoachIndex,
  };
}

const press = async (id: string) => { await fireEvent.press(await screen.findByTestId(id)); };
/** The session screen's own button (Today's card, kept mounted in its tab, has one of the same name). */
const pressOnSession = async (id: string) => { await fireEvent.press(within(await screen.findByTestId('session')).getByTestId(id)); };
afterEach(() => { setSampleNot100RefusalsForTests(0); });

async function openSession(id: string) {
  await renderRouter(app(), { initialUrl: '/plan' });
  await screen.findByTestId('week-title');
  const { router } = require('expo-router');
  await act(async () => { router.push({ pathname: '/plan/session/[id]', params: { id } }); });
  return screen.findByTestId('session');
}

describe('run_purpose_seen', () => {
  it('a planned run opened is counted once, by the server\'s word for its purpose and nothing else', async () => {
    const seen: unknown[] = [];
    setAnalyticsSink((event, props) => { if (event === 'run_purpose_seen') seen.push(props); });
    try {
      await openSession('2026-11-27-tempo');
      expect(seen).toEqual([{ kind: 'threshold' }]);
      await pressOnSession('button-Not feeling 100%');
      await screen.findByTestId('not100-sheet');
      expect(seen).toHaveLength(1);
    } finally { setAnalyticsSink(null); }
  });
});

describe('Plan session: Not feeling 100%', () => {
  it('sits with Move, Swap and Skip, and opens the same sheet as Today: the choices for this session, naming its own day', async () => {
    await openSession('2026-11-27-tempo');
    const session = within(screen.getByTestId('session'));
    expect(['Move', 'Swap', 'Skip', 'Not feeling 100%'].map((l) => session.getAllByTestId(`button-${l}`).length)).toEqual([1, 1, 1, 1]);
    await fireEvent.press(session.getByTestId('button-Not feeling 100%'));
    const sheet = within(await screen.findByTestId('not100-sheet'));
    await screen.findByTestId('not100-choices');
    expect(sheet.getByTestId('not100-title')).toHaveTextContent('Not feeling 100%?');
    const rows = sheet.getAllByRole('radio').map((r) => r.props.accessibilityLabel as string);
    expect(rows.map((l) => l.split('. ')[0])).toEqual(['Make it easy', 'Lighter run', expect.stringMatching(/^Swap with /), 'Skip this run']);
    expect(sheet.getByTestId('button-Change my week').props.accessibilityState).toMatchObject({ disabled: true });
  });

  it('Change my week: the toast with the answer’s words and the watch’s and Undo; Plan and Today fetch again; back on the week', async () => {
    let fetched = 0;
    const stop = onPlanChanged(() => { fetched += 1; });
    try {
      await openSession('2026-11-27-tempo');
      await pressOnSession('button-Not feeling 100%');
      await press('not100-lighter');
      await press('button-Change my week');
      const toast = within(await screen.findByTestId('not100-toast'));
      expect(toast.getByTestId('not100-toast-text')).toHaveTextContent('Today\'s 10 km is now 8 km. Updated on your watch. Arrives at next sync.');
      // The session may be a different one now: the sheet and the session screen are gone, the week is there.
      expect(screen.queryByTestId('not100-sheet')).toBeNull();
      expect(screen.queryByTestId('session')).toBeNull();
      expect(await screen.findByTestId('week-title')).toBeTruthy();
      expect(fetched).toBe(1);
      await fireEvent.press(toast.getByTestId('toast-undo'));
      expect(await screen.findByText('Back as it was. Updated on your watch. Arrives at next sync.')).toBeTruthy();
      expect(fetched).toBe(2);
    } finally { stop(); }
  });

  it('Garmin refuses: the toast says so and nothing changed; the sheet is left on the week', async () => {
    setSampleNot100RefusalsForTests(1);
    await openSession('2026-11-27-tempo');
    await pressOnSession('button-Not feeling 100%');
    await press('not100-skip');
    await press('button-Change my week');
    expect(await screen.findByText('Couldn’t update your watch. Nothing changed. Try again in a moment.')).toBeTruthy();
  });

  it('a session the server does not offer it for has no button: one not on the watch, and a recorded or past one', async () => {
    // Next week's sessions are not on Garmin's calendar yet: no schedule id, no offer.
    await openSession('2026-12-02-intervals');
    expect(within(screen.getByTestId('session')).queryByTestId('button-Not feeling 100%')).toBeNull();
    expect(within(screen.getByTestId('session')).getByTestId('button-Move')).toBeTruthy();
  });

  it('SessionDetailView: never for a session that is done, a rest day, or one with no offer, whatever it carries', async () => {
    const base = PERSONA_PLAN.weeks[1].days.flatMap((d) => d.sessions).find((s) => s.id === '2026-11-27-tempo')!;
    const draw = (s: typeof base) => render(s);
    const render = (s: typeof base) => renderRouter({ _layout: () => <ThemeProvider><Stack screenOptions={{ headerShown: false }} /></ThemeProvider>,
      index: () => <ThemeProvider><SessionDetailView session={s} basis={PERSONA_PLAN.basis} coach={false} step={0} onStep={() => {}}
        actions={{ send: jest.fn(), resend: jest.fn(), remove: jest.fn(), trouble: jest.fn(), move: jest.fn(), swap: jest.fn(), skip: jest.fn(), not100: jest.fn() }} /></ThemeProvider> });
    await draw({ ...base, not100: { prominent: false } });
    expect(screen.getByTestId('button-Not feeling 100%')).toBeTruthy();
    await draw({ ...base, done: true, not100: { prominent: false } });
    expect(screen.queryByTestId('button-Not feeling 100%')).toBeNull();
    await draw({ ...base, type: 'rest', not100: { prominent: false } });
    expect(screen.queryByTestId('button-Not feeling 100%')).toBeNull();
    await draw({ ...base, not100: null });
    expect(screen.queryByTestId('button-Not feeling 100%')).toBeNull();
  });
});
